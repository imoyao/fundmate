import type { McpFlowRow } from "@/api/mcp";

/** 预览行 + 稳定 key。
 *
 * 为什么需要额外的 key：上游没有流水号，同指纹多行（分笔成交）靠 `#2`/`#3` 后缀
 * 区分，但错误行的 `import_hash` 是空串、会互相撞；索引前缀保证整表唯一。
 * 勾选状态按它以字符串存 Set，跨页翻动不会丢。
 */
export type KeyedFlowRow = McpFlowRow & { _key: string };

/** 「往哪个账本记谁家的流水」——对账结果 → 流水对话框的交接结构。
 *
 * 两处要用同一份形状（对账对话框 emit、页面持有 flowTarget），所以提到这里，
 * 避免内联结构体各写一遍、改字段时漏一边（Vue 的 v-bind 漏传 prop 是静默的）。
 */
export interface FlowTarget {
  account: { group: string; id: string; name?: string };
  ledgerId: number;
}
