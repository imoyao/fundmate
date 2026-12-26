import { onScopeDispose, ref, watch, type Ref } from "vue";

/**
 * PageTocMenu 面板开合状态机（2026-12-26）。
 *
 * 为什么独立成模块：`.vue` 有 400 行规模闸门（`scripts/check_vue_size.mjs`），
 * 且「悬停展开 / 点击固定 / 移开延时收起」是纯状态规则，可直接单测。
 *
 * 三条约定：
 * - 悬停只在滚动后的悬浮态（`floating`）生效；页头内仍点击展开，避免扫过页头误弹。
 * - 点击 = 固定（pinned）：悬停展开后点击不是收起而是固定，移开鼠标也不关；
 *   已固定时再点击才收起（并抑制本次 hover 重开，直到指针离开）。
 * - 移开延时关闭：按钮与面板间有 8px 间隙，指针跨间隙时 `pointerleave` 会先到；
 *   160ms 宽限等 `pointerenter` 进入面板（面板是 root 的 DOM 子节点）。
 */
export const HOVER_CLOSE_DELAY = 160;

export interface TocMenuOpenController {
  open: Ref<boolean>;
  toggle: () => void;
  close: () => void;
  onPointerEnter: (event: PointerEvent) => void;
  onPointerLeave: (event: PointerEvent) => void;
}

export function useTocMenuOpen(floating: Ref<boolean>): TocMenuOpenController {
  const open = ref(false);
  const pinned = ref(false);
  const hoverOpened = ref(false);
  let timer: ReturnType<typeof setTimeout> | null = null;
  let suppressHover = false;

  function clearTimer() {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  }

  function close() {
    clearTimer();
    open.value = false;
    pinned.value = false;
    hoverOpened.value = false;
  }

  function toggle() {
    clearTimer();
    if (pinned.value) {
      close();
      // 指针此刻仍停在触发按钮上：不抑制的话悬浮态会被 hover 立即重新打开
      if (floating.value) suppressHover = true;
      return;
    }
    if (open.value && hoverOpened.value) {
      // hover 展开状态下点击 = 固定住，避免用户「点一下想操作」反而关掉
      pinned.value = true;
      hoverOpened.value = false;
      return;
    }
    pinned.value = true;
    hoverOpened.value = false;
    open.value = true;
    suppressHover = false;
  }

  function scheduleHoverClose() {
    if (!floating.value || pinned.value || !hoverOpened.value) return;
    clearTimer();
    timer = setTimeout(() => {
      timer = null;
      if (!pinned.value && hoverOpened.value) close();
    }, HOVER_CLOSE_DELAY);
  }

  function onPointerEnter(event: PointerEvent) {
    // 触屏无悬停语义（且 pointerenter 紧跟点击，自动展开会让点击变成固定）
    if (event.pointerType === "touch") return;
    if (!floating.value || suppressHover) return;
    clearTimer();
    if (open.value) return;
    pinned.value = false;
    hoverOpened.value = true;
    open.value = true;
  }

  function onPointerLeave(event: PointerEvent) {
    if (event.pointerType === "touch") return;
    suppressHover = false;
    scheduleHoverClose();
  }

  watch(floating, isNowFloating => {
    if (isNowFloating) return;
    // 滚回页头后恢复「只能点击展开」：悬停开的浮层不留到页头外
    clearTimer();
    suppressHover = false;
    if (hoverOpened.value) close();
  });

  onScopeDispose(clearTimer);

  return { open, toggle, close, onPointerEnter, onPointerLeave };
}
