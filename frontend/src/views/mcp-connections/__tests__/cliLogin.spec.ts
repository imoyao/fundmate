// 扫码登录纯函数：二维码几何 / 轮询状态文案 / 倒计时。
//
// 核心陷阱：二维码内容是授权页 URL（含 session_id），不能发给第三方图片服务；
// 这里断言由本地编码器生成（路径非空、随 URL 变化、不同 URL 不同矩阵），
// 以及终态文案都给出下一步动作（刷新二维码），不只报错。

import { describe, expect, it } from "vitest";

import {
  cliLoginCountdown,
  cliLoginPollText,
  cliLoginQrSvg
} from "../cliLogin";

describe("cliLoginQrSvg", () => {
  it("同 URL 稳定、不同 URL 不同，包含静区且路径非空", () => {
    const url =
      "https://skills.tiantianfunds.com/ttfund-skills/cli-approve?session_id=ses_1";
    const a = cliLoginQrSvg(url);
    const b = cliLoginQrSvg(url);
    const c = cliLoginQrSvg(`${url}_2`);
    expect(a.path).not.toBe("");
    expect(a.path).toBe(b.path);
    expect(a.path).not.toBe(c.path);
    expect(a.size).toBeGreaterThan(21);
  });

  it("坐标从静区偏移开始（左上不紧贴边缘）", () => {
    const { path, size } = cliLoginQrSvg(
      "https://example.com/approve?session_id=abc"
    );
    // 静区 2 格：所有模块坐标 ≥ 2，且 ≤ size - 1
    const coords = [...path.matchAll(/M(\d+) (\d+)/g)].map(match => [
      Number(match[1]),
      Number(match[2])
    ]);
    expect(coords.length).toBeGreaterThan(0);
    expect(coords.every(([x, y]) => x >= 2 && y >= 2)).toBe(true);
    expect(coords.every(([x, y]) => x <= size - 1 && y <= size - 1)).toBe(true);
  });
});

describe("cliLoginPollText", () => {
  it("pending 是等待提示，其余终态都指向刷新二维码", () => {
    expect(cliLoginPollText("pending")).toBe("等待手机端扫码确认");
    for (const status of ["rejected", "expired", "revoked", "error"] as const) {
      expect(cliLoginPollText(status)).toContain("刷新二维码");
    }
  });
});

describe("cliLoginCountdown", () => {
  it("秒数格式化为 mm:ss，负数归零不出现 -00", () => {
    expect(cliLoginCountdown(600)).toBe("10:00");
    expect(cliLoginCountdown(59)).toBe("00:59");
    expect(cliLoginCountdown(0)).toBe("00:00");
    expect(cliLoginCountdown(-5)).toBe("00:00");
  });
});
