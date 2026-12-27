/**
 * 「问这个」上下文（#1764）：纯函数 + 三处接线守卫。
 *
 * 纯函数部分钉住 query 键名 / 预填模板 / 轻提示的单一真相源；
 * 接线部分是源码守卫——vitest 不挂载组件，E2E（e2e/agent-ask-entry.spec.ts）
 * 才验证真实点击行为；这里拦「入口/接收端被摘掉」这类结构性回退。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import {
  agentAskHint,
  agentAskPrefill,
  agentAskQuery,
  parseAgentAskQuery
} from "../agentAsk";

describe("agentAsk 纯函数（#1764 单一真相源）", () => {
  it("agentAskQuery 产出三键 query（键名与接收端同一份常量逻辑）", () => {
    expect(
      agentAskQuery({ symbol: "023887", name: "某某混合A", from: "watchlist" })
    ).toEqual({ symbol: "023887", name: "某某混合A", from: "watchlist" });
  });

  it("parse：完整 query 往返还原", () => {
    expect(
      parseAgentAskQuery({
        symbol: "023887",
        name: "某某混合A",
        from: "inventory"
      })
    ).toEqual({
      symbol: "023887",
      name: "某某混合A",
      from: "inventory"
    });
  });

  it("parse：缺 symbol 返回 null（不是「问这个」入口来的）", () => {
    expect(parseAgentAskQuery({ name: "x", from: "watchlist" })).toBeNull();
    expect(parseAgentAskQuery({})).toBeNull();
    expect(parseAgentAskQuery({ symbol: "  ", name: "x" })).toBeNull();
  });

  it("parse：缺 name 回退为 symbol；数组值取首个；未知 from 归一 watchlist", () => {
    expect(parseAgentAskQuery({ symbol: "110007" })).toEqual({
      symbol: "110007",
      name: "110007",
      from: "watchlist"
    });
    expect(
      parseAgentAskQuery({ symbol: ["023887"], name: ["某某混合A"], from: [] })
    ).toEqual({ symbol: "023887", name: "某某混合A", from: "watchlist" });
    expect(parseAgentAskQuery({ symbol: "x", from: "hacker" })?.from).toBe(
      "watchlist"
    );
  });

  it("预填模板与卡面示例逐字一致（只预填、不自动发送由 E2E 断言零请求）", () => {
    expect(
      agentAskPrefill({
        symbol: "023887",
        name: "某某混合A",
        from: "watchlist"
      })
    ).toBe("某某混合A（023887）最近的收益情况怎么样？");
  });

  it("轻提示带标的名与代码（卡面「已带上 {标的} 上下文」）", () => {
    expect(
      agentAskHint({ symbol: "023887", name: "某某混合A", from: "watchlist" })
    ).toBe("已带上 某某混合A（023887）上下文");
  });

  it("manager 分支往返还原（经理上下文不被归一成 watchlist）", () => {
    expect(
      parseAgentAskQuery({
        symbol: "MGR_717C44D674BF",
        name: "董辰",
        from: "manager"
      })
    ).toEqual({
      symbol: "MGR_717C44D674BF",
      name: "董辰",
      from: "manager"
    });
  });

  it("manager 预填问「任职回报/回撤」，不带 MGR_ 哈希（对用户无意义）", () => {
    const prefill = agentAskPrefill({
      symbol: "MGR_717C44D674BF",
      name: "董辰",
      from: "manager"
    });
    expect(prefill).toContain("董辰");
    expect(prefill).toContain("任职回报");
    expect(prefill).not.toContain("MGR_");
  });

  it("manager 轻提示是「基金经理 {名}」而非代码", () => {
    expect(
      agentAskHint({
        symbol: "MGR_717C44D674BF",
        name: "董辰",
        from: "manager"
      })
    ).toBe("已带上基金经理 董辰 上下文");
  });

  it("detail 入口 query 带 asset_type + auto=1（直接作答标记）", () => {
    const query = agentAskQuery({
      symbol: "005827",
      name: "易方达蓝筹",
      from: "detail",
      assetType: "fund",
      autoSend: true
    });
    expect(query).toEqual({
      symbol: "005827",
      name: "易方达蓝筹",
      from: "detail",
      asset_type: "fund",
      auto: "1"
    });
    expect(
      parseAgentAskQuery({ ...query, asset_type: ["fund"], auto: ["1"] })
    ).toEqual({
      symbol: "005827",
      name: "易方达蓝筹",
      from: "detail",
      assetType: "fund",
      autoSend: true
    });
  });

  it("detail 预填问句按品类命中对应工具语义，经理分支不带 MGR_ 哈希", () => {
    const base = {
      symbol: "717c44d674bf",
      name: "董辰",
      from: "detail" as const
    };
    const cases: Array<[string, string[]]> = [
      ["fund", ["收益", "回撤", "费率"]],
      ["portfolio", ["表现", "调仓"]],
      ["stock", ["股价", "财务"]],
      ["etf", ["跟踪误差", "折溢价"]],
      ["index", ["估值分位", "走势"]],
      ["bond", ["条款", "转股溢价率"]]
    ];
    for (const [assetType, cues] of cases) {
      const text = agentAskPrefill({ ...base, assetType });
      expect(text).toContain("董辰");
      for (const cue of cues) expect(text).toContain(cue);
    }
    const mgr = agentAskPrefill({ ...base, assetType: "manager" });
    expect(mgr).toContain("任职回报");
    expect(mgr).not.toContain("MGR_");
    // 未知品类回退通用句，不给出空问句
    expect(agentAskPrefill({ ...base, assetType: "unknown" })).toContain(
      "最近的收益情况怎么样"
    );
  });

  it("detail autoSend 轻提示带「正在直接作答」", () => {
    expect(
      agentAskHint({
        symbol: "005827",
        name: "易方达蓝筹",
        from: "detail",
        autoSend: true
      })
    ).toBe("已带上 易方达蓝筹 上下文，正在直接作答");
  });
});

function src(relFromSrc: string): string {
  return readFileSync(
    fileURLToPath(new URL(`../../${relFromSrc}`, import.meta.url)),
    "utf-8"
  );
}

describe("「问这个」三处接线守卫（#1764 结构回退拦截）", () => {
  const watchlistRenderer = src("views/asset/watchlist/columnRenderers.tsx");
  const watchlistTable = src(
    "views/asset/watchlist/composables/useWatchlistTable.ts"
  );
  const holdingsTable = src(
    "views/asset/inventory/components/InvestmentPositionTable.vue"
  );
  const inventoryPage = src("views/asset/inventory/index.vue");
  const agentPage = src("views/agent/index.vue");
  const productDetail = src("views/product/detail.vue");
  const productAskButton = src("views/product/components/ProductAskButton.vue");
  const managerIdentity = src(
    "views/product/components/mgrSection/ManagerIdentity.vue"
  );

  it("自选表操作列有「问这个」按钮且回调到 actions.askAbout", () => {
    expect(watchlistRenderer).toContain('"问这个"');
    expect(watchlistRenderer).toContain("a.askAbout(row)");
    expect(watchlistRenderer).toContain(
      "askAbout: (row: WatchlistRow) => void"
    );
  });

  it("useWatchlistTable 把 askAbout 接到 AgentChat 路由（带 query）", () => {
    expect(watchlistTable).toContain("askAbout:");
    expect(watchlistTable).toContain('name: "AgentChat"');
    expect(watchlistTable).toContain("agentAskQuery({");
    expect(watchlistTable).toContain('from: "watchlist"');
  });

  it("持仓表有行内 ask 出口（aria-label + emit），盘点页接到 AgentChat", () => {
    expect(holdingsTable).toContain("问这个："); // aria-label=`问这个：${row.name}`
    expect(holdingsTable).toContain("emit('ask'");
    expect(holdingsTable).toContain("ask: [row: Position]");
    expect(inventoryPage).toContain('@ask="askAbout"');
    expect(inventoryPage).toContain('from: "inventory"');
    expect(inventoryPage).toContain('name: "AgentChat"');
  });

  it("精灵页消费 query：预填 + 轻提示；auto=1 时直接作答并强制 fast；刻意不摘 query", () => {
    expect(agentPage).toContain("parseAgentAskQuery(");
    expect(agentPage).toContain("input.value = agentAskPrefill(ctx)");
    expect(agentPage).toContain("ElMessage.info(agentAskHint(ctx))");
    expect(agentPage).toContain(
      'if (ctx.autoSend) void send(undefined, "fast")'
    );
    // lay-content 以 fullPath 为 router-view key：摘 query 会重挂载清空会话（#1764 踩过）
    expect(agentPage).not.toMatch(/route[Rr]outer\.replace/);
  });

  it("详情页页头右上角「问这个」出口：from=detail + autoSend（接线防回退）", () => {
    expect(productDetail).toContain('<ProductAskButton v-if="product"');
    expect(productAskButton).toContain("agentAskQuery({");
    expect(productAskButton).toContain('from: "detail"');
    expect(productAskButton).toContain("autoSend: true");
    expect(productAskButton).toContain("assetType: props.product.asset_type");
    expect(productAskButton).toContain('name: "AgentChat"');
    // 经理卡身份行不再放按钮（避免与「基金公司」并排被误读）
    expect(managerIdentity).not.toContain("mgr-section__ask");
    expect(managerIdentity).not.toContain("agentAskQuery");
  });
});
