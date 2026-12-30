import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 经理报告页回归网（2026-12-27 用户实测两缺陷 + 目录语言对齐；2026-12-30 目录改形态 B）。
 *
 * 1. 锚点跳转错误：原生 `<a href="#id">` 在本仓 hash 路由下会把
 *    `location.hash` 从 `#/manager/<code>/report` 改成 `#id`（冲掉路由），
 *    且滚动宿主是 `.el-scrollbar__wrap`；修法是复用站点统一目录形态 B
 *    （页头右上角 `PageTocMenu` 下拉）与 `nav-*` 锚点，本测试钉住接线。
 * 2. 报告页一直等待：叙事与事实层同在一个 `Promise.allSettled` 里，冷启动 LLM
 *    实测 305s，页面一直停在「正在计算…」；前端轮询 30s 又提前放弃。
 */
const read = (rel: string) =>
  readFileSync(new URL(rel, import.meta.url), "utf8");
const reportSource = read("../report.vue");
const navSource = read("../composables/useManagerReportNav.ts");
const loaderSource = read("../composables/useManagerReportLoader.ts");
const tailSource = read("../components/ReportTail.vue");
const taskSource = read("../composables/useManagerReportTask.ts");
const backendTaskSource = read(
  "../../../../../backend/app/services/manager/manager_report_task.py"
);

describe("报告页章节目录（站点形态 B：页头 PageTocMenu 下拉）", () => {
  it("复用通用 PageTocMenu，不再用顶部胶囊 PageNav / 右侧 rail PageToc，也不自绘目录", () => {
    expect(reportSource).toContain("<PageTocMenu");
    expect(reportSource).not.toMatch(/<PageNav\b/);
    expect(reportSource).not.toMatch(/<PageToc(?!Menu)\b/);
    expect(reportSource).not.toContain("components/PageNav/");
    expect(reportSource).not.toContain("components/PageToc/");
    expect(reportSource).not.toContain('<nav class="rpt__toc"');
    expect(reportSource).not.toContain("ReportToc");
  });

  it("七个区块都以 nav-* 挂锚点（usePageNav 只扫该前缀），结论/复核分属两文件", () => {
    for (const id of [
      "nav-verdict",
      "nav-return",
      "nav-drawdown",
      "nav-timing",
      "nav-source",
      "nav-evidence"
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
      "nav-evidence",
      "nav-review"
    ]) {
      expect(navSource).toContain(`"${id}"`);
    }
  });

  it("跳转走 usePageNav，定位线交给通用 PageNav 高度计算", () => {
    expect(navSource).toContain("usePageNav(container");
    expect(navSource).not.toMatch(/resolveLineOffset\s*:/);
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

  it("AI 解释生成中显示品牌浅底状态条（非阻塞，含阶段与可读提示）", () => {
    expect(reportSource).toContain('class="rpt__narrative-state"');
    expect(reportSource).toContain('role="status"');
    expect(reportSource).toContain("rpt__narrative-spinner");
    expect(reportSource).toContain(
      "事实数据已可阅读；AI 解释就绪后自动补入各节。"
    );
    const scss = read("../report.scss");
    expect(scss).toContain("background: var(--brand-100)");
    expect(scss).toContain("prefers-reduced-motion: reduce");
  });

  it("任务失败原因透传到页面：后端保留业务文案、前端读 error 并渲染", () => {
    // 后端：SBException 分支保留原始 message，不吞成通用兜底。
    // 兼容两种等价写法：早期直接 error=exc.message；dev 后续提交改为
    // 先 message = exc.message or RUN_ERROR_FALLBACK 再 error=message（仍保留原始文案）。
    expect(backendTaskSource).toMatch(
      /except SBException as exc:[\s\S]{0,300}(?:error=exc\.message|message = exc\.message[\s\S]{0,200}error=message)/
    );
    // 后端：请求路径配额预检，耗尽当场 429
    expect(backendTaskSource).toContain("_require_quota");
    // 前端：轮询结果带出 task.error，loader 暴露 narrativeError，页面渲染失败态
    expect(taskSource).toContain(
      'error: task.status === "failed" ? task.error : null'
    );
    expect(loaderSource).toContain("narrativeError");
    expect(reportSource).toContain(
      "narrativeError || MANAGER_REPORT_STAGE_LABEL.failed"
    );
  });

  it("页面卸载/换经理中止叙事轮询（防止旧实例后台空转 15 分钟）", () => {
    expect(taskSource).toContain("AbortSignal");
    expect(taskSource).toContain("signal?.aborted");
    expect(loaderSource).toContain("new AbortController()");
    expect(loaderSource).toContain("onScopeDispose");
    expect(loaderSource).toContain("narrativeAbort?.abort()");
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

describe("报告页基金引用与图表口径文案（2026-12-27 用户实测）", () => {
  const fundRefSource = read("../components/FundRef.vue");
  const narrativeSource = read("../components/ManagerNarrativeBlock.vue");
  const presentationSource = read("../composables/useManagerReport.ts");
  const analysisSource = read("../components/ReportAnalysisContent.vue");
  const summarySource = read("../components/ReportSummaryContent.vue");

  it("提到的基金渲染「名称（编码）」，名称内链详情页且新标签页打开", () => {
    expect(fundRefSource).toContain("productRoute({ assetType: 'fund'");
    expect(fundRefSource).toContain('target="_blank"');
    expect(fundRefSource).toContain('rel="noopener noreferrer"');
    expect(fundRefSource).toContain("fund-ref__code");
    expect(reportSource).toContain("<FundRef");
    expect(tailSource).toContain("<FundRef");
    expect(narrativeSource).toContain("<FundRef");
    expect(summarySource).toContain(':fund-names="report.fund_names"');
    expect(analysisSource).toContain(':fund-names="report.fund_names"');
    expect(tailSource).toContain(':fund-names="report.fund_names"');
  });

  it("基准图例用中文名（不再显示 885001.WI 这类指数代码）", () => {
    expect(presentationSource).toContain("series.value?.benchmark?.label");
    expect(presentationSource).toContain("series.value?.benchmark?.code");
    expect(presentationSource).not.toMatch(
      /name:\s*series\.value\?\.benchmark\?\.code/
    );
    expect(analysisSource).toContain("props.series?.benchmark?.label");
    expect(analysisSource).not.toMatch(
      /name:\s*props\.series\?\.benchmark\?\.code\s*\|\|/
    );
  });

  it("风格参照口径不再出现「大盘成长减大盘价值」这类公式式行话", () => {
    expect(tailSource).not.toContain("成长价值为");
    expect(tailSource).toContain("判断偏成长还是偏价值");
    expect(tailSource).toContain("判断偏大盘还是偏小盘");
  });
});
