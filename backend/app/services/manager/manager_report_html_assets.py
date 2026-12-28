# -*- coding: utf-8 -*-
"""单文件经理深度报告的内联样式与浏览器端交互脚本（#4154 / #4167）。

这些资产**只服务单文件 HTML 交付物**，与 Vue 在线页互不影响：

- 导出钉亮色（`color-scheme: light`），在线页随主题切换（设计稿 §9.8）；
- 字体只用系统栈，绝不引 Google Fonts / CDN，保证零外链、双击即看；
- ECharts 统一 `renderer: 'svg'`（设计稿 §9.5）：屏幕态保留 tooltip / 图例 /
  十字准线联动，打印态靠 `@media print` 与 `resize()` 降级为矢量静态定稿；
- #4167 对齐 IMA `design.md`：分页浏览 / 连续滚动双模式、方向键翻页、
  hash 直达、时间窗口分段切换、图表十字准线联动、表格排序与行-图高亮、
  名词卡、关键数字 sparkline、分项判断卡、观点地图、逐图 `.src` 与 `.mini`、
  `<mark class="hl">` 只读高亮、附录与局限；
- 打印样式四件套（设计稿 §4.5）：保留色块、图表与表格防拦腰截断、
  隐藏交互控件、`@page` 页眉页脚与页码；打印时强制展开全部章节。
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
h3{font-size:16px;font-weight:700;margin:16px 0 8px}
p{margin:0 0 14px}
.num,.mono{font-family:var(--mono);font-variant-numeric:tabular-nums}
.up{color:var(--up)} .down{color:var(--down)}
mark.hl{background:#fff0c2;color:inherit;padding:0 2px;border-radius:2px}
.mast{padding-block:40px 26px;border-bottom:1px solid var(--line)}
.eyebrow{font-size:12.5px;letter-spacing:.14em;color:var(--brand-ink);font-weight:700}
.mast .sub{color:var(--ink2);font-size:15.5px;margin:8px 0 0}
.meta{display:flex;flex-wrap:wrap;gap:8px 18px;font-size:12.5px;color:var(--muted);margin-top:10px}
.meta b{color:var(--ink2);font-weight:600}
.toolbar{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}
.toolbar button{font-family:var(--sans);font-size:13px;font-weight:600;color:#fff;background:var(--brand-700);
  border:1px solid var(--brand-700);border-radius:6px;padding:7px 14px;cursor:pointer}
.toolbar button.secondary{color:var(--brand-ink);background:var(--brand-100)}
nav.toc{position:sticky;top:0;z-index:6;background:rgba(251,248,242,.96);backdrop-filter:blur(6px);
  border-bottom:1px solid var(--line);margin-inline:-20px;padding:8px 20px;
  display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px}
nav.toc .modes{display:inline-flex;border:1px solid var(--line);border-radius:6px;overflow:hidden}
nav.toc .modes button{font-family:var(--sans);font-size:12px;font-weight:600;color:var(--ink2);
  background:var(--paper);border:0;padding:4px 10px;cursor:pointer}
nav.toc .modes button.is-on{background:var(--brand-700);color:#fff}
nav.toc .tabs{display:flex;flex-wrap:wrap;gap:2px 10px;flex:1}
nav.toc a{font-size:13px;color:var(--ink2);text-decoration:none;padding:3px 0;
  border-bottom:2px solid transparent;cursor:pointer}
nav.toc a:hover,nav.toc a.is-on{color:var(--brand-ink);border-color:var(--brand-700)}
nav.toc .pageno{font-family:var(--mono);font-size:12px;color:var(--muted)}
section{padding-block:40px 8px;border-bottom:1px solid var(--line2);scroll-margin-top:64px}
/* #4167 分页浏览：只显示当前页；打印时强制展开全部章节 */
body.mode-paged section.is-paged-off{display:none}
.sec-tag{font-size:12px;letter-spacing:.12em;color:var(--muted);font-weight:700;margin:0 0 6px}
.mini{background:var(--brand-100);border:1px solid #f6d9d2;border-left:4px solid var(--brand-700);
  border-radius:8px;padding:10px 14px;margin:12px 0;font-size:13.5px;color:var(--ink)}
.mini .t{color:var(--brand-ink)}
.src{font-size:11.5px;color:var(--muted);margin-top:6px}
.verdict{background:var(--paper);border:1px solid var(--line);border-left:4px solid var(--brand-700);
  border-radius:12px;padding:22px clamp(18px,3vw,30px);margin-top:18px}
.verdict .stamp{font-family:var(--serif);font-size:19px;font-weight:900;color:var(--brand-ink);margin-bottom:10px}
.grid.g6{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:10px;margin:16px 0}
.grid.g4{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:16px 0}
.kpi{background:#fffefb;border:1px solid var(--line);border-radius:10px;padding:12px 14px;position:relative}
.kpi .k{font-size:12px;color:var(--muted)}
.kpi .v{font-family:var(--mono);font-size:20px;font-weight:600;line-height:1.35}
.kpi .d,.kpi .s{font-size:11.5px;color:var(--ink2)}
.kpi svg{display:block;width:100%;height:34px;margin-top:6px}
@media(max-width:980px){.grid.g6{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:860px){.grid.g4{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:620px){.grid.g6,.grid.g4{grid-template-columns:repeat(2,minmax(0,1fr))}}
.panel{background:var(--paper);border:1px solid var(--line);border-radius:12px;padding:16px;margin:14px 0}
.panel .ph{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 14px;margin-bottom:8px}
.panel .pt{font-weight:700;font-size:14.5px}
.panel .pn{font-size:12px;color:var(--muted)}
.win{display:inline-flex;border:1px solid var(--line);border-radius:6px;overflow:hidden}
.win button{font-family:var(--sans);font-size:11.5px;color:var(--ink2);background:var(--paper);
  border:0;padding:3px 9px;cursor:pointer}
.win button.is-on{background:var(--brand-100);color:var(--brand-ink);font-weight:700}
.chart{width:100%;height:300px}
.chart.tall{height:340px}.chart.short{height:230px}
.cap{font-size:12.5px;color:var(--ink2);margin:8px 0 0}
table{width:100%;border-collapse:collapse;font-size:13px;margin-top:10px}
th,td{padding:7px 10px;border-bottom:1px solid var(--line2);text-align:left}
th{color:var(--muted);font-weight:600;font-size:12px}
th[data-sort]{cursor:pointer;user-select:none}
th[data-sort]:hover{color:var(--brand-ink)}
th.is-sort{color:var(--brand-ink)}
tbody tr.is-sel{background:var(--brand-100)}
td.n,th.n{text-align:right;font-family:var(--mono);font-variant-numeric:tabular-nums}
.quad{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
.quad-cell{background:#fffefb;border:1px solid var(--line);border-radius:10px;padding:12px;display:grid;gap:2px}
.quad-cell.is-sel,.quad-cell:hover{border-color:var(--brand-700);background:var(--brand-100)}
.quad-label{font-size:12px;color:var(--muted)}
.quad-value{font-family:var(--mono);font-size:20px;font-weight:600}
.quad-meta{font-size:11.5px;color:var(--ink2)}
.gloss{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:14px 0}
.gloss div{background:#fffefb;border:1px solid var(--line);border-radius:8px;padding:10px 12px;font-size:12.5px;color:var(--ink2)}
.gloss b{display:block;color:var(--ink);font-size:13px;margin-bottom:3px}
@media(max-width:860px){.quad,.gloss{grid-template-columns:repeat(2,minmax(0,1fr))}}
.acards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:14px 0}
.acard{background:var(--paper);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.acard.is-sel{border-color:var(--brand-700);box-shadow:0 0 0 2px var(--brand-100)}
.acard .hd{display:flex;align-items:center;gap:7px;margin-bottom:8px}
.acard .sw{width:9px;height:9px;border-radius:50%;display:inline-block}
.acard .tag{margin-left:auto;font-size:11px;font-weight:700;padding:1px 7px;border-radius:10px}
.acard .tag.ow{background:#fff0ed;color:var(--brand-ink)}
.acard .tag.uw{background:#eef3fb;color:#2a78d6}
.acard .tag.nw{background:#f2efe9;color:var(--muted)}
.meter{position:relative;height:26px;margin-bottom:8px}
.meter .track{position:absolute;left:0;right:0;top:5px;height:3px;background:var(--line);border-radius:2px}
.meter .dot{position:absolute;top:1px;width:11px;height:11px;border-radius:50%;background:var(--brand-700);
  transform:translateX(-50%)}
.meter .lab{position:absolute;left:0;right:0;top:14px;display:flex;justify-content:space-between;
  font-size:10px;color:var(--muted)}
.acard .pc{display:grid;grid-template-columns:1fr 1fr;gap:10px;font-size:12.5px;color:var(--ink2)}
.acard em{display:block;font-style:normal;font-weight:700;color:var(--ink);font-size:11.5px;margin-bottom:2px}
.acard .chg{margin-top:8px;font-size:12px;color:var(--ink2)}
.omap{width:100%;height:280px}
@media(max-width:860px){.acards{grid-template-columns:1fr}}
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
.ev-list{display:grid;gap:14px}
.ev .mini{margin:0 0 10px}
.ev h3{font-size:13.5px;color:var(--ink);margin:14px 0 4px}
.ev-pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 18px}
.cov{font-size:11px;font-weight:700;padding:2px 8px;border-radius:10px;white-space:nowrap}
.cov.is-avail{background:#eaf5ee;color:#1c7a4a}
.cov.is-part{background:#fff4e5;color:#a36200}
.cov.is-none{background:#f2efe9;color:var(--muted)}
.ev-quote{border-left:3px solid var(--line);padding:2px 0 2px 12px;margin:10px 0}
.ev-quote blockquote{margin:4px 0 0;font-family:var(--serif);font-size:13.5px;color:var(--ink);line-height:1.7}
.appendix{margin-top:20px}
.appendix .defs p{font-size:13px;color:var(--ink2)}
.pager{display:flex;justify-content:space-between;gap:12px;margin-top:22px}
.pager button{font-family:var(--sans);font-size:13px;font-weight:600;color:var(--brand-ink);
  background:var(--paper);border:1px solid var(--line);border-radius:6px;padding:7px 14px;cursor:pointer}
.pager button:hover{border-color:var(--brand-700)}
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
  .toolbar,nav.toc,.pager,.win{display:none!important}
  body.mode-paged section.is-paged-off{display:block}
  .mast,.verdict,.panel,.kpi,section,.quad-cell,.narrative,table,.chart,.acard,.mini,.gloss{
    break-inside:avoid;page-break-inside:avoid}
  section{padding-block:18px 4px}
  .chart{height:240px}
  .omap{height:240px}
}
"""

REPORT_SCRIPT = r"""
(function () {
  var raw = document.getElementById('__MANAGER_REPORT_DATA__');
  if (!raw || typeof echarts === 'undefined') return;
  var data;
  try { data = JSON.parse(raw.textContent); } catch (e) { return; }
  var palette = ['#e34f38', '#2a78d6', '#8d8a83'];
  var charts = {};
  var order = ['nav-verdict', 'nav-return', 'nav-drawdown', 'nav-timing', 'nav-source', 'nav-review'];
  var baseText = { color: '#4b5261', fontFamily: 'sans-serif', fontSize: 11 };
  var axisLine = { lineStyle: { color: '#e9e2d4' } };
  var splitLine = { lineStyle: { color: '#f1ebe0' } };
  var crossPointer = { type: 'cross', label: { backgroundColor: '#fffdf9', borderColor: '#e9e2d4' } };
  var mode = 'paged';
  var windowKey = 'all';
  var activeId = order[0];

  function commonGrid() {
    return { left: 52, right: 62, top: 34, bottom: 30, containLabel: true };
  }

  function initChart(id, option, group) {
    var el = document.getElementById(id);
    if (!el) return null;
    var chart = echarts.init(el, null, { renderer: 'svg' });
    if (group) chart.group = group;
    chart.setOption(option);
    charts[id] = chart;
    return chart;
  }

  function setChart(id, option) {
    if (charts[id]) charts[id].setOption(option, true);
    else initChart(id, option, id === 'chart-nav' || id === 'chart-drawdown' ? 'manager-timeline' : '');
  }

  function datePairs(rows) {
    return (rows || []).map(function (r) { return [r[0], r[1]]; });
  }

  function sliceWindow(rows) {
    var arr = rows || [];
    if (windowKey === 'all' || arr.length < 2) return arr;
    var last = arr[arr.length - 1][0];
    var end = new Date(last);
    if (isNaN(end.getTime())) return arr;
    end.setFullYear(end.getFullYear() - (windowKey === '1y' ? 1 : 3));
    var limit = end.toISOString().slice(0, 10);
    var cut = arr.filter(function (r) { return r[0] >= limit; });
    return cut.length >= 2 ? cut : arr.slice(-Math.min(arr.length, 60));
  }

  function navOption() {
    var nav = sliceWindow(data.series && data.series.nav);
    var bench = sliceWindow(data.series && data.series.bench);
    var endLabel = {
      show: true, position: 'end', distance: 6, color: '#b8361f',
      fontFamily: 'monospace', fontSize: 11, fontWeight: 600,
      backgroundColor: 'rgba(255,253,249,0.92)', padding: [1, 3],
      formatter: function (p) { return p.value != null ? Number(p.value).toFixed(2) : ''; }
    };
    return {
      animation: false,
      grid: commonGrid(),
      legend: { top: 0, textStyle: baseText },
      tooltip: { trigger: 'axis', axisPointer: crossPointer },
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      xAxis: { type: 'category', data: nav.map(function (r) { return r[0]; }),
        axisLabel: baseText, axisLine: axisLine },
      yAxis: { type: 'value', scale: true, axisLabel: baseText, splitLine: splitLine },
      series: [
        { name: '累计净值', type: 'line', showSymbol: false, data: datePairs(nav),
          lineStyle: { color: palette[0], width: 2 }, itemStyle: { color: palette[0] },
          endLabel: endLabel },
        { name: '比较基准', type: 'line', showSymbol: false, data: datePairs(bench),
          lineStyle: { color: palette[1], width: 1.6 }, itemStyle: { color: palette[1] },
          endLabel: { show: false } }
      ]
    };
  }

  function ddOption() {
    var dd = sliceWindow(data.series && data.series.drawdown);
    return {
      animation: false,
      grid: commonGrid(),
      tooltip: { trigger: 'axis', axisPointer: crossPointer },
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      xAxis: { type: 'category', data: dd.map(function (r) { return r[0]; }),
        axisLabel: baseText, axisLine: axisLine },
      yAxis: { type: 'value', max: 0, axisLabel: Object.assign({}, baseText, { formatter: '{value}%' }),
        splitLine: splitLine },
      series: [{ name: '回撤', type: 'line', showSymbol: false, data: datePairs(dd),
        lineStyle: { color: '#16884a', width: 1.5 },
        areaStyle: { color: 'rgba(22,136,74,0.16)' },
        endLabel: { show: true, position: 'end', color: '#16884a', fontFamily: 'monospace',
          fontSize: 11, formatter: function (p) { return p.value != null ? Number(p.value).toFixed(2) + '%' : ''; } } }]
    };
  }

  var nav = data.series && data.series.nav;
  if (nav && nav.length) initChart('chart-nav', navOption(), 'manager-timeline');
  var dd = data.series && data.series.drawdown;
  if (dd && dd.length) initChart('chart-drawdown', ddOption(), 'manager-timeline');
  if (typeof echarts.connect === 'function') echarts.connect('manager-timeline');

  var rolling = data.series && data.series.rolling_excess;
  if (rolling && rolling.length) {
    initChart('chart-rolling', {
      animation: false,
      grid: commonGrid(),
      tooltip: { trigger: 'axis', axisPointer: crossPointer },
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
      tooltip: { trigger: 'axis', axisPointer: crossPointer },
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

  // 观点地图气泡图：数据全部来自事实层象限统计（design.md §5.4）
  var quadCells = (data.fact && data.fact.quadrants && data.fact.quadrants.cells) || [];
  var mapPoints = quadCells.filter(function (c) {
    return c.mean_excess != null && c.win_rate != null && c.months != null;
  });
  if (mapPoints.length) {
    initChart('chart-omap', {
      animation: false,
      grid: { left: 48, right: 24, top: 16, bottom: 44 },
      tooltip: {
        trigger: 'item', confine: true, backgroundColor: '#fffdf9', borderColor: '#e9e2d4',
        textStyle: { color: '#4b5261', fontSize: 12 },
        formatter: function (p) {
          var d = p.data || {};
          return d.label + '<br/>月均超额 ' + d.mean + '% · 胜率 ' + d.win + '% · ' + d.months + ' 个月';
        }
      },
      xAxis: { type: 'value', name: '月均超额 %', nameLocation: 'middle', nameGap: 26,
        nameTextStyle: baseText, axisLine: axisLine, axisTick: { show: false }, axisLabel: baseText },
      yAxis: { type: 'value', name: '胜率 %', nameLocation: 'middle', nameGap: 34,
        min: 0, max: 100, nameTextStyle: baseText, axisLine: { show: false },
        axisTick: { show: false }, splitLine: splitLine, axisLabel: baseText },
      series: [{
        type: 'scatter',
        data: mapPoints.map(function (c) {
          return {
            key: c.key, label: c.label, mean: c.mean_excess,
            win: Math.round(Number(c.win_rate) || 0), months: c.months,
            value: [c.mean_excess, Math.round(Number(c.win_rate) || 0)],
            symbolSize: Math.max(14, Math.sqrt(Number(c.months) || 1) * 8),
            itemStyle: { color: Number(c.mean_excess) >= 0 ? '#d23a3a' : '#16884a', opacity: 0.78 }
          };
        }),
        label: { show: true, position: 'right', formatter: '{b}', color: '#1e2430', fontSize: 11 },
        markLine: { silent: true, symbol: 'none', lineStyle: { color: '#8d8a83', type: 'dashed', width: 0.8 },
          label: { show: false }, data: [{ xAxis: 0 }, { yAxis: 50 }] }
      }]
    });
    charts['chart-omap'].on('mouseover', function (p) {
      selectJudgement(p && p.data && p.data.key ? String(p.data.key) : '');
    });
    charts['chart-omap'].on('mouseout', function () { selectJudgement(''); });
  }

  function selectJudgement(key) {
    var cards = document.querySelectorAll('.acard');
    for (var i = 0; i < cards.length; i += 1) {
      cards[i].classList.toggle('is-sel', !!key && cards[i].getAttribute('data-key') === key);
    }
  }

  function selectQuad(key) {
    var cells = document.querySelectorAll('.quad-cell');
    for (var i = 0; i < cells.length; i += 1) {
      cells[i].classList.toggle('is-sel', !!key && cells[i].getAttribute('data-key') === key);
    }
  }

  // 表格排序 + 行-图高亮（design.md §9.3）
  var tables = document.querySelectorAll('table[data-sortable]');
  for (var t = 0; t < tables.length; t += 1) {
    (function (table) {
      var heads = table.querySelectorAll('th[data-sort]');
      for (var h = 0; h < heads.length; h += 1) {
        heads[h].addEventListener('click', function () {
          var key = this.getAttribute('data-sort');
          var asc = this.getAttribute('data-dir') !== 'asc';
          for (var j = 0; j < heads.length; j += 1) {
            heads[j].removeAttribute('data-dir');
            heads[j].classList.remove('is-sort');
          }
          this.setAttribute('data-dir', asc ? 'asc' : 'desc');
          this.classList.add('is-sort');
          var tbody = table.querySelector('tbody');
          if (!tbody) return;
          var rows = Array.prototype.slice.call(tbody.querySelectorAll('tr'));
          rows.sort(function (a, b) {
            var av = a.getAttribute('data-' + key) || '';
            var bv = b.getAttribute('data-' + key) || '';
            var an = parseFloat(av), bn = parseFloat(bv);
            var cmp = (!isNaN(an) && !isNaN(bn)) ? an - bn : av.localeCompare(bv, 'zh-CN');
            return asc ? cmp : -cmp;
          });
          for (var k = 0; k < rows.length; k += 1) tbody.appendChild(rows[k]);
        });
      }
      var bodyRows = table.querySelectorAll('tbody tr[data-row-key]');
      for (var r = 0; r < bodyRows.length; r += 1) {
        (function (row) {
          function highlight(on) {
            var key = row.getAttribute('data-row-key');
            row.classList.toggle('is-sel', on);
            selectQuad(key);
            if (table.getAttribute('data-chart') === 'chart-annual' && charts['chart-annual']) {
              charts['chart-annual'].dispatchAction({ type: on ? 'highlight' : 'downplay', seriesName: '基金' });
            }
          }
          row.addEventListener('mouseenter', function () { highlight(true); });
          row.addEventListener('mouseleave', function () { highlight(false); });
        })(bodyRows[r]);
      }
    })(tables[t]);
  }

  var quadNodes = document.querySelectorAll('.quad-cell[data-key]');
  for (var q = 0; q < quadNodes.length; q += 1) {
    (function (node) {
      node.addEventListener('mouseenter', function () { selectJudgement(node.getAttribute('data-key')); });
      node.addEventListener('mouseleave', function () { selectJudgement(''); });
    })(quadNodes[q]);
  }

  // 双模式导航、方向键翻页、hash 直达（design.md §2 / §10）
  function renderNav() {
    document.body.classList.toggle('mode-paged', mode === 'paged');
    document.body.classList.toggle('mode-scroll', mode === 'scroll');
    var idx = Math.max(0, order.indexOf(activeId));
    var tabs = document.querySelectorAll('nav.toc a[data-go]');
    for (var i = 0; i < tabs.length; i += 1) {
      tabs[i].classList.toggle('is-on', tabs[i].getAttribute('data-go') === activeId);
    }
    var btns = document.querySelectorAll('nav.toc .modes button');
    for (var j = 0; j < btns.length; j += 1) {
      btns[j].classList.toggle('is-on', btns[j].getAttribute('data-mode') === mode);
    }
    var secs = document.querySelectorAll('section[data-page]');
    for (var s = 0; s < secs.length; s += 1) {
      var id = secs[s].getAttribute('data-page');
      secs[s].classList.toggle('is-paged-off', mode === 'paged' && id !== activeId);
    }
    var pageno = document.querySelector('nav.toc .pageno');
    if (pageno) pageno.textContent = (idx + 1) + ' / ' + order.length;
    if (mode === 'scroll') {
      var target = document.getElementById(activeId);
      if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    } else {
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
    resizeAll();
  }

  function go(id, updateHash) {
    if (order.indexOf(id) < 0) return;
    activeId = id;
    if (updateHash !== false && location.hash !== '#' + id) {
      try { history.replaceState(null, '', '#' + id); } catch (e) { location.hash = '#' + id; }
    }
    renderNav();
  }

  function step(delta) {
    if (mode !== 'paged') return;
    var idx = order.indexOf(activeId);
    var next = order[Math.max(0, Math.min(order.length - 1, idx + delta))];
    go(next);
  }

  var navBtns = document.querySelectorAll('nav.toc .modes button[data-mode]');
  for (var m = 0; m < navBtns.length; m += 1) {
    navBtns[m].addEventListener('click', function () {
      mode = this.getAttribute('data-mode');
      renderNav();
    });
  }
  var goNodes = document.querySelectorAll('[data-go]');
  for (var g = 0; g < goNodes.length; g += 1) {
    goNodes[g].addEventListener('click', function (e) {
      e.preventDefault();
      go(this.getAttribute('data-go'));
    });
  }
  window.addEventListener('keydown', function (e) {
    if (mode !== 'paged' || /INPUT|TEXTAREA|SELECT/.test((e.target && e.target.tagName) || '')) return;
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') { e.preventDefault(); step(1); }
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') { e.preventDefault(); step(-1); }
  });

  // 时间窗口切换（全部 / 近三年 / 近一年）
  var winBtns = document.querySelectorAll('.win button[data-window]');
  for (var wb = 0; wb < winBtns.length; wb += 1) {
    winBtns[wb].addEventListener('click', function () {
      windowKey = this.getAttribute('data-window');
      var group = this.parentNode;
      var siblings = group.querySelectorAll('button');
      for (var k = 0; k < siblings.length; k += 1) siblings[k].classList.toggle('is-on', siblings[k] === this);
      if (charts['chart-nav']) charts['chart-nav'].setOption(navOption(), true);
      if (charts['chart-drawdown']) charts['chart-drawdown'].setOption(ddOption(), true);
    });
  }

  function resizeAll() {
    Object.keys(charts).forEach(function (id) {
      try { charts[id].resize(); } catch (e) {}
    });
  }

  // §9.5 修正：SVG renderer 下打印态空白的根因是图表未按打印纸张宽度重排；
  // #4167 补充：打印前强制切换为全部章节展开，避免只打印当前页。
  function preparePrint() {
    mode = 'scroll';
    document.body.classList.remove('mode-paged');
    document.body.classList.add('mode-scroll');
    var secs = document.querySelectorAll('section[data-page]');
    for (var i = 0; i < secs.length; i += 1) secs[i].classList.remove('is-paged-off');
    resizeAll();
    return Promise.resolve();
  }
  window.__preparePrint = preparePrint;
  window.addEventListener('beforeprint', preparePrint);
  var btn = document.getElementById('btn-print');
  if (btn) btn.addEventListener('click', function () {
    preparePrint().then(function () { window.print(); });
  });

  var initial = (location.hash || '').replace('#', '');
  go(order.indexOf(initial) >= 0 ? initial : order[0], false);
  window.addEventListener('hashchange', function () {
    var id = (location.hash || '').replace('#', '');
    if (order.indexOf(id) >= 0) go(id, false);
  });
  if (location.hash === '#autoprint') {
    preparePrint().then(function () { window.print(); });
  }
})();
"""
