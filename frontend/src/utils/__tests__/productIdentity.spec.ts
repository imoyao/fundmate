// frontend/src/utils/__tests__/productIdentity.spec.ts
//
// #2006 回归样本：详情页 URL 不承载 `market` / `venue` 消歧参数。
//
// 背景：这两个参数从前由 `productRoute` 拼进 query，而 `parseProductRef` 的
// 对象形式只读 `route.params`（路由 `/:assetType/:symbol` 没有对应参数位），
// 于是「写了没人读」。取证确认库内无同码多实体后按「URL 不承载消歧参数」收敛，
// 这组用例把这个结论钉住——将来谁想加回来，先看这里为什么要删。
import { describe, expect, it } from "vitest";
import {
  bareManagerCode,
  isManagerSymbol,
  managerSymbol,
  parseProductRef,
  productRoute
} from "../productIdentity";

describe("productRoute", () => {
  it("只产出品类段 + symbol", () => {
    expect(productRoute({ assetType: "stock", symbol: "SH601899" })).toBe(
      "/stock/SH601899"
    );
    expect(productRoute({ assetType: "fund", symbol: "004369" })).toBe(
      "/fund/004369"
    );
  });

  it("URL 里不出现 ? / market / venue（消歧参数不再经 URL 传递）", () => {
    const url = productRoute({ assetType: "stock", symbol: "SZ000001" });

    expect(url).not.toContain("?");
    expect(url).not.toContain("market");
    expect(url).not.toContain("venue");
  });

  it("品类段不在白名单、或 symbol 为空 → 空串（调用方据此回退）", () => {
    // 「不在白名单」的样本改用 `crypto`（index #2028、bond #1864 起都已开放，不能再用它们）；
    // crypto 不在详情页白名单内，且它不是「还没做」而是「不做」。
    expect(productRoute({ assetType: "crypto", symbol: "BTC" })).toBe("");
    expect(productRoute({ assetType: "stock", symbol: "  " })).toBe("");
  });

  it("bond 自 #1864 起产出 /bond/ 路径段（骨架早已就绪，仅白名单放行）", () => {
    expect(productRoute({ assetType: "bond", symbol: "113050" })).toBe(
      "/bond/113050"
    );
  });

  it("index 自 #2028 起产出 /index/ 路径段（#1407 拍板后开放）", () => {
    // 分位口径拍板（乐咕近 5 年月频基线）后，指数详情区块落地
    expect(productRoute({ assetType: "index", symbol: "000300" })).toBe(
      "/index/000300"
    );
  });

  it("etf 自 #1974 起产出 /etf/ 路径段，不套 /fund/", () => {
    // ETF 是场内证券、落 securities 表，与场外基金不同口径——URL 必须能区分二者
    expect(productRoute({ assetType: "etf", symbol: "SZ159915" })).toBe(
      "/etf/SZ159915"
    );
  });

  it("symbol 只编码一次（含特殊字符的代码不被中途改写）", () => {
    expect(productRoute({ assetType: "stock", symbol: "A B" })).toBe(
      "/stock/A%20B"
    );
  });

  it("#4060 经理 URL 统一 MGR_<小写哈希>，保留 MGR_ 命名空间", () => {
    expect(managerSymbol("MGR_98CE0328FFF1")).toBe("MGR_98ce0328fff1");
    expect(managerSymbol("98CE0328FFF1")).toBe("MGR_98ce0328fff1");
    expect(managerSymbol("mgr_98ce0328fff1")).toBe("MGR_98ce0328fff1");
    expect(
      productRoute({ assetType: "manager", symbol: "MGR_98CE0328FFF1" })
    ).toBe("/manager/MGR_98ce0328fff1");
    expect(productRoute({ assetType: "manager", symbol: "98ce0328fff1" })).toBe(
      "/manager/MGR_98ce0328fff1"
    );
    // 其他品类大小写不变（不误伤 SH/SZ 市场前缀）
    expect(productRoute({ assetType: "stock", symbol: "SH601899" })).toBe(
      "/stock/SH601899"
    );
  });
});

describe("isManagerSymbol / bareManagerCode（经理码判据与剥前缀的唯一实现）", () => {
  it("isManagerSymbol：大小写不敏感的 MGR_ 前缀且后有内容", () => {
    expect(isManagerSymbol("MGR_98ce0328fff1")).toBe(true);
    expect(isManagerSymbol("mgr_98CE0328FFF1")).toBe(true);
    expect(isManagerSymbol("  MGR_abc  ")).toBe(true);
    // 前缀后没有内容不算经理码（空哈希没有意义）
    expect(isManagerSymbol("MGR_")).toBe(false);
    expect(isManagerSymbol("MGR_   ")).toBe(false);
    // 普通代码不误判
    expect(isManagerSymbol("SH600519")).toBe(false);
    expect(isManagerSymbol("004369")).toBe(false);
    expect(isManagerSymbol("ZH123456")).toBe(false);
    expect(isManagerSymbol("")).toBe(false);
    expect(isManagerSymbol(null)).toBe(false);
    expect(isManagerSymbol(undefined)).toBe(false);
  });

  it("bareManagerCode：MGR_xxx / 裸大写 / 裸小写都归一到裸小写码", () => {
    expect(bareManagerCode("MGR_98CE0328FFF1")).toBe("98ce0328fff1");
    expect(bareManagerCode("mgr_98ce0328fff1")).toBe("98ce0328fff1");
    expect(bareManagerCode("98CE0328FFF1")).toBe("98ce0328fff1");
    expect(bareManagerCode("  98ce0328fff1  ")).toBe("98ce0328fff1");
    expect(bareManagerCode("")).toBe("");
    expect(bareManagerCode("   ")).toBe("");
    expect(bareManagerCode(null)).toBe("");
    expect(bareManagerCode(undefined)).toBe("");
  });

  it("managerSymbol 与 bareManagerCode 互逆（同一口径的不同方向）", () => {
    expect(managerSymbol(bareManagerCode("MGR_98CE0328FFF1"))).toBe(
      "MGR_98ce0328fff1"
    );
  });
});

describe("parseProductRef", () => {
  it("对象形式（vue-router route）只读 params", () => {
    expect(
      parseProductRef({ params: { assetType: "fund", symbol: "004369" } })
    ).toEqual({ assetType: "fund", symbol: "004369" });
  });

  it("字符串形式解析裸 path", () => {
    expect(parseProductRef("/stock/SH601899")).toEqual({
      assetType: "stock",
      symbol: "SH601899"
    });
  });

  it("忽略 query：带 ?market=&venue= 也不再解析出来（死链清理）", () => {
    const ref = parseProductRef("/stock/SH601899?market=CN_A&venue=EXCHANGE");

    expect(ref).toEqual({ assetType: "stock", symbol: "SH601899" });
    expect(ref).not.toHaveProperty("market");
    expect(ref).not.toHaveProperty("venue");
  });

  it("返回值里没有 market / venue 字段（本卡行为锁）", () => {
    const ref = parseProductRef("/fund/004369");

    expect(ref).not.toBeNull();
    expect(Object.keys(ref ?? {}).sort()).toEqual(["assetType", "symbol"]);
  });

  it("品类段非白名单 / 缺 symbol / 输入为空 → null", () => {
    expect(parseProductRef("/crypto/BTC")).toBeNull();
    expect(parseProductRef("/stock/")).toBeNull();
    expect(parseProductRef("")).toBeNull();
    expect(parseProductRef(undefined)).toBeNull();
  });

  it("index 路径段可解析（#2028 开放，与 productRoute 往返一致）", () => {
    expect(parseProductRef("/index/000300")).toEqual({
      assetType: "index",
      symbol: "000300"
    });
  });

  it("etf 路径段可解析（#1974 开放，与 productRoute 往返一致）", () => {
    expect(parseProductRef("/etf/SZ159915")).toEqual({
      assetType: "etf",
      symbol: "SZ159915"
    });
  });

  it("symbol 只解码一次", () => {
    expect(parseProductRef("/stock/A%20B")).toEqual({
      assetType: "stock",
      symbol: "A B"
    });
  });

  it("与 productRoute 互为逆运算（往返一致）", () => {
    const ref = { assetType: "stock", symbol: "SH601899" };

    expect(parseProductRef(productRoute(ref))).toEqual(ref);
  });
});
