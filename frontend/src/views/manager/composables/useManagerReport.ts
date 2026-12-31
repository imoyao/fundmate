// 报告页的展示派生：格式化与图表 series；页头标题/小结/读图文案由后端 report_copy 单一来源提供。
// 独立成 composable 的原因：这些派生只依赖 (report, series) 两个只读 ref，
// 与路由/权限/加载状态无关，既不撑大页面文件，也能单独测。

import { computed, type Ref } from "vue";
import type {
  ManagerConclusionRule,
  ManagerDeepAnalysisResult,
  ManagerSeriesResult
} from "@/api/products";
import type { ReportSeries } from "../components/reportSeries";

export function fmt(
  v: number | null | undefined,
  digits = 2,
  signed = false
): string {
  if (v == null || Number.isNaN(v)) return "—";
  const text = v.toFixed(digits);
  return signed && v > 0 ? `+${text}` : text;
}

/** 累计指数 → 涨跌幅百分数。唯一允许的前端换算：指数是 1.05 还是 +5% 属展示 */
export function pctPoint(v: number | null): string {
  if (v == null) return "—";
  return ((v - 1) * 100).toFixed(2);
}

export function excessColor(v: number | null): string {
  if (v == null) return "var(--text-tertiary-ink)";
  return v >= 0 ? "var(--color-rise-ink)" : "var(--color-fall-ink)";
}

export function ruleClass(rule: ManagerConclusionRule): string {
  if (!rule.available) return "is-na";
  return rule.passed ? "is-pass" : "is-miss";
}

/** `[日期, 值]` → 图表的 categories + data，两者都用同一份日期序 */
function split(points: Array<[string, number]> | undefined) {
  return {
    cats: (points || []).map(p => p[0]),
    data: (points || []).map(p => p[1])
  };
}

export function useManagerReportPresentation(
  report: Ref<ManagerDeepAnalysisResult | null>,
  series: Ref<ManagerSeriesResult | null>
) {
  /** 与单文件 HTML 共享的页面文案（后端 manager_report_copy 派生） */
  const reportCopy = computed(() => series.value?.report_copy);

  const navTotal = computed(() => {
    const list = series.value?.nav;
    return list && list.length ? list[list.length - 1][1] : null;
  });
  const benchTotal = computed(() => {
    const list = series.value?.bench;
    return list && list.length ? list[list.length - 1][1] : null;
  });

  const navCats = computed(() => split(series.value?.nav).cats);
  const navSeries = computed<ReportSeries[]>(() => {
    const nav = split(series.value?.nav);
    const bench = new Map(series.value?.bench || []);
    return [
      { name: "本基金", data: nav.data, colorVar: "--brand-600" },
      {
        name:
          series.value?.benchmark?.label ||
          series.value?.benchmark?.code ||
          "基准",
        // 基准按「本基金的交易日」对齐：两边节假日不同，各画各的会让人以为基准多了几天
        data: nav.cats.map(d => bench.get(d) ?? null),
        colorVar: "--text-tertiary",
        dashed: true
      }
    ];
  });

  const ddCats = computed(() => split(series.value?.drawdown).cats);
  const ddSeries = computed<ReportSeries[]>(() => [
    {
      name: "回撤",
      data: split(series.value?.drawdown).data,
      colorVar: "--color-fall",
      area: true
    }
  ]);

  const rollingCats = computed(() => split(series.value?.rolling_excess).cats);
  const rollingSeries = computed<ReportSeries[]>(() => [
    {
      name: "滚动一年超额",
      data: split(series.value?.rolling_excess).data,
      colorBySign: true
    }
  ]);

  const annualCats = computed(() =>
    (series.value?.annual || []).map(r => String(r.year))
  );
  const annualSeries = computed<ReportSeries[]>(() => [
    {
      name: "本基金",
      data: (series.value?.annual || []).map(r => r.fund),
      kind: "bar",
      colorVar: "--brand-600"
    },
    {
      name: "基准",
      data: (series.value?.annual || []).map(r => r.bench),
      kind: "bar",
      colorVar: "--text-tertiary"
    }
  ]);

  const betaRows = computed(() => {
    const betas = report.value?.attribution.betas || {};
    const ts = report.value?.attribution.t_stats || {};
    const labels: Record<string, string> = {
      market: "市场整体",
      style: "成长风格（相对价值）",
      size: "小盘风格（相对大盘）"
    };
    return Object.keys(betas).map(key => ({
      key,
      label: labels[key] || key,
      beta: betas[key],
      t: ts[key] ?? null
    }));
  });

  const drawdownCaption = computed(() => {
    const dd = report.value?.drawdown;
    if (!dd) return "";
    const parts = [];
    if (dd.peak_date) parts.push(`高点 ${dd.peak_date}`);
    if (dd.trough_date) parts.push(`低点 ${dd.trough_date}`);
    if (dd.current_drawdown != null)
      parts.push(`当前距高点 ${fmt(dd.current_drawdown, 2)}%`);
    return parts.join(" · ");
  });

  const alphaCaption = computed(() => {
    const attr = report.value?.attribution;
    if (!attr) return "";
    return `t = ${fmt(attr.alpha_t, 2)}${attr.significant ? " · 显著" : " · 不显著"}`;
  });

  return {
    reportCopy,
    navTotal,
    benchTotal,
    navCats,
    navSeries,
    ddCats,
    ddSeries,
    rollingCats,
    rollingSeries,
    annualCats,
    annualSeries,
    betaRows,
    drawdownCaption,
    alphaCaption
  };
}
