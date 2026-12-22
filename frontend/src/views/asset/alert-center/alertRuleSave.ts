/**
 * 单标的规则的「草稿 → 写入」口径（唯一实现）。
 *
 * ## 为什么要抽出来
 *
 * 这套分流逻辑在提醒中心里跑通过一轮（`views/asset/alert-center/index.vue` 的
 * `onSaveRow`），产品详情页的快捷入口（#3934）又要用同一套。**抄一份必然漂移**：
 * 这里有两个不显然的口径，抄漏任何一条都会静默出错——
 *
 * 1. **「关掉已存在的规则」必须走 PATCH，不能走 upsert**。`upsert` 会覆盖整行，
 *    `last_triggered_at`（「已触发过」记录）会被抹掉 ⇒ 到价提醒在用户关掉再打开后
 *    **当天重复提醒一次**。PATCH 只改 `is_active`，保留触发记录。
 * 2. **幅度类「家庭默认开着、用户在这里关掉」必须落一行停用规则**。若直接跳过不写，
 *    下次渲染时 `effective` 又按家庭默认点亮 ⇒ 用户关不掉。
 *
 * ## 反过来也一样重要：没在抑制任何东西时**不要写停用行**
 *
 * 「无既有规则 + 这次是关着的」有两种情况，长得一样但含义完全不同：
 *
 * | 家庭默认 | 写停用行的意义 |
 * |---|---|
 * | **开着**（`effective[type].source === "family"`） | 必要——不写就压不住默认，用户关不掉 |
 * | 本来就是关的（`source === "off"`） | **纯属浪费**：没有任何东西需要抑制 |
 *
 * 第二种以前也照样 upsert，而**停用规则一样占配额**（`quota.py`：「停用仍计条数」）。
 * 单只标的的编辑器一保存就是 5~7 条草稿（含用户没碰过的价格 / 幅度项，阈值有默认值），
 * 于是**首次保存就吃掉免费 10 条里的一半**，界面上完全看不出来。故这里显式收紧：
 * 只有在抑制家庭默认时才落停用行。
 *
 * ## 为什么用注入的 transport 而不是直接 import API
 *
 * 提醒中心的两条通道挂在 `useAlertCenter` 上（`saveRule` / `setRuleActive`，带 `saving` 状态），
 * 详情页入口直接调 API。把 API 写死在这里会让前者绕开 composable，所以这里只负责
 * **决策**（该 PATCH 还是该 upsert、要不要写停用行、阈值合不合法），**执行**交给调用方。
 */
import type {
  WatchlistAlertEffective,
  WatchlistAlertRule,
  WatchlistAlertType,
  WatchlistMagnitudeType
} from "@/api/watchlistAlerts";
import type { AlertRuleDraft } from "./alertCenterModel";

/** 规则要落的标的业务键（#3854：不需要先有自选行） */
export interface AlertSaveItem {
  symbol: string;
  market?: string | null;
  venue?: string | null;
  asset_type?: string | null;
}

export interface AlertSaveTransport {
  /** 按业务键 upsert（同标的同类型只留一行） */
  upsert(
    item: AlertSaveItem,
    alertType: WatchlistAlertType,
    threshold: number,
    isActive: boolean,
    stepPct: number | null
  ): Promise<boolean>;
  /** 只改启停（PATCH），不清「已触发过」 */
  setActive(alertId: number, isActive: boolean): Promise<boolean>;
}

export type AlertSaveFailure = "invalid-threshold" | "request-failed";

export interface AlertSaveResult {
  ok: boolean;
  /** 首个失败原因；`ok` 为 true 时不带 */
  failure?: AlertSaveFailure;
  /** 失败发生在哪一类规则上（用于提示「哪一项没存上」） */
  alertType?: WatchlistAlertType;
}

/** 只有这三类有「家庭默认」；到价 / 持有收益率是逐标的，默认不存在。 */
const MAGNITUDE_TYPES: WatchlistAlertType[] = [
  "CHANGE_PCT",
  "CHANGE_UP",
  "DRAWDOWN"
];

function isMagnitude(type: WatchlistAlertType): type is WatchlistMagnitudeType {
  return MAGNITUDE_TYPES.includes(type);
}

/**
 * 逐条落库。**遇到失败立即停**（后面的规则不写）——半成功状态最容易让用户
 * 以为「全存上了」，而实际只存了前两条。
 *
 * `effective` 传当前行的生效口径（`row.effective`）。不传时按「默认全关」处理：
 * 只写用户主动开启的规则，绝不凭默认值写停用行。
 */
export async function saveAlertDrafts(params: {
  item: AlertSaveItem;
  rules: WatchlistAlertRule[];
  drafts: AlertRuleDraft[];
  effective?: Record<string, WatchlistAlertEffective> | null;
  transport: AlertSaveTransport;
}): Promise<AlertSaveResult> {
  const { item, rules, drafts, effective, transport } = params;
  for (const draft of drafts) {
    const threshold = Number(draft.threshold ?? 0);
    // 启用了却没填有效阈值 ⇒ 这是输入错误，要报给用户，不能静默跳过
    if (draft.isActive && !(threshold > 0)) {
      return {
        ok: false,
        failure: "invalid-threshold",
        alertType: draft.alertType
      };
    }
    if (!(threshold > 0)) continue;
    const existing = rules.find(rule => rule.alert_type === draft.alertType);
    if (existing && !draft.isActive) {
      // 已存在且这次关掉：只改启停，保住「已触发过」记录
      if (!(await transport.setActive(existing.id, false))) {
        return {
          ok: false,
          failure: "request-failed",
          alertType: draft.alertType
        };
      }
      continue;
    }
    if (!draft.isActive) {
      // 无既有规则且关着：只有「压住家庭默认」这一种情况值得写一行（见头注释）
      const familyOn =
        isMagnitude(draft.alertType) &&
        effective?.[draft.alertType]?.source === "family";
      if (!familyOn) continue;
    }
    const ok = await transport.upsert(
      item,
      draft.alertType,
      threshold,
      draft.isActive,
      draft.stepPct ?? null
    );
    if (!ok) {
      return {
        ok: false,
        failure: "request-failed",
        alertType: draft.alertType
      };
    }
  }
  return { ok: true };
}
