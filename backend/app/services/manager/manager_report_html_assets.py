# -*- coding: utf-8 -*-
"""单文件经理深度报告的内联样式与浏览器端图表脚本（#4154）。

这些资产**只服务单文件 HTML 交付物**，与 Vue 在线页互不影响：

- 导出钉亮色（`color-scheme: light`），在线页随主题切换（设计稿 §9.8）；
- 字体只用系统栈，绝不引 Google Fonts / CDN，保证零外链、双击即看；
- ECharts 统一 `renderer: 'svg'`（设计稿 §9.5）：屏幕态保留 tooltip / 图例 /
  缩放，打印态靠 `@media print` 与 `resize()` 降级为矢量静态定稿；
- 打印样式四件套（设计稿 §4.5）：保留色块、图表与表格防拦腰截断、
  隐藏交互控件、`@page` 页眉页脚与页码。
"""

from __future__ import annotations

from pathlib import Path

#: ECharts 发行包的 pinned 副本，与 `frontend/package.json` 的 echarts 版本一致。
_ECHARTS_VENDOR = Path(__file__).resolve().parents[2] / 'assets' / 'echarts.min.js'


def load_echarts_source() -> str:
    """读取内联 ECharts 源码；缺失时 fail-loud，不降级为 CDN 外链。"""
    if not _ECHARTS_VENDOR.is_file():
        raise FileNotFoundError(f'单文件报告缺少内联 ECharts 资产：{_ECHARTS_VENDOR}')
    return _ECHARTS_VENDOR.read_text(encoding='utf-8').replace('</script', '<\\/script')


REPORT_CSS = r"""
:root{
  color-scheme:light;
  --ground:#fbf8f2; --paper:#fffdf9; --ink:#1e2430; --ink2:#4b5261; --muted:#8a8f99;
  --line:#e9e2d4; --line2:#f1ebe0; --brand-700:#e34f38; --brand-ink:#b8361f; --brand-100:#fff5f3;
  --up:#d23a3a; --down:#16884a; --series-1:#e34f38; --series-2:#2a78d6; --series-3:#8d8a83;
  --serif:"Songti SC","STSong","Noto Serif SC",Georgia,serif;
  --sans:"PingFang SC","Microsoft YaHei","Noto Sans SC",system-ui,sans-serif;
  --mono:ui-monospace,"SFMono-Regular",Menlo,Consolas,monospace;
}
*{box-sizing:border-box}
html,body{background:var(--ground);color:var(--ink)}
body{font-family:var(--sans);font-size:15px;line-height:1.78;margin:0;padding:0 20px 64px}
.wrap{max-width:1120px;margin:0 auto}
h1,h2,h3{font-family:var(--serif);margin:0;color:var(--ink);text-wrap:balance}
h1{font-size:clamp(28px,4.4vw,44px);font-weight:900;line-height:1.25}
h2{font-size:clamp(21px,2.6vw,27px);font-weight:900;line-height:1.35}
p{margin:0 0 14px}
.num,.mono{font-family:var(--mono);font-variant-numeric:tabular-nums}
.up{color:var(--up)} .down{color:var(--down)}
.mast{padding-block:40px 26px;border-bottom:1px solid var(--line)}
.eyebrow{font-size:12.5px;letter-spacing:.14em;color:var(--brand-ink);font-weight:700}
.mast .sub{color:var(--ink2);font-size:15.5px;margin:8px 0 0}
.meta{display:flex;flex-wrap:wrap;gap:8px 18px;font-size:12.5px;color:var(--muted);margin-top:10px}
.meta b{color:var(--ink2);font-weight:600}
.toolbar{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}
.toolbar button{font-family:var(--sans);font-size:13px;font-weight:600;color:#fff;background:var(--brand-700);
  border:1px solid var(--brand-700);border-radius:6px;padding:7px 14px;cursor:pointer}
.toolbar button.secondary{color:var(--brand-ink);background:var(--brand-100)}
nav.toc{position:sticky;top:0;z-index:5;background:rgba(251,248,242,.94);backdrop-filter:blur(6px);
  border-bottom:1px solid var(--line);margin-inline:-20px;padding:8px 20px}
nav.toc a{font-size:13px;color:var(--ink2);text-decoration:none;margin-right:18px;padding:3px 0;
  border-bottom:2px solid transparent}
nav.toc a:hover,nav.toc a:focus-visible{color:var(--brand-ink);border-color:var(--brand-700)}
section{padding-block:40px 8px;border-bottom:1px solid var(--line2)}
.sec-tag{font-size:12px;letter-spacing:.12em;color:var(--muted);font-weight:700;margin:0 0 6px}
.verdict{background:var(--paper);border:1px solid var(--line);border-left:4px solid var(--brand-700);
  border-radius:12px;padding:22px clamp(18px,3vw,30px);margin-top:18px}
.verdict .stamp{font-family:var(--serif);font-size:19px;font-weight:900;color:var(--brand-ink);margin-bottom:10px}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:16px 0}
.kpi{background:#fffefb;border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.kpi .k{font-size:12px;color:var(--muted)}
.kpi .v{font-family:var(--mono);font-size:22px;font-weight:600;line-height:1.35}
.kpi .s{font-size:11.5px;color:var(--ink2)}
@media(max-width:860px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:420px){.kpis{grid-template-columns:1fr}}
.panel{background:var(--paper);border:1px solid var(--line);border-radius:12px;padding:16px;margin:14px 0}
.panel .ph{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 14px;margin-bottom:8px}
.panel .pt{font-weight:700;font-size:14.5px}
.panel .pn{font-size:12px;color:var(--muted)}
.chart{width:100%;height:300px}
.chart.tall{height:340px}.chart.short{height:230px}
.cap{font-size:12.5px;color:var(--ink2);margin:8px 0 0}
table{width:100%;border-collapse:collapse;font-size:13px;margin-top:10px}
th,td{padding:7px 10px;border-bottom:1px solid var(--line2);text-align:left}
th{color:var(--muted);font-weight:600;font-size:12px}
td.n,th.n{text-align:right;font-family:var(--mono);font-variant-numeric:tabular-nums}
.quad{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
.quad-cell{background:#fffefb;border:1px solid var(--line);border-radius:10px;padding:12px;display:grid;gap:2px}
.quad-label{font-size:12px;color:var(--muted)}
.quad-value{font-family:var(--mono);font-size:20px;font-weight:600}
.quad-meta{font-size:11.5px;color:var(--ink2)}
.narrative{border-left:3px solid var(--brand-700);background:var(--brand-100);border-radius:0 8px 8px 0;
  padding:12px 16px;margin:14px 0}
.narrative .badge{display:inline-block;font-size:11px;font-weight:700;color:var(--brand-ink);
  letter-spacing:.06em;margin-bottom:6px}
.narrative p{margin:0 0 8px;font-size:14px}
.narrative ul{margin:0;padding-left:1.2em;font-size:13.5px}
.review{list-style:none;padding:0;margin:0}
.review li{display:grid;gap:4px;padding:10px 0;border-bottom:1px solid var(--line2);font-size:13.5px;color:var(--ink2)}
.review li b{color:var(--ink);font-size:14px}
.review .gap{padding-left:14px;font-size:12.5px;color:var(--muted)}
.foot{padding-top:28px;font-size:12.5px;line-height:1.8;color:var(--muted)}
.foot h3{font-size:15px;color:var(--ink);margin-bottom:10px}
.foot ul{padding-left:1.1em;margin:0}
.foot .note{margin-top:14px;color:var(--brand-ink);font-weight:600}
@page{size:A4;margin:16mm 14mm 18mm;
  @top-right{content:"基金经理深度报告 · 离线定稿";font-family:var(--sans);font-size:9px;color:var(--muted)}
  @bottom-right{content:counter(page)" / "counter(pages);font-family:var(--mono);font-size:9px;color:var(--muted)}
}
@media print{
  html,body{background:#fff;-webkit-print-color-adjust:exact;print-color-adjust:exact}
  body{padding:0;font-size:11.5pt}
  .wrap{max-width:none}
  .toolbar,nav.toc{display:none!important}
  .mast,.verdict,.panel,.kpi,section,.quad-cell,.narrative,table,.chart{break-inside:avoid;page-break-inside:avoid}
  section{padding-block:18px 4px}
  .chart{height:240px}
}
"""


REPORT_SCRIPT = r"""
(function () {
  var raw = document.getElementById('__MANAGER_REPORT_DATA__');
  if (!raw || typeof echarts === 'undefined') return;
  var data;
  try { data = JSON.parse(raw.textContent); } catch (e) { return; }
  var palette = ['#e34f38', '#2a78d6', '#8d8a83'];
  var charts = [];
  var baseText = { color: '#4b5261', fontFamily: 'sans-serif', fontSize: 11 };
  var axisLine = { lineStyle: { color: '#e9e2d4' } };
  var splitLine = { lineStyle: { color: '#f1ebe0' } };

  function commonGrid() {
    return { left: 52, right: 62, top: 34, bottom: 30, containLabel: true };
  }

  function initChart(id, option) {
    var el = document.getElementById(id);
    if (!el) return;
    var chart = echarts.init(el, null, { renderer: 'svg' });
    chart.setOption(option);
    charts.push(chart);
  }

  function datePairs(rows) {
    return (rows || []).map(function (r) { return [r[0], r[1]]; });
  }

  function lastValue(rows) {
    if (!rows || !rows.length) return null;
    return rows[rows.length - 1][1];
  }

  var nav = data.series && data.series.nav;
  var bench = data.series && data.series.bench;
  if (nav && nav.length) {
    var endLabel = {
      show: true, position: 'end', distance: 6, color: '#b8361f',
      fontFamily: 'monospace', fontSize: 11, fontWeight: 600,
      backgroundColor: 'rgba(255,253,249,0.92)', padding: [1, 3],
      formatter: function (p) { return p.value != null ? Number(p.value).toFixed(2) : ''; }
    };
    initChart('chart-nav', {
      animation: false,
      grid: commonGrid(),
      legend: { top: 0, textStyle: baseText },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', axisLabel: baseText, axisLine: axisLine },
      yAxis: { type: 'value', scale: true, axisLabel: baseText, splitLine: splitLine },
      series: [
        { name: '累计净值', type: 'line', showSymbol: false, data: datePairs(nav),
          lineStyle: { color: palette[0], width: 2 }, itemStyle: { color: palette[0] },
          endLabel: endLabel },
        { name: '比较基准', type: 'line', showSymbol: false, data: datePairs(bench),
          lineStyle: { color: palette[1], width: 1.6 }, itemStyle: { color: palette[1] },
          endLabel: { show: false } }
      ]
    });
  }

  var dd = data.series && data.series.drawdown;
  if (dd && dd.length) {
    initChart('chart-drawdown', {
      animation: false,
      grid: commonGrid(),
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', axisLabel: baseText, axisLine: axisLine },
      yAxis: { type: 'value', max: 0, axisLabel: Object.assign({}, baseText, { formatter: '{value}%' }),
        splitLine: splitLine },
      series: [{ name: '回撤', type: 'line', showSymbol: false, data: datePairs(dd),
        lineStyle: { color: '#16884a', width: 1.5 },
        areaStyle: { color: 'rgba(22,136,74,0.16)' },
        endLabel: { show: true, position: 'end', color: '#16884a', fontFamily: 'monospace',
          fontSize: 11, formatter: function (p) { return p.value != null ? Number(p.value).toFixed(2) + '%' : ''; } } }]
    });
  }

  var rolling = data.series && data.series.rolling_excess;
  if (rolling && rolling.length) {
    initChart('chart-rolling', {
      animation: false,
      grid: commonGrid(),
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', axisLabel: baseText, axisLine: axisLine },
      yAxis: { type: 'value', axisLabel: Object.assign({}, baseText, { formatter: '{value}%' }),
        splitLine: splitLine },
      series: [{ name: '滚动一年超额', type: 'line', showSymbol: false, data: datePairs(rolling),
        lineStyle: { color: palette[0], width: 1.6 }, itemStyle: { color: palette[0] },
        markLine: { silent: true, symbol: 'none', lineStyle: { color: '#8d8a83', type: 'dashed' },
          data: [{ yAxis: 0 }] } }]
    });
  }

  var annual = data.series && data.series.annual;
  if (annual && annual.length) {
    initChart('chart-annual', {
      animation: false,
      grid: commonGrid(),
      legend: { top: 0, textStyle: baseText },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: annual.map(function (r) { return String(r.year); }),
        axisLabel: baseText, axisLine: axisLine },
      yAxis: { type: 'value', axisLabel: Object.assign({}, baseText, { formatter: '{value}%' }),
        splitLine: splitLine },
      series: [
        { name: '基金', type: 'bar', data: annual.map(function (r) { return r.fund; }),
          itemStyle: { color: palette[0] }, label: { show: true, position: 'top', fontSize: 10,
            formatter: function (p) { return p.value != null ? Number(p.value).toFixed(1) : ''; } } },
        { name: '基准', type: 'bar', data: annual.map(function (r) { return r.bench; }),
          itemStyle: { color: palette[1] } }
      ]
    });
  }

  // §9.5 修正：SVG renderer 下打印态空白的根因是图表未按打印纸张宽度重排。
  // beforeprint 触发 resize，返回 Promise 让打印等待矢量重绘完成。
  function preparePrint() {
    return Promise.all(charts.map(function (c) {
      try { c.resize(); } catch (e) {}
      return Promise.resolve();
    }));
  }
  window.__preparePrint = preparePrint;
  window.addEventListener('beforeprint', preparePrint);
  var btn = document.getElementById('btn-print');
  if (btn) btn.addEventListener('click', function () {
    preparePrint().then(function () { window.print(); });
  });
  if (location.hash === '#autoprint') {
    preparePrint().then(function () { window.print(); });
  }
})();
"""


__all__ = ['REPORT_CSS', 'REPORT_SCRIPT', 'load_echarts_source']
