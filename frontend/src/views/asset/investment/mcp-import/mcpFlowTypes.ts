import type { McpFlowRow } from "@/api/mcp";

/** 预览行 + 稳定 key。
 *
 * 为什么需要额外的 key：上游没有流水号，同指纹多行（分笔成交）靠 `#2`/`#3` 后缀
 * 区分，但错误行的 `import_hash` 是空串、会互相撞；索引前缀保证整表唯一。
 * 勾选状态按它以字符串存 Set，跨页翻动不会丢。
 */
export type KeyedFlowRow = McpFlowRow & { _key: string };
