/**
 * 风险偏好（#1943 / D202）的**接线判据**——改回去也不会红，只能靠守卫钉住：
 * 1. 三个中文档位与后端 Literal 三档逐字一致（保守 / 平衡 / 进取）；
 * 2. 新建与编辑两个表单都有这个字段（只加一处会出现「建得出来改不掉」）；
 * 3. 清空下拉 = 传 null（不传 undefined，否则后端按「没传」处理、清不掉）；
 * 4. 同源集中的「穿透股票仓位」把档位文案渲染出来（阈值与档位由后端下发，前端不算）。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const api = read("../../../../api/portfolio.ts");

const createPage = read("../../portfolio/index.vue");
const editDialog = read("../../../../components/PortfolioEditDialog/index.vue");
const metrics = read("../SourceConcentrationMetrics.vue");

describe("风险偏好（D202）接线", () => {
  it("三档枚举与中文标签固定（与后端 Literal 逐字一致）", () => {
    expect(api).toContain(
      'export type RiskProfile = "conservative" | "balanced" | "aggressive";'
    );
    for (const label of ["保守", "平衡", "进取"]) {
      expect(api).toContain(`label: "${label}"`);
    }
  });

  it("新建与编辑两个表单都有风险偏好字段", () => {
    expect(createPage).toContain('label="风险偏好"');
    expect(createPage).toContain("RISK_PROFILE_OPTIONS");
    expect(editDialog).toContain('label="风险偏好"');
    expect(editDialog).toContain("RISK_PROFILE_OPTIONS");
  });

  it("清空下拉 = 传 null（不是 undefined，否则后端按「没传」忽略）", () => {
    expect(editDialog).toContain(
      "risk_profile: editForm.value.risk_profile ?? null"
    );
    expect(createPage).toContain(
      "risk_profile: form.value.risk_profile ?? null"
    );
  });

  it("穿透股仓渲染后端下发的档位文案（前端不重算阈值）", () => {
    expect(metrics).toContain("equity.risk_band");
    expect(metrics).toContain("equity.risk_band.level_label");
    expect(metrics).toContain("equity.risk_band.band_text");
    expect(metrics).toContain("equity.risk_band.deviation_pp");
    // 阈值区间文案由后端 band_text 下发，前端不写死 40%~65%
    expect(metrics).not.toContain("40%~65%");
  });

  it("档位同时给文字与颜色（不靠颜色单独编码）", () => {
    expect(metrics).toContain(':class="`is-${equity.risk_band.level}`"');
    expect(metrics).toContain("metrics-block__band-tag");
  });
});
