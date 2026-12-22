import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import {
  saveAlertDrafts,
  type AlertSaveTransport
} from "@/views/asset/alert-center/alertRuleSave";
import type { AlertRuleDraft } from "@/views/asset/alert-center/alertCenterModel";
import type { WatchlistAlertRule } from "@/api/watchlistAlerts";

/**
 * 产品详情页的提醒入口（#3934）。
 *
 * 分两段，各钉一件不同的事：
 *
 * ① **写入口径**（`saveAlertDrafts`）——详情页与提醒中心共用同一份实现。这里钉的是
 *    三个「抄漏了也不会变红」的口径：关掉已存在的规则必须走 PATCH（保住「已触发过」
 *    记录）、家庭默认开着时关掉必须落停用行（否则压不住默认）、没有默认可压时
 *    **不要**白写停用行（停用规则一样占配额）。形态错了在界面上完全看不出来，
 *    只在「用户关掉后又被提醒了一次」或「额度莫名其妙少了一半」时才暴露。
 * ② **入口源码**——按钮的显隐判据必须来自后端 `has_quote`，且**不写自选**。
 *    这两条都骗得过渲染断言（按钮照样能画出来），只能读源码字符串
 *    （先例：`src/api/__tests__/reconciliationApiPrefix.spec.ts`）。
 */

const ITEM = {
  symbol: "SH600519",
  market: "SH",
  venue: "EXCHANGE",
  asset_type: "stock"
};

function rule(alertType: WatchlistAlertRule["alert_type"], id = 7) {
  return {
    id,
    alert_type: alertType,
    threshold_value: 100,
    is_active: true,
    step_pct: null
  } as WatchlistAlertRule;
}

/** 记录每一次调用；`failOn` 让第 N 次调用失败（测「失败即停」） */
function makeTransport(failOn?: number) {
  const calls: Array<[string, ...unknown[]]> = [];
  let seq = 0;
  const track = async (name: string, args: unknown[]) => {
    seq += 1;
    calls.push([name, ...args]);
    return failOn === undefined || seq !== failOn;
  };
  const transport: AlertSaveTransport = {
    upsert: (item, alertType, threshold, isActive, stepPct) =>
      track("upsert", [item, alertType, threshold, isActive, stepPct]),
    setActive: (alertId, isActive) => track("setActive", [alertId, isActive])
  };
  return { transport, calls };
}

function draft(
  alertType: AlertRuleDraft["alertType"],
  threshold: number | null,
  isActive: boolean,
  stepPct?: number | null
): AlertRuleDraft {
  return { alertType, threshold, isActive, ...(stepPct ? { stepPct } : {}) };
}

describe("saveAlertDrafts：草稿到写入的分流", () => {
  it("关掉「已存在」的规则走 PATCH，不动阈值（保「已触发过」记录）", async () => {
    const { transport, calls } = makeTransport();
    const drafts = [draft("PRICE_UP", 1700, false)];

    const result = await saveAlertDrafts({
      item: ITEM,
      rules: [rule("PRICE_UP", 42)],
      drafts,
      transport
    });

    expect(drafts.length).toBeGreaterThan(0);
    expect(result).toEqual({ ok: true });
    expect(calls).toEqual([["setActive", 42, false]]);
  });

  it("幅度类「无既有规则、这次关掉」且家庭默认开着时落一行停用规则", async () => {
    const { transport, calls } = makeTransport();

    await saveAlertDrafts({
      item: ITEM,
      rules: [],
      drafts: [draft("CHANGE_PCT", 5, false)],
      effective: { CHANGE_PCT: { source: "family" } as never },
      transport
    });

    expect(calls.length).toBe(1);
    const [name, item, alertType, threshold, isActive] = calls[0];
    expect(name).toBe("upsert");
    expect(item).toEqual(ITEM);
    expect(alertType).toBe("CHANGE_PCT");
    expect(threshold).toBe(5);
    // 关键：is_active=false 也要真的写进去，否则家庭默认会把它重新点亮
    expect(isActive).toBe(false);
  });

  it("家庭默认本来就关着时，关掉的项一个请求都不发（停用行同样占配额）", async () => {
    const { transport, calls } = makeTransport();

    const result = await saveAlertDrafts({
      item: ITEM,
      rules: [],
      drafts: [
        draft("CHANGE_PCT", 5, false),
        draft("CHANGE_UP", 5, false),
        draft("DRAWDOWN", 10, false)
      ],
      effective: {
        CHANGE_PCT: { source: "off" } as never,
        CHANGE_UP: { source: "off" } as never,
        DRAWDOWN: { source: "off" } as never
      },
      transport
    });

    expect(result).toEqual({ ok: true });
    // 免费额度只有 10 条：编辑器一次交出 5~7 条草稿，白写停用行等于首次保存吃掉一半
    expect(calls).toEqual([]);
  });

  it("到价与持有收益率没有家庭默认，关掉时不写停用行", async () => {
    const { transport, calls } = makeTransport();

    await saveAlertDrafts({
      item: ITEM,
      rules: [],
      drafts: [
        draft("PRICE_UP", 1600, false),
        draft("PRICE_DOWN", 1600, false),
        draft("HOLDING_RETURN_UP", 20, false, 5)
      ],
      effective: {
        CHANGE_PCT: { source: "family" } as never,
        CHANGE_UP: { source: "off" } as never,
        DRAWDOWN: { source: "off" } as never
      },
      transport
    });

    expect(calls).toEqual([]);
  });

  it("不传 effective 时按「默认全关」处理：只写主动开启的规则", async () => {
    const { transport, calls } = makeTransport();

    await saveAlertDrafts({
      item: ITEM,
      rules: [],
      drafts: [draft("CHANGE_PCT", 5, false), draft("PRICE_UP", 1700, true)],
      transport
    });

    expect(calls.length).toBe(1);
    expect(calls[0][1]).toEqual(ITEM);
    expect(calls[0][2]).toBe("PRICE_UP");
  });

  it("启用但阈值为空时报 invalid-threshold，且一条请求都不发", async () => {
    const { transport, calls } = makeTransport();

    const result = await saveAlertDrafts({
      item: ITEM,
      rules: [],
      drafts: [draft("PRICE_UP", null, true), draft("CHANGE_PCT", 5, true)],
      transport
    });

    expect(result).toEqual({
      ok: false,
      failure: "invalid-threshold",
      alertType: "PRICE_UP"
    });
    // 先校验后写入：不能让第一条非法草稿把后面几条也带成部分写入
    expect(calls).toEqual([]);
  });

  it("写入失败立即停：后面的规则不再发请求", async () => {
    const { transport, calls } = makeTransport(2);

    const result = await saveAlertDrafts({
      item: ITEM,
      rules: [],
      drafts: [
        draft("PRICE_UP", 1700, true),
        draft("PRICE_DOWN", 1400, true),
        draft("DRAWDOWN", 10, true)
      ],
      transport
    });

    expect(result).toEqual({
      ok: false,
      failure: "request-failed",
      alertType: "PRICE_DOWN"
    });
    expect(calls.length).toBe(2);
    expect(calls.every(c => c[1] === ITEM)).toBe(true);
  });

  it("持有收益率的步进（stepPct）原样透传，价格类不带步进", async () => {
    const { transport, calls } = makeTransport();

    await saveAlertDrafts({
      item: ITEM,
      rules: [],
      drafts: [
        draft("HOLDING_RETURN_UP", 20, true, 5),
        draft("PRICE_UP", 1700, true)
      ],
      transport
    });

    expect(calls.length).toBe(2);
    // upsert 的第 5 个参数是 stepPct
    expect(calls[0][5]).toBe(5);
    expect(calls[1][5]).toBeNull();
  });
});

const SOURCE = readFileSync(
  new URL("../ProductAlertButton.vue", import.meta.url),
  "utf8"
);

describe("产品详情页提醒入口：显隐与不写自选（#3934）", () => {
  it("复用提醒中心的编辑器与保存口径，不重写第二套", () => {
    expect(SOURCE).toContain("AlertRuleEditor");
    expect(SOURCE).toContain("saveAlertDrafts");
  });

  it("读写全走业务键 API", () => {
    expect(SOURCE).toContain("getAlertTargetFor");
    expect(SOURCE).toContain("upsertAlert");
    expect(SOURCE).toContain("patchAlert");
    // #3854 之前的旧通道：按自选行 id 建规则，详情页不该再用
    expect(SOURCE).not.toContain("upsertItemAlert");
  });

  it("入口显隐由后端 has_quote 决定，前端不抄品类清单", () => {
    expect(SOURCE).toContain("row.has_quote");
    // 前端自抄一份「哪些品类没行情」的清单的话，后端改判据时这里必然漂，且不会变红
    expect(SOURCE).not.toMatch(/"manager"|"portfolio"|'manager'|'portfolio'/);
  });

  it("设提醒不写自选（不凭空多出一行自选记录）", () => {
    expect(SOURCE).not.toContain("createWatchlistItem");
    expect(SOURCE).not.toContain("AddToWatchlistModal");
  });

  it("弹窗挂到 body：页头容器有层叠上下文时不会被压暗或裁切", () => {
    expect(SOURCE).toContain("append-to-body");
  });
});
