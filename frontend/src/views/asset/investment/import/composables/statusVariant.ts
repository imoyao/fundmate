import type { StatusKind } from "./statusKind";

/**
 * 状态种类 → 语义色的唯一映射（二期，docs/design/import-ui-unification.md §2.2）。
 *
 * 与 `statusKindOf`（判定）分居两侧：那边回答「这行是什么状态」，这里回答
 * 「这个状态该是什么颜色」。用 `Record<StatusKind, …>` 而不是部分键——
 * statusKind 新增种类而忘记配色时，这里**编译期**就红，不会像模板 `v-else`
 * 那样静默吞掉。
 *
 * 严重度对齐 import/ 页既有 el-tag 用色（改前视觉等价）：
 * - info：需要看一眼但不是问题（已随兑付清仓 / 待补全 / 含手续费）
 * - warning：有疑问要动手或核对（税有疑问 / 重复 / 疑似重复 / 代码未匹配 /
 *   金额不符 / 待确认）
 * - danger：无法导入（错误）
 * - success：正常
 */
export type StatusVariant = "success" | "warning" | "info" | "danger";

const VARIANT_OF_KIND: Record<StatusKind, StatusVariant> = {
  consumed: "info",
  linkWarning: "warning",
  duplicate: "warning",
  duplicateWarning: "warning",
  error: "danger",
  missingCode: "warning",
  blocked: "info",
  mismatch: "warning",
  feeExplained: "info",
  calculated: "warning",
  ok: "success"
};

export function statusVariantOf(kind: StatusKind): StatusVariant {
  return VARIANT_OF_KIND[kind];
}
