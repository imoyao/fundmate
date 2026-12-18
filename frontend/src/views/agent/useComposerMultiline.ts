/**
 * 输入胶囊的多行形态判定（2026-12-18 用户反馈长输入「畸变」）。
 *
 * 旧实现是「一个整圆角胶囊 + align-items:flex-end」：textarea 长高后，左右两个
 * 开关贴到胶囊底边，左上留出一大片空，Windows 原生滚动条还带上下箭头——
 * 截图里就成了圆角被切、文字被挤、按钮悬在边上的畸形框。
 *
 * 判据用 textarea 的真实高度（scrollHeight 对单行行高），不数 \n：长句自动
 * 折行也算多行，这时候切成「第 1 行纯文本 / 第 2 行工具条」的卡片布局。
 *
 * 回退带迟滞：进入多行后只要还有换行、或文字仍长（≥30 字）就保持卡片形态，
 * 避免「窄列折行→切宽→不折行→切回窄→再折行」的布局抖动。
 *
 * 抽成模块而不是留在 .vue：AgentComposer.vue 已到 393/400 行门禁边缘。
 */
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import type { Ref } from "vue";

type TextareaRef = { textarea?: HTMLTextAreaElement } | null;

export function useComposerMultiline(
  value: Ref<string>,
  taRef: Ref<TextareaRef>
) {
  const multiline = ref(false);
  let observer: ResizeObserver | null = null;

  function measure(): void {
    const ta = taRef.value?.textarea;
    if (!ta) return;
    const lineHeight = parseFloat(getComputedStyle(ta).lineHeight) || 20;
    // 单行 scrollHeight = 行高 + 上下 padding（token 是 4px×2）；留 4px 容差，
    // 免得亚像素抖动让胶囊在两态之间来回跳。
    const wraps = ta.scrollHeight > lineHeight + 12;
    const text = value.value;
    multiline.value =
      text.includes("\n") ||
      (multiline.value ? text.trim().length >= 30 : wraps);
  }

  function observe(): void {
    observer?.disconnect();
    const ta = taRef.value?.textarea;
    if (!ta || typeof ResizeObserver === "undefined") return;
    observer = new ResizeObserver(measure);
    observer.observe(ta);
    measure();
  }

  onMounted(observe);
  watch(taRef, observe);
  onBeforeUnmount(() => {
    observer?.disconnect();
    observer = null;
  });

  return { multiline };
}
