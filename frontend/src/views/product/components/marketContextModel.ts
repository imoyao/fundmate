/**
 * 详情页「市场背景」卡的视图模型：行业归属 × 行业拥挤度（形态二）。
 *
 * 对齐纪律：只按 **item_code === industry_code** 精确匹配（两者都是裸六位申万码），
 * 绝不用中文行业名模糊匹配——「汽车」「食品饮料」这类名字在证监会 / 申万 / 东财
 * 三套体系里语义不同，名字撞上就对齐是静默错数。
 *
 * 另一条纪律：拥挤度的两个口径不能混着讲。`crowding_pct`（综合分位）需要长历史，
 * 未积累满时后端给 null；此时降级到 `amount_pct_rank`（成交额占比分位）。展示时
 * 必须把**当前口径名**一起下发，否则用户会把「成交额分位」读成「综合拥挤度」。
 */
import type { IndustryProfile } from "@/api/products";
import { crowdingColorClass } from "@/utils/temperatureFormat";

/** 只声明本卡真正读到的字段，不放开索引签名（拼错字段名仍会报错） */
interface CrowdingRecord {
  crowding_pct?: number | null;
  amount_pct_rank?: number | null;
}

export interface CrowdingItemLike {
  item_code?: string;
  item_name?: string;
  data?: unknown;
  stale?: boolean;
}

export interface MarketContextRow {
  industry_code: string;
  industry_name: string;
  /** 指数为成分股只数占比；股票/ETF 恒 100 */
  share_pct: number | null;
  crowding_pct: number | null;
  /** 当前展示的分位口径，随数值一起展示 */
  crowdingBasis: string;
  crowdingClass: string;
  stale: boolean;
}

/** 单个行业的拥挤度展示单元（表内「拥挤度」列与市场背景卡共用） */
export interface CrowdingCell {
  pct: number | null;
  /** 当前展示的分位口径：综合拥挤度 / 成交额占比分位 / 拥挤度 */
  basis: string;
  colorClass: string;
  stale: boolean;
}

function asCrowdingRecord(data: unknown): CrowdingRecord {
  if (!data || typeof data !== "object") return {};
  return data as CrowdingRecord;
}

/** 选一个真实可得的分位口径；两者都缺 → null，由 UI 显示「—」而不是 0 */
export function pickCrowding(item?: CrowdingItemLike): {
  value: number | null;
  basis: string;
} {
  const record = asCrowdingRecord(item?.data);
  if (record.crowding_pct != null)
    return { value: record.crowding_pct, basis: "综合拥挤度" };
  if (record.amount_pct_rank != null)
    return { value: record.amount_pct_rank, basis: "成交额占比分位" };
  return { value: null, basis: "拥挤度" };
}

/** 按裸六位申万码建拥挤度索引；同一码取第一条，对齐纪律同市场背景卡 */
export function buildCrowdingIndex(
  items: CrowdingItemLike[]
): Map<string, CrowdingCell> {
  const index = new Map<string, CrowdingCell>();
  for (const item of items) {
    const code = item.item_code;
    if (!code || index.has(code)) continue;
    const picked = pickCrowding(item);
    index.set(code, {
      pct: picked.value,
      basis: picked.basis,
      colorClass: crowdingColorClass(picked.value),
      stale: Boolean(item.stale)
    });
  }
  return index;
}

/** 按代码匹配生成展示行；没匹配到拥挤度时保留行业行、数值为 null（诚实空态） */
export function buildMarketContextRows(
  profile: IndustryProfile | null,
  items: CrowdingItemLike[]
): MarketContextRow[] {
  if (!profile) return [];
  const index = buildCrowdingIndex(items);
  return profile.industries.map(industry => {
    const cell = index.get(industry.industry_code);
    return {
      industry_code: industry.industry_code,
      industry_name: industry.industry_name,
      share_pct: industry.share_pct,
      crowding_pct: cell?.pct ?? null,
      crowdingBasis: cell?.basis ?? "拥挤度",
      crowdingClass: cell?.colorClass ?? "",
      stale: Boolean(cell?.stale)
    };
  });
}
