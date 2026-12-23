/**
 * 「首访不许让用户点重试」的源码判据（2026-12-23 走查反馈）。
 *
 * 形态：冷启动要连打上游（华泰 resolve + image + 天天基金画像，实测约 12s），旧实现
 * 首访直接卡在请求里 → 前端 10s 超时 → 显示「重试」→ 用户点一次才拿到刚写好的快照。
 * 后端已改成「无快照先回 pending、后台取数」，前端必须**自己轮询到出结果**。
 *
 * 这是「改回去也不会有人发现」的形态（把轮询删掉仍然 typecheck 绿、页面也照样能显示，
 * 只是要用户手点一次），故钉成四条可执行判据。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const src = read("../ManagerScore.vue");
const api = read("../../../../../api/products/manager.ts");
const skeleton = read("../ManagerScoreSkeleton.vue");
const busy = read("../ManagerScoreBusy.vue");

/** 去掉注释再判（注释里复述了旧写法 / 机制说明，不能算命中） */
const code = src
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/<!--[\s\S]*?-->/g, "")
  .replace(/\/\/[^\n]*/g, "");

describe("经理评分：pending 自动轮询（不要求用户点重试）", () => {
  it("有轮询节奏与上限，不是只发一次请求", () => {
    expect(code).toMatch(/POLL_MS\s*=\s*\d+/);
    expect(code).toMatch(/MAX_POLLS\s*=\s*\d+/);
    // 轮询与退避都靠 setTimeout 串起来（只出现一次说明根本没再取数）
    expect(code.match(/setTimeout\(/g)?.length ?? 0).toBeGreaterThanOrEqual(2);
  });

  it("pending 会触发再取数（轮询上限内靠 setTimeout，不是判失败）", () => {
    expect(code).toContain("hasPending");
    const idx = code.indexOf("if (hasPending.value)");
    expect(idx, "找不到 pending 分支").toBeGreaterThan(-1);
    // 分支内必须先安排下一轮轮询；「轮询到上限仍无结论」才允许转失败态（有意的兜底）
    const branch = code.slice(idx, idx + 320);
    expect(branch).toMatch(/setTimeout\(/);
    expect(branch).toMatch(/MAX_POLLS/);
  });

  it("网络抖动自动退避重试（用户不该为一次抖动点按钮）", () => {
    expect(code).toMatch(/RETRY_DELAYS/);
    expect(code).toMatch(/retry < RETRY_DELAYS\.length/);
  });

  it("卸载时清定时器（否则离开页面后还在轮询）", () => {
    expect(code).toContain("onBeforeUnmount(clearTimer)");
    expect(code).toMatch(/function clearTimer\(\)/);
  });
});

describe("加载态是骨架 + 一句话，不是只有文案（2026-12-23 用户追问）", () => {
  it("区块两处都接了骨架组件：首访整块 + 单栏 pending", () => {
    expect(code).toContain("<ManagerScoreBusy");
    expect(code).toContain("<ManagerScoreSkeleton");
    // 单栏 pending 走骨架，而不是回到「只有一句提示」
    expect(code).toMatch(/v-else-if="htbrSource\?\.status === 'pending'"/);
    expect(code).toMatch(/v-else-if="ttSource\?\.status === 'pending'"/);
  });

  it("骨架的流光来自单一来源，不自己写渐变", () => {
    // 判据同 `_skeleton.scss` 的 docstring：组件只 @include，不改扫光曲线
    expect(skeleton).toContain('@use "@/style/skeleton"');
    expect(skeleton).toContain("@include sk.wave-bar");
    const skeletonCode = skeleton
      .replace(/\/\*[\s\S]*?\*\//g, "")
      .replace(/<!--[\s\S]*?-->/g, "");
    expect(skeletonCode).not.toContain("linear-gradient(");
  });

  it("「约需 10~15 秒」的说明与骨架并存（12s 的纯扫光会被读成假死）", () => {
    expect(busy).toContain("正在向上游取数");
    expect(code).toContain("正在向上游取数");
  });
});

describe("接口契约与前端类型对齐", () => {
  it("status 联合类型包含 pending", () => {
    expect(api).toMatch(/ManagerScoreStatus[\s\S]{0,200}"pending"/);
  });

  it("经理评分请求放宽超时（显式刷新走同步上游约 12s）", () => {
    const idx = api.indexOf("function getManagerScore");
    expect(idx, "找不到 getManagerScore").toBeGreaterThan(-1);
    expect(api.slice(idx, idx + 800)).toMatch(/timeout:\s*\d{4,}/);
  });
});
