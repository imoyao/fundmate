/**
 * `CompareAddDialog` 的纯逻辑（可单测）：按品类过滤搜索结果、经理码剥 `MGR_` 前缀、
 * 上限提示与「开始对比」文案。组件只管交互与渲染，判据集中在这里。
 *
 * 口径与后端 `services/manager/manager_code.bare_manager_code` 一致：
 * 后端搜索把经理码下发成 `MGR_<mgr_code>`，展示 / 入篮前统一剥前缀并小写，
 * 发对比请求时仍由后端归一（前端不改写请求参数字符串）。
 */
import {
  COMPARE_KIND_LABELS,
  COMPARE_LIMITS,
  COMPARE_MIN,
  type CompareKind
} from "@/composables/compareKinds";

/** 搜索源最小形状（`useAssetSearch` 的结果项结构兼容此接口） */
export interface CompareSearchSource {
  code: string;
  symbol?: string;
  name: string;
  type: string;
  extra?: { company?: string | null } | null;
}

/** 规范化后的候选：symbol 已按品类剥前缀，company 仅经理品类有值 */
export interface CompareSearchCandidate {
  symbol: string;
  name: string;
  company: string;
}

/** `MGR_xxx` → 裸 `mgr_code`（不区分大小写剥 4 位并小写）；空串返回空串 */
export function bareManagerCode(raw: string | null | undefined): string {
  const text = (raw || "").trim();
  if (!text) return "";
  const stripped = text.toUpperCase().startsWith("MGR_") ? text.slice(4) : text;
  return stripped.toLowerCase();
}

/** 搜索结果项 → 入篮 symbol（经理剥 `MGR_`；其余原样，仅去首尾空白） */
export function symbolForKind(
  kind: CompareKind,
  item: Pick<CompareSearchSource, "code" | "symbol">
): string {
  const raw = (item.symbol || item.code || "").trim();
  if (!raw) return "";
  return kind === "manager" ? bareManagerCode(raw) : raw;
}

/** 单条结果 → 候选；品类不符或 symbol 为空返回 null（不把其它品类塞进本篮） */
export function toCompareCandidate(
  kind: CompareKind,
  item: CompareSearchSource
): CompareSearchCandidate | null {
  if (item.type !== kind) return null;
  const symbol = symbolForKind(kind, item);
  if (!symbol) return null;
  const name = (item.name || "").trim() || symbol;
  const company =
    kind === "manager" ? String(item.extra?.company ?? "").trim() : "";
  return { symbol, name, company };
}

/** 按品类过滤 + 去重保序候选清单 */
export function filterCompareCandidates(
  kind: CompareKind,
  items: readonly CompareSearchSource[]
): CompareSearchCandidate[] {
  const seen = new Set<string>();
  const out: CompareSearchCandidate[] = [];
  for (const item of items) {
    const candidate = toCompareCandidate(kind, item);
    if (!candidate || seen.has(candidate.symbol)) continue;
    seen.add(candidate.symbol);
    out.push(candidate);
  }
  return out;
}

/** 达上限提示（与 CompareToggle 同一套文案口径） */
export function addLimitHint(kind: CompareKind): string {
  return `最多对比 ${COMPARE_LIMITS[kind]} 个${COMPARE_KIND_LABELS[kind]}，先移除一个`;
}

/** 是否够数开始对比（≥ COMPARE_MIN） */
export function canStartCompare(count: number): boolean {
  return count >= COMPARE_MIN;
}

/** 底部主按钮文案：不够数时明确告知还差 1 个 */
export function startCompareLabel(count: number): string {
  return canStartCompare(count) ? `开始对比（${count}）` : "再选 1 个";
}

/** 搜不到同品类结果时的退化说明（通用搜索不能硬塞非同类标的进对比） */
export const KIND_SEARCH_HINT =
  "当前仅支持按品类搜索，可到详情页 / 自选行点「对比」加入";

/** 弹窗标题按品类区分 */
export function dialogTitle(kind: CompareKind): string {
  return `添加对比${COMPARE_KIND_LABELS[kind]}`;
}

/** 搜索框占位文案按品类区分 */
export function searchPlaceholder(kind: CompareKind): string {
  if (kind === "manager") return "搜索基金经理姓名";
  return `搜索${COMPARE_KIND_LABELS[kind]}名称或代码`;
}
