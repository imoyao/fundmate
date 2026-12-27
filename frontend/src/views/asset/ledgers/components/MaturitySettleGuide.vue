<!--
  MaturitySettleGuide · 「到期了，现在结清吗」的引导（#931 / D114 / #3407）

  逆回购：到期已自动转现金，但流水还停在「只有买入」——引导去登记到期回款，
  复用 `LedgerReverseRepoSettleDialog`（同一条 POST /cash-like/reverse-repo/settle/）。

  银行理财（#3407）：到期后补贴「登记结清」入口（复用 `BankWealthSettleDialog`）；
  开放式（未设到期日）走「改市值」路径，不弹结清引导。判据在
  `positionMaturity.bankWealthDueForSettle`（纯函数、有单测）。
-->
<template>
  <LedgerReverseRepoSettleDialog
    v-model="visible"
    :ledger-id="ledgerId"
    :rows="selectedRows"
    :initial-symbol="initialSymbol"
    @settled="onSettled"
  />
  <BankWealthSettleDialog
    v-model:visible="bankVisible"
    :position="bankRow"
    @settled="onBankSettled"
  />
</template>

<script setup lang="ts">
import { computed, reactive, ref } from "vue";
import { ElMessageBox } from "element-plus";
import LedgerReverseRepoSettleDialog from "./LedgerReverseRepoSettleDialog.vue";
import BankWealthSettleDialog from "./BankWealthSettleDialog.vue";
import { bankWealthDueForSettle, dueSettleCandidate } from "./positionMaturity";
import type { CashLikeBreakdownRow } from "@/composables/ledger/types";
import type { useLedgerDetailPage } from "../composables/useLedgerDetailPage";

defineOptions({ name: "MaturitySettleGuide" });

type SettleRow = {
  id: number;
  asset_type?: string | null;
  symbol?: string | null;
  name?: string | null;
  maturity_date?: string | null;
  ownership_status?: string | null;
  market_value_override?: number | null;
};

// 与同目录各面板同一模式：页面 state 以整对象传入，reactive 代理后模板里直接绑，
// 不必把每个 ref 拆成单独 prop（这里只需要 ledgerId / 概览明细 / 两个 reload）。
const props = defineProps<{ page: ReturnType<typeof useLedgerDetailPage> }>();
const p = reactive(props.page);

const visible = ref(false);
const initialSymbol = ref("");
const selectedRows = ref<CashLikeBreakdownRow[]>([]);

const bankVisible = ref(false);
const bankRow = ref<{
  id: number;
  name?: string | null;
  symbol?: string | null;
  market_value_override?: number | null;
} | null>(null);

const ledgerId = computed(() => Number(p.ledgerId));

/**
 * 保存到期日后调用。命中判据就弹确认；用户点「登记回款/登记结清」才打开表单。
 *
 * 确认框而非直接弹表单：到期日填错了也会走到这里（改成过去日期本身就是常见误操作），
 * 上来就让填本金与回款日，等于把误操作直接推到一次真实写库之前。
 */
async function maybePrompt(row: SettleRow, maturityDate: string | null) {
  // 逆回购：仍需有在途本金才弹（判据见 dueSettleCandidate，已结清不弹）
  const candidate = dueSettleCandidate({
    assetType: row.asset_type,
    symbol: row.symbol,
    maturityDate,
    rows: p.summaryData?.cash_like_breakdown ?? []
  });
  if (candidate) {
    if (
      await confirmPrompt(
        "该到期日已过，这笔逆回购已转为现金、不再计入投资。现在登记到期回款吗？",
        "到期回款",
        "登记回款"
      )
    ) {
      selectedRows.value = [candidate];
      initialSymbol.value = candidate.symbol ?? "";
      visible.value = true;
    }
    return;
  }
  // 银行理财：已到期且未清仓 → 引导登记结清
  if (
    bankWealthDueForSettle({
      assetType: row.asset_type,
      maturityDate,
      ownershipStatus: row.ownership_status
    })
  ) {
    if (
      await confirmPrompt(
        "该理财已到期。现在登记结清吗？",
        "登记结清",
        "登记结清"
      )
    ) {
      openBankWealth(row);
    }
  }
}

async function confirmPrompt(
  message: string,
  title: string,
  confirmButtonText: string
): Promise<boolean> {
  try {
    await ElMessageBox.confirm(message, title, {
      confirmButtonText,
      cancelButtonText: "稍后",
      type: "warning"
    });
    return true;
  } catch {
    // 取消 = 什么都不做。稍后仍可从同一入口进入
    return false;
  }
}

/** 直接打开银行理财结清（弹窗里的「登记结清」按钮用） */
function openBankWealth(row: SettleRow) {
  bankRow.value = row;
  bankVisible.value = true;
}

/** 结清会同时改变在途本金与类现金余额：两者都要重取（只刷一个，页面两个数字会打架） */
function onSettled() {
  p.loadSummary();
  p.loadHoldings();
}

function onBankSettled() {
  onSettled();
}

// 父组件在保存成功后调用；没有默认动作，不做成 emits 是为了避免「保存 → 弹窗」的
// 时序再走一遍事件链（父组件已经拿到了这次保存的结果，再绕一圈只会多一个状态）。
defineExpose({ maybePrompt, openBankWealth });
</script>
