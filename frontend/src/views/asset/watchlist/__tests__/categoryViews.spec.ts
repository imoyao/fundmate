/**
 * 自选页「品类视图统一表」模板回归判据（#4022）。
 *
 * 设计文档：`docs/spec/watchlist-category-views.md`。
 *
 * ## 钉什么
 *
 * 1. **模板引用的列 key 必须真实存在**——写错 key 不会报错，只会静默少一列；
 * 2. **模板列必须对该品类成立且可隐藏**——否则 `isVisibleInView` 会先按 `appliesTo`
 *    裁掉，模板写了也看不到；
 * 3. **`applyCategoryTemplateOrder` 是纯函数**：结果等长、key 唯一、不丢列，
 *    且非拖拽列（固定列 / 内置列）锚点不动；
 * 4. **预留卡槽只登记、不渲染**——不得进入 `watchlistColumnDefs`，不占宽度、
 *    不参与列设置分组守卫；
 * 5. **混合视图口径不受影响**——`scope: "mixed"` 的默认列集仍是那 9 列。
 */
import { describe, expect, it } from "vitest";

import { watchlistColumnDefs, type ColumnDef } from "../columnDefs";
import {
  CATEGORY_VIEW_TEMPLATES,
  applyCategoryTemplateOrder,
  getCategoryTemplate,
  isInCategoryTemplate
} from "../categoryViews";

const byKey = new Map(watchlistColumnDefs.map(d => [d.key, d]));
const keysOf = (defs: ColumnDef[]) => defs.map(d => d.key);

const CATEGORIES = Object.keys(CATEGORY_VIEW_TEMPLATES);

describe("品类模板：列 key 必须真实存在、适用且可隐藏", () => {
  it("每个品类模板至少声明一列", () => {
    for (const cat of CATEGORIES) {
      expect(CATEGORY_VIEW_TEMPLATES[cat].columns.length, cat).toBeGreaterThan(
        0
      );
    }
  });

  it("模板引用的列 key 都在 watchlistColumnDefs 里（拼错 key 会静默少列）", () => {
    for (const cat of CATEGORIES) {
      const missing = CATEGORY_VIEW_TEMPLATES[cat].columns.filter(
        k => !byKey.has(k)
      );
      expect(
        missing,
        `${cat} 模板引用了不存在的列：${missing.join(", ")}`
      ).toEqual([]);
    }
  });

  it("模板列必须对当前品类成立（appliesTo 含该品类或缺省）", () => {
    for (const cat of CATEGORIES) {
      for (const key of CATEGORY_VIEW_TEMPLATES[cat].columns) {
        const def = byKey.get(key);
        if (!def) continue;
        const ok = !def.appliesTo || def.appliesTo.includes(cat);
        expect(ok, `${cat} 模板的 ${key} appliesTo=${def.appliesTo}`).toBe(
          true
        );
      }
    }
  });

  it("模板列必须可隐藏（固定列 product 除外，它由 hideable=false 常驻）", () => {
    for (const cat of CATEGORIES) {
      for (const key of CATEGORY_VIEW_TEMPLATES[cat].columns) {
        const def = byKey.get(key);
        if (!def) continue;
        if (key === "product") continue;
        expect(def.hideable, `${cat} 模板的 ${key} 不可隐藏`).toBe(true);
      }
    }
  });

  it("模板不重复列同一 key", () => {
    for (const cat of CATEGORIES) {
      const cols = CATEGORY_VIEW_TEMPLATES[cat].columns;
      expect(new Set(cols).size, `${cat} 模板有重复列`).toBe(cols.length);
    }
  });

  it("每个模板都含 product（固定列不靠模板也会显示，但列序锚点需要它）", () => {
    for (const cat of CATEGORIES) {
      expect(CATEGORY_VIEW_TEMPLATES[cat].columns, cat).toContain("product");
    }
  });
});

describe("预留卡槽：只登记、不渲染", () => {
  it("reserved 卡槽的 key 不进入 watchlistColumnDefs（否则会占宽度 / 进分组守卫）", () => {
    for (const cat of CATEGORIES) {
      const reserved = CATEGORY_VIEW_TEMPLATES[cat].reserved ?? [];
      for (const slot of reserved) {
        expect(
          byKey.has(slot.key),
          `${cat} 预留卡槽 ${slot.key} 不应出现在 columnDefs`
        ).toBe(false);
        expect(
          slot.source.length,
          `${cat} 预留卡槽 ${slot.key} 缺来源说明`
        ).toBeGreaterThan(0);
      }
    }
  });
});

describe("getCategoryTemplate / isInCategoryTemplate", () => {
  it("混合视图 / 未知品类返回 null，不误伤既有 appliesTo 口径", () => {
    expect(getCategoryTemplate(null)).toBeNull();
    expect(getCategoryTemplate(undefined)).toBeNull();
    expect(getCategoryTemplate("")).toBeNull();
    expect(getCategoryTemplate("unknown_type")).toBeNull();
  });

  it("isInCategoryTemplate 只认模板列", () => {
    expect(isInCategoryTemplate("manager", "manager_score")).toBe(true);
    expect(isInCategoryTemplate("manager", "manager_max_drawdown_3y")).toBe(
      true
    );
    expect(isInCategoryTemplate("manager", "manager_volatility_3y")).toBe(
      false
    );
    expect(isInCategoryTemplate("manager", "manager_fund_count")).toBe(false);
    expect(isInCategoryTemplate(null, "manager_score")).toBe(false);
  });
});

describe("applyCategoryTemplateOrder：可拖拽列按模板重排，锚点不动", () => {
  it("无模板（混合视图）时原样返回同一引用", () => {
    expect(applyCategoryTemplateOrder(watchlistColumnDefs, null)).toBe(
      watchlistColumnDefs
    );
  });

  it("结果等长、key 唯一、不丢列", () => {
    for (const cat of CATEGORIES) {
      const result = applyCategoryTemplateOrder(watchlistColumnDefs, cat);
      const keys = keysOf(result);
      expect(result).toHaveLength(watchlistColumnDefs.length);
      expect(new Set(keys).size, `${cat} 出现重复列`).toBe(keys.length);
      expect(new Set(keys)).toEqual(new Set(keysOf(watchlistColumnDefs)));
    }
  });

  it("非拖拽列（固定列 / 内置列）锚点位置恒不变", () => {
    for (const cat of CATEGORIES) {
      const result = applyCategoryTemplateOrder(watchlistColumnDefs, cat);
      watchlistColumnDefs.forEach((d, i) => {
        if (!d.draggable) {
          expect(result[i].key, `${cat} 第 ${i} 列锚点被移动`).toBe(d.key);
        }
      });
    }
  });

  it("模板里的可拖拽列按模板顺序排在拖拽区最前", () => {
    const result = applyCategoryTemplateOrder(watchlistColumnDefs, "manager");
    const draggableKeys = keysOf(result.filter(d => d.draggable));
    const expectedHead = CATEGORY_VIEW_TEMPLATES.manager.columns.filter(k => {
      const def = byKey.get(k);
      return def?.draggable;
    });
    expect(draggableKeys.slice(0, expectedHead.length)).toEqual(expectedHead);
  });

  it("模板之外的列不被丢弃，只是排在模板列之后", () => {
    const result = applyCategoryTemplateOrder(watchlistColumnDefs, "manager");
    const draggableKeys = keysOf(result.filter(d => d.draggable));
    // manager_fund_count 不在 manager 模板内，但仍是可拖拽列，必须出现在末尾区
    expect(draggableKeys).toContain("manager_fund_count");
    const templateDraggable = CATEGORY_VIEW_TEMPLATES.manager.columns.filter(
      k => byKey.get(k)?.draggable
    );
    expect(draggableKeys.indexOf("manager_fund_count")).toBeGreaterThanOrEqual(
      templateDraggable.length
    );
  });

  it("不修改入参数组（纯函数）", () => {
    const snapshot = keysOf(watchlistColumnDefs);
    applyCategoryTemplateOrder(watchlistColumnDefs, "bond");
    expect(keysOf(watchlistColumnDefs)).toEqual(snapshot);
  });
});

describe("Phase 2a 卡槽落地（#4024 拍板）", () => {
  it("经理模板默认含近3年回撤与近3年夏普（紧邻任职年化之后）", () => {
    const cols = getCategoryTemplate("manager")?.columns ?? [];
    const i = cols.indexOf("manager_annualized");
    expect(i).toBeGreaterThanOrEqual(0);
    expect(cols[i + 1]).toBe("manager_max_drawdown_3y");
    expect(cols[i + 2]).toBe("manager_sharpe_3y");
  });

  it("波动率与同类夏普分位为默认隐藏的列设置可选列（不进模板、defaultHidden=true）", () => {
    for (const key of [
      "manager_volatility_3y",
      "fund_sharpe_peer_percentile"
    ]) {
      const def = byKey.get(key);
      expect(def, `${key} 应在 columnDefs 中`).toBeTruthy();
      expect(def?.defaultHidden).toBe(true);
      expect(def?.hideable).toBe(true);
      const inAnyTemplate = Object.values(CATEGORY_VIEW_TEMPLATES).some(t =>
        t.columns.includes(key)
      );
      expect(inAnyTemplate, `${key} 不应进入默认模板列`).toBe(false);
    }
  });

  it("已落地与已否决卡槽从 reserved 清出；保留项附来源说明", () => {
    const reservedKeys = Object.values(CATEGORY_VIEW_TEMPLATES).flatMap(t =>
      (t.reserved ?? []).map(s => s.key)
    );
    for (const removed of [
      "manager_risk_metrics",
      "fund_peer_rank",
      "bond_put_price",
      "manager_style",
      "fund_manager_tenure_return",
      "stock_valuation"
    ]) {
      expect(reservedKeys).not.toContain(removed);
    }
  });
});

describe("Phase 2b 剩余卡槽落地（#4024 拍板）", () => {
  it("投资风格与经理任期年化为默认隐藏的列设置可选列（不进模板、defaultHidden=true）", () => {
    for (const key of ["manager_style_labels", "fund_manager_tenure_return"]) {
      const def = byKey.get(key);
      expect(def, `${key} 应在 columnDefs 中`).toBeTruthy();
      expect(def?.defaultHidden).toBe(true);
      expect(def?.hideable).toBe(true);
      expect(def?.draggable).toBe(true);
      const inAnyTemplate = Object.values(CATEGORY_VIEW_TEMPLATES).some(t =>
        t.columns.includes(key)
      );
      expect(inAnyTemplate, `${key} 不应进入默认模板列`).toBe(false);
    }
    expect(byKey.get("manager_style_labels")?.appliesTo).toEqual(["manager"]);
    expect(byKey.get("fund_manager_tenure_return")?.appliesTo).toEqual([
      "fund"
    ]);
  });

  it("manager / fund 模板 reserved 已清空（两卡槽均落地）", () => {
    expect(CATEGORY_VIEW_TEMPLATES.manager.reserved ?? []).toEqual([]);
    expect(CATEGORY_VIEW_TEMPLATES.fund.reserved ?? []).toEqual([]);
  });
});

describe("个股估值落地（#4035）", () => {
  it("PE/PB 两列为默认隐藏可选项（不进模板、不进排序、归属 stock 分组）", () => {
    for (const key of ["stock_pe", "stock_pb"]) {
      const def = byKey.get(key);
      expect(def, `${key} 应在 columnDefs 中`).toBeTruthy();
      expect(def?.defaultHidden).toBe(true);
      expect(def?.hideable).toBe(true);
      expect(def?.draggable).toBe(true);
      expect(def?.sortable).toBeFalsy();
      expect(def?.renderer).toBe("stock");
      expect(def?.appliesTo).toEqual(["stock"]);
      const inAnyTemplate = Object.values(CATEGORY_VIEW_TEMPLATES).some(t =>
        t.columns.includes(key)
      );
      expect(inAnyTemplate, `${key} 不应进入默认模板列`).toBe(false);
    }
  });

  it("stock 模板 reserved 已清空（stock_valuation 卡槽落地）", () => {
    expect(CATEGORY_VIEW_TEMPLATES.stock.reserved ?? []).toEqual([]);
  });
});
