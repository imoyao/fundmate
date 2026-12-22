import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import {
  saveAlertDrafts,
  type AlertSaveTransport
} from "@/views/asset/alert-center/alertRuleSave";
import type { AlertRuleDraft } from "@/views/asset/alert-center/alertCenterModel";
import type {
  AlertBatchOperation,
  WatchlistAlertRule
} from "@/api/watchlistAlerts";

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
 *    2026-12-22 起执行方式从「逐条回调」改成**一次批量提交**：上面的决策不变，
 *    变的是「一条也不发 / 只发一次」——批量是整批回滚，不再有半批写入。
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

/** 记录每一次批量提交；`fail` 让唯一那次提交失败（批量只有成 / 败两态） */
function makeTransport(fail = false) {
  const calls: AlertBatchOperation[][] = [];
  const transport: AlertSaveTransport = {
    batch: async operations => {
      calls.push(operations);
      return !fail;
    }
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

describe("saveAlertDrafts：草稿到写入的分流（一次批量提交）", () => {
  it("关掉「已存在」的规则走 PATCH，不动阈值（保「已触发过」记录）", async () => {
    const { transport, calls } = makeTransport();
    const drafts = [draft("PRICE_UP", 1700, false)];

    const result = await saveAlertDrafts({
      item: ITEM,
      rules: [rule("PRICE_UP", 42)],
      drafts,
      transport
    });

    expect(result).toEqual({ ok: true });
    expect(calls).toEqual([[{ op: "patch", id: 42, is_active: false }]]);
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
    expect(calls[0]).toEqual([
      {
        op: "upsert",
        symbol: "SH600519",
        market: "SH",
        venue: "EXCHANGE",
        asset_type: "stock",
        alert_type: "CHANGE_PCT",
        threshold_value: 5,
        // 关键：is_active=false 也要真的写进去，否则家庭默认会把它重新点亮
        is_active: false
      }
    ]);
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
    expect(calls[0]).toHaveLength(1);
    expect(calls[0][0]).toMatchObject({
      op: "upsert",
      alert_type: "PRICE_UP",
      is_active: true
    });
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

  it("一次保存只提交一批；失败是整批回滚，不再有「半成功」", async () => {
    const { transport, calls } = makeTransport(true);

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

    expect(result).toEqual({ ok: false, failure: "request-failed" });
    // 三条规则进同一次请求：此前是 3 次往返，中途失败会留下「前两条已写入」
    expect(calls.length).toBe(1);
    expect(calls[0].map(op => op.op)).toEqual(["upsert", "upsert", "upsert"]);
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

    expect(calls.length).toBe(1);
    const [holding, price] = calls[0];
    expect(holding).toMatchObject({
      alert_type: "HOLDING_RETURN_UP",
      step_pct: 5
    });
    // 价格类没有步进概念：带上了后端会 422（批量不吞字段）
    expect(price).not.toHaveProperty("step_pct");
  });
});

const SOURCE = readFileSync(
  new URL("../ProductAlertButton.vue", import.meta.url),
  "utf8"
);

describe("产品详情页提醒入口：显隐与不写自选（#3934）", () => {
  it("与提醒中心同构：复用同一只抽屉与同一份保存口径，不重写第二套", () => {
    expect(SOURCE).toContain("AlertRuleDrawer");
    expect(SOURCE).toContain("saveAlertDrafts");
    // 弹窗形态已退役：两处设置做的是同一件事，壳不该有两套
    expect(SOURCE).not.toContain("el-dialog");
  });

  it("读写全走业务键 API + 一次批量提交", () => {
    expect(SOURCE).toContain("getAlertTargetFor");
    expect(SOURCE).toContain("applyAlertBatch");
    // #3854 之前的旧通道：按自选行 id 建规则，详情页不该再用
    expect(SOURCE).not.toContain("upsertItemAlert");
    expect(SOURCE).not.toContain("upsertAlert");
    expect(SOURCE).not.toContain("patchAlert");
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
});
