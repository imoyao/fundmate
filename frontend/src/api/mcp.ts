import { http } from "@/utils/http";

/** 连接管理页可见的连接字段（后端 list_connections 不含任何 token / 密文） */
export type McpConnection = {
  provider: string;
  auth_type: "oauth2" | "static_token" | "cli_login";
  /**
   * 是否有 refresh_token（后端只回布尔，不含内容）。
   * 凭据健康度的判据：为 true 时 access_token 过期也只是一次自动续期的事，
   * 不该显示成「授权已过期」逼用户重新授权。
   */
  has_refresh_token: boolean;
  status: string;
  expires_at: string | null;
  updated_at: string | null;
  last_error_kind: string | null;
  key_version: number;
};

/** 统一信封：错误响应是 {data, message, error_code}，由 http 拦截器处理 */
export type McpEnvelope<T> = { data: T; message: string };

/** 发起浏览器授权：返回授权 URL，前端整页跳转（OAuth 回调是后端路由） */
export type McpOAuthBegin = {
  authorization_url: string;
  state: string;
  expires_in: number;
};

/** 当前用户的连接列表 */
export function listMcpConnections() {
  return http.request<McpEnvelope<McpConnection[]>>(
    "get",
    "/api/mcp/connections/"
  );
}

/** 应用市场目录：服务级元数据（能力胶囊 + 动作清单），不含任何用户凭据 */
export type McpProviderCapability = { group: string; count: number };

export type McpProviderAction = {
  provider: string;
  action_key: string;
  name: string;
  summary: string;
  capability_group: string;
  capability_tag: string | null;
  tool_name: string | null;
  auth_types: string[];
  /** tools/list 是否已采样到该工具；产品定义 ≠ 上游事实 */
  sampled: boolean;
};

export type McpProviderInfo = {
  provider: string;
  name: string;
  description: string;
  icon_key: string;
  auth_types: string[];
  preferred_auth_type: string;
  supports_sync: boolean;
  capabilities: McpProviderCapability[];
  actions: McpProviderAction[];
};

export function listMcpProviders() {
  return http.request<McpEnvelope<McpProviderInfo[]>>(
    "get",
    "/api/mcp/providers/"
  );
}

/** 保存用户自带 API Key（静态凭据型） */
export function connectMcpStaticToken(data: {
  provider: string;
  api_key: string;
  /** IMA 账号级静态凭证需要 Client ID + API Key 双字段 */
  client_id?: string;
}) {
  return http.request<
    McpEnvelope<{ provider: string; auth_type: "static_token" }>
  >("post", "/api/mcp/connections/static/", { data });
}

/** 断开连接：删本用户凭据，并尽力通知上游撤销 */
export function disconnectMcp(provider: string) {
  return http.request<McpEnvelope<{ provider: string; connected: false }>>(
    "delete",
    `/api/mcp/connections/${encodeURIComponent(provider)}/`
  );
}

/** 发起 OAuth 授权码流程（DCR + PKCE 在后端完成） */
export function beginMcpOAuth(provider: string) {
  return http.request<McpEnvelope<McpOAuthBegin>>(
    "post",
    "/api/mcp/oauth/begin/",
    // 后端把浏览器绑定因子写进 cookie；跨源部署（app → api 子域）必须带凭据才收得到。
    { data: { provider }, withCredentials: true }
  );
}

/** 上游工具清单（连接校验返回）：连接之后能干什么的直接回答 */
export type McpVerifyResult = {
  provider: string;
  tool_count: number;
  tools: { name: string; description: string }[];
  /** 连接器校验会带回上游账户快照 / 脱敏账号摘要；MCP 服务不返回 */
  account?: Record<string, unknown>;
  account_summary?: Record<string, unknown>;
  /** IMA 不是 MCP 协议服务：校验返回账号下可选知识库数而非上游工具数 */
  kind?: "ima_knowledge";
  /** 用户自选的目标知识库 ID（未选为空串） */
  target_knowledge_base_id?: string;
};

/** 校验连接：向上游握手并拉工具清单（过期 / 失效在这一步暴露成明确文案） */
export function verifyMcpConnection(provider: string) {
  return http.request<McpEnvelope<McpVerifyResult>>(
    "post",
    `/api/mcp/connections/${encodeURIComponent(provider)}/verify/`
  );
}

// ── 扫码登录（cli_login 连接器）：发起会话 → 轮询确认状态 ──────────────────

/** 发起扫码登录返回的会话信息（设备私钥只在后端，绝不回给前端） */
export type McpCliLoginStart = {
  provider: string;
  session_id: string;
  /** 授权页完整 URL（二维码内容与「在浏览器打开」兜底链接共用） */
  verification_uri_complete: string;
  qr_code_url: string;
  expires_in: number;
  expires_at: string | null;
  /** 轮询间隔（秒），由上游下发 */
  interval: number;
  status: string;
};

export type McpCliLoginStatus =
  "pending" | "connected" | "rejected" | "expired" | "revoked" | "error";

/** 轮询扫码状态；status=connected 时凭据已由后端加密落库 */
export type McpCliLoginPoll = {
  provider: string;
  session_id: string;
  status: McpCliLoginStatus;
  expires_at?: string | null;
  expires_in?: number;
  account_summary?: Record<string, unknown>;
};

export function startMcpCliLogin(provider: string) {
  return http.request<McpEnvelope<McpCliLoginStart>>(
    "post",
    `/api/mcp/connections/${encodeURIComponent(provider)}/cli-login/`
  );
}

export function pollMcpCliLogin(provider: string, sessionId: string) {
  return http.request<McpEnvelope<McpCliLoginPoll>>(
    "get",
    `/api/mcp/connections/${encodeURIComponent(provider)}/cli-login/${encodeURIComponent(sessionId)}/`
  );
}

/** 工具目录条目（GET tools/）：capabilities = 命中的 Fund Mate 内部能力标签（能力高亮） */
export type McpToolInfo = {
  name: string;
  description: string;
  fetched_at: string;
  capabilities: string[];
};

/** 读工具目录（provider 级共享缓存）：不触发上游调用，未采样过为空数组 */
export function fetchMcpTools(provider: string) {
  return http.request<McpEnvelope<{ provider: string; tools: McpToolInfo[] }>>(
    "get",
    `/api/mcp/connections/${encodeURIComponent(provider)}/tools/`
  );
}

/** 账户绑定状态（#3315 阶段②）：null = 未绑定过。当前 UI 语义为「默认账本」 */
export type McpAccountLink = {
  ledger_id: number;
  ledger_name: string | null;
  /** upstream = 上游为准；local = 本地为准（按账户组后端默认推导） */
  authority: string;
};

/** 同步向导第一步：上游账户清单的一个条目（id/name 来自账户发现真实返回） */
export type McpAccountEntry = {
  id: string;
  name: string;
  /** 上游 PC 端最后同步时间（证券账户才有；null = 未同步过） */
  lastSyncTime: string | null;
  link?: McpAccountLink | null;
};

/** 按账户类型分好组（label/param 由后端下发，前端不再维护一份映射） */
export type McpAccountGroup = {
  group: string;
  label: string;
  param: string;
  accounts: McpAccountEntry[];
};

/** 拉上游账户清单（同步前必经步骤：不选账户不允许发起同步） */
export function fetchMcpAccounts(provider: string) {
  return http.request<
    McpEnvelope<{ provider: string; groups: McpAccountGroup[] }>
  >("post", `/api/mcp/connections/${encodeURIComponent(provider)}/accounts/`);
}

/** 一条绑定：上游账户 → 本地账本（对账结论可疑时，用户来这里核对/解绑） */
export type McpProviderLink = {
  group: string;
  /** 组的中文名（后端 ACCOUNT_GROUPS 下发，前端不维护映射） */
  group_label: string;
  upstream_account_id: string;
  ledger_id: number | null;
  ledger_name: string | null;
  /** upstream = 上游为准；local = 本地为准 */
  authority: string;
  updated_at: string | null;
};

/** 读该服务的全部账户绑定（不打上游，纯本地表） */
export function fetchMcpLinks(provider: string) {
  return http.request<
    McpEnvelope<{ provider: string; links: McpProviderLink[] }>
  >("get", `/api/mcp/connections/${encodeURIComponent(provider)}/links/`);
}

/** 同步所选账户：组键 + 账户 id */
export type McpSyncAccount = { group: string; id: string };

/** 对账行状态：顺序即展示优先级（有差异的在前，一致的压尾） */
export type McpReconcileStatus =
  | "only_upstream"
  | "only_local"
  | "quantity_diff"
  | "market_value_diff"
  | "cost_diff"
  | "match";

/** 上游一侧的持仓（数值均为人类单位；缺字段为 null，不猜 0） */
export type McpUpstreamHolding = {
  quantity: number | null;
  costPrice: number | null;
  currentPrice: number | null;
  marketValue: number | null;
  profit: number | null;
  holdDays: number | null;
};

/** 本地一侧的持仓（quantity 单位份、avgPrice/marketValue 单位元） */
export type McpLocalPosition = {
  position_id: number;
  symbol: string;
  name: string | null;
  quantity: number;
  avgPrice: number;
  marketValue: number;
};

export type McpReconcileRow = {
  code: string;
  name: string;
  status: McpReconcileStatus;
  upstream: McpUpstreamHolding | null;
  local: McpLocalPosition | null;
  /** 差值一律「上游 − 本地」，前端按正负展示 */
  diff: {
    quantity: number | null;
    costPrice: number | null;
    costPct: number | null;
    marketValue: number | null;
  };
};

export type McpReconcileCounts = {
  upstream: number;
  match: number;
  only_upstream: number;
  only_local: number;
  quantity_diff: number;
  market_value_diff: number;
  cost_diff: number;
  /** 本地已清仓但还留着持仓行（只计数，不逐条列） */
  dormant_local: number;
};

/** 对账结论：只比对、不写账本（`wrote` 恒为 false，是契约不是注释） */
export type McpReconcileResult = {
  mode: "reconcile";
  wrote: false;
  tool: string;
  provider: string;
  /** 连接器只有市值口径时为 market_value；MCP 缺省按数量+成本 */
  compare_dimension?: "quantity" | "market_value";
  account: McpSyncAccount;
  ledger: { id: number; name: string | null };
  as_of: string;
  confidence: "high" | "low";
  /** empty = 本地该账本还没有持仓（≠ 绑错账本） */
  ledger_state: "empty" | "ok";
  reasons: string[];
  account_summary: {
    upstream: {
      availableFunds: number | null;
      totalMarketValue: number | null;
      totalAsset: number | null;
      totalLiability: number | null;
    };
    /** 本地不单独记现金，所以这里没有 cash 字段 */
    local: { positionCount: number; marketValue: number; dormantCount: number };
    diff: { marketValue: number | null };
  };
  counts: McpReconcileCounts;
  rows: McpReconcileRow[];
};

/** 对账任务状态（异步化）：POST 建任务即返回，之后按 task_id 轮询 */
export type McpSyncTask = {
  task_id: number;
  status: "running" | "success" | "error";
  /** 仅建任务响应有意义：true = 复用了该账户正在跑的任务（连点/超时重试），
   *  不是新起了一次同步。轮询响应恒为 false。 */
  reused: boolean;
  provider: string;
  account: McpSyncAccount;
  ledger_id: number;
  /** 仅 success 时有值，结构同 McpReconcileResult */
  result: McpReconcileResult | null;
  /** 仅 error 时有值（后端已脱敏的中文原因，可直接展示） */
  error: string | null;
  created_at: string | null;
  /** worker 认领时间（null = 还在排队/从未被认领），排查「建了但没跑」用 */
  started_at: string | null;
  finished_at: string | null;
};

/** 发起一次对账：**立即返回 202 + 任务快照**，取数在后台线程跑。
 *
 * 为什么不再同步等结果：上游取数 10~35s，而全局 axios timeout 只有 10s
 * （utils/http/index.ts）——同步等就成了「后端成功、前端报失败」，再叠加用户
 * 重试撞唯一键 500。超时在这里只覆盖「建任务」这一瞬间，所以给 15s 足够。
 *
 * 没有 force：对账不写账本，也就不存在「低置信仍要导入」。
 */
export function startMcpSync(
  provider: string,
  data: { accounts: McpSyncAccount[]; ledger_id: number }
) {
  return http.request<McpEnvelope<McpSyncTask>>(
    "post",
    `/api/mcp/connections/${encodeURIComponent(provider)}/sync/`,
    { data, timeout: 15000 }
  );
}

/** 查同步任务状态（轮询用）：只读，超时保持全局 10s */
export function fetchMcpSyncTask(provider: string, taskId: number) {
  return http.request<McpEnvelope<McpSyncTask>>(
    "get",
    `/api/mcp/connections/${encodeURIComponent(provider)}/sync/${taskId}/`
  );
}

/** 解除账户绑定（#3315 阶段②）：幂等，不存在也成功 */
export function unbindMcpLink(
  provider: string,
  group: string,
  upstreamAccountId: string
) {
  return http.request<McpEnvelope<{ unbound: boolean }>>(
    "delete",
    `/api/mcp/connections/${encodeURIComponent(
      provider
    )}/links/${encodeURIComponent(group)}/${encodeURIComponent(upstreamAccountId)}/`
  );
}

/** 保存默认账本：上游账户 → 本地账本（连接详情抽屉的默认账本入口）。
 *
 * 同键再次提交即改默认（后端唯一键 upsert 覆盖落点与权威方向）。
 * 对账本身不要求先绑定：对账时选的账本会由后端记为默认。
 */
export function bindMcpLink(
  provider: string,
  data: { group: string; upstream_account_id: string; ledger_id: number }
) {
  return http.request<
    McpEnvelope<{
      group: string;
      upstream_account_id: string;
      ledger_id: number;
      ledger_name: string | null;
      authority: string;
    }>
  >("post", `/api/mcp/connections/${encodeURIComponent(provider)}/links/`, {
    data
  });
}

// ── 流水同步（#3326）：上游成交流水 → 预览行 → 勾选落库 ──────────────────
//
// 与对账的区别：对账产出「持仓对不对」的结论（不写库）；流水同步产出「具体哪几笔
// 要进账本」的行，用户勾选后才写。两者共用账户/账本选择，所以都挂在 connections 下。

/** 预览行：字段与导入预览行同构（后端 `domains/importers` 的 confirm 直接用） */
export type McpFlowRow = {
  trade_date: string;
  type: string;
  symbol: string;
  name: string;
  op_type: string;
  /** 该行来自哪种导入方式（后端算好；opening 行只允许写进空账本） */
  flow_mode?: "history" | "opening";
  /** 份（0 = 现金类，如派息/缴税） */
  quantity: number;
  /** 元 */
  price: number;
  /** 元（成交金额，不含费） */
  amount: number;
  /** 元 */
  fee: number;
  account_name: string;
  ledger_id: number;
  import_hash: string;
  source: string;
  /** 本地已有同一笔（同指纹，或手工录过的同标的同日同方向近似金额） */
  is_duplicate: boolean;
  /** 无法映射的原因（上游新增操作名 / 日期或代码不可解析）；有值即不可导入 */
  error: string | null;
  /** 仅错误行携带：上游原始字段（展示「这条到底是什么数据」用） */
  raw?: Record<string, string | null>;
};

export type McpFlowPreview = {
  /** history = 历史成交流水；opening = 按期初持仓建仓 */
  mode: "history" | "opening";
  provider: string;
  account: { group: string; id: string; name?: string };
  ledger: { id: number; name: string };
  /** 对账基准时该账本是否真正为空（既无持仓行也无流水行） */
  ledger_empty: boolean;
  /** 本次预览的账本是期初建仓账本时回显建仓日，否则 null */
  opening_date?: string | null;
  as_of: string;
  counts: { total: number; new: number; duplicate: number; error: number };
  rows: McpFlowRow[];
};

export type McpFlowCommitResult = {
  imported: number;
  skipped: number;
  orphan_count: number;
  errors: { symbol?: string; name?: string; error: string }[];
};

/** 异步流水预览任务（后端 POST 即 202 + 快照，前端按 task_id 轮询）。
 *
 * 为什么异步：天天基金详情拉取 120 条 × 0.6s ≈ 70s，超过本页旧同步请求的
 * 60s 超时 ⇒「后端成功、前端报失败」。任务落在后端，刷新/离开页面结果不丢。
 */
export type McpFlowPreviewTask = {
  task_id: number;
  status: "running" | "success" | "error";
  /** 仅建任务响应有意义：true = 复用了同账户正在跑的任务（连点/重试） */
  reused: boolean;
  provider: string;
  account: { group: string; id: string; name?: string | null };
  ledger_id: number;
  mode: "history" | "opening";
  /** 已拉详情条数 / 本批总数（缓存命中的不计入，用户无感）；success 时 done = total */
  progress: { done: number; total: number };
  /** 仅 success 时有值，结构同 McpFlowPreview */
  result: McpFlowPreview | null;
  /** 仅 error 时有值（后端已脱敏的中文原因，可直接展示） */
  error: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
};

/** 发起一次异步流水预览：**立即返回 202 + 任务快照**，拉数在后台线程跑。
 *
 * 超时只覆盖「建任务」这一瞬间（15s），不覆盖实际取数——长等待交给轮询。
 */
export function startFlowPreviewTask(
  provider: string,
  data: {
    account: { group: string; id: string };
    account_name?: string;
    ledger_id: number;
    mode: "history" | "opening";
    as_of?: string;
    start?: string;
    end?: string;
  }
) {
  return http.request<McpEnvelope<McpFlowPreviewTask>>(
    "post",
    `/api/mcp/connections/${encodeURIComponent(provider)}/flows/preview/tasks/`,
    { data, timeout: 15000 }
  );
}

/** 查流水预览任务状态（轮询用）：含 progress；只读，超时保持全局 10s */
export function fetchFlowPreviewTask(provider: string, taskId: number) {
  return http.request<McpEnvelope<McpFlowPreviewTask>>(
    "get",
    `/api/mcp/connections/${encodeURIComponent(provider)}/flows/preview/tasks/${taskId}/`
  );
}

/** 拉流水预览（**不写库**）。
 *
 * 单独放宽超时：股票流水一年 3 页（每页 200 行），实测 3~6 秒；全局 10 秒在
 * 上游抖动时容易踩线，而这里超时会让用户以为「没有流水」。60 秒足够覆盖分页。
 */
export function previewMcpFlows(
  provider: string,
  data: {
    account: { group: string; id: string };
    account_name?: string;
    ledger_id: number;
    mode: "history" | "opening";
    as_of?: string;
    start?: string;
    end?: string;
  }
) {
  return http.request<McpEnvelope<McpFlowPreview>>(
    "post",
    `/api/mcp/connections/${encodeURIComponent(provider)}/flows/preview/`,
    { data, timeout: 60000 }
  );
}

/**
 * 手动重拉单笔上游详情（错误行抽屉用）：绕过负缓存，成功覆盖缓存。
 *
 * 传整行 `raw`（含 tradeId/tradeType/tradeTime），后端据此精确点名一笔重拉；
 * 返回的 detail 为 null 表示业务失败（如实展示 error），成功前端会重跑一次预览。
 */
export function refreshMcpFlowDetail(
  provider: string,
  trade: Record<string, string | null>
) {
  return http.request<
    McpEnvelope<{ detail: Record<string, unknown> | null; error: string }>
  >(
    "post",
    `/api/mcp/connections/${encodeURIComponent(provider)}/flows/detail/refresh/`,
    { data: { trade }, timeout: 30000 }
  );
}

/** 勾选后的预览行落库：幂等（重复提交只会 skip，不会多记） */
export function commitMcpFlows(provider: string, rows: McpFlowRow[]) {
  return http.request<McpEnvelope<McpFlowCommitResult>>(
    "post",
    `/api/mcp/connections/${encodeURIComponent(provider)}/flows/commit/`,
    { data: { rows }, timeout: 30000 }
  );
}

// ── 账本级同步概况（D140）：账本详情页的「数据同步」区块 ───────────────────
//
// 与连接的 `/links/` 区别：那边按 provider 列全部绑定（连接详情抽屉用）；
// 这边按**账本**反查，并带上最近一次上游声明与能力矩阵——账本页只有
// ledger_id，没有 provider，不能反过来猜。

/** 一条可同步能力：ready = 已接通并有落点；planned = 上游有、本地还没定义口径 */
export type McpSyncCapability = {
  key: string;
  label: string;
  detail: string;
  status: "ready" | "planned";
  /** 对应的上游工具名（排查「到底调了哪个工具」时唯一可查的线索） */
  tool: string;
};

/** 账本 → 上游账户的绑定（与 provider 级 links 同构，少了 ledger 那一侧） */
export type McpLedgerLink = {
  provider: string;
  group: string;
  group_label: string;
  upstream_account_id: string;
  /** upstream = 上游为准；local = 本地为准 */
  authority: string;
  updated_at: string | null;
};

/**
 * 上游账户的一次「声明」（金额单位元；缺字段为 null，绝不补 0）。
 *
 * 它是**第三方在某时刻说自己的账户长什么样**，不是我们账本里的资产：
 * 后端把它留在同步审计行上（不另建表），这里只做展示投影。
 */
export type McpUpstreamStatement = {
  /** 上游返回被接收的时刻（东八区朴素墙钟，展示时不要 new Date） */
  as_of: string | null;
  /** 产生这条声明的上游工具名（排查「哪次同步带回来的」） */
  tool: string | null;
  confidence: string | null;
  total_asset: number | null;
  available_funds: number | null;
  total_market_value: number | null;
  total_liability: number | null;
  /** 对账**当时**的本地持仓市值（价格会变，事后不可复算，故随声明一起留痕） */
  local_market_value: number | null;
  local_position_count: number | null;
  /** 上游 − 本地（缺任一值即 null） */
  diff_market_value: number | null;
};

export type McpLedgerSync = {
  ledger: { id: number; name: string | null };
  /** false = 该账本没有绑定上游账户（正常空态，页面不渲染同步区块） */
  bound: boolean;
  links: McpLedgerLink[];
  link: McpLedgerLink | null;
  provider_name?: string;
  group_label?: string;
  /** 最近一次上游声明；null = 绑定过但还没成功同步过 */
  statement: McpUpstreamStatement | null;
  /** 与上一次声明的总资产差（只有两次以上同步才有） */
  change: { previous_as_of: string | null; total_asset: number } | null;
  capabilities: McpSyncCapability[];
};

/** 账本的导入方式策略：前端不靠 URL 猜账本状态，首屏向这里要唯一真相 */
export type McpFlowPolicy = {
  ledger: { id: number; name: string | null };
  /** 真正为空：既无持仓行也无流水行（全清仓但有历史流水的账本不是空账本） */
  ledger_empty: boolean;
  /** 期初建仓账本的建仓日（YYYY-MM-DD）；非期初建仓账本为 null */
  opening_date?: string | null;
  default_mode: "opening" | "history";
  /** 允许的导入方式：非空账本只有 history，不出现 opening */
  modes: ("opening" | "history")[];
};

/** IMA 账号下的知识库（仅 id/name 元数据，选库用；#4144） */
export type ImaKnowledgeBase = {
  knowledge_base_id: string;
  name: string;
  selected?: boolean;
};

/** IMA 连接态 + 用户自选目标库（服务端按 user_id 持久化；#4144） */
export type ImaConnectionStatus = {
  connected: boolean;
  target_knowledge_base_id: string;
  target_knowledge_base_name: string;
  allowed_knowledge_base_ids: string[];
  default_knowledge_base_id: string | null;
  scope_notice: string;
  authority_notice: string;
};

/** 读 IMA 连接态与目标库（纯本地状态，不打上游） */
export function fetchImaConnectionStatus() {
  return http.request<McpEnvelope<ImaConnectionStatus>>(
    "get",
    "/api/research/ima/connection/"
  );
}

/** 按需拉 IMA 账号下可选知识库（仅元数据，不读正文） */
export function fetchImaKnowledgeBases() {
  return http.request<McpEnvelope<ImaKnowledgeBase[]>>(
    "get",
    "/api/research/ima/knowledge-bases/"
  );
}

/** 用户自选 / 更换目标知识库 */
export function saveImaTargetKb(knowledgeBaseId: string) {
  return http.request<McpEnvelope<ImaConnectionStatus>>(
    "put",
    "/api/research/ima/target/",
    { data: { knowledge_base_id: knowledgeBaseId } }
  );
}

/** 移除目标知识库绑定；之后内容读写 fail-closed */
export function clearImaTargetKb() {
  return http.request<McpEnvelope<ImaConnectionStatus>>(
    "delete",
    "/api/research/ima/target/"
  );
}

/** 读账本导入方式策略（空账本默认期初建仓；非空账本只允许历史流水） */
export function fetchMcpFlowOptions(ledgerId: number) {
  return http.request<McpEnvelope<McpFlowPolicy>>(
    "get",
    `/api/mcp/ledgers/${ledgerId}/flow-options/`
  );
}

/** 读账本级同步概况；账本不属于当前家庭时后端 404 */
export function fetchLedgerSync(ledgerId: number) {
  return http.request<McpEnvelope<McpLedgerSync>>(
    "get",
    `/api/mcp/ledgers/${ledgerId}/sync/`
  );
}
