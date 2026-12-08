/**
 * 「这条差异该点哪个按钮」的判据（纯函数，无 Vue 依赖，可单测）。
 *
 * ## 为什么它必须是一个有测试的函数
 *
 * 按钮与类型绑错不会报错，只会让人点了没用：
 * - `no_anchor` 的成因是「没有快照基准」，`expected_value` 是重新按全量流水算出来的
 *   数，与持仓本就不该互校。给它「补录这笔」等于让用户编造一笔不存在的交易去凑数；
 * - 反过来，把 `quantity` 引导到「以此为准」更糟：那是**有**基准的真差异，直接承认
 *   现状会把真错的数据固化成基准，从此再也对不出来。
 *
 * 所以两个方向的错都有代价，判据只能有一处、且必须被测试咬住
 * （模板里写 `v-if="row.discrepancy_type === 'no_anchor'"` 同样容易，但红了没人知道）。
 *
 * ## 为什么 `quantity` 不能再走「补录」
 *
 * `quantity` 差异的定义是「持仓份额 − 按流水算出的份额」。补录（increment）走买卖汇点，
 * **同时**写流水与持仓，两端同步移动 ⇒ 差额恒等于补录前的值（#3134 真库实测：补了一笔
 * 卖出 3000，持仓 4000→1000、流水 3000→0，差额仍是 1000 份）。能改变差额的只有改持仓
 * 这一侧：流水算出来仍是正份额时按流水重算（`recompute`），流水算到 0 / 负数时由用户
 * 照账单填（`set`）——那多半是流水缺腿，系统不许据此清仓（2026-11-16 用户定调）。
 */

import type { DiscrepancyItem } from "@/api/reconciliation";

/** 份额量级失衡阈值，与后端 reconciliation_theory.SHARE_SCALE_MISMATCH_RATIO 同源。 */
const SHARE_SCALE_MISMATCH_RATIO = 1000;

/** 差异类型 → 唯一可用动作 */
export type DiscAction = "supplement" | "anchor" | "recompute" | "set";

/** 判据需要的字段（`expected_value` / `actual_value` 在 `quantity` / `no_anchor` 上用） */
type DiscActionRow = Pick<DiscrepancyItem, "discrepancy_type"> & {
  expected_value?: number | null;
  actual_value?: number | null;
};

/**
 * 按差异类型选动作。
 *
 * - `no_anchor` → `anchor`：缺基准，写当前值为基准；
 * - `quantity` 且理论份额 > 0 → `recompute`：流水与账单都指向「还持有」，只是数量
 *   对不上；按流水改份额是可回滚的正向调整（改前 / 改后都写进审计）；
 * - `quantity` 且理论份额 ≤ 0 → `set`：流水算到 0 或负数，说明流水缺了买入腿（或
 *   多记了一笔卖出），**不是真的清仓**。按流水重算会把它清零（后端
 *   `assert_recompute_keeps_position` 已硬拦），而份额的真相是账单 ⇒ 交给用户照
 *   账单填；账单上确实没有了这只就填 0（这是唯一合法的清仓入口）。
 * - 其余（cost / cash / orphan）→ `supplement`：补一笔缺失的流水才有意义。
 */
export function discActionOf(row: DiscActionRow): DiscAction {
  if (row.discrepancy_type === "no_anchor") return "anchor";
  if (row.discrepancy_type === "quantity") {
    return isShortfall(row) ? "set" : "recompute";
  }
  return "supplement";
}

/**
 * 理论份额 ≤ 0 的「卖出多于买入」形态（与 `discActionOf` 的 set 分支同源）。
 *
 * 真库 162411：一笔场外买入 132、两笔场内卖出 132 + 257 都是孤儿 ⇒ 理论 −257。
 * 对账算得没错，错在只给「改成账单份额」而不说真因——用户被引导去重记一笔卖出。
 * 这条判据让列表和抽屉都能点明「先查未挂接流水 / 缺买入腿」，不再误导。
 */
export function isShortfall(row: DiscActionRow): boolean {
  if (row.discrepancy_type !== "quantity") return false;
  return !(typeof row.expected_value === "number" && row.expected_value > 0);
}

/**
 * `no_anchor` 的次选动作判据：账上份额与流水推算份额**量级失衡**时，「以此为准」
 * 会把错误的份额固化成基准，多给一条用户自选的「按流水重算份额」出路。
 *
 * 两个方向都要给（与后端 `share_scale_mismatch` 同一口径）：
 * - 账上远大于流水（118001：2436 份 / 0.27 份）——最小单位当成份；
 * - 账上远小于流水（015916：1.4891 份 / 14888.15 份）——份写进最小单位列。
 *
 * 旧判据 `Math.abs(actual - expected) > expected` 只覆盖第一种：它要求账上至少是
 * 流水的 2 倍，015916 的 actual 只有 expected 的万分之一，恒为 false ⇒ 界面上
 * 「以此为准」是唯一按钮，而那条路会把错误值写成人工锚点。阈值 1000 与后端同源
 * （份 ↔ 最小单位差 10000 倍），普通漏记/尾差远小于此，不会误伤。
 *
 * 写不写仍由用户决定；主判据（no_anchor → anchor）不因此改。
 */
export function hasUnanchoredRecomputeChoice(row: DiscActionRow): boolean {
  if (row.discrepancy_type !== "no_anchor") return false;
  const expected = row.expected_value ?? 0;
  const actual = row.actual_value ?? 0;
  if (expected <= 0 || actual <= 0) return false;
  const high = Math.max(actual, expected);
  const low = Math.min(actual, expected);
  return high >= low * SHARE_SCALE_MISMATCH_RATIO;
}

/**
 * 动作 → 上抛的事件名。
 *
 * 判据与事件同源：两个宿主（差异表 / 抽屉单条执行区）都调这里，不再各写一份
 * 「什么动作发什么事件」——那种 switch 一旦分叉，表现就是「按钮说重算、实际开补录弹窗」。
 */
export function discActionEvent(
  action: DiscAction
): "supplement" | "recompute" {
  return action === "recompute" ? "recompute" : "supplement";
}

/**
 * 补录弹窗打开时默认选中的模式。
 *
 * 与 `discActionOf` 同源：`no_anchor` → 「以此为准」、`quantity` 且流水算到 ≤ 0 →
 * 「改成这个持仓」（set，含填 0 清仓），其余 → 「补一笔交易」。这行判据若在弹窗里另写一遍
 * （`discrepancy_type === "no_anchor"`），两处迟早分叉——表现是「按钮说以此为准，
 * 弹窗默认补一笔」，用户照着填就编出一笔不存在的交易。
 */
export function defaultSupplementKind(
  row: DiscActionRow | null | undefined
): "increment" | "anchor" | "set" {
  if (!row) return "increment";
  const action = discActionOf(row);
  if (action === "anchor") return "anchor";
  if (action === "set") return "set";
  return "increment";
}

/** 动作按钮文案（与判据同源，避免「按钮说补录、点了写基准」） */
export const DISC_ACTION_LABELS: Record<DiscAction, string> = {
  supplement: "补录这笔",
  anchor: "以此为准",
  recompute: "按流水重算份额",
  set: "改成账单份额"
};

/** 按钮下方的解释（一句话说清「点了会改哪一侧」，避免用户以为三个按钮是同一件事） */
export const DISC_ACTION_HINTS: Record<DiscAction, string> = {
  supplement: "补一笔漏记的买卖，会同时记流水并重算持仓",
  anchor: "把当前份额固定为基准，之后只核对新流水",
  recompute: "只改持仓、不动流水；确认这只的流水确实记得全再点",
  set: "按券商账单份额改持仓（不走流水）。若理论份额≤0，说明卖出多于买入：先到「修正数据·悬空流水」挂接已在库的卖出，或补上缺失的买入腿，别再记一笔卖出"
};
