import { buyQuantityMeta } from "@/components/QuickEntry/buyQuantityMeta";
import type { PositionPreview } from "@/api/types";
import { formatQuantity } from "@/utils/format";

/**
 * 「本次变更」条的展示模型（纯函数，可单测）。
 *
 * 为什么不把这几条判断写在 `.vue` 模板里：数量单位（张/股/份）、是否算「新增」、
 * 到账与支出何时要同时列 —— 都是**口径**，写在模板里就只能靠看界面验证。
 * 模型层则是断言：输入一个 preview 对象，产出确定的几行文字。
 */

export interface ImpactCashLine {
  label: string;
  amount: number;
}

export interface ImpactSummary {
  /** 数量变化：`30 → 0 张` / 新增时为 `新增 100 股` / 不变时为 `100 股` */
  quantityText: string;
  /** 现金流分项（到账 / 支出 / 手续费 / 净额），按展示顺序 */
  cashLines: ImpactCashLine[];
  /** 已实现盈亏（元）；null = 本次不产生 */
  realizedPnl: number | null;
  /** 后端告警文案（清仓、派生腿、新建…） */
  warnings: string[];
  /** 派生腿条数（卖出回款自动申购等） */
  derivedCount: number;
}

/**
 * 品种 → 数量单位。复用买入表单的同一份映射（`buyQuantityMeta`），
 * 不在这里新写一张「bond → 张」的表 —— 两处口径分叉时，预览条会说「30 股」，
 * 而同一页的买入表单说「30 张」。
 */
export function unitOf(assetType: string | null | undefined): string {
  return buyQuantityMeta({ type: assetType ?? undefined }).unit;
}

/** 数量格式化：份保留 2 位（与全站一致），股/张取整并加千分位（30 张不是 30.00 张） */
export function formatImpactQuantity(value: number, unit: string): string {
  return unit === "份"
    ? formatQuantity(value)
    : Math.round(value).toLocaleString("zh-CN");
}

export function summarizeImpact(
  preview: PositionPreview,
  unit?: string
): ImpactSummary {
  const pos = preview.position;
  const resolvedUnit = unit ?? unitOf(pos?.asset_type);

  let quantityText = "";
  if (pos) {
    const before = formatImpactQuantity(pos.quantity_before, resolvedUnit);
    const after = formatImpactQuantity(pos.quantity_after, resolvedUnit);
    if (pos.created) {
      quantityText = `新增 ${after} ${resolvedUnit}`;
    } else if (pos.quantity_before === pos.quantity_after) {
      quantityText = `${after} ${resolvedUnit}（不变）`;
    } else {
      quantityText = `${before} → ${after} ${resolvedUnit}`;
    }
  }

  const cash = preview.cash;
  const cashLines: ImpactCashLine[] = [];
  if (cash) {
    if (cash.received > 0)
      cashLines.push({ label: "到账", amount: cash.received });
    if (cash.paid > 0) cashLines.push({ label: "支出", amount: cash.paid });
    if (cash.fee > 0) cashLines.push({ label: "手续费", amount: -cash.fee });
    // 一进一出（卖出回款 + 自动申购）时净额必须显式给：否则用户看到两条相反金额，
    // 只能自己心算「钱到底留没留下」。
    if (cash.received > 0 && cash.paid > 0) {
      cashLines.push({ label: "净额", amount: cash.net });
    }
  }

  return {
    quantityText,
    cashLines,
    realizedPnl: preview.realized_pnl,
    warnings: preview.warnings.map(w => w.message),
    derivedCount: (preview.transactions ?? []).filter(t => t.derived).length
  };
}
