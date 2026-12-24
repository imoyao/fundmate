/**
 * #3864：修复路由切换后 el-scrollbar 容器滚动位置不复位/不恢复。
 *
 * 根因（Edge 实测）：真实滚动容器是 layout 的 `.el-scrollbar__wrap`，而 Vue Router 的
 * `scrollBehavior` 只操作 window/document——`window.scrollTo(0,0)` 后容器 scrollTop 纹丝
 * 不动（实测 553→553）。所以 vue-router 传给 scrollBehavior 的 `savedPosition` 恒为
 * {left:0,top:0}，既不能反映离开页位置，也恢复不了容器。
 *
 * 修法：自己按 fullPath 记容器 scrollTop。scrollBehavior 触发时容器还是旧内容、
 * scrollTop 仍是离开页位置（实测前进后保持 553），读出来存进 Map[from]，再按方向
 * 决定目标：后退/前进（savedPosition 非 null）恢复 Map[to]，普通前进置 0。
 *
 * 纯函数，便于单测；router 只负责取容器与调用。
 */

/** 兼容 fixedHeader / 非 fixedHeader 两条布局分支的滚动容器选择器 */
export const SCROLL_WRAP_SELECTOR =
  ".app-main .el-scrollbar__wrap, " +
  ".app-main-nofixed-header .el-scrollbar__wrap";

/**
 * 计算本次导航后容器应有的 scrollTop，并顺带记录离开页位置。
 *
 * @param map 全应用共享的「fullPath → scrollTop」表
 * @param fromKey 离开页 fullPath
 * @param toKey 目标页 fullPath
 * @param currentTop 容器当前 scrollTop（= 离开页位置，scrollBehavior 触发时旧内容还在）
 * @param isBackOrForward 是否浏览器后退/前进（savedPosition 非 null）
 * @returns 目标 scrollTop
 */
export function resolveScrollTop(
  map: Map<string, number>,
  fromKey: string,
  toKey: string,
  currentTop: number,
  isBackOrForward: boolean
): number {
  // 离开页位置先存下来（含 from === to 的同页 query 变化：存了再取回，等于不动）
  if (fromKey) map.set(fromKey, currentTop);
  // 后退/前进：恢复目标页上次的位置；普通导航（前进）：新页从顶部开始
  return isBackOrForward ? (map.get(toKey) ?? 0) : 0;
}

/** 取当前滚动容器（不存在返回 null，如登录页等无 layout 的场景） */
export function getScrollWrap(): HTMLElement | null {
  if (typeof document === "undefined") return null;
  return document.querySelector<HTMLElement>(SCROLL_WRAP_SELECTOR);
}

/** 轮询间隔：够快以跟上表格重渲染，又不至于空转太多 */
const POLL_INTERVAL_MS = 50;
/** 最短守候时长：实测后退后约 500ms 才发生"内容变矮 → 位置被夹回 0"，之前不算稳定 */
const MIN_HOLD_MS = 1200;
/** 过了最短守候期后，再连续这么多次（= 1 秒）稳定在目标位置才收手 */
const STABLE_TICKS = 20;
/** 最多守这么久（列表异步加载最慢也就 2~3 秒），超时放弃，不无限重试 */
const DEFAULT_TIMEOUT_MS = 3000;

/**
 * 把目标位置应用到容器，并在内容重渲染期间「守住」它。
 *
 * Edge 实测（#3864）：后退恢复时首次赋值是成功的（scrollTop=524），但 250~500ms 后
 * 列表数据重新拉取、表格行变化导致容器 scrollHeight 从 2400 缩到 1657，浏览器把
 * scrollTop 夹回 0，内容长回来也不会自己回去。所以不能「设一次就完事」：轮询若干次，
 * 只要高度够（scrollHeight - clientHeight >= target）且位置被冲掉了就再设回去，
 * 直到连续 STABLE_TICKS 次稳定在目标位置，或超时。
 *
 * 用户自己滚动（wheel / touchstart）即中止，不跟用户抢滚动条。
 */
export function applyScrollTop(
  getWrap: () => HTMLElement | null,
  target: number,
  timeoutMs: number = DEFAULT_TIMEOUT_MS
): void {
  const el = getWrap();
  if (!el) return;
  el.scrollTop = target;
  if (target <= 0) return; // 置顶一次即可，无需守

  let stable = 0;
  let aborted = false;
  const onUserScroll = () => {
    aborted = true;
  };
  const win = typeof window !== "undefined" ? window : null;
  win?.addEventListener("wheel", onUserScroll, { passive: true });
  win?.addEventListener("touchstart", onUserScroll, { passive: true });
  win?.addEventListener("pointerdown", onUserScroll, { passive: true });

  const stop = () => {
    clearInterval(timer);
    win?.removeEventListener("wheel", onUserScroll);
    win?.removeEventListener("touchstart", onUserScroll);
    win?.removeEventListener("pointerdown", onUserScroll);
  };

  const startedAt = Date.now();
  const timer = setInterval(() => {
    const again = getWrap();
    const elapsed = Date.now() - startedAt;
    if (!again || aborted || elapsed > timeoutMs) {
      stop();
      return;
    }
    const canHold = again.scrollHeight - again.clientHeight >= target;
    if (canHold && Math.abs(again.scrollTop - target) < 1) {
      stable++;
      if (elapsed >= MIN_HOLD_MS && stable >= STABLE_TICKS) stop();
      return;
    }
    stable = 0;
    if (canHold) again.scrollTop = target;
  }, POLL_INTERVAL_MS);
}

/**
 * 浏览器后退/前进（popstate）标志。
 *
 * 为什么不能只靠 scrollBehavior 的 savedPosition：hash 路由 + SPA 内导航后调
 * history.back() 时，vue-router 传给 scrollBehavior 的 savedPosition 可能为 null
 * （Edge 实测：后退被误判成前进，位置丢失）。popstate 是更可靠的"用户在走历史"信号。
 * 模块级单例，由 router 在入口注册一次监听，scrollBehavior 读取后消费。
 */
let popNavigationPending = false;

/** 注册 popstate 监听（router 初始化时调一次） */
export function installPopNavigationListener(): void {
  if (typeof window === "undefined") return;
  window.addEventListener("popstate", () => {
    popNavigationPending = true;
  });
}

/**
 * 消费"本次是否历史导航"标志：true 时清除（一次性信号）。
 * scrollBehavior 调用它决定是否恢复历史位置。
 */
export function consumePopNavigation(): boolean {
  const wasPop = popNavigationPending;
  popNavigationPending = false;
  return wasPop;
}
