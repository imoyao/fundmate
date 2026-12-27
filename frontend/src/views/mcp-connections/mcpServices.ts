// 连接管理页的服务清单（UI 侧登记）。
//
// 与后端两份登记表一一对应，**新增服务必须前后端同步**：
// - 浏览器跳转型 → backend/app/services/mcp/oauth.py 的 PROVIDERS；
// - API Key 型 → backend/app/services/mcp/registry.py 的 @register_provider。
//
// 为什么不从后端拉清单：后端只返回 provider 名，展示名 / 说明 / 认证方式本来就是
// UI 元数据；让前端再按名字映射一遍等于多一次漂移机会。这里直接把「名字 + 展示」
// 放在一起，改一家服务只动这一行。
//
// 不提供 URL 输入框：SSRF 红线（docs/dev/mcp-connection-management.md §7），
// provider 只能是代码登记的常量，用户输入地址一概不接受。

export type McpAuthType = "oauth2" | "static_token" | "cli_login";

export type McpService = {
  /** 与后端 provider 名逐字一致，大小写敏感 */
  provider: string;
  /** 展示名：用户看到的就是这个，不要在这里拼 provider 名 */
  name: string;
  /** 一句话说明这个服务能带来什么，面向小白 */
  description: string;
  authType: McpAuthType;
  /** 认证方式的中文短标签（卡片角标） */
  authLabel: string;
  /** 点击连接前的提示（OAuth 会跳浏览器，API Key 只在本站填） */
  connectHint: string;
  /** OAuth 为主、API Key 兜底：卡片出「改用 API Key」次入口（且慢双通道，#3304） */
  staticFallback?: boolean;
  /** 已接入数据同步流（#3304）：连接后卡片出「同步数据」入口 */
  supportsSync?: boolean;
};

export const MCP_SERVICES: readonly McpService[] = [
  {
    provider: "tzzb",
    name: "同花顺投资账本",
    description:
      "授权同花顺投资账本后，可验证连接并查看上游提供的全部数据工具（账户、持仓、盈亏、流水等）。",
    authType: "oauth2",
    authLabel: "浏览器授权",
    connectHint:
      "在弹窗中完成授权后自动回到本页，无需离开当前页面；凭证过期后点「重新授权」即可一键静默续期。",
    supportsSync: true
  },
  {
    provider: "qieman",
    name: "且慢",
    description:
      "授权且慢账号后，可验证连接并查看你账户的数据工具；也可以改用 API Key，只看市场温度等平台公开数据。",
    authType: "oauth2",
    authLabel: "浏览器授权",
    connectHint:
      "在弹窗中登录且慢账号并确认授权后自动回到本页；没有弹窗登录条件时，可改用 API Key 连接。",
    staticFallback: true
  },
  {
    provider: "ttfund",
    name: "天天基金",
    description:
      "扫码登录天天基金后，可拉取账户持仓与全历史交易流水（只读），用于对账与流水导入。",
    authType: "cli_login",
    authLabel: "扫码登录",
    connectHint:
      "弹窗展示二维码，用天天基金 App 扫码确认后自动完成连接；设备密钥由后端加密保存。",
    supportsSync: true
  },
  {
    // 万得（#1679）：用户自带 Token。同一张 Bearer 对各 vserver 都有效，连接页只上架
    // 这一张卡；上游没有浏览器 OAuth 授权端点，故只支持粘贴 Token（不伪造授权入口）。
    provider: "wind",
    name: "万得",
    description:
      "填入你自己的 Wind Token 后，可查指数估值 / K 线、基金档案与持仓、个股基本面与档案。",
    authType: "static_token",
    authLabel: "Token",
    connectHint:
      "在下方粘贴你的 Wind Token（只保存在本站，按用户隔离加密存储）。"
  },
  {
    // IMA（#4139，设计稿 §9.12）：账号级 Client ID + API Key，无按库收窄的 scope；
    // 后端白名单是唯一读取边界，连接页只负责递交凭据与明示真实范围。
    provider: "ima",
    name: "IMA 知识库",
    description:
      "连接你自己的 IMA 账号，仅在后端白名单知识库内读取研究原文与显式镜像原始链接。IMA 授权为账号级，无法按库收窄；我们保留权威副本，断开不删研究记录与判断快照。",
    authType: "static_token",
    authLabel: "Client ID + API Key",
    connectHint:
      "填写你自己的 IMA Client ID 与 API Key（按用户隔离加密存储）。IMA 为账号级授权，无法按知识库收窄；实际读写只在后端白名单知识库内执行。"
  }
];

/**
 * 后端目录加载后覆盖展示名 / 同步开关；接口失败时仍用上面的静态登记兜底，
 * 保证 OAuth 回调提示与同步入口不会因为一次目录读失败就失语。
 * 目录是唯一权威来源：这里只存索引，不复制描述与动作。
 */
let catalogNames: Record<string, string> = {};
let catalogSyncProviders = new Set<string>();
let catalogLoaded = false;

export function registerProviderCatalog(
  providers: { provider: string; name: string; supports_sync: boolean }[]
): void {
  catalogNames = Object.fromEntries(
    providers.map(item => [item.provider, item.name])
  );
  catalogSyncProviders = new Set(
    providers.filter(item => item.supports_sync).map(item => item.provider)
  );
  catalogLoaded = true;
}

/** provider → 中文名；目录加载后以目录为准，未加载成功才用静态登记兜底 */
export function serviceName(provider: string): string {
  if (catalogLoaded) return catalogNames[provider] ?? "该服务";
  return (
    MCP_SERVICES.find(service => service.provider === provider)?.name ??
    "该服务"
  );
}

/** 该服务是否已接入数据同步流（#3304）：目录加载后目录是唯一判据 */
export function syncSupported(provider: string): boolean {
  if (catalogLoaded) return catalogSyncProviders.has(provider);
  return (
    MCP_SERVICES.find(service => service.provider === provider)
      ?.supportsSync === true
  );
}

/**
 * 已登记服务的工具展示元数据：**给普通用户读的中文标签 + 一句话说明**。
 *
 * 上游的 name（`queryStockPosition`）与 description（含 fundKey→fundKey 这类
 * 调用方参数说明）是喂给 AI / 程序员的，直接上页面等于把接口文档甩给用户
 * （#3303 页面走查反馈）。这里按工具名单点收口人话版；**未登记的工具回落
 * 原始 name + description**——宁可露英文也不猜错，新工具上线等这里补登记。
 */
const TOOL_LABELS: Record<
  string,
  Record<string, { label: string; summary: string }>
> = {
  tzzb: {
    promptAccountSelection: {
      label: "选择同步账户",
      summary: "拉取你在同花顺的账户清单，数据同步前先在这里选账户"
    },
    queryStockPosition: {
      label: "股票持仓",
      summary: "股票账户的持仓明细与总资产"
    },
    queryClearedPosition: {
      label: "已清仓记录",
      summary: "股票账户的历史清仓记录"
    },
    queryAssetChangeSummary: {
      label: "资金变动",
      summary: "某段时间内股票、基金账户的资金进出汇总"
    },
    queryMoneyHistory: {
      label: "资金流水",
      summary: "股票账户的资金交易流水明细"
    },
    queryDayProfitSummary: {
      label: "当日盈亏明细",
      summary: "某个交易日里每只股票、基金的盈亏"
    },
    queryPnlSummary: {
      label: "盈亏汇总",
      summary: "一段时间内的资产变化、总盈亏和收益率，可对比大盘"
    },
    queryDayCalendarSummary: {
      label: "每日盈亏日历",
      summary: "按月查看每天的盈亏走势和品种明细"
    },
    queryMonthCalendarSummary: {
      label: "月度盈亏日历",
      summary: "按年查看每个月的盈亏走势和品种明细"
    },
    queryFundAccount: {
      label: "基金账户持仓",
      summary: "基金账户的汇总资产与持仓明细"
    },
    queryFundHoldingReturns: {
      label: "基金持有收益",
      summary: "基金持仓的日、周、月、年与累计收益"
    },
    queryFundSummaryHistory: {
      label: "基金交易流水",
      summary: "基金账户的历史交易流水"
    },
    queryFundConfirmNav: {
      label: "基金确认净值",
      summary: "申购、赎回确认日的基金单位净值"
    },
    queryFundFeeRate: {
      label: "基金费率",
      summary: "基金申购、赎回的费率查询"
    },
    queryStockMarketRemark: {
      label: "行情备注",
      summary: "你在同花顺里记录的股票行情备注"
    }
  }
};

export type McpToolDisplayMeta = { label: string; summary: string };

/** 工具 → 页面展示用的标签与说明；未登记回落原始 name + description（不猜） */
export function toolDisplayMeta(
  provider: string,
  tool: { name: string; description: string }
): McpToolDisplayMeta {
  return (
    TOOL_LABELS[provider]?.[tool.name] ?? {
      label: tool.name,
      summary: tool.description
    }
  );
}

/** 连接状态 → 展示文案与徽标语义（未知状态一律按「未连接」处理，不猜）
 *
 * 判据是**凭据健康度**——「能不能调通 / 能不能自愈」，不是「token 还剩多少秒」：
 * 上游 access_token 寿命很短（同花顺约 5 分钟），若把剩余寿命当健康度，卡片每
 * 5 分钟红一次，用户被反复引导去重新授权；而后端每次调用前会自动续期
 * （user_token_with_refresh），根本不需要人介入。
 *
 * - ``active`` + 未过期 → 已连接（connected）
 * - ``active`` + 已过期 + 有 refresh_token → 已连接（renewable，中性提示，不是报警）
 * - ``active`` + 已过期 + 无 refresh_token → 需要重新授权（problem，换不到新 token）
 * - 库显式 expired / revoked / error → 需要重新连接（problem）
 *
 * ``authExpired`` 是 verify / 同步调用收到 McpAuthError 时的兜底（上游提前撤销，
 * 或 refresh 也换不到新 token）：此时连自愈都不成立，必须 problem（#3303）。
 * 过期判定只影响展示，不回写库。
 */
export type McpConnectionTone = "connected" | "renewable" | "problem" | "idle";

export function connectionState(
  status?: string | null,
  expiresAt?: string | null,
  nowMs: number = Date.now(),
  authExpired = false,
  canAutoRefresh = false,
  authType?: McpAuthType
): {
  label: string;
  tone: McpConnectionTone;
} {
  if (authExpired) {
    return {
      label: authType === "cli_login" ? "登录已过期" : "授权已过期",
      tone: "problem"
    };
  }
  if (status === "active") {
    if (isExpired(expiresAt, nowMs)) {
      // 能自愈就不报警：label 仍是「已连接」，tone 只用于把剩余寿命降级成弱提示
      return canAutoRefresh
        ? { label: "已连接", tone: "renewable" }
        : {
            label: authType === "cli_login" ? "需要重新扫码" : "需要重新授权",
            tone: "problem"
          };
    }
    return { label: "已连接", tone: "connected" };
  }
  if (status === "expired" || status === "revoked" || status === "error") {
    return { label: "需要重新连接", tone: "problem" };
  }
  return { label: "未连接", tone: "idle" };
}

/**
 * 授权类失败的文案特征（后端 ``services/mcp/errors.py`` 的 user_message 稳定前缀）。
 *
 * 单独导出而不是写在 `isMcpAuthError` 里：异步同步的失败发生在后端 worker，
 * 前端拿到的是任务行的 error 文案、**没有 HTTP 响应**，只能按同一句话判断
 * 「该不该把卡片翻成重新授权」——两处判断必须同一份正则，否则同步报的授权过期
 * 和验证报的授权过期会走出两种界面。
 */
export const AUTH_ERROR_RE = /授权已(过期|失效)|请更新\s*Token/;

/**
 * 后端 McpAuthError 的 4xx 响应 → 该把卡片切到「重新授权」。
 * 只认 4xx + 后端稳定文案（授权已过期 / 授权已失效 / 请更新 Token），
 * 不把「验证失败，请稍后重试」这类通用文案或 5xx 误判成过期。
 * 映射契约见 backend/app/domains/mcp/views.py 的 McpAuthError → 400 分支。
 */
export function isMcpAuthError(error: unknown): boolean {
  const payload = (
    error as {
      response?: { status?: number; data?: { message?: string } };
    }
  )?.response;
  if (!payload || ![400, 401, 403].includes(payload.status ?? 0)) return false;
  return AUTH_ERROR_RE.test(payload.data?.message ?? "");
}

/** 主按钮文案：OAuth 过期态点名「重新授权」，API Key 态仍是「重新连接」
 * （renewable 不进这里：可自愈的连接不显示重连主按钮） */
export function connectButtonLabel(
  tone: McpConnectionTone,
  authType: McpAuthType
): string {
  if (tone !== "problem") return "连接";
  if (authType === "oauth2") return "重新授权";
  if (authType === "cli_login") return "重新扫码";
  return "重新连接";
}

/** 发起授权失败：只露后端已脱敏且带动作指令的文案，其余一律兜底。
 *
 * 上游错误页不在我们域名下，拦不到；能做的是回到本站后给出下一步动作。
 * 后端文案若含「请」就是可执行指令（如「请点重新连接重试」），可直接展示。
 */
export function oauthStartFailureText(name: string, message?: string): string {
  const text = (message ?? "").trim();
  return text.includes("请") ? `${name}${text}` : "发起授权失败，请稍后重试";
}

/** expires_at 是否已过；空值 / 不可解析一律视为未过期（API Key 无过期概念）。
 *
 * ``nowMs`` 可选注入当前时间：过期徽章由页面的心跳钟驱动（useMcpConnections
 * 的 nowMs），否则 computed 只在 connection 变化时算一次——5 分钟寿命的 token
 * 到点后卡片会一直挂着「已连接」，直到用户手动刷新页面才翻面。
 */
export function isExpired(
  expiresAt?: string | null,
  nowMs: number = Date.now()
): boolean {
  if (!expiresAt) return false;
  const time = new Date(expiresAt).getTime();
  return !Number.isNaN(time) && time <= nowMs;
}

/** 是否即将过期（60 秒内）：给还能自愈的连接一个弱化预告，
 * 别等翻面才让用户以为出了问题。已过期 / 空值 / 远未到期都是 false。 */
export function isExpiringSoon(
  expiresAt?: string | null,
  nowMs: number = Date.now()
): boolean {
  if (!expiresAt) return false;
  const time = new Date(expiresAt).getTime();
  if (Number.isNaN(time)) return false;
  const remaining = time - nowMs;
  return remaining > 0 && remaining <= 60_000;
}

/** 验证按钮文案：随校验状态换字，让「正在验证 / 再验一次」一眼可辨 */
export function verifyButtonLabel(
  verify: { status: "loading" | "ok" | "fail" } | null
): string {
  if (!verify) return "验证连接";
  if (verify.status === "loading") return "验证中…";
  return verify.status === "ok" ? "再验一次" : "重新验证";
}

/** 数据清单折叠钮文案：展开 / 收起两态，计数让「有多少数据可查」不点开也知道 */
export function toolsToggleLabel(open: boolean, count: number): string {
  return open ? "收起数据清单" : `可查询的数据（${count} 项）`;
}

/**
 * 工具的能力徽章文案：命中 Fund Mate 内部能力时「已对上：交易对账」样式。
 * 语义是**能力映射命中**（上游工具对得上我们的某个内部能力），不是对账已完成。
 */
export function toolCapLabel(capabilities: string[]): string {
  return capabilities.length ? `已对上：${capabilities.join("、")}` : "";
}

/**
 * 过期时间 → 卡片上的辅助说明；没有过期时间（API Key）返回空串。
 *
 * 文案跟随**健康度**而不是倒计时：有 refresh_token 时过期只是「下次调用自动续期」，
 * 不能写成催办的话（否则每 5 分钟催一次重新授权，而用户根本不需要动手）；
 * 没有 refresh_token 时徽章与主按钮都已点名「重新授权」，这里只补到期时间，
 * 不再重复一遍动作，免得一行小字写满两句废话。
 */
export function expiryHint(
  expiresAt?: string | null,
  nowMs: number = Date.now(),
  authExpired = false,
  canAutoRefresh = false,
  authType?: McpAuthType
): string {
  const scan = authType === "cli_login";
  // verify / 数据调用报授权失效但 expires_at 尚未到点：文案与主按钮同指一个动作
  if (authExpired) {
    return scan ? "登录已失效，需重新扫码" : "授权已失效，需重新授权";
  }
  if (!expiresAt) return "";
  const date = new Date(expiresAt);
  if (Number.isNaN(date.getTime())) return "";
  const at = date.toLocaleString("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit"
  });
  if (date.getTime() <= nowMs) {
    if (scan) return `登录已于 ${at} 到期`;
    return canAutoRefresh
      ? `令牌已于 ${at} 到期，下次调用自动续期，无需操作`
      : `授权已于 ${at} 到期`;
  }
  if (isExpiringSoon(expiresAt, nowMs)) {
    if (scan) return `登录将于 ${at} 到期`;
    return canAutoRefresh
      ? `令牌将于 ${at} 到期，调用时自动续期`
      : `授权将于 ${at} 到期`;
  }
  return scan ? `登录有效期至 ${at}` : `授权有效期至 ${at}`;
}

/**
 * 认证方式的中文名（#3322 从抽屉里提出）：连接事实表、动作清单共用一份，
 * 免得两处各写一遍三元表达式（改文案时漏掉一处就会自相矛盾）。
 */
export function authLabel(type: string): string {
  if (type === "oauth2") return "浏览器授权";
  if (type === "cli_login") return "扫码登录";
  return "API Key";
}
