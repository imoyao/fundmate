import { computed, ref, watch, type Ref } from "vue";
import type { SecurityOption } from "./useSecuritySearch";
import { resolveTradeOption, type VenueMode } from "../venueOption";

interface VenueForm {
  symbol: string;
  name: string;
  market: string;
  type: string;
  price: number | undefined;
  shares: number | undefined;
}

/**
 * 交易场所（场内 / 场外申购）的状态与口径同步。
 *
 * ## 两个身份，别混成一个
 *
 * - `searchOption`（搜索原形，带前缀的场内形态）：只给 `el-select` 当 v-model。它的
 *   `symbol` 是控件认人的键（`value-key="symbol"`），**任何时候都不能改写**
 *   —— 改了，选中项就匹配不到候选，输入框显示为空（2026-12-06 真机复现）。
 * - `selectedSecurityOption`（实际交易身份）：`原形 + 场所` 派生。场外为「裸码 + fund」，
 *   后端据此推断 venue=OTC，申购价按净值、不走撮合区间校验。
 * 下游（数量口径 / 费率 / 净值 / 校验 / 载荷）一律读派生身份。
 *
 * ## 切换场所为什么要清价格与份额
 *
 * 两个口径差得很远：场内是撮合价 + 整手股数，场外是确认净值 + 申购份额。把「100 股」
 * 原样带进申购口径，记下来的就是 100 份 —— 成本差一个数量级。故只在**身份真的变了**
 * 时才清（新选标的已由 onSecuritySelected 写同一份身份，不该被清掉刚回填的价格）。
 *
 * 净值与确认日交给 `useBuyNavSync`：它 watch 派生身份，场所一变就按新代码重拉
 * （拉不到则置 navMissing 并清价）。本 composable 的 watch 注册在前，先清后拉。
 */
export function useBuyVenue(deps: {
  form: VenueForm;
  navMissing: Ref<boolean>;
}) {
  const { form, navMissing } = deps;
  /** 搜索原形：`el-select` 的模型，永不改写 */
  const searchOption = ref<SecurityOption | null>(null);
  /** 场所：场内（撮合价）/ 场外申购（确认净值） */
  const venueMode = ref<VenueMode>("exchange");
  const selectedSecurityOption = computed(() =>
    resolveTradeOption(searchOption.value, venueMode.value)
  );

  watch(venueMode, () => {
    const opt = selectedSecurityOption.value;
    if (!opt) return;
    const identityChanged =
      form.symbol !== opt.symbol || form.type !== opt.type;
    if (identityChanged) {
      // 旧口径的输入作废（场内价格 ≠ 净值；股数 ≠ 份额）
      form.price = undefined;
      form.shares = undefined;
      navMissing.value = false;
    }
    form.symbol = opt.symbol;
    form.type = opt.type;
    form.market = opt.market || "CN_A";
  });

  /** 新选标的 / 换账户 / 重置表单：场所回到默认的场内 */
  function resetVenue() {
    venueMode.value = "exchange";
  }

  return { searchOption, venueMode, selectedSecurityOption, resetVenue };
}
