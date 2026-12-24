import { getTransactions, type TransactionRecord } from "@/api/transactions";

/**
 * 卖出重复录入的软提示判据（只确认、不硬拦）。
 *
 * 为什么是 5 个字段：账本 + 标的 + 卖出类型 + 归属日 + 数量。
 * - 单价 / 手续费刻意不比：它们是用户手填的，填错不该让重复检测漏判（LOF 交割单价
 *   与当日净值本就不同，1.13 vs 1.1150）；
 * - 标的用后端 `symbol` 过滤的变体归一（transaction_symbol_scope）：`SZ162411`
 *   与 `162411` 是同一只，字面量比对会像对账中心修正前那样把两笔拆开；
 * - 加账本与买卖类型：否则同日回转、跨账本真两笔会误报。
 *
 * 归属日按 confirm_date 优先、trade_date 兜底（#3453），与交易列表的「有效日」
 * 筛选同源。命中只弹一次确认——判据分不清真两笔时，硬拦等于替用户删账（#3448）。
 */
export interface DuplicateSellProbe {
  ledger_id?: number | null;
  symbol?: string | null;
  op_type?: string | null;
  quantity?: number | null;
  confirm_date?: string | null;
  trade_date?: string | null;
}

export interface DuplicateSellHit {
  id: number;
  symbol: string | null;
  day: string;
  shares: number;
  price: number;
}

/** 归属日：确认日优先、交易日兜底；截到日粒度，避开 DateTime 的时分秒。 */
export function effectiveDayOf(row: {
  confirm_date?: string | null;
  trade_date?: string | null;
}): string | null {
  const confirm = row.confirm_date ? String(row.confirm_date).slice(0, 10) : "";
  if (confirm) return confirm;
  return row.trade_date ? String(row.trade_date).slice(0, 10) : null;
}

/** 份额按最小单位（1e-4 份）取整比较，避开浮点误差。 */
function sameShares(a: number, b: number): boolean {
  return Math.round(a * 10000) === Math.round(b * 10000);
}

/**
 * 在已按「标的 + 类型 + 有效日」查出的流水里，按账本 + 数量精筛重复项。
 * 后两道本地再钉一次：接口参数若因版本漂移漏传，不能让防呆静默失效。
 */
export function matchDuplicateSell(
  rows: TransactionRecord[],
  probe: DuplicateSellProbe
): DuplicateSellHit | null {
  const day = effectiveDayOf(probe);
  const shares = Number(probe.quantity ?? 0);
  if (
    !probe.symbol ||
    !day ||
    !shares ||
    shares <= 0 ||
    probe.ledger_id == null
  ) {
    return null;
  }
  for (const row of rows) {
    if (row.ledger_id !== probe.ledger_id) continue;
    if (row.type !== "sell") continue;
    if (effectiveDayOf(row) !== day) continue;
    if (!sameShares(Number(row.quantity), shares)) continue;
    return {
      id: row.id,
      symbol: row.symbol,
      day,
      shares: Number(row.quantity),
      price: Number(row.price)
    };
  }
  return null;
}

/** 提交前查库：后端已做场内外变体归一 + 有效日筛选，本地只剩账本 / 数量精筛。 */
export async function findDuplicateSell(
  probe: DuplicateSellProbe
): Promise<DuplicateSellHit | null> {
  const day = effectiveDayOf(probe);
  if (!probe.symbol || !day || probe.ledger_id == null) return null;
  const res = await getTransactions({
    symbol: probe.symbol,
    type: "sell",
    time_range: "custom",
    start_date: day,
    end_date: day,
    page: 1,
    per_page: 100
  });
  return matchDuplicateSell(res.data ?? [], probe);
}

/** 确认框文案：点名流水的身份信息，让用户一眼认出「那笔已经在库里」。 */
export function duplicateSellMessage(hit: DuplicateSellHit): string {
  return (
    `这笔卖出可能已经记过了：流水 #${hit.id}（${hit.day} ${hit.symbol ?? "无代码"} ` +
    `${hit.shares} 份 · 成交价 ¥${hit.price}）。` +
    "重复录入会把同一笔卖出记两遍，导致持仓与盈亏失真。请确认是否真的要再记一笔。"
  );
}
