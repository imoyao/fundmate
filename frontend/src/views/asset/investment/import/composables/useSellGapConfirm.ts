import { ref } from "vue";
import { ElMessage } from "element-plus";
import { checkSellGaps, type SellGapProposal } from "@/api/importer";
import { submitVenueTransfer } from "@/api/positions";
import { genIdempotencyKey } from "@/utils/idempotency";

/**
 * 卖出前兜底（D152 第 4 点）：提交导入**之前**问一句「这笔份额是从场外转来的吗」。
 *
 * 为什么必须有这一问、不能自动补腿：四道门（场内挂牌 / 场外有余额 / 同码 / 时序）
 * 全都只是**必要条件**。「场外 390 份是长期底仓、场内另买了 390 份但那天忘了记」
 * 同样满足四门，自动补会把一笔真实买入抹成转托管（成本平移、场所改写、现金流说谎）。
 *
 * 确认后走的是**真实转托管接口**（两腿落库、日期用户可改），不是伪造流水：
 * 转完那份额就在场内持仓里，随后的导入卖出必然挂得上，孤儿从机制上消失。
 */
export function useSellGapConfirm() {
  const visible = ref(false);
  const proposals = ref<SellGapProposal[]>([]);
  const submitting = ref(false);
  let resolver: ((ok: boolean) => void) | null = null;

  function ask(items: SellGapProposal[]): Promise<boolean> {
    proposals.value = items;
    visible.value = true;
    return new Promise<boolean>(resolve => {
      resolver = resolve;
    });
  }

  function settle(ok: boolean) {
    visible.value = false;
    resolver?.(ok);
    resolver = null;
  }

  /** 用户选「照原样导入」：不补腿，继续落库（孤儿行为与既有一致） */
  function proceedAsIs() {
    settle(true);
  }

  /**
   * 用户关掉弹窗（X / ESC）：本次**不导入**。
   *
   * 不能把「关掉」读成「同意照原样导入」——那等于用一个 ESC 替用户做了一次
   * 「我知道会落孤儿」的决定，而用户很可能只是想先去看一眼持仓。
   */
  function abort() {
    settle(false);
  }

  /**
   * 确认：**先补两腿、再放行导入**。
   *
   * 到账日由弹窗自己持有（`dates` 与 proposals 同序），确认时随事件带出来——
   * 不让子组件改父层数组，避免「改 prop」与「改本地副本」两套状态互相打脸。
   *
   * 任一条转托管失败就中断（不猜、不继续导入），把后端原文抛给用户——
   * 半成功会让「已转一半 + 其余仍孤儿」，比整批不做更难对账。
   */
  async function confirmAndTransfer(dates: string[]) {
    submitting.value = true;
    try {
      for (const [i, item] of proposals.value.entries()) {
        if (item.transfer_quantity <= 0) continue;
        await submitVenueTransfer(item.otc_position_id, {
          to_venue: "EXCHANGE",
          quantity: item.transfer_quantity,
          fee: 0,
          trade_date: dates[i] || item.suggested_transfer_date,
          ledger_id: item.ledger_id,
          notes: `卖出前补记：${item.exchange_symbol} 卖出 ${item.sell_date}`,
          idempotency_key: genIdempotencyKey()
        });
      }
      const short = proposals.value.reduce((sum, it) => sum + it.short_by, 0);
      if (short > 0) {
        ElMessage.warning(
          `已转 ${proposals.value.length} 笔，但仍有 ${short} 份场外余额不足，这部分卖出仍会落孤儿`
        );
      }
      settle(true);
    } catch (e) {
      ElMessage.error(
        (e as { response?: { data?: { message?: string } } })?.response?.data
          ?.message || "转托管失败，已中止导入（避免只转一半）"
      );
      settle(false);
    } finally {
      submitting.value = false;
    }
  }

  /**
   * 向导入口：检查 → 有提案就问 → 返回是否放行。
   *
   * 检查失败**放行**（兜底是增值行为，不能拦住整批导入），但明确告知用户——
   * 静默失败会让「本该问一句」的场合悄悄落成孤儿，而用户以为已经检查过。
   */
  async function guardBeforeImport(rows: unknown[]): Promise<boolean> {
    try {
      const res = await checkSellGaps(rows as never[]);
      const items = res.data?.proposals ?? [];
      if (!items.length) return true;
      return await ask(items);
    } catch {
      ElMessage.warning("卖出兜底检查失败，本次仍按原样导入（卖出可能落孤儿）");
      return true;
    }
  }

  return {
    visible,
    proposals,
    submitting,
    ask,
    proceedAsIs,
    abort,
    confirmAndTransfer,
    guardBeforeImport
  };
}
