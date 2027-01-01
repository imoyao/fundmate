import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 单文件 HTML 交付与 PDF 派生接线契约（#4154，源码断言）。
 *
 * 钉住「一次设计、三处消费」的边界：导出走带鉴权头的 Blob，
 * 打印由同一 HTML 的 `@media print` 与 `#autoprint` 派生，不引入位图截图库。
 */
const read = (path: string) =>
  readFileSync(new URL(path, import.meta.url), "utf8");

describe("单文件 HTML 导出接线", () => {
  it("报告页挂导出栏，导出栏收为「导出 ▾」下拉（HTML 单文件 / 保存为 PDF）", () => {
    const report = read("../../views/manager/report.vue");
    const bar = read(
      "../../views/manager/components/ManagerReportExportBar.vue"
    );
    expect(report).toContain("ManagerReportExportBar");
    expect(report).toContain('v-if="report"');
    // 报告页把经理姓名传给导出栏（下载文件名靠姓名 + 日期派生，不用内部编码）
    expect(report).toContain(':mgr-name="report.name"');
    expect(bar).toContain('trigger="click"');
    expect(bar).toContain("el-dropdown-menu");
    expect(bar).toContain("HTML 单文件");
    expect(bar).toContain("保存为 PDF");
    expect(bar).not.toContain("导出单文件 HTML");
    expect(bar).not.toContain("打印 / 存 PDF");
    expect(bar).toMatch(/@media print[\s\S]*?display:\s*none/);
  });

  it("导出经 blob 取回并交给浏览器下载 / 打印；文件名不含内部编码", () => {
    const composable = read(
      "../../views/manager/composables/useManagerReportExport.ts"
    );
    expect(composable).toContain("fetchManagerReportHtml({");
    // 下载名由纯函数 managerReportFileName（姓名 + 日期）派生，
    // 不再把 mgrCode（可能是 MGR_<hash> 派生码）写进文件名。
    expect(composable).toContain("a.download = managerReportFileName(");
    expect(composable).not.toContain("manager-report-${mgrCode}");
    expect(composable).not.toContain("`manager-report-");
    expect(composable).toContain('window.open(`${url}#autoprint`, "_blank")');
  });

  it("后端同一 HTML 同时具备内联 ECharts、打印样式与自动打印钩子", () => {
    const assets = read(
      "../../../../backend/app/services/manager/manager_report_html_assets.py"
    );
    expect(assets).toContain("renderer: 'svg'");
    expect(assets).toContain("print-color-adjust:exact");
    expect(assets).toContain("break-inside:avoid");
    expect(assets).toContain("location.hash === '#autoprint'");
    expect(assets).toContain("window.__preparePrint = preparePrint");
  });
});
