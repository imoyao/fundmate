import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  REPORT_TABS,
  sliceReportWindow
} from "../composables/useManagerReportView";
import { splitHighlight } from "../composables/useManagerReportHighlight";

/**
 * 对齐 IMA design.md 的页面交互与组件回归网（#4167）。
 *
 * 钉住三条纪律：
 * 1. hash 路由下页内深链走 `?section=`，绝不写 `location.hash`；
 * 2. 滚动/spy 复用站点唯一引擎 `usePageNav`，双模式不自造滚动机制；
 * 3. 只读高亮只高亮结论句，且只输出片段、不渲染 HTML 字符串。
 */
const read = (rel: string) =>
  readFileSync(new URL(rel, import.meta.url), "utf8");
const reportSource = read("../report.vue");
const viewSource = read("../composables/useManagerReportView.ts");
const navSource = read("../composables/useManagerReportNav.ts");
const chartSource = read("../components/ReportChart.vue");
const miniBoxSource = read("../components/ReportMiniBox.vue");
const scssSource = read("../report.scss");

describe("四段式 IA 与双模式导航", () => {
  it("页签按结论 → 分析 → 数据 → 附录排列，共七页", () => {
    expect(REPORT_TABS.map(t => t.part)).toEqual([
      "结论",
      "分析",
      "分析",
      "分析",
      "数据",
      "数据",
      "附录"
    ]);
    expect(REPORT_TABS.map(t => t.id)).toEqual([
      "nav-verdict",
      "nav-return",
      "nav-drawdown",
      "nav-timing",
      "nav-source",
      "nav-evidence",
      "nav-review"
    ]);
    expect(reportSource).toContain('id="nav-evidence"');
    expect(reportSource).toContain("<ReportEvidenceContent");
  });

  it("分页/连续滚动可切换，方向键翻页，打印强制展开", () => {
    expect(reportSource).toContain("<ReportNavBar");
    expect(reportSource).toContain("<ReportSectionFrame");
    expect(reportSource).toContain("<ReportSummaryContent");
    expect(reportSource).toContain("<ReportAnalysisContent");
    expect(viewSource).toContain('e.key === "ArrowRight"');
    expect(viewSource).toContain('e.key === "ArrowLeft"');
    expect(scssSource).toContain(".is-paged-off");
    expect(scssSource).toContain("@media print");
  });

  it("页头统一走 PageHeaderBar，正文宽度引站点令牌（不再写死窄列字面量）", () => {
    expect(reportSource).toContain("<PageHeaderBar");
    expect(reportSource).not.toContain('class="rpt__mast"');
    expect(scssSource).toContain("var(--layout-content-width)");
    expect(scssSource).not.toContain("1120px");
    expect(scssSource).not.toContain("1300px");
  });

  it("深链走 ?section=，不写 location.hash；滚动仍交 usePageNav", () => {
    expect(viewSource).toContain("route.query.section");
    expect(navSource).toContain('sectionQuery: "section"');
    const codeOnly = viewSource
      .split("\n")
      .filter(line => !line.trim().startsWith("//"))
      .join("\n");
    expect(codeOnly).not.toMatch(/location\.hash\s*=/);
    expect(reportSource).toContain("useManagerReportNav");
    expect(viewSource).not.toContain("scrollIntoView");
  });

  it("页内切页/翻页写地址栏只走 history.replaceState，不得用 router.replace 重建整页", () => {
    // 2026-12-29 用户实测：分页浏览点「下一页」整页刷新（模式被打回连续滚动、数据重拉）。
    // 根因是 lay-content 用 fullPath 作 key，router.replace({ query }) 改 fullPath 即重挂载；
    // 同 analysisScope / reconcile-workbench 的修法：只改地址栏，不触发路由。
    expect(viewSource).toContain("history.replaceState");
    const codeOnly = viewSource
      .split("\n")
      .filter(line => !line.trim().startsWith("//"))
      .join("\n");
    expect(codeOnly).not.toMatch(/router\.replace\(\s*\{\s*query/);
    expect(codeOnly).not.toMatch(/router\.push\(\s*\{\s*query/);
  });

  it("ReportMiniBox 的 windows 是可选 prop，模板与默认值都容忍缺省", () => {
    // #4167 引入时 windows?: 可选却在模板里裸 windows.length，
    // timing / source 段不传 windows 即抛 TypeError，连带整棵报告渲染树崩溃
    // （图表白屏、叙事块不渲染、按钮失效）。两道防线缺一不可：
    // 1. withDefaults 给空数组默认值；2. 模板用可选链。
    expect(miniBoxSource).toContain("windows?:");
    expect(miniBoxSource).toContain("windows: () => []");
    expect(miniBoxSource).toContain('v-if="windows?.length && activeWindow"');
    expect(miniBoxSource).not.toContain('v-if="windows.length"');
    // 时间窗口复用全站唯一 SegmentedControl，不再自绘第二套分段按钮
    expect(miniBoxSource).toContain(
      'import SegmentedControl from "@/components/SegmentedControl/index.vue"'
    );
    expect(miniBoxSource).not.toContain('class="rmb__seg"');
  });

  it("结论页去重：名词卡只留附录，关键数字/观点地图/分项判断副本不再渲染", () => {
    const summary = read("../components/ReportSummaryContent.vue");
    const tail = read("../components/ReportTail.vue");
    const narrative = read("../components/ManagerNarrativeBlock.vue");
    const analysis = read("../components/ReportAnalysisContent.vue");
    const judgement = read("../components/ReportJudgementCards.vue");
    expect(tail).toContain("<ReportGlossary");
    expect(summary).not.toContain("<ReportGlossary");
    expect(summary).not.toContain("<ReportKeyNumbers");
    expect(summary).not.toContain("<ReportOpinionMap");
    expect(summary).toContain("<ManagerVerdictFacts");
    expect(summary).toContain("<ReportJudgementCards");
    expect(narrative).toContain("核心判断");
    expect(narrative).not.toContain("我的思路");
    expect(narrative).not.toContain("关键数字");
    expect(narrative).not.toContain("分项判断");
    expect(analysis).toContain("<ReportOpinionMap");
    expect(judgement).not.toContain("为什么不多配");
    expect(judgement).not.toContain("跌破该判据的阈值即重新复核");
    expect(judgement).not.toContain("coverageNote ||");
    expect(tail).not.toContain('<footer class="rpt__foot">');
  });

  it("小结在正文之后收口，与页头/读图三层分工且同源 report_copy", () => {
    const frame = read("../components/ReportSectionFrame.vue");
    const analysis = read("../components/ReportAnalysisContent.vue");
    const tail = read("../components/ReportTail.vue");
    expect(frame.indexOf('class="rsf__body"')).toBeLessThan(
      frame.indexOf('class="rsf__mini"')
    );
    expect(frame.indexOf('class="rsf__mini"')).toBeLessThan(
      frame.indexOf('class="rsf__pager"')
    );
    expect(reportSource).toContain("reportCopy?.headings[");
    expect(reportSource).toContain("reportCopy?.summaries[");
    expect(analysis).toContain("reportCopy?.readers.");
    expect(tail).toContain('series.report_copy.summaries["nav-review"]');
    expect(tail).not.toContain("report.conclusion.summary");
    // 释义型导语与过期口径不得回潮
    for (const stale of [
      "六项证据",
      "统计显著性只说明过去",
      "共同决定持有体验",
      "面积越深、修复越久"
    ]) {
      expect(reportSource).not.toContain(stale);
      expect(analysis).not.toContain(stale);
      expect(tail).not.toContain(stale);
    }
  });

  it("时间窗口切片只裁剪可见点，不重算数值", () => {
    const pts: Array<[string, number]> = [
      ["2022-01-01", 1],
      ["2023-01-01", 2],
      ["2024-01-01", 3],
      ["2025-01-01", 4]
    ];
    expect(sliceReportWindow(pts, "all")).toHaveLength(4);
    expect(sliceReportWindow(pts, "3y").map(p => p[0])).toEqual([
      "2022-01-01",
      "2023-01-01",
      "2024-01-01",
      "2025-01-01"
    ]);
    expect(sliceReportWindow(pts, "1y").map(p => p[0])).toEqual([
      "2024-01-01",
      "2025-01-01"
    ]);
  });
});

describe("只读高亮与图表联动", () => {
  it("只高亮第一句承载结论的话，不高亮口径与样本说明", () => {
    const text =
      "数据来源：本地库日频净值。累计净值跑赢基准 3.2 个百分点，统计显著。样本 720 天。";
    const segs = splitHighlight(text);
    expect(segs.filter(s => s.highlight)).toHaveLength(1);
    expect(segs.find(s => s.highlight)?.text).toContain("跑赢基准");
    expect(segs.map(s => s.text).join("")).toBe(text);
    expect(splitHighlight("")).toEqual([]);
  });

  it("图表组共享十字准线，表格排序与行-图高亮已接线", () => {
    expect(chartSource).toContain("echarts.connect");
    expect(chartSource).toContain('type: "cross"');
    const analysisSource = read("../components/ReportAnalysisContent.vue");
    expect(analysisSource).toContain('group="manager-timeline"');
    expect(analysisSource).toContain("<ReportDataTable");
    expect(analysisSource).toContain("@hover=");
  });
});
