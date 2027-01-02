import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 对比页「准备中」双态空态（#4305）的接线判据。
 *
 * 这一批的失败形态同样是「composable / 样式写好了，但宿主没接上」：
 * 页面不调 useComparePending、不把 pendingIndices / timedOut 传给块卡片、
 * 块卡片漏掉 isPendingCell 分支或把文案改成别的，行为单测和纯函数测试都抓不到
 * （compareModel 只能测到 `isPendingCell` 返回 true，测不到模板里有没有人用它）。
 * 故照 compareUxWiring.spec.ts 的范式直接读源码字符串钉住接线。
 */
const read = (relative: string) =>
  readFileSync(new URL(relative, import.meta.url), "utf8");

const comparePage = read("../index.vue");
const compareApi = read("../../../api/products/compare.ts");
const blockCard = read("../components/CompareBlockCard.vue");
const pendingComposable = read("../composables/useComparePending.ts");
const compareModelSource = read("../compareModel.ts");

describe("对比页「准备中」双态空态接线（#4305）", () => {
  it("CompareResult 声明了 pending_keys?: string[]（旧后端缺省即无轮询）", () => {
    expect(compareApi).toContain("pending_keys?: string[]");
    expect(compareComposableContract()).toBe(true);
  });

  it("页面宿主调 useComparePending + pendingColumnIndices，并渲染 SoftBanner 提示", () => {
    expect(comparePage).toContain("useComparePending");
    expect(comparePage).toContain("pendingColumnIndices");
    expect(comparePage).toMatch(/import\s+SoftBanner\s+from/);
    expect(comparePage).toContain('icon="ep:loading"');
    expect(comparePage).toMatch(
      /<SoftBanner[\s\S]*?v-if="pendingIndices\.length"/
    );
    // 首次加载与轮询走同一条取数路径（load 里把响应交给 sync）
    expect(comparePage).toMatch(/async function load[\s\S]*?pending\.sync\(/);
    expect(comparePage).toContain("pending.stop()");
  });

  it("页面把 pendingIndices / preparingTimedOut 传给每个 CompareBlockCard", () => {
    expect(comparePage).toContain(':pending-indices="pendingIndices"');
    expect(comparePage).toContain(':timed-out="preparingTimedOut"');
    expect(comparePage).toContain("const pendingIndices = computed(() =>");
    expect(comparePage).toContain("pendingColumnIndices(");
  });

  it("块卡片：pending 的 null 格先骨架后「准备中」文案，非 pending 的 null 仍走 CompareCell「—」", () => {
    expect(blockCard).toContain("isPendingCell");
    expect(blockCard).toContain("compare-cell__pending");
    expect(blockCard).toContain("is-timed-out");
    expect(blockCard).toContain("准备中");
    // 非 pending 分支必须是 v-else 的 CompareCell（缺数「—」由它统一兜底）
    expect(blockCard).toMatch(
      /<CompareCell[\s\S]*?v-else|v-else[\s\S]*?<CompareCell/
    );
    expect(blockCard).toContain("pendingIndices?: number[]");
    expect(blockCard).toContain("timedOut?: boolean");
    // 骨架超时后降级为纯文案：不再是脉冲骨架（样式判据）
    expect(blockCard).toMatch(
      /\.compare-cell__pending\.is-timed-out\s*\{[\s\S]*?animation:\s*none/
    );
  });

  it("准备中定时参数与 composable 清理接线（8s 超时 / 4s 拍 / 6 次封顶）", () => {
    expect(compareModelSource).toContain("PREPARING_TIMEOUT_MS = 8000");
    expect(compareModelSource).toContain("PENDING_POLL_INTERVAL_MS = 4000");
    expect(compareModelSource).toContain("PENDING_POLL_MAX = 6");
    expect(pendingComposable).toContain("onBeforeUnmount(stop)");
  });

  it("页面规模守住 400 行红线（本卡未新增超阈文件）", () => {
    const lines = comparePage.split("\n").length;
    expect(lines).toBeLessThanOrEqual(400);
  });
});

/** 跨文件契约：composable 引用的常量名与 compareModel 的导出一致 */
function compareComposableContract(): boolean {
  return (
    pendingComposable.includes("PREPARING_TIMEOUT_MS") &&
    pendingComposable.includes("PENDING_POLL_INTERVAL_MS") &&
    pendingComposable.includes("PENDING_POLL_MAX")
  );
}
