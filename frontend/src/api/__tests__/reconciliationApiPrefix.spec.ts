import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * #2866 实测事故：api/reconciliation.ts 的 12 个端点漏写 `/api` 前缀，
 * vite 只代理 `/api`，未知路径会走 SPA 回退返回 index.html（HTTP 200）。
 * 前端把 HTML 当数据，字段全 undefined → 「0 条 + 空态」，且不抛错、catch 不触发；
 * e2e 用 page.route 桩拦旧路径所以一路全绿，真实页面却整页空。
 *
 * 这条用例直接读源码字符串，不依赖任何桩：桩能骗过渲染断言，骗不过源码本身。
 *
 * #3932 补漏（2026-12-22 实测）：上面两条正则只看**双引号**字面量，于是 7 个用
 * **模板字符串**拼 id/指纹的写端点整批漏网，全部 404 —— 差异忽略（临时/永久）、
 * 差异撤销、重复组忽略、重复组撤销（两个）、转股忽略、转股撤销。
 * 症状与 #2866 不同也更隐蔽：GET 漏前缀会拿到 HTML（静默空态），POST/DELETE 漏前缀
 * 拿到 404（axios 报「Request failed with status code 404」），功能整块不可用。
 * 故这里把模板字符串也纳入扫描：`` ` `` 开头、截到 `${` 或结尾，凡是 `/` 开头
 * 的对账路径一律必须 `/api/` 开头。
 */
const source = readFileSync(
  new URL("../reconciliation.ts", import.meta.url),
  "utf8"
);

/** 双引号字面量里的 API 路径（与 #2866 同口径） */
const literalPaths = Array.from(
  source.matchAll(/"(\/[a-z][a-z0-9/_.-]*)"/g),
  m => m[1]
);

/**
 * 模板字符串里的 API 路径前缀：从首个 `/` 截到 `` ` `` 或 `${`。
 * 例：`` `/reconciliation/discrepancies/${id}/ignore/` `` ⇒ `/reconciliation/discrepancies/`
 */
const templatePaths = Array.from(source.matchAll(/`(\/[^`$]*)`?/g), m => m[1]);

const allPaths = [...literalPaths, ...templatePaths];
const reconPaths = allPaths.filter(p => p.includes("/reconciliation/"));

describe("对账接口路径前缀（#2866 防回潮）", () => {
  it("至少覆盖 12 个对账端点，避免集合为空导致恒真", () => {
    expect(reconPaths.length).toBeGreaterThanOrEqual(12);
  });

  it("不存在漏写 /api 的对账路径（双引号 + 模板字符串都查）", () => {
    expect(allPaths.filter(p => p.startsWith("/reconciliation/"))).toEqual([]);
  });

  it("所有对账端点都以 /api/ 开头", () => {
    for (const p of reconPaths) {
      expect(p.startsWith("/api/")).toBe(true);
    }
  });

  it("带 id/指纹的模板字符串端点确实被扫到（防「正则漏掉一类写法」）", () => {
    const templateRecon = templatePaths.filter(p =>
      p.includes("/reconciliation/")
    );
    // 差异忽略/撤销 + 重复组忽略/撤销×2 + 转股忽略/撤销 = 7 个写端点
    expect(templateRecon.length).toBeGreaterThanOrEqual(7);
    for (const p of templateRecon) {
      expect(p.startsWith("/api/")).toBe(true);
    }
  });
});
