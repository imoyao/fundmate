/**
 * 财报红旗纯函数层 + **接线判据**（#1946）。
 *
 * 接线这几条改回去也不会红，只能靠守卫钉住：
 * 1. 只在股票品类渲染（不污染基金 / ETF / 指数页）；
 * 2. 端点 URL 带尾斜杠（conventions §2.6）；
 * 3. 口径进问号（SectionHeader info），不铺正文；
 * 4. 导航登记「财报红旗」锚点（scan() 找不到标签会跳过该区块）；
 * 5. 缺数一律「—」，不写 0。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import {
  METRIC_KEYS,
  flagsUsable,
  levelClass,
  metricText,
  summarySegments
} from "../financialFlagsModel";
import type { StockFinancialItem } from "@/api/products";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const sections = read("../ProductDetailSections.vue");
const flags = read("../ProductFinancialFlags.vue");
const api = read("../../../../api/products/stock.ts");
const nav = read("../../composables/useProductPageNav.ts");

function makeItem(over: Partial<StockFinancialItem> = {}): StockFinancialItem {
  return {
    secucode: "600519.SH",
    display_symbol: "600519.SH",
    available: true,
    reason: null,
    as_of: "2026-09-30",
    latest_report_name: "2026三季报",
    source: "eastmoney_datacenter_financials",
    disclaimer: "客观参考，非投资建议",
    flags: {
      available: true,
      reason: null,
      as_of: "2026-09-30",
      items: [
        {
          key: "ocf_negative",
          title: "经营现金流连续为负",
          level: "alert",
          level_label: "需核查",
          value_text: "2/2 年为负",
          threshold_text: "连续 2 个年报经营现金流为负",
          detail: null,
          reason: null,
          report_date: "2025-12-31"
        }
      ],
      counts: { alert: 1, watch: 0, ok: 4, unknown: 1 },
      key_metrics: {},
      caveats: ["缺数不当作合格"],
      disclaimer: "客观参考，非投资建议"
    },
    ...over
  };
}

describe("财报红旗纯函数层", () => {
  it("档位 → 修饰类，认不出的回落 unknown", () => {
    expect(levelClass("alert")).toBe("is-alert");
    expect(levelClass("watch")).toBe("is-watch");
    expect(levelClass("ok")).toBe("is-ok");
    expect(levelClass("unknown")).toBe("is-unknown");
    expect(levelClass("whatever")).toBe("is-unknown");
  });

  it("关键指标缺数一律「—」，不写 0", () => {
    expect(metricText(undefined)).toBe("—");
    expect(
      metricText({
        key: "roe",
        label: "ROE",
        value: null,
        unit: "%",
        report_date: null,
        available: false
      })
    ).toBe("—");
    expect(
      metricText({
        key: "roe",
        label: "ROE",
        value: 24.47,
        unit: "%",
        report_date: "2026-09-30",
        available: true
      })
    ).toBe("24.47%");
    expect(
      metricText({
        key: "free_cash_flow",
        label: "自由现金流（年报）",
        value: 2e10,
        unit: "元",
        report_date: "2025-12-31",
        available: true
      })
    ).toBe("200.00 亿");
  });

  it("摘要四档全列出（0 也显示）", () => {
    expect(summarySegments(makeItem()).map(s => [s.level, s.count])).toEqual([
      ["alert", 1],
      ["watch", 0],
      ["ok", 4],
      ["unknown", 1]
    ]);
    expect(summarySegments(null)).toEqual([]);
  });

  it("不可用 / 无条目时不算「可用」", () => {
    expect(flagsUsable(null)).toBe(false);
    expect(flagsUsable(makeItem({ available: false }))).toBe(false);
    const noItems = makeItem();
    noItems.flags.items = [];
    expect(flagsUsable(noItems)).toBe(false);
    expect(flagsUsable(makeItem())).toBe(true);
  });

  it("关键指标顺序固定六项", () => {
    expect([...METRIC_KEYS]).toEqual([
      "roe",
      "revenue_yoy",
      "net_profit_yoy",
      "gross_margin",
      "nco_np",
      "free_cash_flow"
    ]);
  });
});

describe("财报红旗接线", () => {
  it("只在股票品类渲染", () => {
    expect(sections).toMatch(
      /<ProductFinancialFlags\s+v-if="product\.asset_type === ['"]stock['"]"/
    );
    expect(sections).toContain(
      'import ProductFinancialFlags from "./ProductFinancialFlags.vue"'
    );
  });

  it("端点 URL 带尾斜杠", () => {
    expect(api).toContain('"/api/stocks/financials/"');
  });

  it("口径进问号，不铺页面正文", () => {
    // info 由 SectionHeader（问号 tooltip）承载；模板正文不出现 caveats 清单 / age_note
    const template = flags.slice(0, flags.indexOf("<script"));
    expect(flags).toContain(':info="info');
    expect(template).not.toContain("caveat");
    expect(flags).not.toContain("age_note");
  });

  it("导航登记「财报红旗」锚点（标题与 SectionHeader 逐字一致）", () => {
    expect(nav).toContain('"nav-financials": "财报红旗"');
    expect(flags).toContain('title="财报红旗"');
  });

  it("不摆空壳数字：不可用先出 reason", () => {
    expect(flags).toContain('v-else-if="!usable"');
    expect(flags).toContain("flag.value_text ?? DASH");
  });

  it("固定免责声明渲染在块尾", () => {
    expect(flags).toContain("item.disclaimer");
  });
});
