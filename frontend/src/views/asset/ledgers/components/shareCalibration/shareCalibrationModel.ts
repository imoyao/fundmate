/**
 * 「按账单校准份额」的载荷与文案（纯函数，可单测）。
 *
 * ## 背景
 * 错误清仓后持仓带 0 锚点 + 净额 0 → 域 B 差异表不生成行、自洽面板又过滤带锚点行，
 * 用户在界面上找不到能把份额改回正数的入口，只能改库。这里给持仓抽屉补一个直连
 * `kind='set'` 的校准入口：用户按账单填真实份额/成本/生效日，覆盖错误锚点。
 *
 * ## 为什么复用 set 而不是新增端点
 * 后端 `_apply_set`（reconciliation_decision.py）已内置全套语义：
 * - `anchor_kind='manual'` + `allow_anchor_rewind=True`：可覆盖更旧日期的 0 锚点；
 * - 正数份额走 `upsert_anchor_preserving_identity`，会把 cleared 复活成 active；
 * - 审计写 adjustment_logs。前端只负责把三件事填对，不重造派生口径。
 *
 * 定位持仓强依赖 ledger_id（后端 `_find_existing_position` 按 ledger_id + symbol），
 * 故 ledgerId 为必填；缺失时前端直接拒绝，避免「改到了别的账户的同码持仓」。
 */

import type { AdjustmentPayload } from "@/api/reconciliation";

/** 校准表单（只含用户填写的三件事 + 定位键） */
export interface ShareCalibrationForm {
  /** 按账单的真实份额（份，可小数） */
  quantity: number | null;
  /** 成本单价（元/份） */
  avgPrice: number | null;
  /** 生效日（YYYY-MM-DD）：以哪一天的事实校准 */
  snapshotDate: string;
}

/** 构造 set 载荷：份额与成本价都必须是正数（后端 upsert 要求 qty>0 且 price>0） */
export function buildCalibrationPayload(input: {
  form: ShareCalibrationForm;
  symbol: string;
  ledgerId: number;
  today: string;
}): AdjustmentPayload {
  const { form, symbol, ledgerId, today } = input;
  return {
    kind: "set",
    symbol,
    ledger_id: ledgerId,
    quantity: form.quantity ?? undefined,
    avg_price: form.avgPrice ?? undefined,
    snapshot_date: form.snapshotDate || today,
    reason: "按账单校准份额（持仓抽屉）：修正错误锚点"
  };
}

/**
 * 表单校验：返回错误消息数组，空数组表示可提交。
 * - 份额必须是正数（0 要走清仓按钮，不是校准）；
 * - 成本价必须 > 0：后端 `resolve_snapshot_intent` 硬校验 qty>0 且 price>0，
 *   传 0 会 400；份额成本都未知时让用户用别的入口，不猜一个 0。
 * - 生效日必填。
 */
export function validateCalibration(form: ShareCalibrationForm): string[] {
  const errors: string[] = [];
  if (form.quantity == null || Number(form.quantity) <= 0) {
    errors.push("份额必须大于 0（要清仓请用「按账单清仓」，不是校准）");
  }
  if (form.avgPrice == null || Number(form.avgPrice) <= 0) {
    errors.push("成本单价必须大于 0");
  }
  if (!form.snapshotDate) {
    errors.push("请选择生效日期");
  }
  return errors;
}

/** 二次确认文案：把「会覆盖现有锚点、不清历史流水」摆明，避免误点 */
export function calibrationConfirmText(input: {
  symbol: string;
  quantityNow: number | null;
  quantity: number;
  avgPrice: number;
  snapshotDate: string;
}): string {
  const now = input.quantityNow ?? 0;
  return (
    `将 ${input.symbol} 的份额从当前 ${now} 份校准为 ${input.quantity} 份` +
    `（成本 ${input.avgPrice} 元/份），并以 ${input.snapshotDate} 为人工锚点。\n\n` +
    `这会覆盖此前的锚点（含错误清仓写入的 0 锚点）、把持仓恢复为持有状态；` +
    `不会新增或修改任何交易流水。\n` +
    `请确认账单上这只在这一天确实持有 ${input.quantity} 份。`
  );
}

/** 成功提示：点明份额已按账单改写、锚点已更新 */
export function calibrationSuccessText(quantity: number): string {
  return `已按账单校准份额为 ${quantity} 份`;
}
