/**
 * 详情页「准备中」双态空态接线判据（#4313）——源码判据体例（同 fundSectionAcBalance）。
 *
 * 口径只有一份：后端在 `fund-profile` / `fund-performance` 响应里下发 `nav_pending`
 * （真触发/在途 = true），前端只展示、不本地猜测。判据钉住三件事：
 * 1. 信封契约字段在 API 类型里（`nav_pending?: boolean`）；
 * 2. 业绩卡与 hero 的「准备中」双态（骨架 → 超时文案）走 `useSectionPending`，
 *    且静默重拉走 `fetch*Fresh`（绕过页内缓存）；
 * 3. 旧后端无字段 → pending 恒 false → 渲染回到原「暂无」空态（零请求空转）。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const apiType = read("../../../../api/products/fund.ts");
const perfSection = read("../ProductPerformanceSection.vue");
const heroQuote = read("../heroSection/ProductHeroQuote.vue");
const cache = read("../productProfileCache.ts");
const composable = read("../../composables/useSectionPending.ts");

describe("详情页「准备中」接线（#4313）", () => {
  it("API 契约：两个信封都带可选 nav_pending", () => {
    expect(apiType).toMatch(/nav_pending\?: boolean/);
    expect(apiType.match(/nav_pending\?: boolean/g)?.length).toBe(2);
  });

  it("业绩卡：pending 双态（骨架 → 超时文案），旧后端回落「暂无」空态", () => {
    expect(perfSection).toMatch(/useSectionPending/);
    expect(perfSection).toMatch(/fetchFundPerformanceFresh/);
    expect(perfSection).toMatch(/nav_pending/);
    expect(perfSection).toMatch(/performance-section__pending-skeleton/);
    expect(perfSection).toContain("数据准备中，稍后自动出现…");
    expect(perfSection).toContain("暂无可展示的业绩数据"); // 非 pending 的原空态保留
    expect(perfSection).toMatch(/v-else-if="navPending"/);
  });

  it("hero：冷基金首访骨架占位 + 超时文案；非 pending 整块不渲染（原行为）", () => {
    expect(heroQuote).toMatch(/useSectionPending/);
    expect(heroQuote).toMatch(/fetchFundProfileFresh/);
    expect(heroQuote).toMatch(/nav_pending/);
    expect(heroQuote).toMatch(/hero-quote__skeleton/);
    expect(heroQuote).toContain("净值数据准备中，稍后自动出现…");
    // 非 pending 且 quote 为 null → 整块不渲染（#1734 原口径，不被本卡破坏）
    expect(heroQuote).toMatch(/v-else-if="pending"/);
  });

  it("缓存：refresh 绕过缓存且写回结果（轮询用，fetch 契约不变）", () => {
    expect(cache).toMatch(/refresh\(key: string\): Promise<T>/);
    expect(cache).toMatch(/fetchFundProfileFresh/);
    expect(cache).toMatch(/fetchFundPerformanceFresh/);
  });

  it("composable：节流 / 封顶 / 超时常量与收敛判据在场", () => {
    expect(composable).toMatch(/PENDING_POLL_INTERVAL_MS = 4000/);
    expect(composable).toMatch(/PENDING_POLL_MAX = 6/);
    expect(composable).toMatch(/PREPARING_TIMEOUT_MS = 8000/);
    expect(composable).toMatch(/onBeforeUnmount\(stop\)/);
  });
});
