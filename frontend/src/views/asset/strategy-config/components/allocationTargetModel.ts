import type {
  AllocationData,
  AllocationTargetInput
} from "@/api/strategyEngine";
import { productRoute } from "@/utils/productIdentity";
import { getTypeLabel } from "@/constants/assetType";

/**
 * 目标配比卡的派生口径（#980 拆分自 `AllocationTargetCard.vue`）。
 *
 * 只读态展示后端算好的事实（当前 / 目标 / 偏离 / 是否越线），编辑态把用户输入
 * 覆盖到「目标」一列；两种形态走同一个 `buildVisibleRows`，避免两套模板漂移。
 */

/** 编辑行：target 为 null 表示「这一行不设目标」，保存时会被剔除 */
export interface EditRow {
  symbol: string;
  name: string;
  target: number | null;
}

/** 表格一行（只读 / 编辑两态共用） */
export interface VisibleRow {
  symbol: string;
  name: string;
  /** 品类中文标签（ProductDisplay 的弱化小字），未知 / 空品类为空串不渲染 */
  type_label: string;
  /** 产品详情页路由；空串 = 该品类暂无详情页，只读态也不拼链接 */
  detail_route: string;
  weight_pct: number;
  target_pct: number | null;
  deviation_pct: number | null;
  breached: boolean;
  target: number | null;
}

/** 进入编辑态：把后端事实复制成本地可改的行 */
export function toEditRows(data: AllocationData | null): EditRow[] {
  return (data?.items ?? []).map(item => ({
    symbol: item.symbol,
    name: item.name || item.symbol,
    target: item.target_pct
  }));
}

/**
 * 每行展示所需：把编辑行的目标值合并回后端返回的事实行。
 *
 * 编辑态下「目标」以用户输入为准，但「当前 / 是否越线」仍用后端事实——
 * 越线是后端按已存目标算的，编辑中的 buffer 还没生效。
 */
export function buildVisibleRows(
  data: AllocationData | null,
  editing: boolean,
  rows: EditRow[]
): VisibleRow[] {
  const items = data?.items ?? [];
  if (!editing) {
    return items.map(item => ({
      symbol: item.symbol,
      name: item.name || item.symbol,
      type_label: getTypeLabel(item.asset_type || ""),
      detail_route: productRoute({
        assetType: item.asset_type || "",
        symbol: item.symbol
      }),
      weight_pct: item.weight_pct,
      target_pct: item.target_pct,
      deviation_pct: item.deviation_pct,
      breached: item.breached,
      target: item.target_pct
    }));
  }
  return rows.map(row => {
    const item = items.find(i => i.symbol === row.symbol);
    return {
      symbol: row.symbol,
      name: row.name,
      type_label: getTypeLabel(item?.asset_type || ""),
      detail_route: productRoute({
        assetType: item?.asset_type || "",
        symbol: row.symbol
      }),
      weight_pct: item?.weight_pct ?? 0,
      target_pct: row.target,
      deviation_pct:
        row.target === null ? null : (item?.weight_pct ?? 0) - row.target,
      breached: item?.breached ?? false,
      target: row.target
    };
  });
}

/** 编辑态顶部提示：目标总和（百分点，不强制 100） */
export function sumTargets(rows: EditRow[]): number {
  return rows.reduce((sum, row) => sum + (row.target ?? 0), 0);
}

/** 可添加的标的 = 当前持仓里还没出现在编辑行里的 */
export function buildAddableSymbols(
  data: AllocationData | null,
  rows: EditRow[]
): { symbol: string; name: string }[] {
  const taken = new Set(rows.map(row => row.symbol));
  return (data?.items ?? [])
    .filter(item => !taken.has(item.symbol))
    .map(item => ({ symbol: item.symbol, name: item.name || item.symbol }));
}

/**
 * 保存：只提交填了数字的那些行。
 *
 * 后端是**整体覆盖**语义——没提交就等于「这个标的没有目标」，
 * 所以留空的行不能带上 0（0% 是一个合法目标，会被当成真目标写进去）。
 */
export function buildSaveItems(rows: EditRow[]): AllocationTargetInput[] {
  return rows
    .filter(row => row.target !== null)
    .map(row => ({ symbol: row.symbol, target_weight: row.target as number }));
}

/**
 * 百分点展示：最多两位小数、去掉无意义的尾零。
 * 阈值「5」显示成「5」比「5.00」更像人话；占比 46.2 仍保留一位。
 */
export function formatPct(value: number | null | undefined): string {
  return String(Number((value ?? 0).toFixed(2)));
}

/** 偏离带正负号：正号要显式补出来，负数自带符号（且不得取绝对值） */
export function signedPct(value: number): string {
  return value > 0 ? `+${formatPct(value)}` : formatPct(value);
}

export type BatchFillMode = "equal" | "current" | "custom";

function round2(value: number): number {
  return Math.round(value * 100) / 100;
}

/**
 * 把一组非负权重折算成合计 100% 的两位小数占比。
 * 舍入尾差补到权重最大的一项，保证合计严格 100；全为 0 时退化为等权。
 */
export function distributeToHundred(weights: number[]): number[] {
  if (weights.length === 0) return [];
  const safe = weights.map(value =>
    Number.isFinite(value) ? Math.max(0, value) : 0
  );
  const total = safe.reduce((sum, value) => sum + value, 0);
  const base = total > 0 ? safe : safe.map(() => 1);
  const baseTotal = total > 0 ? total : safe.length;
  const shares = base.map(value => round2((value / baseTotal) * 100));
  const residual = round2(100 - shares.reduce((sum, value) => sum + value, 0));
  if (residual !== 0) {
    let adjustIndex = 0;
    for (let i = 1; i < base.length; i += 1) {
      if (base[i] > base[adjustIndex]) adjustIndex = i;
    }
    shares[adjustIndex] = round2(shares[adjustIndex] + residual);
  }
  return shares;
}

/** 批量等权：所选标的均分 100% */
export function buildEqualTargets(symbols: string[]): Record<string, number> {
  const shares = distributeToHundred(symbols.map(() => 1));
  return Object.fromEntries(
    symbols.map((symbol, index) => [symbol, shares[index]])
  );
}

/** 批量按当前市值归一：保留所选标的的相对结构并缩放到 100% */
export function buildCurrentWeightTargets(
  items: Array<{ symbol: string; weight_pct: number }>,
  symbols: string[]
): Record<string, number> {
  const bySymbol = new Map(items.map(item => [item.symbol, item.weight_pct]));
  const shares = distributeToHundred(
    symbols.map(symbol => bySymbol.get(symbol) ?? 0)
  );
  return Object.fromEntries(
    symbols.map((symbol, index) => [symbol, shares[index]])
  );
}

/** 把批量结果写回编辑行：未选中的行保持原目标不动 */
export function applyBatchTargets(
  rows: EditRow[],
  targets: Record<string, number>
): EditRow[] {
  return rows.map(row =>
    Object.prototype.hasOwnProperty.call(targets, row.symbol)
      ? { ...row, target: round2(targets[row.symbol]) }
      : row
  );
}
