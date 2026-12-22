/**
 * #3864：el-scrollbar 容器滚动恢复回归网。
 *
 * 两层：纯函数 resolveScrollTop 的行为（前进置 0 / 后退恢复 / 存离开页位置），
 * 以及 router 接线（scrollBehavior 真的操作容器、不再依赖 window.scrollTo）。
 */
import { describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import {
  applyScrollTop,
  consumePopNavigation,
  installPopNavigationListener,
  resolveScrollTop,
  SCROLL_WRAP_SELECTOR
} from "../scrollRestore";

describe("#3864 resolveScrollTop 纯函数", () => {
  it("普通前进：目标置 0，但先记下离开页位置", () => {
    const map = new Map<string, number>();
    const target = resolveScrollTop(
      map,
      "/transactions",
      "/welcome",
      553,
      false
    );
    expect(target).toBe(0);
    expect(map.get("/transactions")).toBe(553);
  });

  it("后退：恢复目标页上次的位置", () => {
    const map = new Map<string, number>([["/transactions", 553]]);
    const target = resolveScrollTop(
      map,
      "/welcome",
      "/transactions",
      200,
      true
    );
    expect(target).toBe(553);
    expect(map.get("/welcome")).toBe(200); // 离开页位置也记下
  });

  it("前进到没有历史的页：回落 0（不报错）", () => {
    const map = new Map<string, number>();
    expect(resolveScrollTop(map, "/a", "/b", 100, true)).toBe(0);
  });

  it("同页 query 变化：存了再取回，滚动位置保持", () => {
    const map = new Map<string, number>([["/list?page=1", 400]]);
    const target = resolveScrollTop(
      map,
      "/list?page=1",
      "/list?page=2",
      400,
      true
    );
    expect(map.get("/list?page=1")).toBe(400);
    expect(target).toBe(0); // page=2 无历史 → 0（新页语义）
  });
});

describe("#3864 容器选择器与 router 接线", () => {
  const routerSrc = readFileSync(resolve(__dirname, "../index.ts"), "utf8");

  it("选择器指向真容器 .el-scrollbar__wrap，兼容两种布局分支", () => {
    expect(SCROLL_WRAP_SELECTOR).toContain(".el-scrollbar__wrap");
    expect(SCROLL_WRAP_SELECTOR).toContain("app-main");
    expect(SCROLL_WRAP_SELECTOR).toContain("app-main-nofixed-header");
  });

  it("scrollBehavior 操作容器 scrollTop，不再依赖 window.scrollTo", () => {
    expect(routerSrc).toContain("getScrollWrap");
    expect(routerSrc).toContain("applyScrollTop(");
    expect(routerSrc).toContain("resolveScrollTop(");
    expect(routerSrc).toContain("savedPosition != null");
    // 旧的坏实现（return savedPosition / window 滚动）已移除
    expect(routerSrc).not.toContain("return savedPosition;");
    expect(routerSrc).not.toContain("document.documentElement.scrollTop");
  });

  it("兑现 Promise 避免导航悬挂，且不返回位置让 vue-router 再动滚动", () => {
    expect(routerSrc).toContain("resolve(undefined)");
    expect(routerSrc).toContain("nextTick");
    expect(routerSrc).not.toContain("resolve({ left: 0, top: 0 })");
  });

  it("用 popstate 标志判断历史导航（hash 路由 savedPosition 不可靠）", () => {
    expect(routerSrc).toContain("installPopNavigationListener()");
    expect(routerSrc).toContain(
      "consumePopNavigation() || savedPosition != null"
    );
  });
});

describe("#3864 applyScrollTop 守住位置（重渲染不丢）", () => {
  /** 带 clamp 语义的假容器：scrollTop 写入会被夹到 [0, scrollHeight - clientHeight] */
  function makeWrap(scrollHeight: number, clientHeight = 800, top = 0) {
    let value = top;
    const el = {
      scrollHeight,
      clientHeight,
      get scrollTop() {
        return value;
      },
      set scrollTop(v: number) {
        value = Math.max(0, Math.min(v, el.scrollHeight - el.clientHeight));
      }
    };
    el.scrollTop = top;
    return el;
  }

  it("target=0 只设一次，不启动轮询", () => {
    vi.useFakeTimers();
    const el = makeWrap(3000);
    applyScrollTop(() => el as unknown as HTMLElement, 0);
    expect(el.scrollTop).toBe(0);
    expect(vi.getTimerCount()).toBe(0);
    vi.useRealTimers();
  });

  it("重渲染把 scrollTop 冲回 0 后会再设回去，稳定足够久后自动停", () => {
    vi.useFakeTimers();
    const el = makeWrap(3000);
    applyScrollTop(() => el as unknown as HTMLElement, 524);
    expect(el.scrollTop).toBe(524);
    // Edge 实测：约 300~500ms 后表格重渲染、内容变矮 → 浏览器把 scrollTop 夹回 0
    vi.advanceTimersByTime(400);
    el.scrollHeight = 1657;
    el.scrollTop = 0;
    vi.advanceTimersByTime(50);
    expect(el.scrollTop).toBe(524); // 守回来了
    // 内容长回来并保持稳定 → 过了最短守候期 + 连续稳定后停止轮询
    el.scrollHeight = 2400;
    vi.advanceTimersByTime(2600);
    expect(el.scrollTop).toBe(524);
    expect(vi.getTimerCount()).toBe(0);
    vi.useRealTimers();
  });

  it("高度不够时不硬设（写了也会被夹成 0），等长高后再设", () => {
    vi.useFakeTimers();
    const el = makeWrap(900); // 只比视口高 100，容不下 524
    applyScrollTop(() => el as unknown as HTMLElement, 524);
    expect(el.scrollTop).toBe(100); // 被 clamp
    vi.advanceTimersByTime(200);
    expect(el.scrollTop).toBe(100); // 高度不够，不白费力气
    el.scrollHeight = 3000; // 列表数据加载完
    vi.advanceTimersByTime(50);
    expect(el.scrollTop).toBe(524);
    vi.useRealTimers();
  });

  it("用户主动滚动（wheel）后停止守位置，不跟用户抢滚动条", () => {
    vi.useFakeTimers();
    const handlers: Record<string, () => void> = {};
    vi.stubGlobal("window", {
      addEventListener: (evt: string, fn: () => void) => {
        handlers[evt] = fn;
      },
      removeEventListener: (evt: string) => {
        delete handlers[evt];
      }
    });
    const el = makeWrap(3000);
    applyScrollTop(() => el as unknown as HTMLElement, 524);
    expect(handlers.wheel).toBeTypeOf("function");
    handlers.wheel(); // 用户滚了一下
    el.scrollTop = 100;
    vi.advanceTimersByTime(300);
    expect(el.scrollTop).toBe(100); // 不再往回拽
    expect(vi.getTimerCount()).toBe(0);
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });
});

describe("#3864 popstate 标志（一次性信号）", () => {
  it("未注册/未触发时消费为 false", () => {
    expect(consumePopNavigation()).toBe(false);
  });

  it("popstate 触发后消费一次为 true，再消费为 false", () => {
    // node 测试环境无 window：造一个最小假 window 捕获监听回调
    let onPop: (() => void) | undefined;
    vi.stubGlobal("window", {
      addEventListener: (evt: string, fn: () => void) => {
        if (evt === "popstate") onPop = fn;
      }
    });
    installPopNavigationListener();
    expect(onPop).toBeTypeOf("function");
    onPop!(); // 模拟浏览器后退事件
    expect(consumePopNavigation()).toBe(true);
    expect(consumePopNavigation()).toBe(false); // 一次性信号已消费
    vi.unstubAllGlobals();
  });
});
