/**
 * 自选分组排序的纯函数（可独立单测：不碰 DOM / http / Vue）。
 * 拖拽（sortablejs）与键盘重排共用同一套下标运算，保证两条路径产出同一种顺序。
 */

/**
 * 把 from 下标的元素移到 to 下标，返回新数组。
 * - 越界一律收敛到合法区间（Home/End 传 0 / total-1 即可）；
 * - **未发生移动时返回原数组引用**——调用方据此跳过落库与播报。
 */
export function moveItem<T>(list: T[], from: number, to: number): T[] {
  if (from < 0 || from >= list.length) return list;
  const target = Math.max(0, Math.min(list.length - 1, to));
  if (target === from) return list;
  const next = [...list];
  const [moved] = next.splice(from, 1);
  next.splice(target, 0, moved);
  return next;
}

/** 键盘重排的目标下标：↑/↓ 移动一位，Home/End 移到首/尾（越界由 moveItem 收敛）。 */
export function keyboardTarget(
  from: number,
  key: "up" | "down" | "home" | "end",
  total: number
): number {
  switch (key) {
    case "up":
      return from - 1;
    case "down":
      return from + 1;
    case "home":
      return 0;
    case "end":
      return total - 1;
  }
}
