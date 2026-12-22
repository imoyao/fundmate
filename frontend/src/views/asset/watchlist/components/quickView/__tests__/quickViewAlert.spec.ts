import { describe, expect, it } from "vitest";
import {
  buildQuickViewAlertOps,
  isAlertDraftDirty,
  snapshotAlertDraft,
  type QuickAlertDraft
} from "../quickViewModel";

const ITEM = {
  symbol: "000001",
  market: "CN",
  venue: "SZ",
  asset_type: "stock"
};

/** 全关、无既有规则、家庭默认也关：此时表单未改，ops 应为空 */
function offDraft(): QuickAlertDraft {
  return {
    priceUp: { enabled: false, value: 10 },
    priceDown: { enabled: false, value: 9 },
    pct: { enabled: false, value: 5 },
    drawdown: { enabled: false, value: 10 }
  };
}

function offEffective() {
  return {
    CHANGE_PCT: {
      is_enabled: false,
      threshold_value: 5,
      source: "off" as const,
      window_days: null
    },
    DRAWDOWN: {
      is_enabled: false,
      threshold_value: 10,
      source: "off" as const,
      window_days: null
    }
  };
}

describe("buildQuickViewAlertOps", () => {
  it("全量未改且无既有规则 → 零 op", () => {
    const ops = buildQuickViewAlertOps({
      draft: offDraft(),
      item: ITEM,
      rules: [],
      effective: offEffective()
    });
    expect(ops).toEqual([]);
  });

  it("启用到价 → 业务键 upsert active（不带自选行 id 端点）", () => {
    const draft = offDraft();
    draft.priceUp = { enabled: true, value: 12.5 };
    const ops = buildQuickViewAlertOps({
      draft,
      item: ITEM,
      rules: [],
      effective: offEffective()
    });
    expect(ops).toEqual([
      {
        op: "upsert",
        symbol: "000001",
        market: "CN",
        venue: "SZ",
        asset_type: "stock",
        alert_type: "PRICE_UP",
        threshold_value: 12.5,
        is_active: true
      }
    ]);
  });

  it("停用到价：既有规则 active → patch is_active:false（不带阈值）；本来停用 → 无 op", () => {
    const draft = offDraft();
    const active = buildQuickViewAlertOps({
      draft,
      item: ITEM,
      rules: [{ id: 7, alert_type: "PRICE_DOWN", is_active: true }],
      effective: offEffective()
    });
    expect(active).toEqual([{ op: "patch", id: 7, is_active: false }]);

    const inactive = buildQuickViewAlertOps({
      draft,
      item: ITEM,
      rules: [{ id: 7, alert_type: "PRICE_DOWN", is_active: false }],
      effective: offEffective()
    });
    expect(inactive).toEqual([]);
  });

  it("启用幅度 → upsert active，阈值取表单值", () => {
    const draft = offDraft();
    draft.pct = { enabled: true, value: 6 };
    draft.drawdown = { enabled: true, value: 15 };
    const ops = buildQuickViewAlertOps({
      draft,
      item: ITEM,
      rules: [],
      effective: offEffective()
    });
    expect(ops).toEqual([
      {
        op: "upsert",
        symbol: "000001",
        market: "CN",
        venue: "SZ",
        asset_type: "stock",
        alert_type: "CHANGE_PCT",
        threshold_value: 6,
        is_active: true
      },
      {
        op: "upsert",
        symbol: "000001",
        market: "CN",
        venue: "SZ",
        asset_type: "stock",
        alert_type: "DRAWDOWN",
        threshold_value: 15,
        is_active: true
      }
    ]);
  });

  it("幅度停用且有既有规则：active → patch，已停用 → 无 op", () => {
    const active = buildQuickViewAlertOps({
      draft: offDraft(),
      item: ITEM,
      rules: [{ id: 11, alert_type: "CHANGE_PCT", is_active: true }],
      effective: offEffective()
    });
    expect(active).toEqual([{ op: "patch", id: 11, is_active: false }]);

    const inactive = buildQuickViewAlertOps({
      draft: offDraft(),
      item: ITEM,
      rules: [{ id: 11, alert_type: "CHANGE_PCT", is_active: false }],
      effective: offEffective()
    });
    expect(inactive).toEqual([]);
  });

  it("幅度停用且无既有规则：家庭默认开着 → upsert inactive 盖掉默认；家庭默认关着 → 无 op", () => {
    const familyOn = {
      ...offEffective(),
      DRAWDOWN: {
        is_enabled: true,
        threshold_value: 12,
        source: "family" as const,
        window_days: 60
      }
    };
    const ops = buildQuickViewAlertOps({
      draft: offDraft(),
      item: ITEM,
      rules: [],
      effective: familyOn
    });
    expect(ops).toEqual([
      {
        op: "upsert",
        symbol: "000001",
        market: "CN",
        venue: "SZ",
        asset_type: "stock",
        alert_type: "DRAWDOWN",
        threshold_value: 12,
        is_active: false
      }
    ]);

    const familyOff = {
      ...offEffective(),
      DRAWDOWN: {
        is_enabled: false,
        threshold_value: 12,
        source: "family" as const,
        window_days: 60
      }
    };
    expect(
      buildQuickViewAlertOps({
        draft: offDraft(),
        item: ITEM,
        rules: [],
        effective: familyOff
      })
    ).toEqual([]);
  });

  it("标的缺可选业务键时不带出空字段", () => {
    const draft = offDraft();
    draft.priceUp = { enabled: true, value: 1.5 };
    const ops = buildQuickViewAlertOps({
      draft,
      item: { symbol: "110000", venue: null, asset_type: null },
      rules: [],
      effective: offEffective()
    });
    expect(ops).toEqual([
      {
        op: "upsert",
        symbol: "110000",
        alert_type: "PRICE_UP",
        threshold_value: 1.5,
        is_active: true
      }
    ]);
  });

  it("多类同时改动按固定顺序产出（到价 → 幅度）", () => {
    const draft = offDraft();
    draft.priceUp = { enabled: true, value: 20 };
    draft.drawdown = { enabled: true, value: 8 };
    const ops = buildQuickViewAlertOps({
      draft,
      item: ITEM,
      rules: [
        { id: 3, alert_type: "PRICE_DOWN", is_active: true },
        { id: 4, alert_type: "CHANGE_PCT", is_active: true }
      ],
      effective: offEffective()
    });
    expect(ops.map(op => (op.op === "upsert" ? op.alert_type : op.id))).toEqual(
      ["PRICE_UP", 3, 4, "DRAWDOWN"]
    );
  });
});

describe("提醒表单脏判定", () => {
  it("无基线（详情未加载）→ 不脏", () => {
    expect(isAlertDraftDirty(offDraft(), null)).toBe(false);
  });

  it("初始与快照一致 → 不脏；改任意字段 → 脏；改回 → 不脏", () => {
    const form = offDraft();
    const baseline = snapshotAlertDraft(form);

    expect(isAlertDraftDirty(form, baseline)).toBe(false);

    form.pct.enabled = true;
    expect(isAlertDraftDirty(form, baseline)).toBe(true);
    form.pct.enabled = false;
    expect(isAlertDraftDirty(form, baseline)).toBe(false);

    form.drawdown.value = 99;
    expect(isAlertDraftDirty(form, baseline)).toBe(true);
    form.drawdown.value = 10;
    expect(isAlertDraftDirty(form, baseline)).toBe(false);
  });

  it("快照与源对象解耦：之后改源对象不会污染基线", () => {
    const form = offDraft();
    const baseline = snapshotAlertDraft(form);
    form.priceUp.value = 123;
    expect(baseline.priceUp.value).toBe(10);
    expect(isAlertDraftDirty(form, baseline)).toBe(true);
  });
});
