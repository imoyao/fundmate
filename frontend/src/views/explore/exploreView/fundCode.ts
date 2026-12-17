/**
 * 上游榜单基金码 → 本仓裸码。
 *
 * 见基行事公开榜单给场外基金码带 `.OF` 后缀（`021179.OF`），而本仓 funds 表
 * 按裸 6 位码存储（core/venues.py：OTC = 裸码，场内 = `{MARKET}{CODE6}`）。
 * 展示与详情跳转统一剥掉该后缀——否则 `/fund/021179.OF` 被详情页 resolver
 * 按裸码查不到，用户点进去只看到「未找到该产品」。只剥已知后缀、不做推断。
 *
 * 独立成无依赖模块：测试可直接 import，不拉起 api/http/router 整条链（那条链
 * 会在无 Supabase env 的单测环境里初始化客户端而抛错）。
 */
export function bareFundCode(code?: string): string {
  return (code || "").trim().replace(/\.of$/i, "");
}
