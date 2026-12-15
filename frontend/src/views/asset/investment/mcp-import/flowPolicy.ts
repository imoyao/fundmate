// 导入方式策略（账本状态 → 可选方式，纯函数便于钉住「非空账本不列期初建仓」）。
//
// 判据只在后端 flow-options：旧实现从 URL `state=empty` 猜默认方式，但对账页
// 跳转从不带这个参数，空账本默认期初建仓的分支其实是死代码。

import type { McpFlowPolicy } from "@/api/mcp";
import type { FlowMode } from "./composables/useFlowImport";

export type FlowChoices = {
  /** 只有一种合法方式时固定它（不渲染选择卡）；null = 需要用户选 */
  fixed: FlowMode | null;
  options: FlowMode[];
};

/** 策略 → 可选方式。空账本两种都给（默认期初建仓）；非空账本只有历史流水。 */
export function flowChoicesOf(policy: McpFlowPolicy): FlowChoices {
  const options = Array.from(
    new Set(
      policy.modes.filter(
        (mode): mode is FlowMode => mode === "opening" || mode === "history"
      )
    )
  );
  if (options.length <= 1) {
    return { fixed: options[0] ?? "history", options };
  }
  return { fixed: null, options };
}
