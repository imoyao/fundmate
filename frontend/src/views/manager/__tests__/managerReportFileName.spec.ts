/**
 * 经理研究报告导出文件名（`managerReportFileName`）。
 *
 * 背景：导出文件名曾是 ``manager-report-${mgrCode}.html``，而路由上的 mgrCode
 * 可能是 `MGR_<hash>` 命名空间派生码 —— 内部编码落进下载中心 / 文件系统，
 * 对用户没有意义且泄漏内部标识。现口径：`<姓名>-基金经理研究报告-<YYYYMMDD>.html`，
 * 姓名缺失或清洗后为空则退化为 `基金经理研究报告-<YYYYMMDD>.html`。
 */
import { describe, expect, it } from "vitest";
import {
  managerReportFileName,
  sanitizeReportNamePart
} from "../composables/managerReportFileName";

const day = new Date(2027, 0, 1); // 本地时区 2027-01-01

describe("managerReportFileName", () => {
  it("姓名 + 日期派生：`<姓名>-基金经理研究报告-<YYYYMMDD>.html`", () => {
    expect(managerReportFileName("张坤", day)).toBe(
      "张坤-基金经理研究报告-20270101.html"
    );
  });

  it("姓名缺失时退化为 `基金经理研究报告-<YYYYMMDD>.html`", () => {
    for (const empty of [undefined, null, "", "   ", "...", "\\/:*?"]) {
      expect(managerReportFileName(empty, day)).toBe(
        "基金经理研究报告-20270101.html"
      );
    }
  });

  it("文件名不含内部编码（MGR_ 前缀与 12 位裸哈希都不出现）", () => {
    const name = managerReportFileName("张坤", day);
    expect(name).not.toContain("MGR_");
    expect(name).not.toMatch(/[0-9a-f]{12}/);
    expect(name).not.toContain("manager-report-");
  });

  it("日期用本地时区的 YYYYMMDD（月 / 日补零）", () => {
    expect(managerReportFileName("李睿", new Date(2027, 8, 5))).toBe(
      "李睿-基金经理研究报告-20270905.html"
    );
  });
});

describe("sanitizeReportNamePart", () => {
  it('清洗文件名非法字符：\\ / : * ? " < > |', () => {
    expect(sanitizeReportNamePart('张/坤\\李:睿*?"><>|')).toBe("张坤李睿");
  });

  it("折叠空白、去首尾空白与结尾的点（Windows 不接受以 . 结尾）", () => {
    expect(sanitizeReportNamePart("  张   坤 . . ")).toBe("张 坤");
  });
});
