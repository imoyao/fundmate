/**
 * 记一笔「基金卖出」的手填成交价优先级（162411 LOF 场景）。
 *
 * 交割单上的成交价（0.828）与当日净值（0.7681）不同：LOF 场内价围绕净值波动，
 * 按净值记会把 132 份的金额从 109.30 算成 101.39。此前卖出表单对 fund 隐藏价格框，
 * useSellNavSync 又无条件把净值写进 form.price，用户既填不进成交价，
 * 填了也会被下一次日期/持仓联动覆盖。
 *
 * 与买入侧 useBuyNavSync / 补录弹窗 useSupplementNavSync 同口径：
 * 系统回填的净值带 autoNav 标记，用户改过就丢标记，之后回填/清空都不再动它。
 */
import { describe, expect, it, vi } from "vitest";
import { effectScope, nextTick, reactive, ref } from "vue";
import type { Position } from "@/api/types";
import { useSellNavSync } from "../useSellNavSync";

const { calcConfirmAndNav } = vi.hoisted(() => ({
  calcConfirmAndNav: vi.fn()
}));

vi.mock("@/composables/useFundTradeDate", () => ({
  useFundTradeDate: () => ({
    confirmDate: ref(""),
    actualNavDate: ref(""),
    calcConfirmAndNav,
    reset: vi.fn()
  })
}));

function position(symbol: string): Position {
  return {
    id: 1,
    symbol,
    name: "华宝油气LOF",
    market: "CN_A",
    type: "fund",
    account_name: "test",
    quantity: 132,
    avg_price: 0.746,
    currency: "CNY",
    current_price: 0.7681,
    trade_date: "2026-01-30",
    notes: null,
    created_at: "",
    updated_at: ""
  };
}

function setup(nav: number | null) {
  calcConfirmAndNav.mockImplementation(async (args: { symbol: string }) => {
    // 第二只标的处理成「数据源没有净值」：换标的时若不清旧价，
    // 旧代码会把上一只的成交价原样留给新标的（这才是真缺陷）。
    if (nav == null || args.symbol === "161725") return null;
    return {
      actualNavDate: "2026-01-29",
      confirmDate: "2026-01-30",
      nav
    };
  });
  const form = reactive({
    trade_date: "",
    isAfter15: false,
    type: "fund",
    price: undefined as number | undefined,
    quantity: undefined as number | undefined,
    fee: 0
  });
  const selectedPosition = ref<Position | null>(position("162411"));
  const scope = effectScope();
  let api: ReturnType<typeof useSellNavSync>;
  scope.run(() => {
    api = useSellNavSync({ form, selectedPosition });
  });
  return { form, selectedPosition, scope, api: api! };
}

async function flush(): Promise<void> {
  await nextTick();
  await new Promise(resolve => setTimeout(resolve, 0));
  await nextTick();
}

describe("useSellNavSync 手填成交价优先", () => {
  it("基线：拉到净值就回填，对应净值展示真实净值", async () => {
    const s = setup(0.7681);
    s.form.trade_date = "2026-01-30";
    await flush();
    expect(s.form.price).toBe(0.7681);
    expect(s.api.fetchedNav.value).toBe(0.7681);
    s.scope.stop();
  });

  it("手填 0.828 后改交易日：不被净值 0.7681 覆盖（旧代码必败）", async () => {
    const s = setup(0.7681);
    s.form.trade_date = "2026-01-30";
    await flush();
    expect(s.form.price).toBe(0.7681);

    s.form.price = 0.828; // 用户按交割单改价
    await flush();
    s.form.trade_date = "2026-02-02"; // 触发净值 watch 重跑
    await flush();

    expect(s.form.price).toBe(0.828);
    // 展示层仍要显示真实净值，不能把手填价说成"对应净值"
    expect(s.api.fetchedNav.value).toBe(0.7681);
    s.scope.stop();
  });

  it("净值拉不到但手填了价：保留成交价，对应净值显示 --", async () => {
    const s = setup(null);
    s.form.trade_date = "2026-01-30";
    await flush();
    expect(s.form.price).toBeUndefined();

    s.form.price = 0.828;
    s.form.isAfter15 = true; // 再次触发 watch，仍拉不到
    await flush();

    expect(s.form.price).toBe(0.828);
    expect(s.api.fetchedNav.value).toBeUndefined();
    s.scope.stop();
  });

  it("换持仓：旧标的手填价清空，不会带给新标的（旧代码必败）", async () => {
    const s = setup(0.7681);
    s.form.trade_date = "2026-01-30";
    await flush();
    s.form.price = 0.828;
    await flush();

    s.selectedPosition.value = position("161725"); // 这只没有净值
    await flush();
    expect(s.form.price).toBeUndefined();
    expect(s.api.fetchedNav.value).toBeUndefined();
    s.scope.stop();
  });
});
