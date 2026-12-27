import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 经理报告页回归网（2026-12-27 用户实测两缺陷）。
 *
 * 1. 锚点跳转错误：原生 `<a href="#id">` 在 `.el-scrollbar__wrap` 滚动宿主下会被
 *    vue-router scrollBehavior 误当成一次导航（滚错 / 回顶），落点也不让出吸顶
 *    目录高度。修法是复用 `usePageNav` + `nav-*` 锚点，本测试钉住接线。
 * 2. 报告页一直等待：叙事与事实层同在一个 `Promise.allSettled` 里，冷启动 LLM
 *    实测 305s，页面一直停在「正在计算…」；前端轮询 30s 又提前放弃。
 */
const read = (rel: string) =>
  readFileSync(new URL(rel, import.meta.url), "utf8");
const reportSource = read("../report.vue");
const tocSource = read("../components/ReportToc.vue");
const navSource = read("../composables/useManagerReportNav.ts");
const loaderSource = read("../composables/useManagerReportLoader.ts");
const tailSource = read("../components/ReportTail.vue");
const taskSource = read("../composables/useManagerReportTask.ts");
const backendTaskSource = read(
  "../../../../../backend/app/services/manager/manager_report_task.py"
);

describe("报告页章节目录（锚点修复）", () => {
  it("报告页复用 ReportToc，不再手写原生 hash 锚点目录", () => {
    expect(reportSource).toContain("<ReportToc");
    expect(reportSource).not.toContain('<nav class="rpt__toc"');
    expect(tocSource).toContain("@click.prevent=\"emit('navigate', item.id)\"");
  });

  it("六个区块都以 nav-* 挂锚点（usePageNav 只扫该前缀），结论/复核分属两文件", () => {
    for (const id of [
      "nav-verdict",
      "nav-return",
      "nav-drawdown",
      "nav-timing",
      "nav-source"
    ]) {
      expect(reportSource).toContain(`id="${id}"`);
    }
    expect(tailSource).toContain('id="nav-review"');
    for (const id of [
      "nav-verdict",
      "nav-return",
      "nav-drawdown",
      "nav-timing",
      "nav-source",
      "nav-review"
    ]) {
      expect(navSource).toContain(`"${id}"`);
    }
  });

  it("跳转走 usePageNav 且让出自绘吸顶目录高度", () => {
    expect(navSource).toContain("usePageNav(container");
    expect(navSource).toContain("resolveLineOffset");
    expect(navSource).toContain(".rpt__toc");
  });
});

describe("报告加载：事实层不被叙事阻塞，轮询覆盖后端 TTL", () => {
  it("事实层 allSettled 只含 deep / series，叙事在后台独立补齐", () => {
    const factsPromise =
      /Promise\.allSettled\(\[([\s\S]*?)\]\)/.exec(loaderSource)?.[1] ?? "";
    expect(factsPromise).toContain("getManagerDeepAnalysis");
    expect(factsPromise).toContain("getManagerSeries");
    expect(factsPromise).not.toContain("waitForManagerNarrative");
    expect(loaderSource).toMatch(
      /loading\.value = false;[\s\S]{0,200}waitForManagerNarrative/
    );
  });

  it("前端轮询窗口与后端 RUNNING_TTL_SECONDS 同值（防止任务被提前收成 failed）", () => {
    const frontendTtl = Number(
      /REPORT_TASK_TTL_SECONDS = (\d+)/.exec(taskSource)?.[1]
    );
    const backendTtl = Number(
      /RUNNING_TTL_SECONDS = (\d+)/.exec(backendTaskSource)?.[1]
    );
    expect(frontendTtl).toBeGreaterThan(0);
    expect(frontendTtl).toBe(backendTtl);
    expect(frontendTtl).toBeGreaterThanOrEqual(600);
    expect(taskSource).toContain("POLL_SLOW_INTERVAL_MS");
  });
});
