/**
 * 探市「黑马候选」档的数据与状态（#3718）。
 *
 * 列表完全由 /api/market/blackhorse-candidates/ 决定：后端已按任期年化回报排序、
 * 已过滤门槛并绑定代表作；这里只做取数、空态与跳转，**不重算业绩、不补假数据**。
 * 纯格式化口径在 blackhorseDisplay.ts，便于脱离 Supabase/router 单测。
 */

import { onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import {
  getBlackhorseCandidates,
  type BlackhorseCandidate
} from "@/api/blackhorse";
import { bareFundCode } from "./blackhorseDisplay";

export {
  annualizedClass,
  bareFundCode,
  formatAnnualized,
  formatDays,
  formatHealthFlags,
  formatPassedRatio,
  formatScale,
  formatScorePercentile
} from "./blackhorseDisplay";

export function useBlackhorseCandidates() {
  const router = useRouter();
  const candidates = ref<BlackhorseCandidate[]>([]);
  const asOf = ref("");
  const stale = ref(false);
  const loading = ref(false);
  const failed = ref(false);
  const emptyMessage = ref("");

  async function load() {
    loading.value = true;
    failed.value = false;
    try {
      const response = await getBlackhorseCandidates();
      const payload = response?.data;
      candidates.value = Array.isArray(payload?.candidates)
        ? payload.candidates
        : [];
      asOf.value = payload?.as_of ?? "";
      stale.value = payload?.stale === true;
      // 「暂无候选」由后端给出；取数失败时前端自己给出同样诚实的表述，不造样例行。
      emptyMessage.value = payload?.empty_message || "暂无候选";
    } catch {
      failed.value = true;
      candidates.value = [];
      emptyMessage.value = "候选数据暂时取不到，请稍后重试";
    } finally {
      loading.value = false;
    }
  }

  onMounted(load);

  const openFund = (code: string | null | undefined) => {
    const bare = bareFundCode(code);
    if (!bare) return;
    void router.push(`/fund/${bare}`);
  };

  return {
    candidates,
    asOf,
    stale,
    loading,
    failed,
    emptyMessage,
    load,
    openFund
  };
}
