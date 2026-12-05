/**
 * 无归属组「核对并挂回」的执行逻辑（从 ReconItemAction 抽出，SFC 保持 400 行内）。
 *
 * 为什么单独一条写路径：通用 `/dangling-refs/reattach/` 只认「指针指向已删持仓」的
 * 悬空行，无归属行（position_id 为空）走它必 400；而只等夜间回填又让用户看着流水
 * 与持仓对不上、页面却没有任何可点的入口。这里走后端专用端点：唯一候选现算校验 +
 * 清 orphan 标记 + 带闸门重算 + 审计，写前必须先看预览并二次确认。
 */
import { ElMessage, ElMessageBox } from "element-plus";
import {
  previewUnownedReattach,
  reattachUnowned,
  type DanglingRefGroup
} from "@/api/reconciliation";
import { errorMessageOf } from "@/utils/errorMessage";
import { reconQuantity } from "../utils/reconDisplay";
import type { DanglingActionDecision } from "../utils/danglingRefEnrichScope";

/** 卡片上的候选只是提示；真正能不能挂由后端现算，这里只挡明显不可能的情况 */
export function unownedReattachTarget(
  group: DanglingRefGroup | null
): number | null {
  if (!group || !group.flags.includes("auto_attach_after_enrich")) return null;
  return group.candidates?.length === 1 ? group.candidates[0]!.id : null;
}

/** 预览 → 二次确认 → 挂回重算；返回是否真的写过（供调用方决定是否刷新列表） */
export async function confirmAndReattachUnowned(
  group: DanglingRefGroup
): Promise<boolean> {
  const targetId = unownedReattachTarget(group);
  if (targetId === null) {
    ElMessage.warning("这组没有唯一对应的持仓，不能自动挂回；请补全标的或删除");
    return false;
  }
  const transactionIds = group.transactions.map(t => t.id);
  try {
    const res = await previewUnownedReattach({
      transaction_ids: transactionIds,
      target_position_id: targetId
    });
    const preview = res.data;
    const target = preview.target_position;
    const targetLabel = target
      ? `${target.symbol}（#${target.id}）`
      : `#${targetId}`;
    await ElMessageBox.confirm(
      [
        `将把 ${preview.txn_count} 笔流水挂回持仓「${targetLabel}」`,
        `挂回后份额预计：${reconQuantity(preview.quantity_before)} → ${reconQuantity(preview.quantity_if_recomputed)}`,
        ...preview.warnings
      ].join("\n"),
      "核对并挂回",
      {
        // 不自洽（safe=false）时弱化确认（红色描边）、强化取消（主色）：
        // 危险操作不能被塑造成默认动作。
        confirmButtonText: preview.safe ? "确认挂回并重算" : "仍然挂回并重算",
        cancelButtonText: "取消",
        confirmButtonClass: preview.safe ? "" : "el-button--danger is-plain",
        cancelButtonClass: preview.safe ? "" : "el-button--primary",
        type: "warning"
      }
    );
    await reattachUnowned({
      transaction_ids: transactionIds,
      target_position_id: targetId,
      reason: "对账工作台核对后挂回"
    });
    ElMessage.success("已挂回并按流水重算份额");
    return true;
  } catch (e) {
    if (e === "cancel" || e === "close") return false;
    ElMessage.error(errorMessageOf(e));
    return false;
  }
}

/** 无归属组的主动作分派：补字段 / 重建走原弹窗，等回填组走核对挂回 */
export function runUnownedPrimary(
  decision: DanglingActionDecision,
  group: DanglingRefGroup,
  hooks: { onFill: () => void; onRebuild: () => void; onDone: () => void }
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
  if (outcome === "wait") {
    void confirmAndReattachUnowned(group).then(ok => {
      if (ok) hooks.onDone();
    });
  }
}
