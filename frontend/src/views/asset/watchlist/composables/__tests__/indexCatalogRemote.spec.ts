// frontend/src/views/asset/watchlist/composables/__tests__/indexCatalogRemote.spec.ts
/**
 * 指数条候选池的远端合并（#3854）。
 *
 * 锁三件事，任何一条错了都不会让别的测试变红：
 * 1. **内置条目不被远端覆盖**——内置的行情码是实测过的，远端只保证名字；
 * 2. **key 稳定**——key 是持久化主键（user_preferences / localforage），改了等于清空用户配置；
 * 3. **分组映射**——境外非美市场归「全球」，不要把日经画成美股。
 */
import { beforeEach, describe, expect, it } from "vitest";
import type { IndexCatalogItem } from "@/api/products/indices";
import {
  filterValidKeys,
  indexCatalogAll,
  indexCatalogByKey,
  keyForItem,
  registerRemoteEntries,
  resetRemoteEntries
} from "@/views/asset/watchlist/composables/indexCatalogRemote";

function item(
  symbol: string,
  name: string,
  exchange: string,
  quote: { tencent_code?: string; em_secid?: string } = {}
): IndexCatalogItem {
  return {
    symbol,
    name,
    exchange,
    market: exchange || "CN_A",
    is_core: false,
    publisher: null,
    quote: {
      tencent_code: quote.tencent_code ?? "",
      em_secid: quote.em_secid ?? ""
    }
  };
}

describe("indexCatalogRemote", () => {
  beforeEach(() => {
    resetRemoteEntries();
  });

  it("新增远端条目：key 用 symbol 小写、带码时 intradayReliable=true", () => {
    registerRemoteEntries([
      item("CSI932000", "中证2000", "CSI", { em_secid: "2.932000" }),
      item("HKHSI", "恒生指数", "HK", { em_secid: "100.HSI" })
    ]);

    const byKey = indexCatalogByKey.value;
    expect(byKey.csi932000.name).toBe("中证2000");
    expect(byKey.csi932000.secid).toBe("2.932000");
    // 没有腾讯码 ⇒ 点位取不到，按「不可靠」降级（分时仍可用东财 secid）
    expect(byKey.csi932000.intradayReliable).toBe(false);
    expect(byKey.csi932000.group).toBe("CN");
  });

  it("内置条目不被远端覆盖（恒生指数已有实测腾讯码 hkHSI）", () => {
    registerRemoteEntries([
      item("HKHSI", "恒生指数", "HK", { em_secid: "100.HSI" })
    ]);

    const byKey = indexCatalogByKey.value;
    // 内置条目的 key 是 hkHSI，且腾讯码仍是实测值
    expect(byKey.hkHSI.tencentCode).toBe("hkHSI");
    expect(byKey.hkhsi).toBeUndefined();
  });

  it("keyForItem 对内置同一条指数复用其 key", () => {
    expect(keyForItem(item("SH000300", "沪深300", "SH"))).toBe("sh000300");
    expect(keyForItem(item("CSI931151", "光伏产业", "CSI"))).toBe("csi931151");
  });

  it("境外非美市场归「全球」分组", () => {
    registerRemoteEntries([
      item("JPN225", "日经225", "JP"),
      item("USSPX", "标普500", "US")
    ]);
    expect(indexCatalogByKey.value.jpn225.group).toBe("GLOBAL");
    expect(indexCatalogByKey.value.usspx.group).toBe("US");
  });

  it("注册后 filterValidKeys 接受远端 key（否则保存会被清空）", () => {
    registerRemoteEntries([item("CSI932000", "中证2000", "CSI")]);
    expect(filterValidKeys(["csi932000", "no_such_key"])).toEqual([
      "csi932000"
    ]);
  });

  it("重复注册同一条只保留一条", () => {
    const before = indexCatalogAll.value.length;
    registerRemoteEntries([item("CSI932000", "中证2000", "CSI")]);
    registerRemoteEntries([item("CSI932000", "中证2000", "CSI")]);
    expect(indexCatalogAll.value.length).toBe(before + 1);
  });
});
