/**
 * 思考档位的展示文案与本地记忆（D145）。
 *
 * 为什么单独一个文件：档位本身是**接口契约**（`api/agent.ts` 的 AgentThinkingMode），
 * 但「档位叫什么」「怎么解释」「用户上次选的是哪个」是**展示层的事**——
 * 放在视图目录里，别塞进 api 层（api 层不关心用户怎么称呼它）。
 *
 * 为什么记忆到 localStorage：档位是**逐轮**选择的，但用户不该每开一次页面
 * 都重选一遍（他多半知道自己这轮想要快还是想要细）。记的是「上次的选择」，
 * 每轮仍可改，且随时能改回「自动」。
 */

import type { AgentThinkingMode } from "@/api/agent";

/** 三档的展示顺序（自动在前：它是缺省态，也是「不选」的那一档） */
export const THINKING_MODES: readonly AgentThinkingMode[] = [
  "auto",
  "fast",
  "deep"
];

/** 档位短名（控件上显示的那几个字） */
export const THINKING_LABELS: Record<AgentThinkingMode, string> = {
  auto: "自动",
  fast: "快速",
  deep: "深度"
};

/** 档位解释（tooltip / aria 说明）：说清「换来什么」，不写实现细节 */
export const THINKING_HINTS: Record<AgentThinkingMode, string> = {
  auto: "自动：跟随服务端默认（复杂问题会先思考，答得细但慢）",
  fast: "快速：关闭思考，首字更快（约 1~2 秒），复杂问题可能答得糙",
  deep: "深度：开启思考，先想再答，首字可能需要 20~50 秒"
};

const STORAGE_KEY = "agent.thinkingMode";

/** 读上次选择；读不到 / 值不认识时回「自动」（不猜、不报错） */
export function loadThinkingMode(): AgentThinkingMode {
  try {
    const raw = globalThis.localStorage.getItem(STORAGE_KEY);
    return THINKING_MODES.includes(raw as AgentThinkingMode)
      ? (raw as AgentThinkingMode)
      : "auto";
  } catch {
    // 隐私模式 / 禁用存储：档位只是偏好，记不住不影响功能
    return "auto";
  }
}

/** 记下本次选择（写失败静默：偏好不该让对话失败） */
export function saveThinkingMode(mode: AgentThinkingMode): void {
  try {
    globalThis.localStorage.setItem(STORAGE_KEY, mode);
  } catch {
    // 同上：记不住就用默认值
  }
}
