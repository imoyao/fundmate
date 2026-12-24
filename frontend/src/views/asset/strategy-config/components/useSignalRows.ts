// 逐标的行的视图模型构造（#980 家族再瘦身）。
//
// WHY 单独成 composable
//   「把 API 条目翻译成模板可直接摆位的行」是一段纯派生逻辑：接口三件套、
//   行为画像翻译、逐条信号翻译。留在 `DiagnosisSignalList.vue` 里会把组件
//   顶过 400 行门禁，而它和渲染没有关系，本来就该独立。
//
// 为什么先把条目摊平成 `rows` 再渲染：模板里反复 `profileOf(item.symbol)?.xxx`
// 会逼出非空断言（`!`）或一堆 `??`，而行级视图模型让「哪个字段来自哪个口径」
// 在这里一眼可见，模板只负责摆位置。
import { computed, type ComputedRef } from "vue";
import type {
  BehaviorData,
  BehaviorProfile,
  DiagnosisItem,
  EngineStrategyMeta
} from "@/api/strategyEngine";
import { productRoute } from "@/utils/productIdentity";
import { getTypeLabel } from "@/constants/assetType";
import {
  actionDisplay,
  actionExplain,
  buildProfileMap,
  classifiedExplain,
  classifiedLabel,
  earlyExitSidesText,
  formatNullable,
  humanizeReason,
  stateSinceText,
  strategyName,
  tradeCountLabel
} from "./diagnosisModel";

/** 单个信号行的展示字段（全部已翻译，模板不再调函数） */
export interface SignalRow {
  strategy_code: string;
  action: string;
  strategy: string;
  display: string;
  explain: string;
  since: string;
  reason: string;
}

/** 行为画像行的展示字段 */
export interface ProfileRow {
  classification: string;
  classificationExplain: string;
  tradeCount: string;
  avgHoldDays: string;
  chaseBuyRatio: string;
  /** 躲过/少赚双桶方向词；两侧皆空（无已配对卖出）为 null，模板显空态注记 */
  earlyExitSides: string | null;
}

export interface ItemRow {
  symbol: string;
  title: string;
  /** 品类中文标签（ProductDisplay 的弱化小字），未知 / 空品类为空串不渲染 */
  typeLabel: string;
  /** 产品详情页路由；空串 = 该品类暂无详情页，降级为纯文本 */
  detailRoute: string;
  /** 该标的是否处于「样本不够」状态（任一信号的 action 是 watch） */
  watching: boolean;
  signals: SignalRow[];
  profile: ProfileRow | null;
}

function toProfileRow(profile: BehaviorProfile): ProfileRow {
  return {
    classification: classifiedLabel(profile.classified_label),
    classificationExplain: classifiedExplain(profile.classified_label),
    tradeCount: tradeCountLabel(profile.trade_count),
    avgHoldDays: formatNullable(profile.avg_hold_days, "天"),
    chaseBuyRatio: formatNullable(profile.chase_buy_ratio, "%"),
    earlyExitSides: earlyExitSidesText(
      profile.early_exit_dodge_amount,
      profile.early_exit_dodge_count,
      profile.early_exit_gain_amount,
      profile.early_exit_gain_count
    )
  };
}

export function useSignalRows(
  items: () => DiagnosisItem[],
  strategies: () => EngineStrategyMeta[],
  behavior: () => BehaviorData | null
): ComputedRef<ItemRow[]> {
  const profileMap = computed(() => buildProfileMap(behavior() ?? null));

  return computed<ItemRow[]>(() =>
    items().map(item => {
      const profile = profileMap.value[item.symbol];
      return {
        symbol: item.symbol,
        title: item.name || item.symbol,
        typeLabel: getTypeLabel(item.asset_type || ""),
        detailRoute: productRoute({
          assetType: item.asset_type || "",
          symbol: item.symbol
        }),
        watching: item.signals.some(signal => signal.action === "watch"),
        signals: item.signals.map(signal => ({
          strategy_code: signal.strategy_code,
          action: signal.action,
          strategy: strategyName(strategies(), signal.strategy_code),
          display: actionDisplay(signal.action, signal.strategy_code),
          explain: actionExplain(signal.action, signal.strategy_code),
          since: stateSinceText(signal.state_since, signal.action),
          reason: humanizeReason(signal.reason)
        })),
        profile: profile ? toProfileRow(profile) : null
      };
    })
  );
}
