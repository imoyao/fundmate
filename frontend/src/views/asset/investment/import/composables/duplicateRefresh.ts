/**
 * 判重刷新结果的合并与提交前收敛（2026-12-14 导入 0 条事故）。
 *
 * 背景：预览行在用户补码 / 改日期份额后，重复判定使用的字段已经变了，但行上的
 * is_duplicate 还是 parse 阶段的旧值。若直接提交，后端落库前复核会用新字段
 * 再判一次、静默拦掉一批，用户看到「导入完成 0 笔」。
 *
 * 修复分两步，都收口在本模块（纯函数，便于单测）：
 * 1. mergeRefreshedDuplicates：把后端刷新的判重字段按 _rowKey 合并回预览行，
 *    **只覆盖判重相关字段**，绝不动前端客户端字段（_rowKey / _ignored /
 *    编辑态 / children），避免整行替换把它们冲掉。
 * 2. convergeBeforeSubmit：提交前对勾选集再做一次收敛——新标成重复的行从提交集
 *    剔除、返回被剔除的行供界面明确提示。
 *
 * 判据本身仍只有后端一份（preview_dedup_refresh.refresh_preview_duplicates），本模块
 * 只做「结果如何回填 / 如何拦截」的编排，不复制任何阈值。
 */

import type { ImportPreviewRow } from "@/api/importer";
import type { PreviewRow } from "./previewRow";

/** 后端判重刷新会改写的服务端字段（白名单：绝不让整行替换冲掉客户端字段） */
const DEDUP_FIELDS = [
  "is_duplicate",
  "duplicate_reason",
  "duplicate_of",
  "import_hash",
  "hash_stale"
] as const;

/** 提交前收敛的结果 */
export interface SubmitConvergence {
  /** 剔除新重复行后的提交行 */
  rows: PreviewRow[];
  /** 本次被剔除（新判为重复）的行，供界面明确提示 */
  blocked: PreviewRow[];
}

/**
 * 把后端刷新后的行按 _rowKey 合并回现有预览行，返回真正发生判重变化的行。
 *
 * 只写 DEDUP_FIELDS，其余字段（尤其 _rowKey / _ignored / 编辑态 / children）
 * 保持前端原值——后端 jsonify 回来的行不带这些键，整行替换会丢。
 */
export function mergeRefreshedDuplicates(
  current: PreviewRow[],
  refreshed: ImportPreviewRow[]
): PreviewRow[] {
  const byKey = new Map(current.map(r => [r._rowKey, r]));
  const changed: PreviewRow[] = [];
  for (const fresh of refreshed) {
    const key = (fresh as PreviewRow)._rowKey;
    const row = key ? byKey.get(key) : undefined;
    if (!row) continue;
    let touched = false;
    for (const field of DEDUP_FIELDS) {
      const val = (fresh as unknown as Record<string, unknown>)[field];
      if (val === undefined) continue;
      if ((row as unknown as Record<string, unknown>)[field] !== val)
        touched = true;
      (row as unknown as Record<string, unknown>)[field] = val;
    }
    if (touched) changed.push(row);
  }
  return changed;
}

/**
 * 提交前对勾选集收敛：新判为重复 / 仍有错误 / 被忽略 / 不可入账的行都剔除。
 *
 * 与 confirmImport 原有的 rowsToImport 过滤口径一致，额外多一条 is_duplicate
 * 一律剔除 —— 这是本次事故的关键：用户在预览里勾过的行，判重刷新后可能变成
 * 重复，不能让它悄悄进后台再被拦。
 *
 * 注：这里不保留 #1882 的 keep_duplicate 逃生门。用户 2026-12-14 明确要求
 * 「重复的直接拦住、不可以导入」，逃生门的手动勾选在预览表格里已禁用，
 * 提交端自然也不该再放行；后端字段保留供历史草稿 / 其他通道兼容。
 */
export function convergeBeforeSubmit(
  selected: PreviewRow[],
  isBlocked: (row: PreviewRow) => boolean
): SubmitConvergence {
  const rows: PreviewRow[] = [];
  const blocked: PreviewRow[] = [];
  for (const row of selected) {
    if (row.error || row._ignored || isBlocked(row)) continue;
    if (row.is_duplicate) {
      blocked.push(row);
      continue;
    }
    rows.push(row);
  }
  return { rows, blocked };
}
