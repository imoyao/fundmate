/**
 * 国家队信号订阅抽屉的类别选择纯函数（无 Vue / IO，单测直测）。
 *
 * 后端契约（`api/ntSignal.ts`）：`category_ids` 空数组 = 全部核心类。
 * UI 上「全部」也显示为全选，因此「点某一类取消它」必须把
 * 「除它外的全部核心类」写进 payload，而不是把它 push 进空数组——
 * 后者会让界面上其余 5 类全灭，表现为「点一个取消了全部」。
 */

/** UI 展示用的选中集合：空数组（后端 = 全部）展开为全部核心类。 */
export function effectiveCategoryIds(
  selected: string[],
  allIds: string[]
): string[] {
  return selected.length ? selected : allIds;
}

/**
 * 点击一个类别后的新 payload（交给 PUT 保存）。
 * - 点未选中：加入；点已选中：去掉；
 * - 不允许一个都不选：空数组会被后端当成「全部」，语义正好相反；
 * - 重新选满全部核心类 ⇒ 归一化为空数组，与默认契约一致。
 */
export function toggleCategorySelection(
  selected: string[],
  id: string,
  allIds: string[]
): string[] {
  if (!allIds.length) return selected; // 类别清单还没到，无可切换对象
  const current = effectiveCategoryIds(selected, allIds);
  const next = current.includes(id)
    ? current.filter(x => x !== id)
    : [...current, id];
  if (!next.length) return current; // 至少保留一类
  if (allIds.length && allIds.every(x => next.includes(x))) return []; // 全选 = 空
  return next;
}
