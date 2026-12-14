/**
 * 异常 / 后端错误信封的 unknown 安全取值（#2879）。
 *
 * catch 到的值是 unknown：直接点 `e.response.data.message`，在「不是 axios
 * 错误」时会二次抛 TypeError；错误处理路径里再抛错，用户看到的是另一个错。
 * 这里把「取后端中文消息 / HTTP 状态 / 业务 data」收成显式收窄函数。
 */

interface ErrorEnvelope {
  response?: {
    status?: number;
    data?: {
      message?: unknown;
      data?: unknown;
    };
  };
  message?: unknown;
  action?: unknown;
  status?: number;
  code?: unknown;
}

/** 只有对象形态的异常才有信封字段；字符串 / null 一律当空信封。 */
export function asErrorEnvelope(e: unknown): ErrorEnvelope {
  return e && typeof e === "object" ? (e as ErrorEnvelope) : {};
}

/** 后端信封 message 优先，其次 Error.message / 字符串异常；取不到返回空串。 */
export function errorMessageOf(e: unknown): string {
  const env = asErrorEnvelope(e);
  const msg = env.response?.data?.message ?? env.message;
  if (typeof msg === "string" && msg) return msg;
  return typeof e === "string" ? e : "";
}

export function errorStatusOf(e: unknown): number | undefined {
  const env = asErrorEnvelope(e);
  return env.response?.status ?? env.status;
}

export function errorPayloadOf<T = unknown>(e: unknown): T | undefined {
  return asErrorEnvelope(e).response?.data?.data as T | undefined;
}

/**
 * 传输层统一的「请求超时」友好文案（#3611）。
 *
 * 为什么放在这里：axios 超时抛的是英文 `timeout of 10000ms exceeded`，组件里凡是
 * `err.message` / `errorMessageOf(e)` 兜底都会把它直接渲染出来（导入页实测截图）。
 * 在 axios 响应拦截器把超时的 `error.message` 就地替换成本文案，则所有读取点自动
 * 友好——与 5xx 在拦截器统一替换 `payload.message` 是同一套路，避免逐个组件补判。
 */
export const TIMEOUT_ERROR_TEXT = "请求超时，请稍后再试";

/**
 * 是否为网络超时。判据三条并存，兼容「替换前」与「替换后」两个时刻：
 * - `code === ECONNABORTED`：axios 超时码，最可靠；
 * - message 含 `timeout of Nms exceeded`：拦截前的英文原文；
 * - message 含 TIMEOUT_ERROR_TEXT：拦截后已被替换（含后端信封形态）。
 */
export function isTimeoutError(e: unknown): boolean {
  const env = asErrorEnvelope(e);
  if (env.code === "ECONNABORTED") return true;
  const msg = errorMessageOf(e);
  return (
    /timeout of \d+\s*ms exceeded/i.test(msg) ||
    msg.includes(TIMEOUT_ERROR_TEXT)
  );
}
