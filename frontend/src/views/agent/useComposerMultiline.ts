/**
 * 输入胶囊的多行形态判定（2026-12-18 用户反馈长输入「畸变」）。
 *
 * 旧实现是「一个整圆角胶囊 + align-items:flex-end」：textarea 长高后，左右两个
 * 开关贴到胶囊底边，左上留出一大片空，Windows 原生滚动条还带上下箭头——
 * 截图里就成了圆角被切、文字被挤、按钮悬在边上的畸形框。
 *
 * 判据用 textarea 的真实高度（scrollHeight 对「胶囊上限行数 × 行高」），不数 \n：
 * 长句自动折行也算多行，这时候切成「第 1 行纯文本 / 第 2 行工具条」的卡片布局。
 * 2026-12-20 默认行数从 1 提到 2；**2026-12-22 又回到 1**（用户反馈「空态那个两行
 * 空框里文字偏上、和工具条不在一条线上」），判定基线**保持 2 行不变**：
 * 胶囊态本身就是允许长到 2 行的形态，第 3 行才切卡片。基线若跟着默认行数一起降到 1，
 * 输入两个字折行就会跳成 128px 的卡片（实测 150 字即触发），反而更跳。
 * 故本文件的两个常量是**两件事**：textarea 的 minRows 由 AgentComposer 传 1，
 * 这里是「胶囊最多容纳几行」，超过才换形态。
 *
 * 回退带迟滞：进入多行后只要还有换行、或文字仍长（≥30 字）就保持卡片形态，
 * 避免「窄列折行→切宽→不折行→切回窄→再折行」的布局抖动。
 *
 * ⚠️ 2026-12-20：判定只由**内容变化**驱动，刻意不用 ResizeObserver。
 * 原因：切 multiline 会把 textarea 从 flex 胶囊（宽 ~873px）换成 grid 卡片
 * （宽 ~1148px），宽度变化又改变折行与 scrollHeight，ResizeObserver 随即再次
 * 触发 measure —— 形成「尺寸→判定→改尺寸」的反馈环。语音输入法整段替换、
 * 逐字高频修正、偶发瞬时清空，正好不断制造尺寸变化，触发可见的布局闪烁，
 * 而手动输入慢且稳不复现、截图也抓不到瞬态。改为 watch(value) + nextTick：
 * 等 autosize 按新内容调好高度后量一次；布局变化不再回喂判定，环被打断。
 *
 * 抽成模块而不是留在 .vue：AgentComposer.vue 已到 393/400 行门禁边缘。
 */
import { nextTick, onBeforeUnmount, ref, watch } from "vue";
import type { Ref } from "vue";

type TextareaRef = { textarea?: HTMLTextAreaElement } | null;

/**
 * 胶囊态最多容纳的行数（超过则切卡片）。
 * ⚠️ 与 textarea 的 `minRows` **不同源**：minRows=1（空态就是单行，见 AgentComposer），
 * 本值是判定基线。两者相等曾是旧口径，会误判（见文件头）。
 */
export const CAPSULE_MAX_ROWS = 2;
/** 进入多行后保持卡片形态的最少字数（回退迟滞）。 */
export const HOLD_CHARS = 30;
/** 判定「超过默认行数」时给 scrollHeight 的容差（px），吞掉亚像素抖动。 */
export const WRAP_TOLERANCE_PX = 12;

/**
 * 纯判定：给定当前内容、实际 scrollHeight 与行高，是否该用多行卡片。
 * 抽成纯函数供 vitest 钉住迟滞语义，composable 只负责读 DOM 与调度。
 *
 * - 含换行 → 恒为多行（用户显式分行，必然是长输入）；
 * - 已在多行 → 只要还有 ≥HOLD_CHARS 字就保持（迟滞，防临界抖动）；
 * - 否则 → scrollHeight 超过「胶囊上限行数 × 行高 + 容差」才进入。
 */
export function shouldUseMultiline(
  text: string,
  scrollHeight: number,
  lineHeight: number,
  current: boolean
): boolean {
  if (text.includes("\n")) return true;
  if (current) return text.trim().length >= HOLD_CHARS;
  return scrollHeight > lineHeight * CAPSULE_MAX_ROWS + WRAP_TOLERANCE_PX;
}

export function useComposerMultiline(
  value: Ref<string>,
  taRef: Ref<TextareaRef>
) {
  const multiline = ref(false);
  let disposed = false;

  async function measure(): Promise<void> {
    // 等 autosize 依据新内容把 textarea 高度调好再量，避免读到旧高度。
    await nextTick();
    if (disposed) return;
    const ta = taRef.value?.textarea;
    if (!ta) return;
    const lineHeight = parseFloat(getComputedStyle(ta).lineHeight) || 20;
    multiline.value = shouldUseMultiline(
      value.value,
      ta.scrollHeight,
      lineHeight,
      multiline.value
    );
  }

  // 只由内容变化驱动：布局（宽度/高度）变化不再回喂判定，切断反馈环。
  watch(value, measure, { flush: "post" });
  onBeforeUnmount(() => {
    disposed = true;
  });

  return { multiline };
}
