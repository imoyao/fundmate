/**
 * 上游榜单基金码 → 本仓裸码。
 *
 * 见基行事公开榜单给基金码带后缀，且**两类基金后缀不同**：
 * - 场外开放式基金带 `.OF`（`021179.OF`）；
 * - LOF / 场内上市基金按交易所行情惯例带 `.SZ` / `.SH`（`166011.SZ`，中欧盛世成长
 *   混合(LOF)A 这类深市 LOF 既能场外申赎也能场内交易，上游给的即交易所代码）。
 *
 * 而本仓 funds 表按裸 6 位码存储（core/venues.py：OTC = 裸码，场内 = `{MARKET}{CODE6}`）。
 * 展示与详情跳转统一剥掉已知后缀——否则 `/fund/166011.SZ` 被详情页 resolver
 * 按裸码查不到，用户点进去只看到「未找到该产品」。只剥已知后缀、不做推断。
 * 后缀集合与后端 `core/symbol_utils.py::EXCHANGE_PREFIXES`（SH/SZ/BJ）+ 场外 `.OF` 对齐。
 *
 * 独立成无依赖模块：测试可直接 import，不拉起 api/http/router 整条链（那条链
 * 会在无 Supabase env 的单测环境里初始化客户端而抛错）。
 */
export function bareFundCode(code?: string): string {
  return (code || "").trim().replace(/\.(of|sz|sh|bj)$/i, "");
}
