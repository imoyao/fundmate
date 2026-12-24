import { describe, expect, it } from "vitest";
import type { AgentCapability } from "@/api/agent";
import {
  canSend,
  connectLabel,
  connectPath,
  deriveAsk,
  groupCapabilities,
  iconOf,
  inputSpecOf,
  needsConnection,
  relevance,
  topMatches
} from "../capabilityModel";

function cap(
  key: string,
  extra: Partial<AgentCapability> = {}
): AgentCapability {
  return {
    key,
    label: key,
    hint: "",
    group: "account",
    arg_mode: "none",
    arg_schema: {},
    triggers: [],
    source: "tool",
    boundary: "",
    is_new: false,
    icon_key: "",
    requires_flag: null,
    requires_connection: null,
    connection_name: null,
    connected: true,
    ...extra
  };
}

describe("deriveAsk：参数在进入对话前补齐", () => {
  it("零参数能力派生「我的 X 怎么样」问句", () => {
    expect(deriveAsk(cap("get_assets_overview", { label: "资产总览" }))).toBe(
      "我的资产总览怎么样？"
    );
  });

  it("括号别名不混进问句", () => {
    expect(deriveAsk(cap("x", { label: "组合收益（XIRR）" }))).toBe(
      "我的组合收益怎么样？"
    );
  });

  it("Skill 派生「用 X 框架」问句，不编数字", () => {
    expect(
      deriveAsk(
        cap("good-business", {
          label: "好生意",
          group: "analysis",
          source: "skill"
        })
      )
    ).toBe("用「好生意」框架帮我分析一下我的持仓");
  });

  it("inline 无标的返回空串（不可发送，必须先填参）", () => {
    expect(
      deriveAsk(cap("get_fund_profile", { label: "档案", arg_mode: "inline" }))
    ).toBe("");
  });

  it("inline 有标的把代码编进问句", () => {
    expect(
      deriveAsk(
        cap("get_fund_profile", { label: "档案", arg_mode: "inline" }),
        "110011"
      )
    ).toBe("查 110011 的档案");
  });

  it("inline 接受名称（换码归后端解析层，前端不再拦）", () => {
    expect(
      deriveAsk(
        cap("get_fund_profile", { label: "档案", arg_mode: "inline" }),
        "易方达蓝筹精选"
      )
    ).toBe("查 易方达蓝筹精选 的档案");
  });

  it("text 模式把用户输入原文当问句，不套模板", () => {
    const macro = cap("query_macro_indicator", {
      label: "GDP/CPI",
      arg_mode: "text"
    });
    expect(deriveAsk(macro, "近一年 CPI 同比")).toBe("近一年 CPI 同比");
    expect(deriveAsk(macro)).toBe("");
  });
});

describe("canSend：非空即可发（不再用正则拦人）", () => {
  const fund = cap("get_fund_profile", {
    arg_mode: "inline",
    arg_schema: {
      symbol: "fund_code",
      params: [{ name: "fund_code", kind: "fund" }]
    }
  });
  const macro = cap("query_macro_indicator", {
    arg_mode: "text",
    arg_schema: { params: [{ name: "question", kind: "text" }] }
  });

  it("名称与代码都能发", () => {
    expect(canSend(fund, "110011")).toBe(true);
    expect(canSend(fund, "易方达蓝筹精选")).toBe(true);
    expect(canSend(macro, "近一年 CPI")).toBe(true);
  });

  it("空输入不可发", () => {
    expect(canSend(fund, "")).toBe(false);
    expect(canSend(fund, "   ")).toBe(false);
    expect(canSend(macro)).toBe(false);
  });

  it("零参数能力永远可发", () => {
    expect(canSend(cap("get_assets_overview"))).toBe(true);
  });
});

describe("inputSpecOf：控件随槽位变，不再一律「6 位基金代码」", () => {
  it("基金槽给「名称或代码」占位", () => {
    const spec = inputSpecOf(
      cap("get_fund_profile", {
        arg_mode: "inline",
        arg_schema: { params: [{ name: "fund_code", kind: "fund" }] }
      })
    );
    expect(spec.kind).toBe("fund");
    expect(spec.placeholder).toContain("名称或代码");
  });

  it("经理槽给经理占位，text 用后端参数说明", () => {
    expect(
      inputSpecOf(
        cap("htbr_manager_resolve", {
          arg_mode: "inline",
          arg_schema: { params: [{ name: "managerName", kind: "manager" }] }
        })
      ).placeholder
    ).toContain("基金经理");

    expect(
      inputSpecOf(
        cap("query_macro_indicator", {
          arg_mode: "text",
          arg_schema: {
            params: [
              { name: "question", kind: "text", description: "要查的宏观指标" }
            ]
          }
        })
      ).placeholder
    ).toBe("要查的宏观指标");
  });

  it("旧 DTO（只有 symbol）仍可用", () => {
    expect(
      inputSpecOf(
        cap("x", { arg_mode: "inline", arg_schema: { symbol: "mgr_code" } })
      ).kind
    ).toBe("manager");
    expect(
      inputSpecOf(cap("y", { arg_mode: "inline", arg_schema: {} })).kind
    ).toBe("fund");
  });
});

describe("relevance / topMatches：触发词匹配", () => {
  const catalog = [
    cap("good-business", {
      label: "好生意",
      triggers: ["好生意", "生意模式", "护城河"]
    }),
    cap("get_manager_tenure_returns", {
      label: "经理任期收益",
      triggers: ["任期", "历任经理"]
    }),
    cap("get_assets_overview", { label: "资产总览", triggers: ["资产"] })
  ];

  it("触发词命中优先于标签/说明命中", () => {
    expect(relevance(catalog[0], "好生意框架")).toBeGreaterThan(
      relevance(catalog[2], "好生意框架")
    );
  });

  it("无命中 score=0", () => {
    expect(relevance(catalog[0], "今天天气")).toBe(0);
  });

  it("topMatches 上限 3、空输入返回空、按相关度降序", () => {
    expect(topMatches(catalog, "")).toEqual([]);
    expect(topMatches(catalog, "任期")).toEqual([catalog[1]]);
    expect(topMatches(catalog, "资产", 1)).toEqual([catalog[2]]);
  });
});

describe("relevance：模糊搜索（能力名包含输入）", () => {
  // 真实清单里触发词是完整能力名（如「经理任期收益」），不是「任期」这种短词。
  // 夹具按真实形态构造，钉住「搜短词能命中长能力名」的用户预期。
  const catalog = [
    cap("ttfund_fund_detail", {
      label: "天天基金详情",
      triggers: ["天天基金详情", "ttfund_fund_detail"]
    }),
    cap("get_manager_tenure_returns", {
      label: "经理任期收益",
      triggers: ["经理任期收益", "get_manager_tenure_returns"]
    }),
    cap("ownership-mindset", {
      label: "所有者视角",
      triggers: ["所有者视角", "买股票就是买公司", "股东思维"]
    })
  ];

  it("搜「基金」命中名字里带基金的能力（不必输完整能力名）", () => {
    expect(topMatches(catalog, "基金")).toEqual([catalog[0]]);
  });

  it("搜「任期」命中「经理任期收益」（触发词是完整名也能命中）", () => {
    expect(topMatches(catalog, "任期")).toEqual([catalog[1]]);
  });

  it("搜「股票」命中「买股票就是买公司」这类触发词", () => {
    expect(topMatches(catalog, "股票")).toEqual([catalog[2]]);
  });

  it("输入完整能力名仍然命中（旧的正向匹配保留）", () => {
    expect(topMatches(catalog, "天天基金详情")[0]).toBe(catalog[0]);
  });

  it("无关词仍不命中", () => {
    expect(topMatches(catalog, "今天天气")).toEqual([]);
  });
});

describe("groupCapabilities / iconOf：展示派生", () => {
  it("按 group 归类，顺序 account→fund→analysis→external", () => {
    const groups = groupCapabilities([
      cap("ext", { group: "external" }),
      cap("analysis", { group: "analysis" }),
      cap("acc", { group: "account" }),
      cap("fund", { group: "fund" })
    ]);
    expect(groups.map(g => g.group)).toEqual([
      "account",
      "fund",
      "analysis",
      "external"
    ]);
  });

  it("icon 缺省按分组给，后端 icon_key 优先", () => {
    expect(iconOf(cap("x", { group: "fund" }))).toBe("Coin");
    expect(iconOf(cap("x", { icon_key: "Wallet" }))).toBe("Wallet");
  });
});

describe("需连接的能力（#1679）", () => {
  const tzzbCap = (extra: Partial<AgentCapability> = {}) =>
    cap("queryStockPosition", {
      label: "股票持仓",
      requires_connection: "tzzb",
      connection_name: "同花顺投资账本",
      connected: false,
      ...extra
    });

  it("未连接 ⇒ 需连接（点击该去连接，而不是发问句）", () => {
    expect(needsConnection(tzzbCap())).toBe(true);
  });

  it("已连接 ⇒ 照常点即问", () => {
    expect(needsConnection(tzzbCap({ connected: true }))).toBe(false);
  });

  it("平台凭据的能力（requires_connection=null）永远不需要连接", () => {
    expect(needsConnection(cap("get_assets_overview"))).toBe(false);
  });

  it("去连接地址带 provider，直达数据连接页那张卡", () => {
    expect(connectPath(tzzbCap())).toBe(
      "/settings/mcp-connections?provider=tzzb"
    );
  });

  it("入口文案用后端给的服务名，不硬编码", () => {
    expect(connectLabel(tzzbCap())).toBe("需连接 同花顺投资账本");
    expect(connectLabel(cap("x", { requires_connection: "wind" }))).toBe(
      "需连接 wind"
    );
  });
});
