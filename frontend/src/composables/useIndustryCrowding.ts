/**
 * 行业拥挤度索引（详情页持仓明细 / 经理前十大重仓共用）。
 *
 * 纪律同「市场背景」卡：只按 `item_code === industry_code`（裸六位申万码）精确对齐，
 * 绝不按中文行业名模糊匹配。取数失败 → 空索引，展示层显「—」，不造数。
 */
import { onMounted, ref } from "vue";
import { getMultiItems } from "@/api/temperature";
import {
  buildCrowdingIndex,
  type CrowdingCell,
  type CrowdingItemLike
} from "@/views/product/components/marketContextModel";

interface CrowdingPayload {
  index: Map<string, CrowdingCell>;
  date: string;
}

/** 同一页面多处消费（持仓明细 / 经理重仓）共用一个请求 */
let pending: Promise<CrowdingPayload> | null = null;

function fetchCrowding(): Promise<CrowdingPayload> {
  if (!pending) {
    pending = getMultiItems("industry_crowding")
      .then(res => ({
        index: buildCrowdingIndex(
          (res.data?.items ?? []) as CrowdingItemLike[]
        ),
        date: res.data?.date || ""
      }))
      .catch(() => {
        // 失败不缓存，允许下一次重试
        pending = null;
        return { index: new Map<string, CrowdingCell>(), date: "" };
      });
  }
  return pending;
}

export function useIndustryCrowding() {
  const index = ref<Map<string, CrowdingCell>>(new Map());
  const date = ref("");

  async function load() {
    const payload = await fetchCrowding();
    index.value = payload.index;
    date.value = payload.date;
  }

  onMounted(load);

  return { index, date, load };
}
