import type { ManagerDeepSection, ManagerOpinion } from "@/api/products";

/**
 * 见基行事深画像卡片的展示纯函数（2026-12-17）。
 *
 * 上游 section.data 是异构的（dict 或 list[dict]），组件不该散落 `typeof` 判断。
 * 这里统一归一成可渲染结构，钉住两件事：
 * 1. 客观 section 只做**结构化展示**，不解读、不评价；
 * 2. 平台 AI 定性标签有稳定的中文名映射 + 「平台判断」标记，供折叠区使用。
 */

/** 经理画像 dict 里字段 → 中文标签。未登记的字段跳过（不把原始 key 暴露给用户） */
const PROFILE_FIELD_LABELS: Record<string, string> = {
  psn_name: "姓名",
  inst_name: "任职机构",
  inst_full_name: "机构全称",
  education: "学历",
  experience_time: "从业年限",
  fund_num_now: "现任基金数",
  turnover_rate: "换手率",
  net_value: "管理规模",
  gender: "性别"
};

/**
 * 表格型 section 的列映射：只挑核心几列（全字段有 14 列，铺开既不读也不美）。
 * 顺序即列顺序。未登记字段不展示——少而准，不把原始 key 丢给用户。
 */
const TABLE_COLUMNS: Record<string, string> = {
  year: "年度",
  report_date: "报告期",
  return_rate: "收益率",
  max_drawdown: "最大回撤",
  sharpe: "夏普",
  turnover_rate: "换手率"
};

/** 平台 AI 定性字段 → 中文标签（折叠区用，明确是「平台判断」不是事实） */
const PLATFORM_LABELS: Record<string, string> = {
  style_type: "行文风格",
  style_reason: "判断依据",
  style_attitude: "沟通态度",
  style_content_quality: "内容质量",
  style_investment_concept: "投资理念",
  style_strategic: "披露策略",
  buy_industry: "看好行业",
  sell_industry: "看淡行业",
  unclear_industry: "态度不明行业"
};

export interface ProfileFact {
  label: string;
  value: string;
}

export interface SectionTable {
  columns: string[];
  rows: string[][];
}

/** 数值/空值 → 展示文本。空值不编造，统一「—」 */
function cell(v: unknown): string {
  if (v == null || v === "") return "—";
  if (typeof v === "number") {
    if (!Number.isFinite(v)) return "—";
    return String(v);
  }
  return String(v);
}

/** 「经理画像」dict → 有序键值对（只留登记字段，跳过 null） */
export function profileFacts(data: unknown): ProfileFact[] {
  if (!data || typeof data !== "object" || Array.isArray(data)) return [];
  const obj = data as Record<string, unknown>;
  return Object.entries(PROFILE_FIELD_LABELS)
    .map(([key, label]) => ({ label, value: cell(obj[key]) }))
    .filter(f => f.value !== "—");
}

/** 这些字段上游是小数比率（0.275 = 27.5%），展示成百分比才可读 */
const PERCENT_FIELDS = new Set(["return_rate", "max_drawdown"]);

function tableCell(key: string, v: unknown): string {
  if (PERCENT_FIELDS.has(key) && typeof v === "number" && Number.isFinite(v)) {
    return `${(v * 100).toFixed(2)}%`;
  }
  return cell(v);
}

/** list[dict] → 表格（列名取 TABLE_COLUMNS，未登记 key 跳过） */
export function sectionTable(data: unknown): SectionTable | null {
  if (!Array.isArray(data) || data.length === 0) return null;
  const first = data[0];
  if (!first || typeof first !== "object") return null;
  const keys = Object.keys(first as object).filter(k => k in TABLE_COLUMNS);
  if (keys.length === 0) return null;
  return {
    columns: keys.map(k => TABLE_COLUMNS[k]),
    rows: data.map(row =>
      keys.map(k => tableCell(k, (row as Record<string, unknown>)[k]))
    )
  };
}

/** section.data 是否是可表格化的 list（决定组件走表格还是键值对） */
export function isTabular(section: ManagerDeepSection): boolean {
  return Array.isArray(section.data);
}

/** 平台标签 → 有序中文条目（折叠区展示；空值已被后端过滤） */
export function platformEntries(
  op: ManagerOpinion
): Array<{ label: string; value: string }> {
  return Object.entries(PLATFORM_LABELS)
    .map(([key, label]) => ({ label, value: cell(op.platform_view[key]) }))
    .filter(e => e.value !== "—");
}

/** 观点披露元数据行（报告期 / 来源 / 基金代码），默认展示 */
export function opinionMeta(
  op: ManagerOpinion
): Array<{ label: string; value: string }> {
  const p = op.public;
  return [
    { label: "报告期", value: cell(p.end_date) },
    { label: "来源", value: cell(p.info_source) },
    { label: "基金代码", value: cell(p.symbol) }
  ].filter(m => m.value !== "—");
}
