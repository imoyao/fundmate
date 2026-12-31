// 报告页的展示派生：格式化、图表 series 与「结论句」计算。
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

  /** 图表的结论句是「算出来的」而不是写死的：回撤 -32% 与 -8% 不该共用一个标题 */
  const returnHeading = computed(() => {
    const fund = navTotal.value;
    const bench = benchTotal.value;
    if (fund == null || bench == null) return "任职以来的收益与基准";
    const diff = (fund - bench) * 100;
    const verb = diff >= 0 ? "跑赢" : "跑输";
    return `任职以来${verb}基准 ${Math.abs(diff).toFixed(2)} 个百分点`;
  });

  const drawdownHeading = computed(() => {
    const dd = report.value?.drawdown;
    if (!dd || dd.max_drawdown == null) return "回撤：数据不足";
    const days =
      dd.recover_days == null ? "至今未修复" : `${dd.recover_days} 天修复`;
    return `最大回撤 ${fmt(dd.max_drawdown, 2)}%，${days}`;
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

  const timingHeading = computed(() => {
    const list = series.value?.rolling_excess || [];
    if (!list.length) return "超额什么时候出现：样本不足一年";
    const positive = list.filter(p => p[1] > 0).length;
    const ratio = Math.round((positive / list.length) * 100);
    const last = list[list.length - 1][1];
    return `近一年滚动超额 ${fmt(last, 2, true)}%，${ratio}% 的窗口跑赢基准`;
  });

  const sourceHeading = computed(() => {
    const attr = report.value?.attribution;
    if (!attr?.available) return "超额从哪里来：数据不足";
    return attr.significant
      ? `α ${fmt(attr.alpha_annual, 2)}% 且统计显著（t = ${fmt(attr.alpha_t, 2)}）`
      : `α ${fmt(attr.alpha_annual, 2)}%，但 t = ${fmt(attr.alpha_t, 2)} 不足以与运气区分`;
  });

  const alphaCaption = computed(() => {
    const attr = report.value?.attribution;
    if (!attr) return "";
    return `t = ${fmt(attr.alpha_t, 2)}${attr.significant ? " · 显著" : " · 不显著"}`;
  });

  return {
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
    returnHeading,
    drawdownHeading,
    drawdownCaption,
    timingHeading,
    sourceHeading,
    alphaCaption
  };
}
