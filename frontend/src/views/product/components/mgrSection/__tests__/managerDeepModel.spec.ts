import { describe, expect, it } from "vitest";
import type { ManagerDeepSection, ManagerOpinion } from "@/api/products";
import {
  isTabular,
  opinionMeta,
  platformEntries,
  profileFacts,
  sectionTable
} from "../managerDeepModel";

const opinion = (over: Partial<ManagerOpinion> = {}): ManagerOpinion => ({
  public: {
    opinion: "未来关注人工智能驱动的科技创新。",
    info_source: "定期报告:半年度报告",
    publish_date: "2026-06-30",
    end_date: "2026-06-30",
    symbol: "009342"
  },
  platform_view: {
    style_attitude: "真诚沟通型",
    buy_industry: "电子、通信",
    style_reason: "展现极强的专业性"
  },
  ...over
});

describe("profileFacts：画像 dict 只展示登记字段", () => {
  it("原始 key 不外露，中文标签 + 值；null 跳过", () => {
    const facts = profileFacts({
      psn_name: "张坤",
      education: "硕士",
      experience_time: 13.82,
      birthyear: null,
      back_ground: "一长段任职履历"
    });
    expect(facts.map(f => f.label)).toEqual(["姓名", "学历", "从业年限"]);
    expect(facts[2].value).toBe("13.82");
    expect(facts.some(f => f.label.includes("back_ground"))).toBe(false);
  });

  it("非 dict / 空返回空数组", () => {
    expect(profileFacts(null)).toEqual([]);
    expect(profileFacts([{ year: 2024 }])).toEqual([]);
  });
});

describe("sectionTable：表格型 section 核心列 + 百分比", () => {
  it("分年度业绩挑核心列，比率转百分比", () => {
    const sec: ManagerDeepSection = {
      label: "分年度业绩",
      data: [
        {
          year: 2017,
          return_rate: 0.275,
          max_drawdown: -0.0917,
          sharpe: 1.81,
          win_rate: 0.83
        }
      ]
    };
    expect(isTabular(sec)).toBe(true);
    const table = sectionTable(sec.data);
    expect(table?.columns).toEqual(["年度", "收益率", "最大回撤", "夏普"]);
    expect(table?.rows[0]).toEqual(["2017", "27.50%", "-9.17%", "1.81"]);
    expect(table?.columns).not.toContain("win_rate");
  });

  it("非表格数据返回 null", () => {
    expect(sectionTable({ psn_name: "张坤" })).toBe(null);
    expect(sectionTable([])).toBe(null);
  });
});

describe("合规边界：平台定性标签折叠，原话不混入", () => {
  it("平台标签映射成中文条目，空值跳过", () => {
    const entries = platformEntries(
      opinion({
        platform_view: { style_attitude: "真诚沟通型", buy_industry: null }
      })
    );
    expect(entries).toEqual([{ label: "沟通态度", value: "真诚沟通型" }]);
  });

  it("未登记 key 的平台字段不展示（防止原始 key 外露）", () => {
    const entries = platformEntries(
      opinion({
        platform_view: { unknown_field: "x" }
      })
    );
    expect(entries).toEqual([]);
  });

  it("观点元数据默认展示：报告期/来源/基金代码", () => {
    const meta = opinionMeta(opinion());
    expect(meta.map(m => m.label)).toEqual(["报告期", "来源", "基金代码"]);
    expect(meta[0].value).toBe("2026-06-30");
  });
});
