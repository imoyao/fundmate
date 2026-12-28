---
title: 经理报告页图表序列契约（manager-report-series）
---

# 经理报告页图表序列契约（#4056）

`GET /api/products/manager-series/` 是基金经理报告页的**图表序列**端点，与
`GET /api/products/manager-deep-analysis/`（结论 / 归因 / 象限 / 复核条件）构成同一页的两个数据源。

## 为什么拆成两个端点

| | `manager-deep-analysis` | `manager-series` |
|---|---|---|
| 内容 | 结论、判据、归因、象限、回撤统计、复核条件 | 净值 / 基准累计、回撤曲线、滚动一年超额、分年度 |
| 缓存 | 按结论口径 fingerprint 缓存 | **不缓存**（纯派生，日频随净值变） |
| 额度 | 首次分析计 `manager-deep-analysis` 用量（当前默认不设月上限：`DEFAULT_MONTHLY_QUOTA=0`；`MANAGER_DEEP_ANALYSIS_MONTHLY_QUOTA=N` 可恢复每家庭每月 N 位） | **不扣额度**（反复打开报告页不消耗） |
| 门禁 | `@require_pro_feature('manager-deep-analysis')` | 同左 |

把日频序列塞进结论缓存，会让一条结论膨胀成几百 KB，且「今天多了一个净值点」不该让整条结论失效重算。两个端点并发取、分别降级：序列挂了不影响结论，结论挂了也没有图可看。

## 请求

- `mgr_code`（必填，1~30 字符）：经理编码，支持裸小写码与 `MGR_` 大写前缀（前缀归一在 `manager_deep_analysis._resolve_manager` 收口）。
- `legs`（可选，默认 `default`）：因子腿预设 key，见 `manager_legs.PRESETS`；决定基准市场腿。缺参 → 422；未开通权益 → 403 / 1007；经理不存在 → 404。

## 响应

`{'data': ..., 'message': 'ok'}`。`data` 两种形态：

- **无足够净值**：`{'available': false, 'reason': '...', 'manager': {...}}`（或 `subject_fund`），不伪造空曲线、不补 0。
- **有数据**：`available: true`，含 `mgr_code / name / subject_fund / legs / window / benchmark / nav / bench / drawdown / rolling_excess / annual / points / basis`。

所有序列为 `[[ISO 日期, 数值], ...]`；`nav` 与 `bench` 是以首点为 1.0 的累计指数，`drawdown` 与 `rolling_excess` 为百分数。超过 `MAX_POINTS = 1200` 时等距抽稀并保留首末点；**统计量在抽稀之前算完**。`bench` 与 `nav` **严格同日期、等长**：基准按「不超过该净值日的最近一个基准日」取值（as-of 对齐），再与 `nav` 用同一组下标抽稀——各自抽稀会在步长错位时让基准整段变成 `null`（2026-12-27 实测）。

## 口径

- 起点取「经理任职日」与「最多 10 年」两者的较晚者；
- 净值取**累计净值优先**（分红日不造假跌），基准取当前腿的市场腿；
- 超额按共同交易日对齐后复利相减（滚动窗口 `ROLLING_DAYS = 252`），停牌日不补 0；
- 单日涨跌超过 ±30% 的异常点剔除后不插值，剔除数在 `points.dropped` 外显；
- 前端只做「指数 = 1.05 → +5%」这类展示换算，年化、超额、回撤、胜率一律由后端算好。

实现入口：`backend/app/services/manager/manager_report.py`；视图：`backend/app/domains/products/manager_report_views.py`（独立蓝图，不碰 `products/views.py` 冻结基线）。
