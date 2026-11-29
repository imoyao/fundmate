import { http } from "@/utils/http";

/** 连接管理页可见的连接字段（后端 list_connections 不含任何 token / 密文） */
export type McpConnection = {
  provider: string;
  auth_type: "oauth2" | "static_token";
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
    { data: { provider } }
  );
}

/** 上游工具清单（连接校验返回）：连接之后能干什么的直接回答 */
export type McpVerifyResult = {
  provider: string;
  tool_count: number;
  tools: { name: string; description: string }[];
};

/** 校验连接：向上游握手并拉工具清单（过期 / 失效在这一步暴露成明确文案） */
export function verifyMcpConnection(provider: string) {
  return http.request<McpEnvelope<McpVerifyResult>>(
    "post",
    `/api/mcp/connections/${encodeURIComponent(provider)}/verify/`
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

/** 账户绑定状态（#3315 阶段②）：null = 未绑定过 */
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

/** 同步所选账户：组键 + 账户 id */
export type McpSyncAccount = { group: string; id: string };

/** 同步返回的持仓预览条目（字段缺失为 null，不猜） */
export type McpSyncItem = {
  code: string | null;
  name: string | null;
  marketValue: string | null;
  quantity: string | null;
};

/** 同步结果：置信度判定 + 差异摘要 + 预览（低置信默认不导入） */
export type McpSyncResult = {
  tool: string;
  confidence: "high" | "low";
  reasons: string[];
  summary: {
    count: number;
    overlap: number;
    totalAsset: number | null;
    [key: string]: unknown;
  };
  items: McpSyncItem[];
  imported: boolean;
  forced: boolean;
  /** 落点账本（#3315）：同步即绑定 */
  ledger_id: number;
};

/** 同步任务状态（异步化）：POST 建任务即返回，之后按 task_id 轮询 */
export type McpSyncTask = {
  task_id: number;
  status: "running" | "success" | "error";
  /** 仅建任务响应有意义：true = 复用了该账户正在跑的任务（连点/超时重试），
   *  不是新起了一次同步。轮询响应恒为 false。 */
  reused: boolean;
  provider: string;
  account: McpSyncAccount;
  ledger_id: number;
  /** 仅 success 时有值，结构同 McpSyncResult */
  result: McpSyncResult | null;
  /** 仅 error 时有值（后端已脱敏的中文原因，可直接展示） */
  error: string | null;
  created_at: string | null;
  /** worker 认领时间（null = 还在排队/从未被认领），排查「建了但没跑」用 */
  started_at: string | null;
  finished_at: string | null;
};

/** 发起数据同步：**立即返回 202 + 任务快照**，取数在后台线程跑。
 *
 * 为什么不再同步等结果：上游取数 10~35s，而全局 axios timeout 只有 10s
 * （utils/http/index.ts）——同步等就成了「后端成功、前端报失败」，再叠加用户
 * 重试撞唯一键 500。超时在这里只覆盖「建任务」这一瞬间，所以给 15s 足够。
 */
export function startMcpSync(
  provider: string,
  data: { accounts: McpSyncAccount[]; ledger_id: number; force?: boolean }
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
