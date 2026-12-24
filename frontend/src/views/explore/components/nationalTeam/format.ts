// frontend/src/views/explore/components/nationalTeam/format.ts
// 「国家队ETF」档内共用的数值格式化（非价格语义；价格一律走 utils/pricePrecision）。

export function fmtNum(v: number | null | undefined, dp = 2): string {
  return typeof v === "number" && Number.isFinite(v) ? v.toFixed(dp) : "—";
}

/** 带正负号的数值（净申赎用）；正数前缀 + */
export function fmtSigned(v: number | null | undefined, dp = 2): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  return v > 0 ? `+${v.toFixed(dp)}` : v.toFixed(dp);
}
