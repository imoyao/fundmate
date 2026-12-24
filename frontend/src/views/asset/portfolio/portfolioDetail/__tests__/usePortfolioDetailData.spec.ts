/**
 * 组合详情失败态守卫（#3856）。
 *
 * 回归形态（任一出现即意味着「失败被踢回列表 / 与空态混淆」复发）：
 *   1. fetchDetail 的 catch 里重新出现 `router.replace` → 用户被踢回列表；
 *   2. 丢掉 `detailError` / `detailNotFound` 二态 → 失败无法原地重试；
 *   3. 不再用 `errorStatusOf(e) === 404` 区分「真不存在」与「网络失败」；
 *   4. 页面不再渲染 ErrorState 或丢掉 retry 接线。
 *
 * 判据纪律：断言完整子串，不是裸标识符。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const data = read("../usePortfolioDetailData.ts");
const page = read("../../detail.vue");

describe("组合详情失败态（#3856）", () => {
  it("fetchDetail 失败不再 router.replace 踢回列表", () => {
    // 只判「踢回组合列表」这一次具体调用（注释里提到的 router.replace 不算）：
    // 真正的退化是把 `router.replace("/asset/portfolios")` 加回 catch
    expect(data).not.toContain('router.replace("/asset/portfolios")');
    expect(data).not.toContain('"/asset/portfolios"');
  });

  it("详情失败二态：detailError（可重试）/ detailNotFound（404）", () => {
    expect(data).toContain("const detailError = ref(false)");
    expect(data).toContain("const detailNotFound = ref(false)");
    expect(data).toContain("errorStatusOf(e) === 404");
  });

  it("页面渲染 ErrorState 并接 retry→fetchDetail", () => {
    expect(page).toContain(
      'import ErrorState from "@/components/ErrorState/index.vue"'
    );
    expect(page).toContain('kind="error"');
    expect(page).toContain('@retry="fetchDetail"');
    expect(page).toContain("detailErrorMsg");
  });
});
