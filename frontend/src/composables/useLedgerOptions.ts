// 本地账本候选（绑定 / 对账选择落点时用）：一次拉取、按需刷新。
//
// 单独成 composable 而不是写在页面里：连接抽屉的「账本绑定」与对账页的入口
// 选择态都要这份列表，两处都不该自己拼 `getLedgers` 的响应形态。

import { ref } from "vue";
import { getLedgers, type LedgerListItem } from "@/api/ledger";
import { errorMessageOf } from "@/utils/errorMessage";

export function useLedgerOptions() {
  const ledgers = ref<LedgerListItem[]>([]);
  const loading = ref(false);
  const error = ref("");
  let loaded = false;
  let seq = 0;

  /** 读取正常账本（不含归档：归档账本不该再作为新的同步落点）。 */
  async function load(force = false): Promise<void> {
    if (loading.value || (loaded && !force)) return;
    const current = ++seq;
    loading.value = true;
    error.value = "";
    try {
      const response = await getLedgers();
      if (current !== seq) return;
      ledgers.value = response.data ?? [];
      loaded = true;
    } catch (e) {
      if (current !== seq) return;
      error.value = errorMessageOf(e) || "账本列表读取失败，请稍后重试";
    } finally {
      if (current === seq) loading.value = false;
    }
  }

  return { ledgers, loading, error, load };
}
