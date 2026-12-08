/**
 * AI 识别（OCR）文案与判定的**唯一来源**。
 *
 * 全站有三处 AI 识别入口（2026-12-08 收敛，识别弹窗已退役）：
 * ① 导入向导 Step 1 的 AI 档（`AiInputPanel`，识别交易）、② E账户「AI 识别」面板
 * （`EaccountAiPanel`，识别持仓）、③ 自选页（`OcrImportModal`，加自选）。
 *
 * 三处的**结果去向**本来就不同（导入预览 / 持仓预览 / 自选直加），必须分开；
 * 但用户看到的「还剩几次、为什么失败、什么都没识别到」这三类提示必须是同一句。
 * 此前各写一套，漂移出的问题很具体：交易识别的弹窗顶着「今日**持仓**识别额度」，
 * E账户面板失败时只说「AI 识别失败，请稍后重试」——而 503 / 超时其实**不消耗次数**，
 * 不说清楚用户会以为额度被白扣了。
 *
 * 本文件只管文案与判定，不碰任何 UI 结构/样式：面板、页面各自决定怎么摆。
 */

import { apiErrorMessage } from "@/utils/apiError";
import type { OcrRecognizeMeta } from "@/api/ocr";

/** 额度条标签。不写「持仓 / 交易」——额度按 feature 独立计，入口本身已表明场景 */
export const OCR_USAGE_LABEL = "今日 AI 识别额度剩余";

/** 剩余次数低于此值即提示「额度紧张」 */
export const LOW_QUOTA = 2;
/** 拉取额度失败时的兜底总次数 */
export const DEFAULT_QUOTA = 5;
/** 额度用尽的门槛（后端 remaining 可能返回负） */
const EMPTY_QUOTA = 0;

/** 额度条提示文案（三态：正常留空 / 紧张 / 用尽） */
export function usageHintOf(remaining: number, occupied: boolean): string {
  if (occupied) return "额度已用尽，请明日再试";
  if (remaining <= LOW_QUOTA) return "额度紧张，谨慎使用";
  return "";
}

/** 额度条状态类名（驱动配色） */
export function usageStateClassOf(
  remaining: number,
  occupied: boolean
): "" | "is-low" | "is-used-up" {
  if (occupied) return "is-used-up";
  if (remaining <= LOW_QUOTA) return "is-low";
  return "";
}

/** 额度条图标 */
export function usageIconOf(remaining: number, occupied: boolean): string {
  if (occupied) return "ep:warning";
  if (remaining <= LOW_QUOTA) return "ep:bell";
  return "ep:magic-stick";
}

/** 「开始识别」是否可点：额度 + 当前输入方式是否已有内容 */
export function canRecognizeOf(input: {
  remaining: number;
  occupied: boolean;
  tab: "image" | "text";
  hasImage: boolean;
  text: string;
}): boolean {
  if (input.occupied || input.remaining <= EMPTY_QUOTA) return false;
  if (input.tab === "image") return input.hasImage;
  return input.text.trim().length > 0;
}

/** 额度为 0 时点「开始识别」的提示（文本通道与图片通道共用） */
export const EMPTY_QUOTA_HINT = "今日 AI 识别额度已用完，请明日再试";

/**
 * 一条都没识别到时的提示。
 *
 * 不再分「交易记录 / 有效持仓」：同一句话对四个入口都成立，场景由入口自己表明。
 * 「检查图片清晰度或文本格式」是用户此刻唯一能做的两件事，别写成「请重试」。
 */
export const RECOGNIZE_EMPTY_HINT =
  "未能识别出记录，请检查图片清晰度或文本格式";

/**
 * 识别结果的「已入库重复」汇总提醒（四处入口共用）。
 *
 * 后端 preview_records 已用 import_hash 精确指纹 + 跨来源近似命中查库打 is_duplicate，
 * 但识别完成时提示只报「识别到 N 条」——重复数藏在预览表角落的「重复」小标签里，
 * 用户据此反馈「识别有重复却没提醒」。本函数在识别完成那一刻显式说出来：
 * 默认跳过的语义与 #1882 一致（keep_duplicate 是用户显式逃生门），措辞不得改成
 * 「已拦截」——那是落库阶段才发生的事，预览阶段只是标记。
 */
export function duplicateRowsNoticeOf(
  rows: ReadonlyArray<{ is_duplicate?: boolean }>
): string {
  const count = rows.filter(r => r.is_duplicate).length;
  return count > 0
    ? `其中 ${count} 条与已有记录重复，默认跳过入库；如需保留请在预览中逐行勾选`
    : "";
}

/**
 * 重复识别提示：同一份内容短时窗内再次识别时明示「刚识别过」+ 本次仍扣配额。
 * 后端只提示不拦截（模型输出有波动，硬拦会破坏合理重试）；图片与文本两条通道
 * 都下发 duplicate_hint，故措辞用「这份内容」而非「这张图片」。
 */
export function duplicateNoticeOf(meta?: OcrRecognizeMeta): string {
  const hint = meta?.duplicate_hint;
  if (!hint) return "";
  const minutes = Math.max(1, Math.round(hint.seconds_ago / 60));
  return `这份内容约 ${minutes} 分钟前刚识别过（第 ${hint.count} 次）；本次识别已正常消耗 1 次额度，如需重试请确认结果是否有误`;
}

/** 识别失败的错误对象形态（axios 响应 + 可能的业务码） */
export type RecognizeError = {
  response?: { status?: number; data?: { message?: string } };
  code?: string;
  message?: string;
};

/**
 * 识别失败提示：503 / 超时都**不消耗次数**，措辞必须点明这一点（用户据此决定是否
 * 重试）。返回 level 供调用方决定弹 warning 还是 error。
 *
 * 信封文案优先：后端在 429 里会回「今日 xx 次已用完」这类带上下文的句子，必须让它
 * 盖过前端兜底句（`apiErrorMessage` 的判据顺序见 utils/apiError.ts）。
 */
export function recognizeFailureOf(e: unknown): {
  message: string;
  level: "warning" | "error";
} {
  const err = e as RecognizeError;
  const status = err.response?.status;
  if (status === 503) {
    return {
      message: "AI 识别服务暂时繁忙，请稍后重试（失败不消耗次数）",
      level: "error"
    };
  }
  if (status === 429) {
    return {
      message: apiErrorMessage(e, EMPTY_QUOTA_HINT),
      level: "warning"
    };
  }
  if (err.code === "ECONNABORTED" || err.message?.includes("timeout")) {
    return {
      message: "识别超时，请稍后重试（失败不消耗次数）",
      level: "error"
    };
  }
  return {
    message: apiErrorMessage(e, "识别失败，请重试"),
    level: "error"
  };
}
