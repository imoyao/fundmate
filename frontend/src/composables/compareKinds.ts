/**
 * 对比品类的**纯常量与纯函数**（#1969 §10.1）。
 *
 * 从 `compareBasket.ts` 拆出的理由：`compareBasket` 在模块级创建了
 * `useSyncedPreference` 单例（读 localStorage、依赖 api 层），任何只是想要
 * 「品类清单 / 上限 / 文案」的纯逻辑（如 `CompareAddDialog` 的过滤函数）
 * 一旦 import 它，就会连带拉起整条浏览器依赖链——单测在无 Supabase 环境下
 * 直接起不来。品类是产品常量，不该有副作用。
 *
 * `compareBasket` 继续 re-export 这些符号（外部 import 路径不变）。
 */

export type CompareKind = "fund" | "index" | "manager";

export const COMPARE_KINDS: readonly CompareKind[] = [
  "fund",
  "index",
  "manager"
];

/** 前端上限与后端闸门一致；统一来源在这里，后端响应 limits 若在则覆盖显示 */
export const COMPARE_LIMITS: Record<CompareKind, number> = {
  fund: 5,
  index: 5,
  manager: 4
};

export const COMPARE_MIN = 2;

export const COMPARE_KIND_LABELS: Record<CompareKind, string> = {
  fund: "基金",
  index: "指数",
  manager: "基金经理"
};

export function kindFromPath(segment?: string | null): CompareKind | null {
  if (segment === "fund" || segment === "index" || segment === "manager") {
    return segment;
  }
  return null;
}
