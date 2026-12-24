/**
 * 详情页「市场背景」取数：申万一级归属 × 行业拥挤度（形态二）。
 *
 * 从 ProductMarketContextSection 抽出，供两处消费：
 * - 识别卡（compact）：股票/ETF 单行业，只要一个数字；
 * - 完整卡：基金/指数多行业分布。
 *
 * 纪律不变：两路 Promise.allSettled 互不阻塞（归属取不到仍显空态、拥挤度取不到
 * 仍显行业名），按 item_code === industry_code 裸六位码精确对齐，任一失败不让
 * 对方消失，也绝不显示 0。行数口径见 marketContextModel.ts。
 */
import { computed, ref, watch, toValue, type MaybeRefOrGetter } from "vue";
import { getIndustryProfile, type IndustryProfile } from "@/api/products";
import { getMultiItems } from "@/api/temperature";
import {
  buildMarketContextRows,
  type CrowdingItemLike
} from "@/views/product/components/marketContextModel";

export function useMarketContext(
  symbol: MaybeRefOrGetter<string>,
  assetType: MaybeRefOrGetter<string>
) {
  const loading = ref(false);
  const failed = ref(false);
  const profile = ref<IndustryProfile | null>(null);
  const crowdingItems = ref<CrowdingItemLike[]>([]);
  const crowdingDate = ref("");

  const rows = computed(() =>
    buildMarketContextRows(profile.value, crowdingItems.value)
  );
  const primary = computed(() => rows.value[0] ?? null);

  async function load() {
    const sym = toValue(symbol);
    if (!sym) return;
    loading.value = true;
    failed.value = false;
    profile.value = null;
    crowdingItems.value = [];
    crowdingDate.value = "";
    try {
      const [profileResult, crowdingResult] = await Promise.allSettled([
        getIndustryProfile({ symbol: sym, asset_type: toValue(assetType) }),
        getMultiItems("industry_crowding")
      ]);
      if (profileResult.status === "fulfilled") {
        profile.value = profileResult.value.data ?? null;
      } else {
        failed.value = true;
      }
      if (crowdingResult.status === "fulfilled") {
        crowdingItems.value = (crowdingResult.value.data?.items ??
          []) as CrowdingItemLike[];
        crowdingDate.value = crowdingResult.value.data?.date || "";
      }
    } finally {
      loading.value = false;
    }
  }

  watch(() => [toValue(symbol), toValue(assetType)], load, { immediate: true });

  return { loading, failed, profile, rows, primary, crowdingDate, load };
}
