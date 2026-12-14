/**
 * 「深度思考」开关的文案、映射与本地记忆（D168 修订 D145）。
 *
 * 为什么从三档下拉收成二态开关（2026-12-09 用户反馈）
 * ----------------------------------------------------
 * 上一版把 D145 的三档（auto / fast / deep）做成了一个独立于胶囊之外的 el-select：
 * 88×44、圆角 6px 的表单盒，右边是 44 高通栏胶囊，再右边是 44 正圆按钮——一行三种
 * 形状三种圆角、两套焦点环，且下拉朝上弹、盖住消息区的留白。用户的原话是「这三个
 * 一般来说不是可以在输入框里面点选深度思考、默认不勾选吗」。
 *
 * 判据：**用户在输入区要做的决策只有一个——这轮要不要它多想一会儿**。「自动」是
 * 「跟随服务端默认」的运维概念，不是用户的决策；把它摆在输入区等于让用户替运维做
 * 选择。故 UI 只留一枚芯片式开关（默认关）。
 *
 * 语义（唯一的映射口径，改档先改这里）
 * ------------------------------------
 * - 关 → `fast`（显式 `thinking=disabled`，首字约 1~2 秒）
 * - 开 → `deep`（显式 `thinking=enabled`，首字可能要 20~50 秒）
 *
 * ⚠️ **默认行为因此从 `auto` 变成 `fast`**（首字中位 27.7s → 1.5s，D145 实测）。
 * `auto` 仍在接口契约里（`AgentThinkingMode`），只是前端不再产生它——旧客户端与
 * 服务端兜底 `ARK_AGENT_THINKING` 照旧生效。关档的表达纪律由后端
 * `thinking.numeric_format_clause` 兜底（关思考时自动补数值格式约束）。
 */

import type { AgentThinkingMode } from "@/api/agent";

/** 开态说明（tooltip / aria）：说清换来什么，不写实现细节 */
export const DEEP_ON_HINT =
  "深度思考：已开启，先想再答。首字可能要 20~50 秒，适合复杂问题";

/** 关态说明：同上，强调这是「默认」而不是「关闭功能」 */
export const DEEP_OFF_HINT =
  "深度思考：已关闭（默认），直接作答，首字约 1~2 秒；复杂问题可开启";

/** 开关态 → tooltip 文案 */
export function deepThinkingHint(on: boolean): string {
  return on ? DEEP_ON_HINT : DEEP_OFF_HINT;
}

/**
 * 开关态 → 接口档位（**唯一映射**）。
 *
 * 不产生 `auto`：开关只有两态，「跟随服务端默认」没有对应的可视状态。若将来要恢复
 * 三档，改这一处 + 控件即可，接口层无需动。
 */
export function modeForDeep(on: boolean): AgentThinkingMode {
  return on ? "deep" : "fast";
}

/** 当前偏好的存储键（'1' / '0'，比 JSON 更抗手改） */
const STORAGE_KEY = "agent.deepThinking";

/** 三档时代的老键：只在读不到新键时读一次，用来迁移「上次选了深度」的用户 */
const LEGACY_KEY = "agent.thinkingMode";

/**
 * 读上次的开关态；读不到时**默认关**（= 快）。
 *
 * 迁移：老键里存 `deep` 的用户视为开，其余（auto / fast / 坏值 / 无）一律关。
 * 为什么不把老 `auto` 迁成「开」——`auto` 在旧语义下是「服务端默认（多半开思考）」，
 * 直接照搬会让默认行为不变，而本次改版的意图恰恰是把默认落到「快」。
 */
export function loadDeepThinking(): boolean {
  try {
    const raw = globalThis.localStorage.getItem(STORAGE_KEY);
    if (raw === "1") return true;
    if (raw === "0") return false;
    return globalThis.localStorage.getItem(LEGACY_KEY) === "deep";
  } catch {
    // 隐私模式 / 禁用存储：开关只是偏好，记不住不影响功能
    return false;
  }
}

/** 记下本次选择（写失败静默：偏好不该让对话失败） */
export function saveDeepThinking(on: boolean): void {
  try {
    globalThis.localStorage.setItem(STORAGE_KEY, on ? "1" : "0");
  } catch {
    // 同上：记不住就用默认值
  }
}
