/**
 * 行业 PB-ROE 散点 option 数据形状测试（#3569）。
 *
 * 钉的病：series.data 曾直接喂 `{ industry, roe, pb }`，ECharts 只认 `[x,y]` 或
 * `{ value:[x,y] }`，于是每个点坐标 undefined、静默不画、也不走空态——从 #2481
 * 首版起一直是空图但没有任何测试报警。这里断言 value 形状 + 扁平字段保留
 * （tooltip/label formatter 依赖后者）。
 */
import { describe, it, expect } from "vitest";
import { toScatterSeriesData } from "../pbroeChartMetrics";
import type { IndustryPbroePoint } from "@/api/market";

const point = (over: Partial<IndustryPbroePoint>): IndustryPbroePoint => ({
  industry: "某行业",
  roe: 1,
  pb: 1,
  ...over
});

describe("toScatterSeriesData", () => {
  it("每点带 value:[roe,pb] 二元数组（ECharts 唯一定坐标字段）", () => {
    const data = toScatterSeriesData([
      point({ industry: "农林牧渔", roe: 2.71, pb: 2.46 }),
      point({ industry: "房地产", roe: -16.78, pb: 0.78 })
    ]);
    expect(data).toHaveLength(2);
    expect(data[0].value).toEqual([2.71, 2.46]);
    expect(data[1].value).toEqual([-16.78, 0.78]); // 负 ROE 保留在 x 轴左侧
  });

  it("保留 industry/roe/pb 扁平字段（tooltip 与 label formatter 依赖）", () => {
    const [d] = toScatterSeriesData([
      point({ industry: "芯片", roe: 8.5, pb: 3.2 })
    ]);
    expect(d.industry).toBe("芯片");
    expect(d.roe).toBe(8.5);
    expect(d.pb).toBe(3.2);
  });

  it("null 点不产出（与 hasScatterPoints 空态口径一致）", () => {
    expect(
      toScatterSeriesData([point({ roe: null, pb: 1 }), point({ pb: null })])
    ).toEqual([]);
  });
});
