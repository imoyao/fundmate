// 扫码登录（cli_login）展示层纯函数：二维码几何与状态文案。
//
// 二维码在后端返回的只是授权页 URL（qr_code_url 与 verification_uri_complete 同值），
// 这里用零依赖的 qrcode-generator 把 URL 编成模块矩阵 → SVG path，不请求外部图片服务
// （授权链接含 session_id，不能发给第三方二维码接口）。

import qrcode from "qrcode-generator";
import type { McpCliLoginStatus } from "@/api/mcp";

export type QrSvgGeometry = {
  /** viewBox 边长（模块数 + 两侧静区） */
  size: number;
  /** 深色模块的 SVG path data */
  path: string;
};

/** 授权 URL → 二维码矢量路径（含 2 格静区，保证扫码器可识别） */
export function cliLoginQrSvg(text: string): QrSvgGeometry {
  const qr = qrcode(0, "M");
  qr.addData(text);
  qr.make();
  const count = qr.getModuleCount();
  const quiet = 2;
  let path = "";
  for (let row = 0; row < count; row += 1) {
    for (let col = 0; col < count; col += 1) {
      if (qr.isDark(row, col)) {
        path += `M${col + quiet} ${row + quiet}h1v1h-1z`;
      }
    }
  }
  return { size: count + quiet * 2, path };
}

/** 扫码会话状态 → 用户可读的结果文案 */
export function cliLoginPollText(status: McpCliLoginStatus): string {
  switch (status) {
    case "pending":
      return "等待手机端扫码确认";
    case "connected":
      return "已确认，正在完成连接";
    case "rejected":
      return "已在手机端拒绝授权，请刷新二维码后重试";
    case "expired":
      return "二维码已过期，请刷新二维码后重试";
    case "revoked":
      return "授权已撤销，请刷新二维码后重试";
    default:
      return "登录会话异常，请刷新二维码后重试";
  }
}

/** 剩余秒数 → mm:ss */
export function cliLoginCountdown(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const mm = Math.floor(total / 60);
  const ss = total % 60;
  return `${String(mm).padStart(2, "0")}:${String(ss).padStart(2, "0")}`;
}
