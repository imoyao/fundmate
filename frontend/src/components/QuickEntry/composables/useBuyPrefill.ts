import { nextTick, onMounted } from "vue";
import type { Ref } from "vue";
import {
  loadBuyLastSubmitted,
  snapshotToFormPatch,
  snapshotToSecurityOption
} from "../buyLastSubmitted";
import { useInjectedErrorPrefill } from "@/views/asset/investment/manual/manualView/useErrorPrefillFlow";
import { applyErrorPrefillToBuy } from "./useErrorPrefillApply";
import type { SecurityOption } from "./useSecuritySearch";

/**
 * 预填要写回的表单字段（与 snapshotToFormPatch / createBuyFormDefaults 对齐）。
 * 显式列出错误行补录要写的字段——原先用 `[key: string]: unknown` 宽松签名，
 * 传给 `applyErrorPrefillToBuy(BuyFormLike)` 时 TS 认不出这些字段存在。
 */
export interface BuyPrefillForm {
  ledger_id: number | null;
  trade_date: string;
  isAfter15: boolean;
  symbol: string;
  name: string;
  market: string;
  type: string;
  price: number | undefined;
  fee: number | undefined;
  buyAmount: number | undefined;
  [key: string]: unknown;
}

/**
 * 「重记一笔」预填（#2305，从 BuyForm.vue 搬出腾体量）。
 *
 * 挂载时若有会话快照，预填产品+账户（金额/日期/份额留空，避免误提交上次金额）。
 * 放在 onMounted 里，等 defaultLedgerId 的 immediate watcher 跑完再覆盖，
 * 避免被父组件默认值冲掉。
 */
export function useBuyPrefill(deps: {
  form: BuyPrefillForm;
  /** 搜索原形（场外形快照也原样放入：裸码 + fund 的判据见 buyFormPayload） */
  searchOption: Ref<SecurityOption | null>;
  applyFeePreset: () => void;
  calcConfirmAndNav: (args: {
    tradeDate: string;
    symbol: string;
    isAfter15: boolean;
  }) => unknown;
  /** 预填是程序化初始值：回填完必须重记脏基线（否则一挂载就 isDirty） */
  markFormClean: () => void;
}) {
  const { form, searchOption, applyFeePreset, markFormClean } = deps;
  const errorPrefill = useInjectedErrorPrefill();

  onMounted(() => {
    // 错误行补录快照（用户显式点击出口）优先于 #2305 上次提交快照
    const injected = errorPrefill?.value;
    if (injected) {
      applyErrorPrefillToBuy(form as BuyPrefillForm, injected);
      searchOption.value = injected.symbol
        ? {
            symbol: injected.symbol,
            name: injected.name,
            type: form.type as string,
            market: form.market as string
          }
        : null;
      nextTick(() => {
        applyFeePreset();
        markFormClean();
      });
      return;
    }
    const last = loadBuyLastSubmitted();
    if (!last) return;
    Object.assign(form, snapshotToFormPatch(last));
    searchOption.value = snapshotToSecurityOption(last);
    // 预填后触发一次费用预设与净值计算（watch 在模块加载期尚未挂载，需手动触发）
    nextTick(() => {
      applyFeePreset();
      if (last.type === "fund" && form.trade_date) {
        deps.calcConfirmAndNav({
          tradeDate: form.trade_date,
          symbol: last.symbol,
          isAfter15: form.isAfter15
        });
      }
      // 「重记一笔」的预填是**程序化初始值**，不是用户编辑。不回写脏基线的话，
      // 页面一挂载 `isDirty` 就是 true —— 用户什么都不填、只切一下操作类型，
      // 就被弹「记账表单已填写，确定放弃吗？」（#2305 引入的回归）。
      markFormClean();
    });
  });
}
