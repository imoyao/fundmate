// 报告页浏览模式与交互状态（#4167，对齐 IMA design.md §2 / §3 / §10）。
//
// 纪律：
// - 滚动/spy 仍由仓内唯一引擎 usePageNav 负责，本文件只管「分页 vs 连续滚动」、
//   页签顺序、翻页、分段窗口状态，不另写滚动机制；
// - 本仓路由为 hash 模式，深链走 `?section=`（usePageNav.sectionQuery），
//   绝不写 `location.hash = '#id'`，否则会冲掉 `#/manager/<code>/report`；
// - 时间窗口按钮只做可见交易日切片（纯展示），不改后端任何数值口径。

import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch
} from "vue";
import { useRoute, useRouter } from "vue-router";

export type ReportViewMode = "paged" | "scroll";
export type ReportWindowKey = "all" | "3y" | "1y";

export interface ReportTab {
  id: string;
  name: string;
  /** 四段式 IA：结论 → 分析 → 数据 → 附录（design.md §2） */
  part: "结论" | "分析" | "数据" | "附录";
}

export const REPORT_TABS: ReportTab[] = [
  { id: "nav-verdict", name: "综合结论", part: "结论" },
  { id: "nav-return", name: "收益", part: "分析" },
  { id: "nav-drawdown", name: "回撤", part: "分析" },
  { id: "nav-timing", name: "超额时机", part: "分析" },
  { id: "nav-source", name: "超额来源", part: "数据" },
  { id: "nav-evidence", name: "证据核对", part: "数据" },
  { id: "nav-review", name: "复核与附录", part: "附录" }
];

export const REPORT_WINDOWS: Array<{ key: ReportWindowKey; label: string }> = [
  { key: "all", label: "全部" },
  { key: "3y", label: "近 3 年" },
  { key: "1y", label: "近 1 年" }
];

function tabFromSection(raw: unknown): string {
  const value = Array.isArray(raw) ? raw[0] : raw;
  if (typeof value !== "string") return "";
  const trimmed = value.trim();
  const id = trimmed.startsWith("nav-") ? trimmed : `nav-${trimmed}`;
  return REPORT_TABS.some(t => t.id === id) ? id : "";
}

/** 纯展示窗口切片：只按日期裁剪可见点，不重算任何收益/回撤/超额 */
export function sliceReportWindow<T>(
  points: Array<[string, T]> | undefined,
  windowKey: ReportWindowKey
): Array<[string, T]> {
  const list = points || [];
  if (windowKey === "all" || !list.length) return list;
  const years = windowKey === "1y" ? 1 : 3;
  const end = list[list.length - 1][0];
  const endYear = Number(end.slice(0, 4));
  if (!Number.isFinite(endYear)) return list;
  const cutoff = `${endYear - years}${end.slice(4)}`;
  const sliced = list.filter(p => p[0] >= cutoff);
  return sliced.length >= 2 ? sliced : list;
}

export function useManagerReportView(
  spyActiveId: ReturnType<typeof ref<string>>,
  goToSection: (id: string) => void
) {
  const route = useRoute();
  const router = useRouter();

  const mode = ref<ReportViewMode>("scroll");
  const windowKey = ref<ReportWindowKey>("all");
  const deepLink = tabFromSection(route.query.section);
  const activeTab = ref<string>(deepLink || REPORT_TABS[0].id);

  const activeIndex = computed(() =>
    Math.max(
      0,
      REPORT_TABS.findIndex(t => t.id === activeTab.value)
    )
  );
  const pageInfo = computed(
    () =>
      `${activeIndex.value + 1} / ${REPORT_TABS.length} · ${REPORT_TABS[activeIndex.value].name}`
  );

  // 连续滚动模式下跟随 usePageNav 的 scroll-spy 高亮；分页模式由 show() 独占
  watch(spyActiveId, id => {
    if (mode.value === "scroll" && REPORT_TABS.some(t => t.id === id)) {
      activeTab.value = id;
    }
  });

  function show(id: string, updateQuery = true) {
    if (!REPORT_TABS.some(t => t.id === id)) return;
    activeTab.value = id;
    if (updateQuery && route.query.section !== id.replace(/^nav-/, "")) {
      void router.replace({
        query: { ...route.query, section: id.replace(/^nav-/, "") }
      });
    }
  }

  function step(delta: number) {
    const next = Math.min(
      REPORT_TABS.length - 1,
      Math.max(0, activeIndex.value + delta)
    );
    if (next !== activeIndex.value) show(REPORT_TABS[next].id);
  }

  function setMode(next: ReportViewMode) {
    mode.value = next;
  }

  function onKeydown(e: KeyboardEvent) {
    if (mode.value !== "paged") return;
    const target = e.target as HTMLElement | null;
    if (
      e.altKey ||
      e.ctrlKey ||
      e.metaKey ||
      target?.tagName === "INPUT" ||
      target?.tagName === "TEXTAREA" ||
      target?.isContentEditable
    ) {
      return;
    }
    if (e.key === "ArrowRight") step(1);
    if (e.key === "ArrowLeft") step(-1);
  }

  onMounted(() => {
    window.addEventListener("keydown", onKeydown);
    // hash 路由下 ?section=xxx 直达某页，不碰 location.hash（design.md §3.2）
    if (deepLink) void nextTick(() => goToSection(deepLink));
  });
  onBeforeUnmount(() => window.removeEventListener("keydown", onKeydown));

  return {
    mode,
    windowKey,
    activeTab,
    activeIndex,
    pageInfo,
    tabs: REPORT_TABS,
    windows: REPORT_WINDOWS,
    show,
    step,
    setMode
  };
}
