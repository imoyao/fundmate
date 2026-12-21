import { ref, watch } from "vue";
import { getManagerProfile, type ManagerProfileResult } from "@/api/products";
import { unwrap } from "./quickViewModel";

/**
 * 基金经理速览抽屉的档案拉取（2026-12-21，用户反馈「经理抽屉只显示公司、还显示了两遍」）。
 *
 * 按需拉：只有打开的是经理抽屉才发请求（`useQuickViewDetail` 同款纪律——
 * 列表主请求里混入经理档案会拖慢整张表）。
 *
 * 取的是既有端点 `/api/products/manager-profile/`：返回
 * `funds[]`（任职基金，含 `is_classic` 代表作标记）、`best_return_display`（最佳回报）、
 * `scale_display`（在管规模）、`tenure_display`（从业年限）。
 * **入参是 `MGR_<mgr_code>` 原样**——归一（剥前缀 / 大小写）在后端单点做。
 */
export function useQuickViewManager(opts: {
  open: () => boolean;
  symbol: () => string | undefined;
  isManager: () => boolean;
}) {
  const managerLoading = ref(false);
  const managerProfile = ref<ManagerProfileResult | null>(null);

  async function loadProfile(symbol: string) {
    managerLoading.value = true;
    managerProfile.value = null;
    try {
      const res = await getManagerProfile({ mgr_code: symbol });
      managerProfile.value = unwrap<ManagerProfileResult>(res);
    } catch {
      // 档案拿不到就整块不渲染（抽屉其余内容照常），不拿假数据占位
      managerProfile.value = null;
    } finally {
      managerLoading.value = false;
    }
  }

  watch(
    () => [opts.open(), opts.symbol(), opts.isManager()] as const,
    ([open, symbol, isMgr]) => {
      if (!open || !isMgr || !symbol) return;
      void loadProfile(String(symbol));
    },
    { immediate: true }
  );

  return { managerLoading, managerProfile };
}
