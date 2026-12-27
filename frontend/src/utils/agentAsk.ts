/**
 * 「问这个」上下文（#1764）：入口 → 账本精灵的上下文传递链路。
 *
 * query 键名、预填问句、轻提示文案的**单一真相源**——入口（持仓表 / 自选表 /
 * 产品详情页页头）与接收端（/agent/chat）都从这里取，避免两处手抄漂移。
 * 纯函数、零 vue 依赖，可直接被 vitest 钉住。
 */

/** 行来源标识（query.from）：区分入口页面，供提示文案与后续排查使用 */
export type AgentAskFrom = "watchlist" | "inventory" | "manager" | "detail";

export interface AgentAskContext {
  /** 标的代码（必填：缺了就没有「问这个」语义） */
  symbol: string;
  /** 标的名称（缺省回退为代码，保证预填句仍可读） */
  name: string;
  /** 来源页面 */
  from: AgentAskFrom;
  /** 产品品类（detail 入口带来，决定预填问句命中哪类后端工具） */
  assetType?: string;
  /** 是否自动发送（详情页「问这个」带上下文直接作答；行内入口仍只预填） */
  autoSend?: boolean;
}

/** 入口 → 路由 query（`router.push({ name: "AgentChat", query: ... })`） */
export function agentAskQuery(ctx: AgentAskContext): Record<string, string> {
  const query: Record<string, string> = {
    symbol: ctx.symbol,
    name: ctx.name,
    from: ctx.from
  };
  // 可选键只在有值时带上：行内入口的 query 仍是严格三键（既有契约不破）
  if (ctx.assetType) query.asset_type = ctx.assetType;
  if (ctx.autoSend) query.auto = "1";
  return query;
}

/** query 值可能是 string | string[] | null（vue-router LocationQuery），统一取首个非空串 */
function firstString(v: unknown): string {
  if (Array.isArray(v)) v = v[0];
  return typeof v === "string" ? v.trim() : "";
}

/**
 * 接收端：从 `route.query` 解析上下文。
 * `symbol` 缺失返回 null——不是「问这个」入口来的（或 URL 被手改过），不预填。
 */
export function parseAgentAskQuery(
  query: Record<string, unknown>
): AgentAskContext | null {
  const symbol = firstString(query.symbol);
  if (!symbol) return null;
  const rawFrom = firstString(query.from);
  const from: AgentAskFrom =
    rawFrom === "inventory"
      ? "inventory"
      : rawFrom === "manager"
        ? "manager"
        : rawFrom === "detail"
          ? "detail"
          : "watchlist";
  const ctx: AgentAskContext = {
    symbol,
    name: firstString(query.name) || symbol,
    from
  };
  const assetType = firstString(query.asset_type);
  if (assetType) ctx.assetType = assetType;
  if (firstString(query.auto) === "1") ctx.autoSend = true;
  return ctx;
}

/**
 * 预填问句（即自动发送的问题）。
 *
 * 行内入口（watchlist / inventory）：只预填、**不自动发送**——不发请求、不烧 token，
 * 用户可改再发。详情页入口（detail）：带 `auto=1`，接收端直接发送并强制 fast 作答。
 *
 * 预填句按品类定制：把「名称 + 代码 + 该品类最典型的可答维度」写进问题，
 * 让后端 Agent 的通用决策层自主选到对应工具（resolve_target → 各域工具），
 * 前端不硬编码工具名。
 */
export function agentAskPrefill(ctx: AgentAskContext): string {
  // 经理入口预填经理语义的问题：问「他管得怎么样」而不是「这只最近的收益」。
  // symbol 是 MGR_ 编码，对用户无意义，故经理分支不带出来。
  if (ctx.from === "manager") {
    return `${ctx.name}管理的基金，任职回报和最大回撤怎么样？`;
  }
  if (ctx.from === "detail") {
    switch ((ctx.assetType || "").toLowerCase()) {
      case "manager":
        return `${ctx.name}管理的基金，任职回报和最大回撤怎么样？`;
      case "fund":
        return `${ctx.name}（${ctx.symbol}）最近的收益、回撤和费率怎么样？`;
      case "portfolio":
        return `投顾组合「${ctx.name}」最近的表现和调仓情况怎么样？`;
      case "stock":
        return `${ctx.name}（${ctx.symbol}）最近的股价走势和财务情况怎么样？`;
      case "etf":
        return `${ctx.name}（${ctx.symbol}）的跟踪误差、折溢价和近期表现怎么样？`;
      case "index":
        return `${ctx.name}（${ctx.symbol}）当前估值分位和近期走势怎么样？`;
      case "bond":
        return `${ctx.name}（${ctx.symbol}）的条款、转股溢价率和价格表现怎么样？`;
      default:
        break;
    }
  }
  return `${ctx.name}（${ctx.symbol}）最近的收益情况怎么样？`;
}

/** 进入后的轻提示（#1764 要做的事 4）：让用户知道输入框里这句话从哪来 */
export function agentAskHint(ctx: AgentAskContext): string {
  if (ctx.from === "manager") {
    return `已带上基金经理 ${ctx.name} 上下文`;
  }
  if (ctx.autoSend) {
    return `已带上 ${ctx.name} 上下文，正在直接作答`;
  }
  return `已带上 ${ctx.name}（${ctx.symbol}）上下文`;
}
