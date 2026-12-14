// frontend/src/views/explore/components/nationalTeam/useNationalTeamData.ts
//
// 「国家队ETF」档的数据编排：主源 funddb + 兜底 da.cony.fun 并发取数，
// 合并为 `NtUnified`。两源都失败才显示错误态（不展示假数据）。

import { ref } from "vue";
import type { NtUnified } from "@/types/nationalTeam";
import {
  buildUnified,
  fetchConyBundle,
  fetchFunddbSnapshot
} from "@/utils/nationalTeamSources";

export function useNationalTeamData() {
  const loading = ref(false);
  const failed = ref(false);
  const data = ref<NtUnified | null>(null);
  const lastError = ref("");

  async function load() {
    loading.value = true;
    failed.value = false;
    lastError.value = "";

    const [fRes, cRes] = await Promise.allSettled([
      fetchFunddbSnapshot(),
      fetchConyBundle()
    ]);
    const funddb = fRes.status === "fulfilled" ? fRes.value : null;
    const cony = cRes.status === "fulfilled" ? cRes.value : null;
    if (fRes.status === "rejected") {
      console.warn("funddb 主源失败，尝试降级到 da.cony.fun：", fRes.reason);
    }
    if (cRes.status === "rejected") {
      console.warn("da.cony.fun 兜底源失败：", cRes.reason);
    }

    try {
      data.value = buildUnified(funddb, cony);
    } catch (e) {
      data.value = null;
      failed.value = true;
      lastError.value = e instanceof Error ? e.message : String(e);
    } finally {
      loading.value = false;
    }
  }

  return { loading, failed, data, lastError, load };
}
