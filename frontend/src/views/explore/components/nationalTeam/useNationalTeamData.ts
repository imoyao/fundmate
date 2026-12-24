// frontend/src/views/explore/components/nationalTeam/useNationalTeamData.ts
//
// 「国家队ETF」档的数据编排：三源并发取数——
//   主源 funddb（韭圈儿每日看板）+ 兜底 da.cony.fun → 合并为 `NtUnified` 骨架；
//   第三源 fundfof（宽基申赎监控台）→ 增强层，失败不影响前两源。
// 两源都失败才显示错误态（不展示假数据）。

import { ref } from "vue";
import type { NtUnified } from "@/types/nationalTeam";
import {
  buildUnified,
  fetchConyBundle,
  fetchFunddbSnapshot
} from "@/utils/nationalTeamSources";
import { fetchFundfofDashboard } from "@/utils/fundfofSources";

export function useNationalTeamData() {
  const loading = ref(false);
  const failed = ref(false);
  const data = ref<NtUnified | null>(null);
  const lastError = ref("");

  async function load() {
    loading.value = true;
    failed.value = false;
    lastError.value = "";

    const [fRes, cRes, foRes] = await Promise.allSettled([
      fetchFunddbSnapshot(),
      fetchConyBundle(),
      fetchFundfofDashboard()
    ]);
    const funddb = fRes.status === "fulfilled" ? fRes.value : null;
    const cony = cRes.status === "fulfilled" ? cRes.value : null;
    const fundfof = foRes.status === "fulfilled" ? foRes.value : null;
    if (fRes.status === "rejected") {
      console.warn("funddb 主源失败，尝试降级到 da.cony.fun：", fRes.reason);
    }
    if (cRes.status === "rejected") {
      console.warn("da.cony.fun 兜底源失败：", cRes.reason);
    }
    if (foRes.status === "rejected") {
      console.warn("fundfof 监控台源失败，增强区块将不展示：", foRes.reason);
    }

    try {
      data.value = buildUnified(funddb, cony);
      data.value.fundfof = fundfof;
      data.value.sourceStatus.fundfof = fundfof ? "ok" : "fail";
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
