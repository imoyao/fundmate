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
 * ## 为什么是「先算批、再一次提交」
 *
 * 此前 transport 逐条回调（`upsert` / `setActive`），一次保存最多串行发 7 个 POST：
 * 每个请求各自往返、各自鉴权，中途失败还会留下「前两条存上了」的半成品状态。
 * 现在 `planAlertDraftOperations` 先按上面同一套口径算出整批 `AlertBatchOperation[]`
 * （校验不过就一条都不发），再由 transport **一次**提交到 `POST /api/alerts/batch/`：
 * 一个事务里整批成功或整批回滚，调用方只需判「成 / 败」。
 *
 * ## 为什么用注入的 transport 而不是直接 import API
 *
 * 提醒中心那条通道挂在 `useAlertCenter` 上（带 `saving` 状态），详情页入口直接调 API。
 * 把 API 写死在这里会让前者绕开 composable，所以这里只负责**决策**（该 PATCH 还是该
 * upsert、要不要写停用行、阈值合不合法），**执行**交给调用方。
 */
import type {
  AlertBatchOperation,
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
  /** 一次提交整批操作；整批成功返回 true，失败（含整批回滚）返回 false */
  batch(operations: AlertBatchOperation[]): Promise<boolean>;
}

export type AlertSaveFailure = "invalid-threshold" | "request-failed";

export interface AlertSaveResult {
  ok: boolean;
  /** 首个失败原因；`ok` 为 true 时不带 */
  failure?: AlertSaveFailure;
  /**
   * 失败发生在哪一类规则上（用于提示「哪一项没存上」）。
   * 整批提交后只有「整批失败」这一种结论，定位不到具体某条，故请求失败时不带。
   */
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

function isHoldingType(type: WatchlistAlertType): boolean {
  return type === "HOLDING_RETURN_UP" || type === "HOLDING_RETURN_DOWN";
}

export type AlertSavePlan =
  | { ok: true; operations: AlertBatchOperation[] }
  | {
      ok: false;
      failure: "invalid-threshold";
      alertType: WatchlistAlertType;
    };

/**
 * 把草稿算成一批批量操作（纯函数，不发请求）。
 *
 * `effective` 传当前行的生效口径（`row.effective`）。不传时按「默认全关」处理：
 * 只写用户主动开启的规则，绝不凭默认值写停用行。
 */
export function planAlertDraftOperations(params: {
  item: AlertSaveItem;
  rules: WatchlistAlertRule[];
  drafts: AlertRuleDraft[];
  effective?: Record<string, WatchlistAlertEffective> | null;
}): AlertSavePlan {
  const { item, rules, drafts, effective } = params;
  const operations: AlertBatchOperation[] = [];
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
      // 已存在且这次关掉：只改启停（PATCH），保住「已触发过」记录
      operations.push({ op: "patch", id: existing.id, is_active: false });
      continue;
    }
    if (!draft.isActive) {
      // 无既有规则且关着：只有「压住家庭默认」这一种情况值得写一行（见头注释）
      const familyOn =
        isMagnitude(draft.alertType) &&
        effective?.[draft.alertType]?.source === "family";
      if (!familyOn) continue;
    }
    operations.push({
      op: "upsert",
      symbol: item.symbol,
      ...(item.market ? { market: item.market } : {}),
      ...(item.venue ? { venue: item.venue } : {}),
      ...(item.asset_type ? { asset_type: item.asset_type } : {}),
      alert_type: draft.alertType,
      threshold_value: threshold,
      is_active: draft.isActive,
      // 步进只对持有收益率两类有意义；其余类型不带该字段
      ...(isHoldingType(draft.alertType) && draft.stepPct != null
        ? { step_pct: draft.stepPct }
        : {})
    });
  }
  return { ok: true, operations };
}

/**
 * 保存草稿：先算批（校验不过一条也不发），再一次提交。
 *
 * 批为空（草稿全是「关着且压不住任何默认」）时不发请求——空批也是一次无意义的往返。
 */
export async function saveAlertDrafts(params: {
  item: AlertSaveItem;
  rules: WatchlistAlertRule[];
  drafts: AlertRuleDraft[];
  effective?: Record<string, WatchlistAlertEffective> | null;
  transport: AlertSaveTransport;
}): Promise<AlertSaveResult> {
  const plan = planAlertDraftOperations(params);
  if (!plan.ok) return plan;
  if (!plan.operations.length) return { ok: true };
  const ok = await params.transport.batch(plan.operations);
  if (!ok) return { ok: false, failure: "request-failed" };
  return { ok: true };
}
