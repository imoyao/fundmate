import { ref, watch } from "vue";
import {
  getManagerProfile,
  type ManagerProfileResult
} from "@/api/products/manager";
import { unwrap } from "./quickViewModel";
import { bareManagerCode } from "@/utils/productIdentity";

/**
 * 基金经理速览的「代表作 / 年化」按需取数（#1864）。
 *
 * 自选列表只下发 `manager_company`（头部已展示，不再在正文重复）。
 * 代表作与年化在 `manager-profile` 端点里，只有点开经理抽屉才需要——
 * 和成分与调仓一样按需拉取，不进列表主请求。
 *
 * symbol 形如 `MGR_XXXX`，端点要裸 mgr_code，故剥前缀（仓库统一约定见
 * `services/manager/manager_code.py`）；空 / 非经理不拉。
 */
export function useQuickViewManager(opts: {
  open: () => boolean;
  symbol: () => string | undefined;
  isManager: () => boolean;
}) {
  const loading = ref(false);
  const profile = ref<ManagerProfileResult | null>(null);

  let token = 0;
  async function load(symbol: string) {
    const my = ++token;
    const bare = bareManagerCode(symbol);
    if (!bare) return;
    loading.value = true;
    try {
      const res = await getManagerProfile({ mgr_code: bare, fund_limit: 5 });
      if (my !== token) return;
      profile.value = unwrap<ManagerProfileResult>(res);
    } catch {
      if (my === token) profile.value = null;
    } finally {
      if (my === token) loading.value = false;
    }
  }

  watch(
    () => [opts.open(), opts.symbol(), opts.isManager()] as const,
    ([open, symbol, isMgr]) => {
      if (!open || !isMgr || !symbol) {
        profile.value = null;
        return;
      }
      void load(symbol);
    },
    { immediate: true }
  );

  return { loading, profile };
}
