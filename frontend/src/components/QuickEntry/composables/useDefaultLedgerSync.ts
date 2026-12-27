import { watch } from "vue";

/**
 * 「默认账户」的程序化写入 + 脏基线同步（2026-12-24）。
 *
 * ## 为什么需要它
 *
 * `defaultLedgerId` 是父组件决定的默认账户（手动记账页已选账户时传入）。写入方式是
 * `immediate` watcher，而它在 setup 末尾**同步执行**——也就是跑在
 * `useFormDirtySnapshot` 记基线**之后**。只写值不重记基线的话，「打开页面」本身
 * 就被判成一次改动：用户切一下操作类型 / 离开页面就被问「记账表单已填写，确定放弃吗？」，
 * 而他一个字都没填（`useOpTypeSwitch` 的注释把这种情形叫「莫名其妙的确认框」）。
 *
 * ## 口径
 *
 * - 程序化写入默认账户**不是用户输入**，写完重记基线；
 * - **只在表单仍干净时**重记：用户已经开始填了就别把基线往后挪，否则会吞掉他的输入；
 * - `apply` 里若还有异步重置（`SellForm.clearFormData` 走 `nextTick`），由重置动作
 *   自己再记一次基线（「先重置、后 markFormClean」的既有顺序要求）。
 */
export function useDefaultLedgerSync(opts: {
  /** 生效中的默认账户；不适用时返回 null（未开启「隐藏账户选择」的宿主） */
  ledgerId: () => number | null | undefined;
  /** 把默认账户写进表单，可顺带做清场等联动 */
  apply: (id: number) => void;
  isDirty: () => boolean;
  markClean: () => void;
}) {
  watch(
    opts.ledgerId,
    id => {
      if (!id) return;
      const pristine = !opts.isDirty();
      opts.apply(id);
      if (pristine) opts.markClean();
    },
    { immediate: true }
  );
}
