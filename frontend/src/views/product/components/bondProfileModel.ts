// frontend/src/views/product/components/bondProfileModel.ts
/**
 * 可转债详情区块的**纯展示口径**（#1875）：格式化 + 门控 + 两态判定。
 *
 * 为什么独立成模块：组件里直接写 `.toFixed` / 阈值判断会让「同一个数两种写法」
 * 各生长一份（`guard_price_precision` 拦的就是这个）；且 vitest 是 node 环境，
 * 纯函数才可测。
 *
 * 价格类字段一律走 `formatPrice(v, "bond")`（3 位，可转债最小报价单位 0.001，
 * 见 `utils/pricePrecision`）；**不能用「其余 2 位」那一档**——116.036 舍成
 * 116.04 是展示侧的数据丢失。
 */
import type {
  BondAdjustBlock,
  BondAdjustCoverage,
  BondAdjustRow,
  BondProfileResult
} from "@/api/products";
import { formatPrice } from "@/utils/pricePrecision";

/** 缺值占位符（全仓统一，不用 0 兜底） */
export const BOND_DASH = "—";

/** 价格（元）：可转债 3 位；缺值 → 「—」 */
export function bondPrice(v: number | null | undefined): string {
  return formatPrice(v, "bond");
}

/** 百分比：两位小数；缺值 → 「—」；不带正号（溢价率这类无方向口径） */
export function bondPct(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return BOND_DASH;
  return `${v.toFixed(2)}%`;
}

/** 带方向的百分比（YTM）：正号可读，但颜色由调用方决定（此处不返回颜色类） */
export function bondSignedPct(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return BOND_DASH;
  return `${v > 0 ? "+" : ""}${v.toFixed(2)}%`;
}

/** 规模（亿元）：两位 + 单位，缺值 → 「—」 */
export function bondSize(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return BOND_DASH;
  return `${v.toFixed(2)} 亿`;
}

/** 强赎计数进度文案：``13 / 15 天``；任一缺 → 空串（由调用方决定要不要显示） */
export function redeemProgressText(
  count: number | null | undefined,
  required: number | null | undefined
): string {
  if (count == null || required == null) return "";
  return `${count} / ${required} 天`;
}

/**
 * 强赎状态是否「需要警示」（公告要强赎 / 已公告强赎 / 已满足条件）。
 *
 * 「公告不强赎」是利好/中性 ⇒ 不上警示色（与自选列表同一判据，见
 * `columnRenderers.tsx` 的 `renderBond`：`status.includes("强赎") && !includes("不")`）。
 */
export function isRedeemUrgent(status: string | null | undefined): boolean {
  const s = (status || "").trim();
  if (!s) return false;
  return s.includes("强赎") && !s.includes("不");
}

/* ── 「条款与强赎」卡的门控 ─────────────────────────────────────────────── */

/**
 * 「条款与强赎」卡有没有东西可展示。
 *
 * 验收口径（#1875）：**无数据时整块不渲染，不留空框**。判据是「强赎状态 /
 * 强赎条款原文 / 强赎触发价 / 强赎计数」四者有没有至少一项有值——全空就是
 * 一条只有标题的空卡，那正是要避免的。
 */
export function hasClauseCard(
  p: BondProfileResult | null | undefined
): boolean {
  if (!p) return false;
  return Boolean(
    p.redeem_status ||
    p.redeem_clause ||
    p.force_redeem_price != null ||
    p.redeem_count != null ||
    p.redeem_trigger_ratio != null ||
    p.redeem_required != null
  );
}

/** 「条款与强赎」卡里要不要渲染「条款原文」块（null / 空串都不渲染） */
export function hasClauseText(
  p: BondProfileResult | null | undefined
): boolean {
  return Boolean(p?.redeem_clause && p.redeem_clause.trim());
}

/* ── 「下修历史」表：空态两态分开（D68 的已知限制） ───────────────────────── */

/**
 * 下修历史区块的展示态（**三选一**，`rows` 非空时恒为 `rows`）：
 *
 * - `rows`：有下修记录，渲染表格；
 * - `not_backfilled`：job 从没抓过这只债（`coverage === null`）——
 *   **不能**说成「无下修」，只能说「下修明细待补」；
 * - `no_adjust`：抓过且确认没有（`no_records` / `no_adjust`）——
 *   写「历史无下修」；
 * - `unavailable`：抓取失败（`failed`）——结论不可信，与上面两态都不同。
 *
 * 判据顺序有意义：有行 → 优先看 rows（即使 coverage 缺失，有数据就是有数据）。
 */
export type AdjustViewState =
  "rows" | "not_backfilled" | "no_adjust" | "unavailable";

export function adjustViewState(
  adjust: BondAdjustBlock | null | undefined
): AdjustViewState {
  if (!adjust) return "not_backfilled";
  if (adjust.rows && adjust.rows.length > 0) return "rows";
  const cov: BondAdjustCoverage | null = adjust.coverage ?? null;
  if (cov === null) return "not_backfilled";
  if (cov === "failed") return "unavailable";
  return "no_adjust";
}

/** 空态文案（三态三句，互不混用） */
export const ADJUST_EMPTY_TEXT: Record<
  Exclude<AdjustViewState, "rows">,
  { title: string; hint: string }
> = {
  not_backfilled: {
    title: "下修明细待补",
    hint: "这只转债的下修历史尚未回填，可能有下修只是还没取到。"
  },
  no_adjust: {
    title: "历史无下修记录",
    hint: "已抓过，源侧确认这只转债历史上没有已生效的下修。"
  },
  unavailable: {
    title: "下修历史暂取不到",
    hint: "最近一次抓取失败，结论不可信，稍后会再补。"
  }
};

/**
 * 下修历史区块要不要渲染。
 *
 * 「有行」→ 渲染表格；「未回填」→ 渲染一句话空态（**不空框**）；
 * 「确无下修」→ 渲染一句「无记录」；「失败」→ 渲染降级说明。
 * 只有 **adjust 整块缺失**（接口没给）才整块不渲染——那时连结论都没有。
 */
export function hasAdjustCard(
  adjust: BondAdjustBlock | null | undefined
): boolean {
  return Boolean(adjust);
}

/** 单行下修：下修后转股价带了「下修后更低」的语义色（`--color-fall-ink`） */
export function adjustAfterClass(row: BondAdjustRow): string {
  const before = row.convert_price_before;
  const after = row.convert_price_after;
  if (before == null || after == null) return "";
  return after < before ? "is-down" : "";
}

/** 单行下修：下修幅度（%）——给脚注 / tooltip 用，缺操作数返回 null（不编 0） */
export function adjustCutPct(row: BondAdjustRow): number | null {
  const before = row.convert_price_before;
  const after = row.convert_price_after;
  if (before == null || after == null || before <= 0) return null;
  return Number((((after - before) / before) * 100).toFixed(2));
}
