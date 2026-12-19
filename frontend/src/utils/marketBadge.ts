// frontend/src/utils/marketBadge.ts
/**
 * 市场徽标（交易所级）的**唯一实现**（源 CNB #1684 四轮）。
 *
 * ## 评判标准（维护者下次加徽标前先读这段，别照抄调用点）
 *
 * 徽标不是「信息越全越好」，它是**消歧工具**。只在下面两条同时成立时才加：
 *
 * 1. **这个列表真的会跨市场混排** —— 同一屏里可能同时出现 A 股 / 港股 / 美股 /
 *    场外基金（自选、交易流水、持仓明细、清仓周期、探市观察列表…）。只在「全部是
 *    同一品类 / 同一市场」的表里加（基金体检、E 账户对账、经理任职基金、投顾成分
 *    基金、非投资资产表）是纯噪声，**不要加**。
 * 2. **读者靠已有字段分辨不出来** —— 例如 6 位裸码 `004369` 既可能是场外基金、
 *    也可能撞上深市股票代码段，没有徽标就只能靠猜。
 *
 * 只做到**交易所级**（沪 / 深 / 北 / 港 / 美）+ 场外 + 指数（owner 2026-12-19
 * 拍板的 ① 档）。**不做板块级**（科创 / 创业板…）：那必须按代码段推，而
 * `backend/app/core/venues.py` 的教训正是「不许靠代码形态猜市场」（场外裸码
 * `004369` 被推成 `SZ004369` 是实测踩过的坑）。代码形态只认**已带的前后缀**
 * （`SH600519` / `00700.HK` / `US:AAPL`）—— 那是库内事实，不是猜测。
 *
 * 「场内」不入徽标：带前缀的已显示 `沪 / 深 / 北`，无前缀的场内标的本身就是「猜」的
 * 来源（给不出，不猜）。
 *
 * 判不出来就返回空串（**不编造**）：宁可没有徽标，也不要错标一个。
 *
 * ## 不在本函数职责内的事
 *
 * - 不带任何数据源访问、不读 store（`docs/spec/frontend-ui.md` §1.4 编码红线：
 *   组件只负责展示，数据必须由父组件传入）；
 * - `venue` / `asset_type` 的缺省与 `backend/app/core/venues.py` 的
 *   `asset_type → venue` 表同一口径（fund / money_fund → 场外，其余不推）。
 */

export interface MarketBadgeInput {
  /** 资产代码（`SH600519` / `SZ000001` / `HK00700` / `00700.HK` / `US:AAPL` / 裸码） */
  symbol?: string | null;
  /** 市场字段。watchlist 存 normalizer 命名空间（SH/SZ/BJ/HK），positions 存契约市场（CN_A…） */
  market?: string | null;
  /** 资产类型（`stock` / `etf` / `fund` / `index` …） */
  asset_type?: string | null;
  /** 交易场所（`EXCHANGE` / `OTC`），显式给了就优先 */
  venue?: string | null;
}

/** 交易所前缀 → 徽标文案（**只认已带的前缀**，不按裸码推） */
const BADGE_BY_PREFIX: Record<string, string> = {
  SH: "沪",
  SZ: "深",
  BJ: "北",
  HK: "港"
};

/** market 字段 → 徽标文案（契约市场与命名空间两种形态都收） */
const BADGE_BY_MARKET: Record<string, string> = {
  SH: "沪",
  SZ: "深",
  BJ: "北",
  HK: "港",
  CN_HK: "港",
  US: "美"
};

/** 已落形态的后缀 → 徽标（`00700.HK` / `AAPL.US` / `600519.SH`） */
const BADGE_BY_SUFFIX: Record<string, string> = {
  HK: "港",
  US: "美",
  SH: "沪",
  SZ: "深",
  BJ: "北"
};

/**
 * 市场 / 场所徽标。判不出返回空串（调用方据此不渲染，而不是画一个空壳）。
 *
 * 判定顺序（先事实、后缺省推断，**永远不猜交易所**）：
 *
 * 1. symbol 已带的交易所前缀 / 后缀（沪 / 深 / 北 / 港 / 美）；
 * 2. `market` 字段（`CN_A` **不**推向任何交易所 —— 它既可能是裸码 A 股也可能是
 *    场外基金，正是本仓禁止猜的那一类）；
 * 3. `venue` 显式值：只有 `OTC` 出「场外」（场内不给 —— 前缀已表达，或给不出）；
 * 4. `asset_type` 缺省（与 `core/venues.py` 同表）：`index` → 指数、
 *    `fund` / `money_fund` → 场外（裸码与 A 股共用数字空间，必须标明它）。
 */
export function marketBadgeOf(item: MarketBadgeInput): string {
  const raw = (item.symbol ?? "").trim().toUpperCase();
  const market = (item.market ?? "").trim().toUpperCase();
  const venue = (item.venue ?? "").trim().toUpperCase();
  const type = (item.asset_type ?? "").trim().toLowerCase();

  // 1a) 已带的交易所前缀（库内事实）：`SH600519` / `SZ159915` / `BJ830799` / `HK00700`
  const prefix = raw.slice(0, 2);
  if (BADGE_BY_PREFIX[prefix] && /^\d/.test(raw.slice(2))) {
    return BADGE_BY_PREFIX[prefix];
  }
  // 美股习惯写法 `US:AAPL`；`CRYPTO:` 不是市场消歧维度，别硬编一个
  if (raw.startsWith("US:")) return "美";

  // 1b) 已带的后缀形态：`00700.HK` / `AAPL.US` / `600519.SH`
  const dot = raw.lastIndexOf(".");
  if (dot > 0) {
    const suffix = raw.slice(dot + 1);
    if (BADGE_BY_SUFFIX[suffix]) return BADGE_BY_SUFFIX[suffix];
  }

  // 2) market 字段（`CN_A` 不推向交易所 —— 不猜）
  if (BADGE_BY_MARKET[market]) return BADGE_BY_MARKET[market];

  // 3) 显式 venue：只有 OTC 值得出徽标（场内无前缀可给，不猜）
  if (venue === "OTC") return "场外";

  // 4) asset_type 缺省（与 core/venues.venue_of_asset_type 同表）
  if (type === "index") return "指数";
  if (type === "fund" || type === "money_fund") return "场外";
  return "";
}
