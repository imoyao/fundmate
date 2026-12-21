/**
 * 登录后回跳安全校验（#3863）——开放重定向防护。
 *
 * 回归形态：直接 `router.push(route.query.redirect)` 会把用户送去外站（钓鱼）。
 * safeRedirect 只放行站内相对路径，其余一律 null。
 */
import { describe, it, expect } from "vitest";
import { safeRedirect } from "../safeRedirect";

describe("safeRedirect（#3863 开放重定向防护）", () => {
  it("放行站内相对路径（含 query / hash）", () => {
    expect(safeRedirect("/transactions?type=sell")).toBe(
      "/transactions?type=sell"
    );
    expect(safeRedirect("/asset/portfolios/3")).toBe("/asset/portfolios/3");
    expect(safeRedirect("/explore")).toBe("/explore");
  });

  it("拒绝外站绝对 URL 与协议相对 URL", () => {
    expect(safeRedirect("https://evil.com")).toBeNull();
    expect(safeRedirect("//evil.com")).toBeNull();
    expect(safeRedirect("/\\evil.com")).toBeNull();
    expect(safeRedirect("javascript:alert(1)")).toBeNull();
  });

  it("拒绝空 / 非字符串 / 数组（取首元素判）", () => {
    expect(safeRedirect(undefined)).toBeNull();
    expect(safeRedirect(null)).toBeNull();
    expect(safeRedirect("")).toBeNull();
    expect(safeRedirect(123)).toBeNull();
    expect(safeRedirect(["/welcome", "//evil.com"])).toBe("/welcome");
  });
});
