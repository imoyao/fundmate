import type { OcrHoldingRow, OcrRecognizeMeta, OcrTxnRow } from "@/api/ocr";

/**
 * 识别预览的共享类型与提示。
 *
 * 2026-12-08 大幅瘦身：`RecognizerImportModal`（对账中心 / 记一笔抽屉共用的识别弹窗）
 * 退役后，场景路由、候选组装、补码、失败文案等全部失去调用方——场景已固定为
 * `txn_import`（识别只发生在导入向导 Step 1），候选组装由 `onAiRowsFound` 负责，
 * 文案与判定统一收口到 `@/constants/ocr`。
 *
 * 这里只剩两样还有活口的东西：
 * - `PreviewRow`：交易行与持仓行的并集，自选页 `OcrCandidateList` 用；
 * - `truncationNoticeOf`：截断提示，自选页候选列表用。
 *
 * 新增用途前先想清楚：AI 识别的**结果去向**现在只有三条（导入预览 / 持仓预览 /
 * 自选直加），不要再往这里加第四条通道的专用逻辑。
 */

/** 预览行：交易行与持仓行的并集，表格按场景取不同列 */
export type PreviewRow = OcrTxnRow | OcrHoldingRow;

/**
 * 截断提示：识别到的行数多于单次上限时，明示「只展示了多少、还剩多少没展示」。
 *
 * 后端曾经静默截断——界面只显示前 N 条、也不说还有剩下的，用户以为识别全了。
 * 缺字段（旧后端不返回 total/returned）一律静默，避免把 undefined 拼进文案。
 */
export function truncationNoticeOf(
  returned: number,
  meta?: OcrRecognizeMeta
): string {
  const total = meta?.total;
  const limit = meta?.limit;
  const shown = meta?.returned ?? returned;
  if (!meta?.truncated || !total || !limit) return "";
  const omitted = Math.max(0, total - shown);
  return `本次共识别到 ${total} 条，仅展示前 ${shown} 条（单次上限 ${limit} 条）——如需处理剩余 ${omitted} 条，请缩小截图范围后重新识别`;
}
