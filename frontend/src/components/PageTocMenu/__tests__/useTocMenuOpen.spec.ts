import { effectScope, nextTick, ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HOVER_CLOSE_DELAY, useTocMenuOpen } from "../useTocMenuOpen";

const pointer = (pointerType = "mouse") => ({ pointerType }) as PointerEvent;

function setup() {
  const floating = ref(false);
  const scope = effectScope();
  const menu = scope.run(() => useTocMenuOpen(floating))!;
  return { floating, menu, scope };
}

describe("useTocMenuOpen", () => {
  let ctx: ReturnType<typeof setup>;

  beforeEach(() => {
    vi.useFakeTimers();
    ctx = setup();
  });

  afterEach(() => {
    ctx.scope.stop();
    vi.useRealTimers();
  });

  it("页头内（非悬浮态）：悬停不展开，点击切换开合", () => {
    ctx.menu.onPointerEnter(pointer());
    expect(ctx.menu.open.value).toBe(false);
    ctx.menu.toggle();
    expect(ctx.menu.open.value).toBe(true);
    ctx.menu.toggle();
    expect(ctx.menu.open.value).toBe(false);
  });

  it("悬浮态：鼠标移入展开，移开延时收起；期间可取消收起", () => {
    ctx.floating.value = true;
    ctx.menu.onPointerEnter(pointer());
    expect(ctx.menu.open.value).toBe(true);

    ctx.menu.onPointerLeave(pointer());
    vi.advanceTimersByTime(HOVER_CLOSE_DELAY - 1);
    expect(ctx.menu.open.value).toBe(true);
    // 跨过间隙进入面板：pointerenter 取消待执行的收起
    ctx.menu.onPointerEnter(pointer());
    vi.advanceTimersByTime(HOVER_CLOSE_DELAY + 10);
    expect(ctx.menu.open.value).toBe(true);

    ctx.menu.onPointerLeave(pointer());
    vi.advanceTimersByTime(HOVER_CLOSE_DELAY);
    expect(ctx.menu.open.value).toBe(false);
  });

  it("悬停展开后点击 = 固定，移开不关；再次点击关闭且不被 hover 立即重开", async () => {
    ctx.floating.value = true;
    ctx.menu.onPointerEnter(pointer());
    ctx.menu.toggle();
    expect(ctx.menu.open.value).toBe(true);

    ctx.menu.onPointerLeave(pointer());
    vi.advanceTimersByTime(HOVER_CLOSE_DELAY + 10);
    expect(ctx.menu.open.value).toBe(true);

    // 指针仍在按钮上：点击收起后不得被 hover 重新打开
    ctx.menu.toggle();
    expect(ctx.menu.open.value).toBe(false);
    ctx.menu.onPointerEnter(pointer());
    expect(ctx.menu.open.value).toBe(false);

    // 真正移开再移入后恢复悬停展开
    ctx.menu.onPointerLeave(pointer());
    ctx.menu.onPointerEnter(pointer());
    expect(ctx.menu.open.value).toBe(true);
  });

  it("触屏指针不触发悬停，点击仍可打开", () => {
    ctx.floating.value = true;
    ctx.menu.onPointerEnter(pointer("touch"));
    expect(ctx.menu.open.value).toBe(false);
    ctx.menu.toggle();
    expect(ctx.menu.open.value).toBe(true);
  });

  it("滚回页头：悬停打开的收起，点击固定的保留", async () => {
    ctx.floating.value = true;
    await nextTick();
    ctx.menu.onPointerEnter(pointer());
    ctx.floating.value = false;
    await nextTick();
    expect(ctx.menu.open.value).toBe(false);

    ctx.menu.toggle();
    ctx.floating.value = true;
    await nextTick();
    ctx.floating.value = false;
    await nextTick();
    expect(ctx.menu.open.value).toBe(true);
  });

  it("关闭会清掉待执行的收起计时器（卸载后不留定时任务）", () => {
    ctx.floating.value = true;
    ctx.menu.onPointerEnter(pointer());
    ctx.menu.onPointerLeave(pointer());
    ctx.menu.close();
    expect(ctx.menu.open.value).toBe(false);
    vi.advanceTimersByTime(HOVER_CLOSE_DELAY + 10);
    expect(ctx.menu.open.value).toBe(false);
  });
});
