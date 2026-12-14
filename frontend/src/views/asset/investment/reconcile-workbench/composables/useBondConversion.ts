/**
 * 转股候选面板的数据与写操作（#3644）。
 *
 * WHY 抽出来：面板 `.vue` 的模板 + 样式已接近 400 行闸门，而这里全是「拉数据 /
 * 二次确认 / 调接口 / 报错」——与渲染无关。按项目既有拆分口径（编排 + 数据 +
 * 纯函数 + 区块）放到 composable，组件只留「摆什么」。
 *
 * 口径提醒：候选是**实时派生**的，`load()` 每次都是全量重扫；结转成功后必须
 * 重新 load 并通知页面（金额与已实现都变了，别的域也要重拉）。
 */
import { computed, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import type {
  BondConversionCandidate,
  BondConversionIgnore
} from "@/api/reconciliation";
import {
  applyBondConversion,
  ignoreBondConversion,
  listBondConversionCandidates,
  listBondConversionIgnores,
  undoBondConversionIgnore
} from "@/api/reconciliation";
import { centsToYuan, formatAmount } from "@/utils/currency";
import { reconGroupTitle } from "../utils/reconDisplay";

/** 金额展示统一入口：后端一律整数分。 */
export function formatCents(cents: number): string {
  return `¥${formatAmount(centsToYuan(cents))}`;
}

/** 份额已由后端转成「张 / 股」，这里只做千分位，不再二次换算。 */
export function formatShares(value: number): string {
  return value.toLocaleString("zh-CN", { maximumFractionDigits: 4 });
}

/** 后端的 400 带可读 message（面值守恒不过 / 已有成组标记），优先展示它。 */
function errorMessage(e: unknown, fallback: string): string {
  const res = e as { response?: { data?: { message?: string } } } | undefined;
  return res?.response?.data?.message || fallback;
}

export function useBondConversion(onChanged?: () => void) {
  const open = ref(false);
  const ignoredOpen = ref(false);
  const loading = ref(false);
  const loadError = ref("");
  const candidates = ref<BondConversionCandidate[]>([]);
  const ignored = ref<BondConversionIgnore[]>([]);
  const applyingKey = ref<string | null>(null);
  const busy = computed(() => applyingKey.value !== null);

  async function load(): Promise<void> {
    loading.value = true;
    try {
      const [listRes, ignoredRes] = await Promise.all([
        listBondConversionCandidates(),
        listBondConversionIgnores()
      ]);
      candidates.value = listRes.data?.candidates ?? [];
      ignored.value = ignoredRes.data ?? [];
      loadError.value = "";
    } catch {
      // 静默清空会让「没有待确认」与「没加载出来」长得一样，故显式报出来并给重试
      candidates.value = [];
      ignored.value = [];
      loadError.value = "转股候选没能加载，检查网络后重试";
    } finally {
      loading.value = false;
    }
  }

  function toggle(): void {
    open.value = !open.value;
    if (open.value && !loadError.value && candidates.value.length === 0) {
      void load();
    }
  }

  /** 结转会改金额与已实现，属于不可逆的账务动作，故二次确认并把数字摆出来。 */
  async function confirmApply(item: BondConversionCandidate): Promise<void> {
    try {
      await ElMessageBox.confirm(
        `把「${reconGroupTitle(item.bond_symbol, item.bond_name)}」的账面成本 ` +
          `${formatCents(item.bond_book_cost_cents)} 承接到「${reconGroupTitle(
            item.stock_symbol,
            item.stock_name
          )}」上？\n` +
          `债腿金额将改为 ${formatCents(item.bond_amount_after_cents)}（转换日已实现 0），` +
          `股腿金额改为 ${formatCents(item.stock_amount_after_cents)}。`,
        "确认这是转股",
        {
          confirmButtonText: "确认结转",
          cancelButtonText: "再看看",
          type: "warning"
        }
      );
    } catch {
      return; // 用户取消
    }

    applyingKey.value = item.pair_key;
    try {
      const res = await applyBondConversion({
        bond_transaction_id: item.bond_transaction_id,
        stock_transaction_id: item.stock_transaction_id,
        reason: "对账工作台确认转股"
      });
      const no = res.data?.group_no;
      ElMessage.success(no ? `已按账面价值结转（${no}）` : "已按账面价值结转");
      await load();
      onChanged?.();
    } catch (e) {
      ElMessage.error(errorMessage(e, "结转失败，流水未改动"));
    } finally {
      applyingKey.value = null;
    }
  }

  async function markNotConversion(
    item: BondConversionCandidate
  ): Promise<void> {
    applyingKey.value = item.pair_key;
    try {
      await ignoreBondConversion(
        item.bond_transaction_id,
        item.stock_transaction_id,
        { reason: "对账工作台判定不是转股" }
      );
      ElMessage.success("已记录，之后不再提示这一对");
      await load();
    } catch (e) {
      ElMessage.error(errorMessage(e, "记录失败，请重试"));
    } finally {
      applyingKey.value = null;
    }
  }

  async function undoIgnore(row: BondConversionIgnore): Promise<void> {
    applyingKey.value = row.pair_key;
    try {
      await undoBondConversionIgnore(row.id);
      ElMessage.success("已撤销忽略");
      await load();
    } catch (e) {
      ElMessage.error(errorMessage(e, "撤销失败，请重试"));
    } finally {
      applyingKey.value = null;
    }
  }

  return {
    open,
    ignoredOpen,
    loading,
    loadError,
    candidates,
    ignored,
    applyingKey,
    busy,
    load,
    toggle,
    confirmApply,
    markNotConversion,
    undoIgnore
  };
}
