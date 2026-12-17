import { describe, expect, it } from "vitest";
import {
  bandKey,
  bandLabel,
  buildTenureMarkArea,
  isTenureTarget,
  mapBandToAxis,
  type TenureBand
} from "../tenureBandMetrics";

const DATES = [
  "2020-01-02",
  "2020-01-03",
  "2020-01-06",
  "2020-01-07",
  "2020-01-08"
];

const band = (
  start: string,
  end: string,
  names: string[],
  co = false
): TenureBand => ({
  start,
  end,
  managers: names.map(name => ({ name, code: null, is_current: false })),
  is_co_managed: co,
  is_current: false
});

describe("isTenureTarget：只对基金发请求", () => {
  it("基金与空品类允许，其他品类拒绝", () => {
    expect(isTenureTarget("fund")).toBe(true);
    expect(isTenureTarget(undefined)).toBe(true);
    expect(isTenureTarget("stock")).toBe(false);
    expect(isTenureTarget("index")).toBe(false);
    expect(isTenureTarget("etf")).toBe(false);
  });
});

describe("mapBandToAxis：自然日区间夹到交易日轴", () => {
  it("夹到 >= start 的首个交易日 ~ <= end 的末个交易日", () => {
    // 01-01 休市 → 起点 01-02；01-05 周日 → 末个 01-03
    expect(
      mapBandToAxis(band("2020-01-01", "2020-01-05", ["甲"]), DATES)
    ).toEqual({
      startIdx: 0,
      endIdx: 1
    });
  });

  it("整个 band 在窗口左侧 → null（不叠加）", () => {
    expect(
      mapBandToAxis(band("2019-01-01", "2019-12-31", ["甲"]), DATES)
    ).toBeNull();
  });

  it("整个 band 在窗口右侧 → null", () => {
    expect(
      mapBandToAxis(band("2021-01-01", "2021-12-31", ["甲"]), DATES)
    ).toBeNull();
  });

  it("start 晚于轴末 → null", () => {
    expect(
      mapBandToAxis(band("2020-02-01", "2020-03-01", ["甲"]), DATES)
    ).toBeNull();
  });

  it("空轴 → null", () => {
    expect(
      mapBandToAxis(band("2020-01-01", "2020-01-08", ["甲"]), [])
    ).toBeNull();
  });
});

describe("bandKey / bandLabel：共管与独管在文字上区分", () => {
  it("组合 key 与顺序无关", () => {
    const ab = bandKey(band("2020-01-01", "2020-01-08", ["乙", "甲"]));
    const ba = bandKey(band("2020-01-01", "2020-01-08", ["甲", "乙"]));
    expect(ab).toBe(ba); // 只要求稳定一致，不假设汉字的排序结果
    expect(ab.split(" / ").sort()).toEqual(["甲", "乙"].sort());
  });

  it("共管标签带「共管」后缀，独管不带", () => {
    // 名字按 JS 默认码点序 join（只需稳定、与入参顺序无关；不假设拼音序）
    const label = bandLabel(
      band("2020-01-01", "2020-01-08", ["甲", "乙"], true)
    );
    expect(label).toContain("共管");
    expect(label.split(" · ")[0].split(" / ").sort()).toEqual(
      ["乙", "甲"].sort()
    );
    expect(bandLabel(band("2020-01-01", "2020-01-08", ["甲"]))).toBe("甲");
  });
});

describe("buildTenureMarkArea：markArea + 图例", () => {
  const palette = ["#111111", "#222222", "#333333"];

  it("产出 xAxis 锚点与图例，颜色在同一组合间稳定", () => {
    const bands = [
      band("2020-01-01", "2020-01-03", ["甲"]),
      band("2020-01-06", "2020-01-08", ["甲"]) // 同一经理两段 → 同 key 同色
    ];
    const result = buildTenureMarkArea(bands, DATES, palette);
    expect(result.data).toHaveLength(2);
    expect(result.data[0][0].xAxis).toBe("2020-01-02");
    expect(result.data[0][1].xAxis).toBe("2020-01-03");
    expect(result.legend).toHaveLength(1); // 同组合去重
    const firstColor = (result.data[0][0].itemStyle as { color: string }).color;
    const secondColor = (result.data[1][0].itemStyle as { color: string })
      .color;
    expect(secondColor).toBe(firstColor);
  });

  it("窗口外的 band 不产出 markArea、不进图例", () => {
    const result = buildTenureMarkArea(
      [band("2021-01-01", "2021-12-31", ["甲"])],
      DATES,
      palette
    );
    expect(result.data).toHaveLength(0);
    expect(result.legend).toHaveLength(0);
  });

  it("共管 band 图例标记 is_co_managed", () => {
    const result = buildTenureMarkArea(
      [band("2020-01-01", "2020-01-08", ["甲", "乙"], true)],
      DATES,
      palette
    );
    expect(result.legend[0].is_co_managed).toBe(true);
    expect(result.legend[0].label).toContain("共管");
  });

  it("空 bands → 空结果（诚实降级）", () => {
    const result = buildTenureMarkArea([], DATES, palette);
    expect(result.data).toEqual([]);
    expect(result.legend).toEqual([]);
  });
});
