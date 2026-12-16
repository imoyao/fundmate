/**
 * 错误行补录出口的纯口径（P4 §2.3，docs/design/import-ui-unification.md）。
 *
 * 组件内的 `copyRaw` 只负责剪贴板与消息提示；文本构造抽在这里，让「复制出来
 * 长什么样」能被 node 环境的 vitest 直接钉住（仓库 vitest 无 DOM、无
 * @vue/test-utils，见 watchlist/__tests__/quickTypeModel.spec.ts 的约定说明）。
 */

export type RawEntry = { label: string; value: string };

/**
 * 上游原始数据 → TSV 文本（`键\t值` 每行一条）。
 *
 * 返回 null 表示没有可复制内容（组件据此提示，而不是复制出空串让用户
 * 以为复制成功）。TSV 而非 JSON：目标场景是贴进 Excel / 备注里肉眼核对。
 */
export function buildRawCopyText(entries: RawEntry[]): string | null {
  if (!entries.length) return null;
  return entries.map(item => `${item.label}\t${item.value}`).join("\n");
}
