/**
 * 登录后回跳地址的安全校验（#3863）。
 *
 * `?redirect=` 会把用户带去它指向的地址，若不校验就是**开放重定向**漏洞：
 * 攻击者可给一个 `https://fundmate.app/login?redirect=https://evil.com`，
 * 用户「登录成功」后被送到钓鱼站。故只接受**站内相对路径**：
 * - 必须以单个 `/` 开头（站内绝对路径）；
 * - 拒绝 `//evil.com`（协议相对 URL，浏览器会当成外站）；
 * - 拒绝含反斜杠（部分浏览器把 `\` 归一成 `/`，`/\evil.com` 同样会跳外站）。
 *
 * 拿不到 / 不合法一律返回 null，调用方回落到默认落点（`/welcome`）。
 */
export function safeRedirect(raw: unknown): string | null {
  const v = Array.isArray(raw) ? raw[0] : raw;
  if (typeof v !== "string" || !v) return null;
  // 站内绝对路径；`//` 是协议相对 URL（跳外站），挡掉
  if (!v.startsWith("/") || v.startsWith("//")) return null;
  // 反斜杠：浏览器会把 `\` 归一成 `/`，`/\evil.com` 会变 `//evil.com`
  if (v.includes("\\")) return null;
  return v;
}
