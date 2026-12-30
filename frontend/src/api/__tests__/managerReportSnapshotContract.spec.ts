import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 报告快照回看 / 上期对比 / 多版本对照 / 按需归档 IMA 接线契约（#4168 / P3）。
 * 钉住「按需留档 + 纯 opt-in 归档」边界：后端不得自动推送 IMA，
 * 前端必须显式勾选才能调用归档端点。
 */
const read = (path: string) =>
  readFileSync(new URL(path, import.meta.url), "utf8");

describe("报告快照与按需归档接线", () => {
  it("报告页挂载历史面板，导出栏提供历史版本入口", () => {
    const report = read("../../views/manager/report.vue");
    const bar = read(
      "../../views/manager/components/ManagerReportExportBar.vue"
    );
    expect(report).toContain("ManagerReportArchivePanel");
    expect(report).toContain("toggle-archive");
    expect(bar).toContain("历史版本");
    expect(bar).not.toContain("历史版本 / 归档");
  });

  it("IMA 归档必须显式勾选，不随导出/打印自动触发", () => {
    const panel = read(
      "../../views/manager/components/ManagerReportArchivePanel.vue"
    );
    const exportComposable = read(
      "../../views/manager/composables/useManagerReportExport.ts"
    );
    expect(panel).toContain("syncOptIn");
    expect(panel).toContain('type="checkbox"');
    expect(panel).toContain("!syncOptIn || busy");
    expect(panel).toContain("同步到我的 IMA");
    expect(exportComposable).not.toContain("archiveManagerReportSnapshotToIma");
  });

  it("后端归档闸门坚持 opt-in、目标库白名单与官方域名", () => {
    const archive = read(
      "../../../../backend/app/services/manager/manager_report_archive.py"
    );
    const client = read(
      "../../../../backend/app/services/research/ima_client.py"
    );
    expect(archive).toContain("ImaSyncNotOptedIn");
    expect(archive).toContain("default_kb_id(user_id)");
    expect(archive).toContain("openapi/wiki/v1/create_media");
    expect(archive).toContain("openapi/wiki/v1/add_knowledge");
    expect(archive).toContain("MEDIA_TYPE_MARKDOWN");
    expect(client).toContain("def assert_upload_host");
    expect(client).toContain("myqcloud.com");
    expect(client).toContain("IMA_BASE_URL = 'https://ima.qq.com'");
  });

  it("快照以内容哈希与轻量载荷入库，不上 1.2MB HTML 全文", () => {
    const model = read(
      "../../../../backend/app/models/manager_report_snapshot.py"
    );
    const service = read(
      "../../../../backend/app/services/manager/manager_report_snapshot.py"
    );
    expect(model).toContain("content_hash");
    expect(model).toContain("payload_json");
    expect(model).toContain("user_id");
    expect(service).toContain("def render_snapshot_html");
    expect(service).toContain("def compare_with_previous");
    expect(service).toContain("def compare_snapshots");
  });
});
