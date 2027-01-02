import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 基金对比抽屉「准备中」双态空态的**接线判据**（#4331）。
 *
 * 与对比页 #4305 的 `comparePendingWiring.spec.ts` 同范式：composable / 纯函数写好了
 * 但宿主没接上（不 sync、不把 pending 列传给对决逻辑、模板漏掉骨架分支、样式写成
 * 静止灰块、文案换成别的）时，行为单测与纯函数测试都抓不到，故直接读源码字符串钉住。
 */
const read = (relative: string) =>
  readFileSync(new URL(relative, import.meta.url), "utf8");

const drawer = read("../FundCompareDrawer.vue");
const drawerCss = read("../fundCompare.css");
const pendingComposable = read("../composables/useFundComparePending.ts");
const duel = read("../useFundCompareDuel.ts");
const model = read("../holdingOverlapModel.ts");
const api = read("../../../../api/holdingOverlap.ts");

describe("基金对比抽屉「准备中」读型接线（#4331）", () => {
  it("两处 FundCompareData 都声明 metrics_pending?: string[]（且注释要求保持一致）", () => {
    expect(api).toContain("metrics_pending?: string[]");
    expect(model).toContain("metrics_pending?: string[]");
    // 注释 :277 要求两处同名类型保持一致
    expect(api).toContain("holdingOverlapModel.ts");
  });
});

describe("基金对比抽屉「准备中」宿主接线（#4331）", () => {
  it("抽屉调用 useFundComparePending，首次加载 sync、轮询原位替换 data 并静默失败", () => {
    expect(drawer).toContain("useFundComparePending");
    expect(drawer).toContain("pending.sync(");
    expect(drawer).toContain("pending.stop()");
    expect(drawer).toContain("metrics_pending");
    // load() 走 pending.stop() + sync，关闭/换基金对也 stop（重置）
    expect(drawer).toMatch(
      /const load = async \(\) => \{[\s\S]*?pending\.stop\(\)/
    );
    expect(drawer).toMatch(/pending\.sync\(res\.data\.metrics_pending\)/);
    expect(drawer).toMatch(/else pending\.stop\(\)/);
    // 轮询重拉直接调接口并原位替换 data（不设 loading / error，不白屏）
    expect(drawer).toMatch(
      /useFundComparePending\(async \(\) => \{[\s\S]*?getFundCompare\(buildParams\(\)\)[\s\S]*?data\.value = res\.data/
    );
  });

  it("按 fund_code 映射待准备列下标，再把 pendingIndices 交给对决逻辑", () => {
    expect(drawer).toContain("pendingFundIndices(");
    expect(drawer).toContain("pending.pendingCodes.value");
    expect(model).toMatch(/pending\.has\(fund\.fund_code\)/);
    expect(drawer).toContain("useFundCompareDuel(data, pendingIndices)");
    expect(duel).toContain("pendingIndices?: Ref<number[]>");
    expect(duel).toContain("isPendingFundCell(");
    expect(duel).toContain("cellPending");
  });

  it("顶部 SoftBanner(info, ep:loading) 由待准备列非空驱动", () => {
    expect(drawer).toMatch(/import\s+SoftBanner\s+from/);
    expect(drawer).toMatch(/<SoftBanner[\s\S]*?v-if="pendingIndices\.length"/);
    expect(drawer).toContain('variant="info"');
    expect(drawer).toContain('icon="ep:loading"');
    expect(drawer).toContain("部分标的的指标正在后台准备，出数后自动展示");
  });

  it("pending 列缺数格走骨架 → 8s 超时「准备中」文案；非 pending 列仍走原「—」路径", () => {
    expect(drawer).toContain("cellPending(0, row.key)");
    expect(drawer).toContain("cellPending(1, row.key)");
    expect(drawer).toContain("fund-compare__cell-pending");
    expect(drawer).toContain("is-timed-out");
    expect(drawer).toContain("准备中");
    expect(drawer).toContain("preparingTimedOut");
    // 非 pending 分支仍调 cellValue（缺数「—」由原路径兜底）
    expect(drawer).toMatch(/<template v-else>\{\{ cellValue\(0, row\) \}\}/);
    expect(drawer).toMatch(/<template v-else>\{\{ cellValue\(1, row\) \}\}/);
  });

  it("骨架样式写在 fundCompare.css：脉冲动画 + 超时降级去动画，颜色只用 CSS 变量", () => {
    expect(drawerCss).toMatch(
      /\.fund-compare__cell-pending\s*\{[\s\S]*?animation:/
    );
    expect(drawerCss).toMatch(
      /\.fund-compare__cell-pending\.is-timed-out\s*\{[\s\S]*?animation:\s*none/
    );
    expect(drawerCss).toMatch(
      /@keyframes fund-compare-cell-pulse\s*\{[\s\S]*?opacity:/
    );
    expect(drawerCss).toMatch(
      /\.fund-compare__cell-pending\s*\{[\s\S]*?background-color:\s*var\(--bg-soft\)/
    );
    // 禁硬编码 hex：新样式全走 design token（先剥注释，注释里的 issue 号 #4331 会被误判成色值）
    const cssNoComments = drawerCss.replace(/\/\*[\s\S]*?\*\//g, "");
    expect(cssNoComments).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
  });

  it("轮询参数与 composable 清理接线（8s 超时 / 4s 拍 / 6 次封顶 / onBeforeUnmount）", () => {
    expect(pendingComposable).toContain("PREPARING_TIMEOUT_MS = 8000");
    expect(pendingComposable).toContain("PENDING_POLL_INTERVAL_MS = 4000");
    expect(pendingComposable).toContain("PENDING_POLL_MAX = 6");
    expect(pendingComposable).toContain("onBeforeUnmount(stop)");
    // 空数组 / 字段缺失零请求空转
    expect(pendingComposable).toMatch(/if \(!list\.length\) return;/);
  });

  it("抽屉规模守住 400 行红线（本卡未新增超阈文件）", () => {
    const lines = drawer.split("\n").length;
    expect(lines).toBeLessThanOrEqual(400);
  });
});
