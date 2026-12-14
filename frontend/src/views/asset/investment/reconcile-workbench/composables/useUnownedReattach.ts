/**
 * 无归属组的判据与主动作分派（从 ReconItemAction 抽出，SFC 保持 400 行内）。
 *
 * 「核对并挂回」的预览与写入**不在这里**：二次确认是一层独立 UI
 * （`UnownedReattachDialog`），旧实现用 `ElMessageBox` 拼四行字符串，用户读不出
 * 「这一按会发生什么」（2026-12-14 截图）。这里只留两件事：
 *
 * 1. `unownedReattachTarget`：能不能挂、挂到哪条持仓的判据；
 * 2. `runUnownedPrimary`：无归属组的主行动作分派（补字段 / 重建 / 核对挂回）。
 *
 * 为什么「核对挂回」要单独一条写路径：通用 `/dangling-refs/reattach/` 只认
 * 「指针指向已删持仓」的悬空行，无归属行（position_id 为空）走它必 400；而只等夜间
 * 回填又让用户看着流水与持仓对不上、页面却没有任何可点的入口。这里走后端专用端点：
 * 唯一候选现算校验 + 清 orphan 标记 + 带闸门重算 + 审计，写前必须先看预览并二次确认。
 */
import type { DanglingRefGroup } from "@/api/reconciliation";
import type { DanglingActionDecision } from "../utils/danglingRefEnrichScope";

/** 卡片上的候选只是提示；真正能不能挂由后端现算，这里只挡明显不可能的情况 */
export function unownedReattachTarget(
  group: DanglingRefGroup | null
): number | null {
  if (!group || !group.flags.includes("auto_attach_after_enrich")) return null;
  return group.candidates?.length === 1 ? group.candidates[0]!.id : null;
}

/** 无归属组的主动作分派：补字段 / 重建走原弹窗，等回填组走核对挂回 */
export function runUnownedPrimary(
  decision: DanglingActionDecision,
  group: DanglingRefGroup,
  hooks: {
    onFill: () => void;
    onRebuild: () => void;
    /** 打开核对挂回弹窗：目标持仓与预览都在弹窗里现算，这里只递组 */
    onReattach: (group: DanglingRefGroup) => void;
  }
): void {
  const outcome = decision.unowned?.outcome;
  if (outcome === "fill") {
    hooks.onFill();
    return;
  }
  if (outcome === "rebuild") {
    hooks.onRebuild();
    return;
  }
  if (outcome === "wait") hooks.onReattach(group);
}
