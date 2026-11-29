import type { McpFlowRow } from "@/api/mcp";
import type { KeyedFlowRow } from "./mcpFlowTypes";

/** 流水勾选的纯逻辑：与 UI 无关，故单独放这里以便测试。
 *
 * 三条口径都是「宁可少导，不可多记」——导入是往账本里加流水，多记一笔就是
 * 用户的真实成本（持仓、成本、收益全被带偏），而漏记只需再点一次。
 */

/** 可落库 = 无错误。错误行连字段都不全，勾进去后端也只会拒。 */
export function isImportable(row: McpFlowRow): boolean {
  return !row.error;
}

/** 给每行配稳定 key。
 *
 * 上游没有流水号，同指纹多行（分笔成交）只有 `import_hash` 的 `#2`/`#3` 后缀可区分，
 * 而错误行的 `import_hash` 是空串、彼此会撞 —— 索引前缀保证整表唯一。勾选状态按
 * 这个 key 存，翻页/重排都不会错位。
 */
export function keyFlowRows(rows: McpFlowRow[]): KeyedFlowRow[] {
  return rows.map((row, index) => ({
    ...row,
    _key: `${index}:${row.import_hash}`
  }));
}

/** 默认勾选：只勾「新增」。
 *
 * 「本地已有」默认不勾 —— 同指纹或同标的同日同方向的近似金额已经记过一笔，
 * 默认勾上等于替用户决定「再记一次」，而这恰恰是最常见的重复导入事故。
 */
export function defaultCheckedKeys(rows: McpFlowRow[]): Set<string> {
  const fresh = keyFlowRows(rows).filter(
    row => isImportable(row) && !row.is_duplicate
  );
  return new Set(fresh.map(row => row._key));
}

/** 单行勾选切换（返回新 Set：Vue 的 ref 靠引用变化触发更新） */
export function toggleRowKey(
  checked: Set<string>,
  row: KeyedFlowRow
): Set<string> {
  const next = new Set(checked);
  if (next.has(row._key)) next.delete(row._key);
  else next.add(row._key);
  return next;
}

/** 本页全选 / 全不选。
 *
 * 只动本页可勾的行：跨页已选的保持不动（用户在第 1 页勾完再去第 2 页全选，
 * 不能把第 1 页的选择清掉）；错误行永远不进集合。
 */
export function togglePageKeys(
  checked: Set<string>,
  pageRows: KeyedFlowRow[],
  value: boolean
): Set<string> {
  const next = new Set(checked);
  for (const row of pageRows) {
    if (!isImportable(row)) continue;
    if (value) next.add(row._key);
    else next.delete(row._key);
  }
  return next;
}

/** 真正要提交的行：按 key 选中，并**剥掉 `_key`**。
 *
 * `_key` 是纯前端勾选用的，不属于落库契约。后端 `commit_from_preview` 目前按
 * 白名单取键、多余字段会被忽略，但那是隐式契约 —— 前端不该靠它兜着。
 */
export function pickedRows(
  rows: KeyedFlowRow[],
  checked: Set<string>
): McpFlowRow[] {
  return rows
    .filter(row => checked.has(row._key))
    .map(({ _key, ...row }) => row);
}
