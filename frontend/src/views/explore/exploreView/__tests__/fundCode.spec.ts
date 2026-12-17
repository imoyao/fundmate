/**
 * 基金池榜单的字段归一回归网。
 *
 * 上游见基行事给场外基金码带 `.OF` 后缀，而本仓 funds 表按裸 6 位码存
 * （core/venues.py：OTC = 裸码）。若不剥后缀，`/fund/021179.OF` 会被详情页
 * resolver 按裸码查不到，用户点进去只看到「未找到该产品」。这里钉住归一判据。
 */
import { describe, expect, it } from "vitest";

import { bareFundCode } from "../fundCode";

describe("bareFundCode：上游基金码 → 本仓裸码", () => {
  it("剥掉场外后缀 .OF，展示与跳转统一用裸码", () => {
    expect(bareFundCode("021179.OF")).toBe("021179");
  });

  it("大小写后缀同样剥掉", () => {
    expect(bareFundCode("021179.of")).toBe("021179");
  });

  it("已是裸码的原样透传，不去数字、不改形态", () => {
    expect(bareFundCode("021179")).toBe("021179");
  });

  it("空值无副作用，配合 openFund 的短路守卫", () => {
    expect(bareFundCode()).toBe("");
    expect(bareFundCode("  ")).toBe("");
  });

  it("只剥末尾已知后缀，不误伤中间的符号", () => {
    expect(bareFundCode("SH600519")).toBe("SH600519");
  });
});
