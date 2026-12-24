/**
 * 探市页的档位切换（#980 拆分自 views/explore/index.vue）。
 *
 * 五档（概览 / 深度 / 国家队ETF / 基金池优选 / 黑马候选）与 `?view=` 查询参数双向同步。这里的规则本身是
 * 纯映射，抽出来后可以逐条断言：未知 `?view=` 值要落回概览、←/→ 要循环、
 * Home/End 要跳首尾。
 *
 * 2026-12-15：原「行业情绪」一级 tab 撤销，内容并入深度档；旧链接
 * `?view=emotion` 仍要可用，故在这里回落到 detail（页面再滚动定位到该区块）。
 */

import type { RouteLocationNormalizedLoaded, Router } from "vue-router";
import { computed, ref, watch } from "vue";

export type PanelKey =
  "overview" | "detail" | "etf" | "fundpool" | "blackhorse";

/** 档位顺序即 Tab 顺序，也决定 ←/→ 的循环方向 */
export const PANEL_TABS: Array<{ key: PanelKey; label: string }> = [
  { key: "overview", label: "概览" },
  { key: "detail", label: "深度" },
  { key: "etf", label: "国家队ETF" },
  { key: "fundpool", label: "优选基金池" },
  { key: "blackhorse", label: "黑马候选" }
];

/** 每个档位给一句「这档在讲什么」，渲染在 Tab 右侧 */
export const PANEL_HINTS: Record<PanelKey, string> = {
  overview: "一屏看懂市场冷热，并建立自己的观察列表",
  detail: "行业拥挤度、恐贪快照、趋势与全部指标明细",
  etf: "追踪「汪汪队」宽基ETF的每日份额变化与净申赎（全市场份额口径，非官方持仓）",
  fundpool: "全市场客观榜单交叉呈现，切榜即切列，仅供查看",
  blackhorse: "按任期年化回报发现中小规模基金的优秀经理，季度刷新、仅供查看"
};

/**
 * `?view=` → 档位。
 *
 * 任何不认识的值（含 `undefined` / 数组 / 空串）都落回概览：URL 是用户可改的，
 * 这里不做白屏式的报错，而是给一个确定可用的默认档。
 */
export function normalizePanel(raw: unknown): PanelKey {
  if (raw === "detail") return "detail";
  // 旧「行业情绪」tab 已并入深度档：老链接不能白屏，落到深度再看定位。
  if (raw === "emotion") return "detail";
  if (raw === "etf") return "etf";
  if (raw === "fundpool") return "fundpool";
  if (raw === "blackhorse") return "blackhorse";
  return "overview";
}

/**
 * `?focus=` → 深度档内的区块锚点（2026-12-16 场景融合）。
 *
 * 背景：系统侧（自选/产品页）需要一点直达探市的具体区块，而非甩到页面顶部。
 * 探市现只有两个可定位区块，都在深度档；focus 值用短语义名而非 DOM id，
 * 避免把内部 id 泄漏到 URL。未知值返回 null（URL 用户可改，不报错不白屏）。
 */
export type FocusKey = "emotion" | "asset";
export type FocusTarget = { panel: PanelKey; anchorId: string };

export const FOCUS_ANCHORS: Record<FocusKey, FocusTarget> = {
  emotion: { panel: "detail", anchorId: "industry-emotion-anchor" },
  asset: { panel: "detail", anchorId: "asset-overview-anchor" }
};

export function resolveFocus(raw: unknown): FocusTarget | null {
  if (raw === "emotion") return FOCUS_ANCHORS.emotion;
  if (raw === "asset") return FOCUS_ANCHORS.asset;
  return null;
}

/**
 * 键盘事件 → 目标 Tab 下标；不处理的键返回 -1。
 *
 * ←/→ 循环（首项左键到末项、末项右键到首项），Home/End 直达首尾。
 * Enter / Space 刻意不处理：`<button>` 原生 click 已经触发切换，再绑会切两次。
 */
export function nextTabIndex(
  key: string,
  index: number,
  length: number
): number {
  const last = length - 1;
  switch (key) {
    case "ArrowRight":
      return index === last ? 0 : index + 1;
    case "ArrowLeft":
      return index === 0 ? last : index - 1;
    case "Home":
      return 0;
    case "End":
      return last;
    default:
      return -1;
  }
}

export function usePanelSwitch(options: {
  route: RouteLocationNormalizedLoaded;
  router: Router;
}) {
  const { route, router } = options;

  const activePanel = ref<PanelKey>(normalizePanel(route.query.view));
  const activeHint = computed(() => PANEL_HINTS[activePanel.value]);

  // URL 变化（含 /temperature 重定向过来、浏览器前进后退）时同步档位
  watch(
    () => route.query.view,
    raw => {
      activePanel.value = normalizePanel(raw);
    }
  );

  const switchPanel = (key: PanelKey) => {
    activePanel.value = key;
    // replace 而非 push：切换档位不应污染历史栈，避免返回键在档位间循环
    router.replace({
      path: "/explore",
      query: key === "overview" ? {} : { view: key }
    });
  };

  return { activePanel, activeHint, switchPanel };
}
