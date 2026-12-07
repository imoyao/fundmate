/**
 * 记一笔「基金买入」的手填成交价优先级（163208 LOF 场景）。
 *
 * 矛盾点：交割单上的成交价（1.13）与当日净值（1.1150）不同，且数据源可能拉不到
 * 净值。此前价格框对 fund 隐藏、净值回填无条件覆盖 form.price，用户既填不进
 * 成交价，按净值算出的份额又与交割单对不上（871 份被算成 882.7 份）。
 *
 * 这里钉住的核心口径（与补录弹窗 useSupplementNavSync 一致）：
 * - 系统回填的净值带 autoNav 标记；用户改过价就丢标记，之后回填/清空都不动它；
 * - 有手填价时即使净值拉不到也不标 navMissing —— 否则提交会带 pending_nav，
 *   后端 `_apply_nav_pending` 用占位价（最坏 1.0）重算成本，手填价前功尽弃。
 */
import { describe, expect, it, vi } from "vitest";
import { effectScope, nextTick, reactive, ref } from "vue";
import type { SecurityOption } from "../useSecuritySearch";
import { useBuySharesLinkage } from "../useBuySharesLinkage";
import { useBuyNavSync } from "../useBuyNavSync";

// useFundTradeDate 会经 @/utils/http 引到 router / supabase，单测没有那些 env。
// 与 useSupplementNavSync 的测试同一手法：注入净值链路，本模块只依赖 Vue + 状态。
const { calcConfirmAndNav } = vi.hoisted(() => ({
  calcConfirmAndNav: vi.fn()
}));

vi.mock("@/composables/useFundTradeDate", () => ({
  useFundTradeDate: () => ({
    navLoading: ref(false),
    actualNavDate: ref(""),
    confirmDate: ref(""),
    calcConfirmAndNav,
    reset: vi.fn()
  })
}));

vi.mock("@/api/utils", () => ({
  checkTradingDay: vi.fn(async () => ({ data: { is_trading_day: true } }))
}));

function option(symbol: string, name: string): SecurityOption {
  return { symbol, name, market: "SZ", type: "fund" };
}

function setup(nav: number | null) {
  calcConfirmAndNav.mockImplementation(async () => {
    if (nav == null) return null;
    return {
      actualNavDate: "2026-02-02",
      confirmDate: "2026-02-03",
      nav
    };
  });
  const form = reactive({
    trade_date: "",
    isAfter15: false,
    type: "fund",
    price: undefined as number | undefined,
    buyAmount: undefined as number | undefined,
    shares: undefined as number | undefined,
    fee: 0
  });
  const selectedSecurityOption = ref<SecurityOption | null>(
    option("163208", "全球油气能源LOF")
  );
  const navMissing = ref(false);
  const markFormClean = vi.fn();
  const scope = effectScope();
  scope.run(() => {
    // 接上真实的份额联动：手填价能否带动份额、会不会清掉用户填的份额，都在这条链上
    useBuySharesLinkage({ form, navMissing });
    useBuyNavSync({ form, selectedSecurityOption, navMissing, markFormClean });
  });
  return { form, selectedSecurityOption, navMissing, markFormClean, scope };
}

async function flush(): Promise<void> {
  await nextTick();
  await new Promise(resolve => setTimeout(resolve, 0));
  await nextTick();
}

describe("useBuyNavSync 手填成交价优先", () => {
  it("基线：拉到净值就回填，标为非缺失", async () => {
    const s = setup(1.115);
    s.form.trade_date = "2026-02-02";
    await flush();
    expect(s.form.price).toBe(1.115);
    expect(s.navMissing.value).toBe(false);
    s.scope.stop();
  });

  it("手填 1.13 后改交易日：不被净值 1.115 覆盖（旧代码必败）", async () => {
    const s = setup(1.115);
    s.form.trade_date = "2026-02-02";
    await flush();
    expect(s.form.price).toBe(1.115);

    s.form.price = 1.13; // 用户按交割单改价
    await flush();
    s.form.trade_date = "2026-02-03"; // 触发净值 watch 重跑
    await flush();

    expect(s.form.price).toBe(1.13);
    expect(s.navMissing.value).toBe(false);
    s.scope.stop();
  });

  it("净值拉不到但手填了价：保留价格且不标 pending（旧代码必败）", async () => {
    const s = setup(null);
    s.form.trade_date = "2026-02-02";
    await flush();
    expect(s.navMissing.value).toBe(true);

    s.form.price = 1.13;
    await flush();
    s.form.isAfter15 = true; // 再次触发净值 watch，仍拉不到
    await flush();

    expect(s.form.price).toBe(1.13);
    expect(s.navMissing.value).toBe(false);
    s.scope.stop();
  });

  it("真实顺序：净值拉不到 → 先填份额 871 → 再填价 1.13 ⇒ 份额不被联动清掉", async () => {
    const s = setup(null);
    s.form.trade_date = "2026-02-02";
    await flush();
    expect(s.navMissing.value).toBe(true);

    s.form.shares = 871; // 交割单份额（navMissing 期间联动停手，原样保留）
    await flush();
    expect(s.form.shares).toBe(871);

    s.form.price = 1.13;
    await flush();

    expect(s.form.price).toBe(1.13);
    expect(s.form.shares).toBe(871);
    expect(s.form.buyAmount).toBe(984.23);
    expect(s.navMissing.value).toBe(false);
    s.scope.stop();
  });

  it("净值拉不到且无手填价：保持原行为（清价清份额、标 pending）", async () => {
    const s = setup(null);
    s.form.shares = 871;
    s.form.trade_date = "2026-02-02";
    await flush();
    expect(s.form.price).toBeUndefined();
    expect(s.form.shares).toBeUndefined();
    expect(s.navMissing.value).toBe(true);
    s.scope.stop();
  });

  it("换标的：旧标的手填价清空，新标的净值回填（旧代码必败）", async () => {
    const s = setup(1.115);
    s.form.trade_date = "2026-02-02";
    await flush();
    s.form.price = 1.13;
    await flush();

    s.selectedSecurityOption.value = option("161725", "招商中证白酒");
    await flush();
    expect(s.form.price).toBe(1.115);
    s.scope.stop();
  });
});
