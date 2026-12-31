#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""守卫：领域视图层不得继续变厚（视图层职责边界，判据见 #1606）。

WHY
---
`conventions.md` §2.2 与 `architecture.md` §1.3 一直写着「视图只做 HTTP 编排」，
但**没有可执行判据**，于是业务规则持续堆进 views：实测 `domains/ledgers/views.py`
1811 行 / 71 次 DB 调用，`domains/watchlist/views.py` 1445 行 / 45 次 DB 调用；
而 `tech-debt.md` 早已记过「自选模块视图层业务逻辑过重 ✅ 已修复」——属**债务回潮**，
说明当年只做了「抽取动作」，没留下边界、也没有守卫，代码随后在原文件里继续生长。

本守卫把 `decisions.md` 2026-09-19「视图层职责边界」（#1606）钉成机器可执行的判据：

| 指标 | 含义 | 新增上限 |
|---|---|---|
| `lines` | 文件总行数 | 400 |
| `orm_queries` | `*.query(` 调用次数（视图内直接查业务表） | 10 |
| `commits` | `*.commit(` 次数（事务边界；同一函数最多一次） | 5 |
| `max_func` | 最长函数行数（含 docstring，取 `end_lineno - lineno + 1`） | 60 |

存量按 `BASELINE` **冻结、只减不增**（只拦「比基线更厚」，不拦维持现状）：

- 新增 / 改名后的视图文件走上表上限，超标即红；
- 存量文件任一指标超过基线即红（回潮拦截）；
- 基线里已消失的文件会被提示删除（避免基线虚胖）；
- **实测低于基线时打印「请收紧基线」提示**（本脚本不报错——正常收敛不该红掉校验）；
  但「基线必须与实测贴合」由 `backend/tests/test_view_thickness_guard.py::
  test_baseline_matches_current_metrics` 强制：基线只减不增，而「减完不回写」会让该维度
  静默失效（实测 #1606 落地后 `commits` 维度空转了 41/44）。收敛后请**同 PR 内**
  用 `--report` 回写 BASELINE。

为什么不是零容忍：131 个端点的视图批量改写风险远大于收益（同 #1607「判据用边方向、
不用包级双向对数」的思路）——先把边界立住、堵住新增，再按批次收敛。

用法
----
    python scripts/check_view_thickness.py              # 校验（CI / pre-commit）
    python scripts/check_view_thickness.py --report     # 打印当前指标 + 可直接粘贴的基线
    python scripts/check_view_thickness.py -v           # 一并打印达标项

退出码：0 = 通过；1 = 命中栅栏。
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VIEWS_GLOB = "backend/app/domains/*/views.py"

# 新增 / 改名视图文件的上限（判据本体）
NEW_FILE_LIMITS = {
    "lines": 400,
    "orm_queries": 10,
    "commits": 5,
    "max_func": 60,
}

# 存量基线（2026-09-19 冻结，#1606 批次 1 下沉后重取）。
# **只减不增**：不要手工调大——要走「把业务规则下沉 services」的正当路径；
# 确实因合并等原因需要重取时，用 `--report` 生成新块并说明理由。
# 2026-09-20 重取（合并原因，非放宽）：错误信封补齐（#1610 / D27 要求每个错误响应带 error_code）
# 使 4 个视图文件共 +26 行 —— assets +5 / importers +4(+2 max_func) / ledgers +15(+12 max_func) /
# summary +2；增量全部是信封字段，不含任何业务规则，且相对 #1606 下沉前（ledgers 1811 行）仍是大幅收敛。
# 同批 positions 因 #1607 批次 2 把展示口径移出视图而 −24 行，已一并**收紧**（基线只减不增）。
# 2026-09-21 收紧（**纠「基线虚胖」**，非放宽）：#1609 batch 2/3/4 已把视图层 41 处 `commit()` 改为
# `flush()`（`conventions.md` §2.13 / `decisions.md` D33），但基线仍是收敛前的数字 —— 于是
# `commits` 维度 44 的预算里只剩 `reconciliation` 3 处有效，**把 `flush` 改回 `commit` 不会被拦**，
# 相当于守卫在这一维度空转。本次按 `--report` 实测回写（lines 亦随之 −1）。**教训**：做完「下沉 /
# 去冗余」这类收敛动作必须回写基线，否则守卫形同虚设。
# 2026-09-21 再收紧（#1640）：`reconciliation` 的 3 处 `commit()` 已随「`user_session()` 请求级单会话」
# 改为 `flush()`（#1640 / `conventions.md` §2.13），基线 `commits` 3 → 0 —— **至此全仓视图层 `commits` 归零**
# （#1609 batch 2/3/4 收敛 41 处 + #1640 收敛 3 处）。该维度自此进入**零容忍**：任何视图再出现 `commit()`
# 都会被基线拦下（把 `flush` 改回 `commit` 亦然），不必再依赖「只减不增」的存量冻结。
# 2026-09-22 收紧（#1642 B 块）：把 portfolios / strategy / funds / positions / transactions /
# importers / ocr / watchlist 共 8 个视图的超长函数（原 max_func 最高 150）下沉到 `app/services/`，
# 视图只留「入参解析 + 调服务 + 组响应信封」；业务语义逐字段不变、对外 API 契约零变更。
# 按 `--report` 实测回写：funds 324/9/94 → 197/2/39、strategy 239/9/98 → 144/5/22、
# portfolios 266/5/104 → 166/1/29、positions 373/8/81 → 288/6/57、transactions 198/4/76 → 136/2/60、
# importers 254/1/74 → 249/1/53、ocr 262/1/69 → 214/1/48、watchlist 712/14/104 → 622/14/53；
# 全部 max_func 已 ≤ 60。`ledgers` 沿用合入前 dev 的 #1651 A 块数字（723/16/60），未回退。
# **两处比「只减不增」更松，是刻意的**：初稿把「构造 orchestrator → 调 parse_and_preview」抽成
# `services/importer_service.py`（零逻辑的转发壳），并给 `services/ocr_service.py` 塞入转换逻辑 ——
# 后者触发 R6（领域服务不得反向依赖编排层，`decisions.md` D25/D32），且违反该模块自身
# 「本文件勿再堆业务逻辑」的 facade 约定。现改为：纯转换落 `services/importer/candidates.py`，
# 「开会话 + 调 orchestrator」留在视图（`views → services` 是合法边，D26 视图职责即「调服务」）。
# 代价是 importers max_func +1（52 → 53）、ocr lines +23（191 → 214），两者仍 ≤ 60 / 远低于基线；
# 用 +1 行换掉一条违规边与一个空壳模块，账是划算的。基线只减不增。
# 2026-10-04 重取（**新增端点**，非放宽）：#1826 给 summary 加 `GET /summary/penetration/`
# （基金持仓穿透，计算全在 `services/penetration/`）—— 视图侧只有「入参解析 + 400 校验 +
# 调服务 + 三字段信封」，`orm_queries` / `commits` 仍为 **0**，没有业务规则可下沉（口径与四类
# `reason` 全在 services），属本文件允许的视图职责。summary 141 → 176 行、max_func 20 → 31，
# 其中 11 行是穿透口径的 docstring（覆盖率硬上限 / gics 非主口径 / 季报个股只披露前十大），
# 值得写清。按本文件既有先例（2026-09-20「summary +2」那次）以 `--report` 实测回写，非手工拍数。
# 2026-10-08 收紧（#1929，**非放宽**）：给 `money-fund-income` 端点加「组合」维度时，
# scope 合法性校验、账户/组合归属校验与「组合 → 关联账户 ID 集合」解析一并下沉到
# `services/money_fund/money_fund_income.resolve_money_fund_scope`（`views → services` 是合法边，D26），
# 视图只留「入参解析 + 调服务 + 组响应」——顺带修掉 #1929 第一版把 portfolio 分支写在视图里
# 导致的 orm_queries / max_func 回潮（守卫拦下 113/3/55 超基线）。按 `--report` 实测回写：
# 93/1/0/36 → 87/0/0/31（orm_queries 归零，与全仓 views 收敛趋势一致）。基线只减不增。
# 2026-10-09 收紧（#1966，**非放宽**）：`GET /api/positions/` 新增 symbol / market 过滤时，
# **没有**把参数一行行加进视图，而是用 `parse_query(PositionListRequest)` 把入参声明收口到
# `domains/positions/schemas.py`，视图反而净减 2 行（288 → 286）；过滤仍在 service 下推到 SQL。
# 2026-10-14 重取（**新增端点**，非放宽）：#2141 给 summary 加 `GET /summary/fund-valuation/`
# （收盘估值定格清单，查询全在 `services/summary/valuation.py::list_fund_valuation_rows`）——
# 视图侧只有「入参解析 + 400 校验 + 调服务 + 信封」，`orm_queries` / `commits` 仍为 **0**，
# `max_func` 不变（31）。summary 198 → 229 行（+31，含端点 docstring）。按 `--report` 实测回写。
# 这是「新增功能但视图变薄」的样本：入参声明本就不该在视图，业务规则更不该。
# 按本文件既有先例以实测回写，基线只减不增。
# 2026-10-09 重取（#1969，**新增响应字段、非业务规则进视图**）：`GET /api/utils/enums/` 增补
# `venue` 交易场所标签（`app.core.constants.VENUE_LABELS`，EXCHANGE / OTC 原键不再直接上屏，
# 前端 `useEnumLabels` 消费）。视图侧增量只有「import 多一个常量 + 响应 dict 多一个键 + 一行 why
# 注释」，正是本文件明列的视图职责（组响应），**没有可下沉的业务规则**——标签本体是 constants 的
# 唯一真相源、不是视图逻辑，搬进 services 只会得到一个零逻辑转发壳（#1642 已否掉同类做法）。
# 其余三项原地不动：orm_queries 0 / commits 0 / max_func 38，唯 `lines` 126 → 128。
# 按本文件既有先例（2026-09-20 错误信封补齐 4 文件共 +26、2026-10-04 summary 新增端点 141 → 176）
# 以 `--report` 实测回写，非手工拍数；新增字段一律走 `/enums/` 单一出口，不许前端再抄第二份。
# 2026-10-12 重取（#2092，**新增横切接线、非业务规则进视图**）：为修「删除持仓 / 交易偶发 500」，
# 给 3 个 DELETE 端点（ledgers / positions / transactions）挂 `@retry_on_db_locked()`
# 装饰器（`app/core/retry.py`，重试 SQLite 写锁冲突）。视图侧增量只有「import 一行 +
# 装饰器一行」，三个文件同步 +2，而 **orm_queries / commits / max_func 三项原地不动**——
# 视图并未因此「变厚」，变的只是端点接线。
# 没有可下沉的业务规则：重试要包裹**整个端点调用**（含 service 调用与事务边界），下沉到
# service 只会缩小重试边界——SQLite 的锁是在事务提交时抛出的，service 内重试接不住，
# 等于把「重试整个请求」改成「重试半个请求」，反而掩盖错误。装饰器是端点级横切关注点的
# 最小表达，与本文件明列的视图职责同层。按既有先例以 `--report` 实测回写（仅 lines）：
# ledgers 723 → 725、positions 286 → 288、transactions 136 → 138。
# 2026-10-15 收紧（#981，**非放宽**）：把 PATCH 组合的「账户关联 diff（归属校验 +
# 集合差 + 批量写）」从视图下沉到 `services/portfolio/portfolio_service.replace_portfolio_ledger_links`
# （`views → services` 是合法边，D26），视图只留「入参解析 + 调服务 + 异常→HTTP」；
# 顺带把逐字段 if 压成等价 getattr/setattr 循环、删 `get_owned_or_404` 后的永假分支。
# 按 `--report` 实测回写：lines 166 → 161、max_func 29 → 25（orm_queries / commits 不动）。
# 2026-10-15 重取（#1123 P0，**新增入参校验、非业务规则进视图**）：持仓「配置目标（五笔钱）」
# 开放行内编辑，两条写路径都要拦非法值——positions 域收在 `PositionUpdate` 的 pydantic
# field_validator（视图零增长，positions 288 不动）；ledgers 域嵌套端点是裸 dict 读 body、
# 无 schema 体系，白名单只能在视图做（`if not in ALLOCATION_LABELS: abort(400)`）。
# 本文件明列的视图职责是「入参解析 + 归属校验 + 调服务 + 组响应」，**入参白名单正属此列**
# （与同函数上方的 get_owned_or_404 归属校验同层），不是编排逻辑。增量仅 +3 行（注释 1 +
# if 2），orm_queries / commits / max_func 三项不动。按既有先例以 `--report` 实测回写（仅 lines）：
# ledgers 725 → 728。
# 2026-10-15 重取（#1337，**新增端点**，非放宽）：给 users 加 `GET/PUT /users/preferences/<key>/`
# （用户私有偏好键值，#993 方案 B 跨设备同步）——视图侧只有「key 长度校验 + 调 ORM upsert +
# JSON 文本↔对象转换 + 信封」，无业务规则可下沉（upsert 是唯一写语义，合并策略在前端）。
# 按 `--report` 实测回写：lines 115 → 160、orm_queries 4 → 6（max_func / commits 不动）。
# 2026-10-17 重取（#2272，**新增端点**，非放宽）：给 products 加 `GET /api/products/pro/`
# （#994 Phase 1 接口骨架）——视图侧只有「parse_query + 调 services/product/product_pro_status +
# 信封」，`orm_queries` / `commits` 仍为 **0**、`max_func` 不变（30）。骨架不查库（模块
# 是否上线是发布状态而非用户数据），没有任何可下沉的业务规则；docstring 占比高是在写
# 「为什么一期后端全开 / 为什么路径落 products 域」的决策，值得留。products 437 → 458。
# 这是本文件 2026-10-16 升入存量冻结后的第一次生长，按自述通道 `--report` 实测回写。
# 2026-10-17 重取（#2315，**新增端点**，非放宽）：给 summary 加 `GET /summary/cash-like/`
# （持仓页「类现金」分组：账外货基/逆回购逐产品明细，跨账户按「账户 + 产品」归组）——
# 视图侧只有「调 orphan_cash_like_payload + 组信封」，金额换算与合集合计全在 services，
# `orm_queries` / `commits` 仍为 **0**、`max_func` 不变（31）。summary 229 → 245。
# 按本文件既有先例以 `--report` 实测回写，非手工拍数。
# 2026-10-17 再取（#2278，**新增端点**，非放宽）：给 products 加 `GET /api/products/index-returns/`
# 与 `GET /api/products/index-weights/`（详情页指数区块：阶段性收益 + 十大权重）——视图侧
# 只有「parse_query + 调 services/index/index_metrics + 信封」，与同族 index-profile 同款薄编排；
# 名录查询（orm 的 query）在 service 内做（视图层零 db.query 红线不动），`orm_queries` /
# `commits` 仍为 **0**、`max_func` 不变（30）。docstring 在写「数据链为何中证官网优先 /
# 降级语义」的口径，值得留。products 458 → 502（`--report` 实测，其余三维不动）。
# 2026-10-24 收紧（#871，**非放宽**）：收益率三口径（xirr / twr / dietz）落地时，
# `get_xirr` 视图里长的「成功日志」5 行 f-string 下沉到门面
# `services/performance/__init__.py::calculate_return_by_scope`（与计算同生命周期，
# services 侧 loguru 是既有惯例），注释压一行；视图回到「解析 + 调服务 + 异常→HTTP」。
# 按 `--report` 实测回写：performance lines 86 → 83（max_func 31 不动——最长函数是
# money-fund-income，本 PR 未触碰）。教训与 #1642 相同：**给视图加功能前先想好日志/校验
# 落点**，否则「只加 5 行日志」也能顶穿冻结基线。
# 2026-11-10 再取（**新增端点**，非放宽）：资产值变动记录（D99/D100）加
# `GET /api/assets/<id>/value-events/` 与 `GET /api/assets/<id>/value-at/`。
# 值变动字段的 delta/amount 兼容换算、事件字段校验全部下沉到
# `services/asset/asset_value_event_service.py::apply_patch_value_change`，视图只剩
# 「解析 + 归属校验 + 调服务 + 信封」；`orm_queries` 4 / `commits` 0 /
# `max_func` 44 三维实测**均不动**，仅 lines 208 → 244（两个 GET + 口径注释）。
# 2026-11-23 收紧（#3232 大类收敛）：把「传父大类展开历史细分类」的展开逻辑下沉为
# `core/asset_types.expand_major_category()`，视图侧 list_assets 反而更短（展开 inline
# 逻辑 3 行 → 单次调用 1 行），get_assets_summary 注释同步精简。lines 244 → 239、
# max_func 44 → 43（orm_queries 4 / commits 0 不动）。
# 2026-11-23 再取（#3246 账户可见性接入，**真实增长**非放宽）：`ledgers/views.py`
# 661→682 / max_func 46 不动。增长全是编排：① import 可见性三件（access 层）；
# ② create_ledger 解析 scope 后传给服务（3 行调用 + 1 行 400 分支）；
# ③ list_ledgers 与 reorder_ledgers 各叠一条 `Ledger.id.in_(visible_ledger_id_set(db))`。
# 判定逻辑不在视图里（`visibility.py` 纯函数 + `access.py` 单点入口），
# 视图仍只是「取当前用户 → 交给服务 → 组响应」。`orm_queries` 10 / `commits` 0 未变。
BASELINE: dict[str, dict[str, int]] = {
    "backend/app/domains/assets/views.py": {
        "lines": 239,
        "orm_queries": 4,
        "commits": 0,
        "max_func": 43,
    },
    "backend/app/domains/auth/views.py": {
        "lines": 102,
        "orm_queries": 1,
        "commits": 0,
        "max_func": 28,
    },
    "backend/app/domains/families/views.py": {
        "lines": 72,
        "orm_queries": 2,
        "commits": 0,
        "max_func": 22,
    },
    # 2026-10-27 重取（**口径修复**，非放宽）：`GET /api/funds/style/portfolio/` 补
    # `portfolio_id` / `ledger_id` 三级作用域（组合详情页此前复用家庭级结果，标题却写
    # 「组合风格构成」，属口径错误，与 #2595 同类）。视图侧只增加「解析两个 query 参数 +
    # ValueError → 400 信封」与作用域 docstring，作用域解析本身按纪律下沉在
    # `services/common/scope.py`（组合语义 = 显式归属 + 成员账本继承，不在此手写成员账本查询）。
    # 三项实测量未动（orm_queries 2 / commits 0 / max_func 39），唯 lines 263 → 277（+14）。
    # 2026-10-31 重取（**新增端点**，非放宽）：投顾详情页 P0 加 `GET /advisors/<code>/industries/`
    # 与 `GET /advisors/<code>/holdings-history/`，另给 `/holdings/` 补可选 `as_of`。
    # 视图侧只有「解析 as_of + 非法日期 → 400/1001 + 调服务 + 信封」——聚合、时点筛选、
    # `source`/`kind` 归一全在 `services/fund/fund_service`，故 `orm_queries` / `commits` /
    # `max_func` 三项实测不动（2/0/39），唯 lines 277 → 343（+66 = 2 个端点 + as_of 解析器
    # 与哨兵）。**400 与 404 必须分开**：服务层用 `ValueError` 表达「组合不存在」，
    # 若把 as_of 解析也塞进同一个 try 里，拼错日期会显示成「组合没了」。
    # 2026-12-21 D184 重取（**新增端点**，非放宽）：基金域加 `GET /funds/<code>/nav/resolve/`
    # ——净值解析的唯一读入口（当日或之前最近一条）。视图侧只「解析 date + 非法日期 → 400/1001
    # + 调服务 + 信封」，解析链（库内精确 / ≤date / 一次远程窗口）与载荷组装全在
    # `services/fund/fund_nav_resolve`，故 `orm_queries` / `commits` / `max_func` 三项实测不动（2/0/39），
    # 唯 lines 343 → 366（+23 = 1 个端点含 docstring）。**取不到返回 data:null、绝不编价格**：
    # 历史实现的 1.0 兜底把 1000 元记成 1000 份（006717 事故，见 decisions.md D184）。
    # 2026-12-22 #3922 重取（**新增端点**，非放宽）：再加一个 `POST /funds/nav/resolve/`
    # （批量净值解析）。视图只做「解析 date + 非法 mode → 400/1001 + 调服务 + 信封」，
    # 解析链（库内 / 东财窗口 / 新浪兜底 / 限额 / 负缓存）全在 `services/fund/fund_nav_resolve`，
    # 故 orm_queries / commits / max_func 三项实测不动（2/0/39），唯 lines 366 → 390。
    "backend/app/domains/funds/views.py": {
        "lines": 390,
        "orm_queries": 2,
        "commits": 0,
        "max_func": 39,
    },
    # 2026-10-21 重取（#2478 / #2480，**新增端点**，非放宽）：基金域加 4 个只读端点——
    # 风格箱 3 个（style/latest、style/history、style/portfolio，#2478，日频快照由
    # sync/jobs/fund_style_job.py 写入，视图只做 normalize_fund_code + 调
    # services/fund/fund_style_service + 信封）+ 相似基金 1 个（similar/，#2480，
    # 降级契约在 services/fund/similar_fund_service，视图零 try/except）。orm_queries /
    # commits / max_func 三项实测不动（2/0/39），唯 lines 197 → 263（+66，含端点签名与
    # 口径 docstring）。无可下沉的业务规则，按 `--report` 实测回写。
    "backend/app/domains/importers/views.py": {
        # 2026-11-04 收紧（#2854，**下沉**而非放宽）：`/parse/` 的响应体字段映射与
        # 「total 必须与 source_row_count 同时下发」这条对账契约，从视图搬进
        # `services/importer/orchestrator_parse.preview_response`——视图只留
        # `jsonify(preview_response(result))`。lines 247 → 239、max_func 52 → 43。
        # 直接往视图里塞 4 个新字段会让「视图只做编排」当场破口，故本卡先下沉再改。
        #
        # 2026-10-30 收紧（#2777 脱敏改造，**非放宽**）：两处
        # `except Exception → f'服务器内部错误: {str(e)}'` 改走
        # `core.exceptions.internal_error_message`，顺手删掉重复的
        # `logger.exception`（helper 已把留痕绑进同一次调用）——
        # lines 249 → 247、max_func 53 → 52，其余两维不动。
        "lines": 239,
        "orm_queries": 1,
        "commits": 0,
        "max_func": 43,
    },
    # 2026-10-22 收紧（#2497，**下沉**而非放宽）：删除账户的「有数据不可删 + 级联删除
    # 关联数据 + 清理 position_import_meta 引用」下沉到
    # `services/ledger/ledger_write_service.delete_ledger`（视图只留归属校验 / 调服务 / 异常→信封），
    # 视图层少 5 处 `db.query` ⇒ orm_queries 16 → 10、lines 728 → 701。
    # 起因是线上 500：影子记录的 `attributed_to_ledger_id` 未随持仓删除清理，
    # `DELETE FROM ledgers` 被外键拦下；该清理逻辑正属于业务规则，不该留在视图。
    # 按 `--report` 实测回写，基线只减不增。
    # 2026-10-22 再收紧（#2137，**下沉**而非放宽）：交易编辑 PATCH 的响应组装
    # （Money 反算 + 日期归一 + 新增 fee_breakdown）下沉到
    # `services/transaction/transaction_service.transaction_edit_payload`——给响应加字段若写在
    # 视图里必然变厚（lines 701 → 704 已被守卫拦），而组装属展示职责、本就该在
    # services；顺带删除 `_ymd` 闭包与 10 字段字典。orm_queries / commits 不动
    # （10/0），lines 701 → 679、max_func 60 → 44。按 `--report` 实测回写。
    # 2026-10-24 收紧（#1173，**非放宽**）：把 `_ledger_to_dict`（出参序列化口径）整体下沉到
    # 新增的 `services/ledger/ledger_presenter.py::ledger_to_dict`——与既有
    # `services/common/position_presenter.py`（`enrich_position_dict`）同构：展示层序列化属
    # 「展示口径」，不是 HTTP 编排，留在视图里只会让账户域视图随字段增长持续变厚。
    # 本次顺带加了两个归属字段（`owner_member_id` / `owner_member_name`），
    # 若不下沉就得让 `_ledger_to_dict` 再涨 11 行（max_func 44 → 55，越 60 的硬上限虽未破，
    # 但基线已被顶破）。下沉后 ledgers 679 → 635 行、max_func 44 → 43，
    # `orm_queries` / `commits` 不动（10/0）。按 `--report` 实测**收紧**。
    # 2026-11-07 收紧（非放宽）：销售机构默认排序改按 pinyin_short A→Z，
    # 排序链少 1 行、docstring 压短 3 行 ⇒ 635→634 / 43→42，按 `--report` 回写。
    # 2026-11-12 重取（#3087，**新增端点**，非放宽）：630 → 656。新增
    # `POST /ledgers/<id>/cash-like/reverse-repo/settle/`（逆回购到期回款，D114）——
    # 入参解析/校验与提示语全部在 `services/cash/cash_like_settle.py`（`parse_settle_request`
    # / `settle_message`），归属校验复用 `get_owned_or_404`，视图只剩 19 行
    # 「取参 → 调服务 → 组信封」。`orm_queries` 10 / `commits` 0 / `max_func` 42 三项实测不动
    # （与 #2481 / #2616 / #2685 同先例：新增纯编排端点只重取 lines）。
    # 2026-11-19 收紧（#931，**加字段反而不涨**）：`PATCH /positions/<pid>/` 加到期日时
    # 把「五笔钱白名单 / 金额换算 / 到期日解析」整块下沉到
    # `services/position/position_edit_service.py`（`apply_position_edit`），端点只剩
    # 「取参 → 调服务 → 组信封」，656 → 651。`orm_queries` 10 / `commits` 0 /
    # `max_func` 42 三项不动。按 `--report` 实测收紧。
    # 2026-11-22 重取（#3115 D1，**修复分支接线**，非放宽）：`GET /ledgers/<id>/summary/`
    # 的类现金统计 `get_cash_like_stats` 从 stock/fund/e_account 分支内提到分支外
    # 对所有账户类型出数（bank 录入的账户现金在类现金卡上读不到，见视图内注释）；
    # `split_cash_like_allocation` 随之移到统一接线之后（依赖 money_fund_amount，
    # 顺序由回归网锁定）。净增 10 行 = 调用移位 + 口径注释；`orm_queries` 10 /
    # `commits` 0 不动，`max_func` 42 → 46（get_ledger_summary 分支重构）。
    # 按 `--report` 实测回写。
    # 2026-12-24 收紧（#4017）：delete_ledger_position 改调 transfer_group_service
    # 删流水，视图内少 1 条 db.query（lines 682→680、orm_queries 10→9）。
    "backend/app/domains/ledgers/views.py": {
        "lines": 680,
        "orm_queries": 9,
        "commits": 0,
        "max_func": 46,
    },
    # 2026-10-21 重取（#2481，**新增端点**，非放宽）：加 `GET /api/market/industry-pbroe/`
    # （探市行业 PB-ROE 散点，日频快照由 sync/jobs/industry_pbroe_job.py 写入）——
    # 视图侧只有「get_db() + 调 services/industry/industry_pbroe_service + 信封」，orm_queries /
    # commits / max_func 三项实测不动（0/0/21），唯 lines 61 → 85（+24，新增
    # /industry-emotion/ 端点，纯 HTTP 编排：开 db → 调 service → jsonify，无内联
    # 业务逻辑；增长来自端点签名与口径 docstring）。按 `--report` 实测回写。
    # 2026-10-28 重取（#1460 P2，**新增端点**，非放宽）：加
    # `GET /api/market/asset/<asset_key>/history/`（资产日线历史，按需回填在
    # services/market/market_history_service 内完成）——视图仍是「解析参数 → 调 service → 信封」，
    # 实测 orm_queries / commits 均为 0，max_func 21 → 34、lines 85 → 124，增长全部
    # 来自新端点的签名与口径 docstring（含错误码 400/404/503 的说明）。
    # 2026-12-16 qiangungun guide 只读出口（+17）：行业投资分 / 周度信号两个薄 API，
    # 纯调 service（orm_queries/commits/max_func 均不变）；契约说明下沉到 service docstring。
    # 2026-12-16 基金池优选榜单只读出口（+21）：GET /api/market/fund-pool/ 仍是薄编排
    # （get_db → resolve_fund_pool → 信封），读库与 stale 判定全在 service，
    # orm_queries/commits/max_func 三项不变。
    # 2026-12-17 #3718 黑马候选池只读出口（+24）：GET /api/market/blackhorse-candidates/
    # 仍是薄编排（get_db → resolve_blackhorse_candidates → 信封），查询/stale/空态口径
    # 全在 services，orm_queries/commits/max_func 三项不变。按 --report 实测回写。
    # 2026-12-20 中欧财富股债性价比只读出口（+12）：GET /api/market/qiangungun-stockbond/
    # 仍是薄编排（get_db → get_latest_stockbond → 信封），查询/stale/历史序列口径
    # 全在 services，orm_queries/commits/max_func 三项不变。按 --report 实测回写。
    # 2026-12-30 探市「经理评分前 20% 榜」只读出口（+40）：GET /api/market/manager-score-board/ 仍是
    # 薄编排（取 limit → get_db → resolve_manager_score_board → 信封），阈值/排序/缺失维度/空态与
    # stale 判定全在 services/manager/manager_score_board，orm_queries / commits 仍为 0 / 0；
    # max_func 34 → 36 与 lines 198 → 238 来自新端点的 query 解析与契约 docstring。按 --report 实测回写。
    "backend/app/domains/market/views.py": {
        "lines": 238,
        "orm_queries": 0,
        "commits": 0,
        "max_func": 36,
    },
    # 2026-12-04 收紧（**非放宽**）：持仓候选 → 记录的字段映射下沉到
    # `services/importer/holding_candidates.py`（名称反查的 type 归并、告警随行、
    # 快照日解析都属业务规则），视图只留编排 ⇒ 214→187、max_func 48→44
    # 2026-12-08 收紧（**非放宽**）：#3499 修 AI 识别静默截断，响应元信息组装
    # 收敛为 _result_data 单一出口（docstring 与重复注释一并精简），视图函数
    # 最长函数 44 → 37，行数维持 187。按 --report 实测回写，只减不增。
    # 2026-12-08 再取（**真实增长**）：文本通道补 duplicate_hint（识别成功后
    # 登记内容指纹 + 三个返回分支透传），并把 parse 的三分支响应组装收敛为
    # 字典分派单一出口。lines 187→189（+2 为必要功能增长），max_func 仍 37、
    # orm_queries/commits 均未变。按 --report 实测回写。
    "backend/app/domains/ocr/views.py": {
        "lines": 189,
        "orm_queries": 1,
        "commits": 0,
        "max_func": 37,
    },
    # 2026-10-24 重取（#871 / #2133 收敛，**方案 C**，非放宽）：TWR 两套实现二选一，
    # 保留 `#2133` 的日因子引擎（pnl_calendar daily_pnl 连乘，与收益日历同源），
    # `#2133` 的 `GET /api/performance/twr/` 端点**恢复在役**（welcome 页在用）；
    # `#871` 的组合级 TWR 走既有 `/xirr/` 的 `method=twr` 分派（新增 1 参 + 日志
    # 下沉 services）。故 lines 由 D 化时的 83 回到 108（dev 原版 110 − 日志下沉 2）。
    # 按 `--report` 实测回写。
    "backend/app/domains/performance/views.py": {
        "lines": 108,
        "orm_queries": 0,
        "commits": 0,
        "max_func": 31,
    },
    # 2026-10-30 收紧（PR #2754，组合重名）：名称唯一性校验与写路径下沉
    # `services/portfolio/portfolio_service.py` 的 `assert_portfolio_name_available` /
    # `create_portfolio_record` / `update_portfolio_record`，视图回到
    # 「parse → 调 service → 组信封」，错误码只留一张 `_NAME_ERROR_STATUS` 映射。
    "backend/app/domains/portfolios/views.py": {
        "lines": 150,
        "orm_queries": 0,
        "commits": 0,
        "max_func": 22,
    },
    # 2026-10-30 重取（**新增端点**，非放宽）：手动补齐行业映射
    # POST /industry-map/refresh/ 落地（+27 行 / max_func 19→22：symbol 收集在
    # portfolio_service.collect_family_map_symbols，「用户动作触发 job」按 R6
    # 属视图层编排——领域服务不得反向调 DataSyncOrchestrator，故编排调用留在
    # 视图（ocr/views.py 调 ImportOrchestrator 同款先例），视图只有
    # 收集 → 调编排器 → 组信封；orm_queries / commits 仍为 0。
    # 此前 133 → 123 是 #2754 收敛（name 校验下沉）。
    # 2026-10-18 重取（#2326，**新增端点**，非放宽）：基金转换 P0/P1 落地——
    # 试算 POST /api/positions/conversion/estimate/ 与提交 POST /api/positions/conversion/
    # （设计 docs/working-notes/fund-conversion-design-2026-10-17.md）。视图侧只有
    # 「parse_body + 调 conversion_service + 组信封」：业务校验 ValueError 与幂等
    # SBException(1003/409) 均由全局异常处理器收敛，视图零 try/except；
    # orm_queries / commits 不变（6/0）、max_func 不变（57）。positions 288 → 320。
    # 按本文件既有先例以 `--report` 实测回写，非手工拍数。
    # 2026-10-20 重取（#2372，**下沉**而非放宽）：持仓明细 / 删除的兜底流水匹配原按
    # (symbol, account_name)——account_name 是可编辑快照，真库重名账户（支付宝×2 /
    # 天天基金×2）下会把别家流水串进明细、甚至误删别家流水（删除不可恢复）。现下沉为
    # `query_transactions_by_identity` 按 (ledger_id, symbol) 收敛，两处共用同一份判据；
    # 视图层因此少了 2 处 `db.query(Transaction)` ⇒ orm_queries 6 → 4（**收紧**）。
    # lines 320、commits 0、max_func 57 均不动。按本文件既有先例以 `--report` 实测回写。
    # 2026-10-28 重取（#2712，**再次下沉**）：持仓流水端点原在视图里做两段
    # `order_by(...) + 逐行组 dict`（含日期归一 / 资产类型兜底），已整体下沉为
    # `position_service.list_position_transactions` + `serialize_position_transaction`，
    # 与 `/api/transactions` 共用同一套排序与序列化口径。
    # 视图因此 lines 320 → 288、orm_queries 4 → 2（**收紧**），按既有先例以 `--report`
    # 实测回写；max_func 仍为 57（未动）。
    # 2026-10-29 重取（#2740 / D70，**新增端点，非放宽**）：新增
    # `GET /api/positions/<id>/advisor-context/`（投顾组合的主理人调仓提示，只读）。
    # 该端点体只做「取持仓 → 品类校验 → 调 `services/advisor/advisor_position` → 组信封」，
    # limit 夹取与调仓口径都在服务层——**不含任何业务规则**，正是本守卫要保住的形态。
    # 同 PR 顺手把 `portfolio_id` 改派的「目标存在 + 归属本家庭」校验下沉为
    # `position_service.resolve_portfolio_change`（与 #2372 的 `resolve_ledger_change` 同形态），
    # 于是 lines 288 → 307（**净 +19 = 端点编排 +19**）、orm_queries 2 → 1（**收紧**）、
    # max_func 57 / commits 0 不动。之所以不做净零：本文件其余部分是价格区间拦截 / 货基归一
    # 等既有规则，动它们属另一件事（范围外），换行数的正当路径是**下沉规则**而不是
    # 把无关重构塞进这张卡；端点本身已无进一步下沉空间（服务不再拥有 HTTP 语义）。
    # 2026-11-04 收紧（307 → 282，**净减**）：写路径的成交价区间拦截整段下沉为
    # `services/price/price_range_service.validate_trade_price_within_range`（形态正是守卫要的
    # 「视图只做 HTTP 编排」）。同批修复场外品种误入区间校验的缺陷：此前不判场所，
    # 场外基金裸码会被归一成场内代码去抓日线，且与深市股票同码时（000001 华夏成长 vs
    # 平安银行）会拿股票区间拦截基金申购。orm_queries / commits / max_func 三项不动。
    # 2026-11-23 账户可见性读路径（#3246 第三段）：281 → 298。**不是新增业务规则**，
    # 而是给列表端点传 `visible_ledger_id_set(db)`（9 参 facade 被 ruff 拆成一行一参 = +8）
    # 并给两个单行端点补 `assert_ledger_visible`（+2）。判定与过滤全在
    # `domains/ledgers/visibility` 与 `services/position/position_display`，视图仍是纯编排；
    # orm_queries / commits / max_func 三维实测不动（1 / 0 / 57）。
    # 三期 D（给既有端点补作用域，非放宽）：298 → 303。列表端点多传一个 `q.portfolio_id`
    # 实参（+1），并把 `ValueError`（组合不存在 / 与 ledger_id 互斥）映射成 400（+4）——
    # 归属解析在 portfolio_service / position_display，视图仍零业务规则。
    # 2026-12-07 重取（记账页「本次变更」，**新增端点，非放宽**）：新增
    # `POST /api/positions/preview/`（持仓变更预演，只读）。端点体只做「解析 + op_type
    # 白名单 + 调 `services/position/position_preview` + 信封」，预演本身是「真跑一遍写路径再整体
    # 回滚」——服务层实现，视图无算法。同 PR 把这段前端提的两个前置（`op_type` 白名单、
    # 货基 type 归一）从视图下沉到新模块 `services/position/position_entry_normalize.py`
    # （预览与提交必须同口径，留在视图则要复制一份），视图因此 −25 行；净 lines 303 → 311
    # （**+8 = 端点编排 +18 − 下沉 −25 + 净空行**），orm_queries 1 / commits 0 不动，
    # max_func 57 → 47（**收紧**：`create_position` 里那 12 行内联归一搬走了）。
    # 不把无关端点也拆掉凑净零：同类改动属另一件事（同 2026-10-29 判例）。
    # 2026-12-24 收紧（#4017）：流水写入与查询下沉 service，视图少 1 条 db.query（lines 311→307、orm_queries 1→0）。
    # 2026-12-24：持仓流水序列化下沉到 position_txn_read.serialize_position_transactions，
    # 视图少 1 行（307→306）；orm_queries / commits / max_func 未变。
    "backend/app/domains/positions/views.py": {
        "lines": 306,
        "orm_queries": 0,
        "commits": 0,
        "max_func": 47,
    },
    # 2026-10-16 升入存量冻结（#2255 收敛合并，**非放宽**）：CNB 侧 fund-risk 两端点
    # （fund-risk-ranking / fund-risk-types）随收敛移植进本文件（+43 行——两段视图全是
    # 「入参校验 + 调服务 + 信封」的纯编排，orm_queries / commits / max_func 三项实测不动），
    # 394 → 437 顶破新文件上限 400。本文件 2026-10-09 才建（晚于 09-19 冻结日，故此前一直走
    # NEW_FILE_LIMITS），现已是 14 个端点的存量域文件、全部函数 ≤ 30 行，**没有业务规则可下沉**
    # （守卫正解「搬去 services」在本文件已无标的——每段都只剩薄编排）。按本脚本自述的通道
    # 「同时改 LEGACY_VIEWS + BASELINE + 过评审」升入存量冻结集（此后任何端点再生长都会被
    # 「只减不增」拦下），四维实测值取自 `--report`，非手工拍数。
    # 2026-10-17 重取（#2272 新增 pro 端点，详见上方 dated 条目）：437 → 458，其余三维不动。
    # 2026-10-17 再取（#2278 新增 index-returns/index-weights 端点，详见上方 dated 条目）：458 → 502，其余三维不动。
    # 2026-10-17 三取（#2275 新增 index-etf-compare 端点）：502 → 528，其余三维不动——
    # 与同族端点一致的薄编排（入参解析 / 调服务 / 组响应），业务规则全部下沉 etf_compare.py。
    # 2026-10-17 四取（#994 Phase 2 新增 pro-insight 端点）：528 → 548，其余三维不动——
    # 同族薄编排，聚合逻辑全在 pro_insight.py。
    # 查询口径全在 services/fund/fund_risk_ranking.py::user_flags_for_codes），端点本身只多一行调用。
    # orm_queries / commits 仍为 0、max_func 30 不动，唯 lines 548 → 570
    # （+22：助手 10 行 + 两个入参透传 + import 多行展开）。按 `--report` 实测回写。
    # 2026-10-17 六取（#994 Phase 2 **新增 pro-risk 端点**，非放宽）：给 products 加
    # `GET /api/products/pro-risk/`（BIAS + 波动率 + VaR 聚合，计算全在
    # `services/pro/pro_risk.py` + `services/analytics/var.py`）——视图侧只有
    # 「parse_query + get_db() + 调服务 + 信封」，570 → **610**（+40），
    # `orm_queries` / `commits` 仍为 **0**、`max_func` 30 不动（口径与降级 reason
    # 全在 services，无业务规则可下沉）。增量三处：新端点（含口径 docstring）+
    # 两条 import + ValueError→400 防御
    # （防空白/纯前缀 symbol 过 schema 后服务层归一为空时漏 500，与 index-returns
    # 同族范式）；同卡顺手修 pro-insight 误用 `market_session_factory`（该端点经
    # calculate_symbol_xirr 读 user 域表，双库生产必 500）→ 改路由会话 `get_db()`，
    # 属「接线修正」不推高 max_func。按本文件既有先例以 `--report` 实测回写。
    # 2026-10-18 七取（#994 Phase 2 **新增 pro-allocation 端点**，非放宽）：给 products
    # 加 `GET /api/products/pro-allocation/`（当前标的 vs 家庭持仓相关性，聚合在
    # `services/pro/pro_allocation.py`、计算全在 `analytics/correlation.py`）——视图侧
    # 只有「parse_query + get_db() + 调服务 + 信封」，`orm_queries` / `commits`
    # 仍为 **0**、`max_func` 30 不动：相关性口径、60 日样本门槛、零方差降级全在
    # services/analytics，视图层没有业务规则可下沉。
    # 行数两笔：610 → 645（本端点 + import + ValueError→400 防御），再因
    # rebase 到合并后的 dev（#2314 / #2318 等同期改动）落到 **639**——后者不是
    # 本卡的生长，取 `--report` 实测值，不手工倒推。
    # 2026-10-31 收紧（**非放宽**）：`product_trend` 的「降级品类」docstring 更正口径
    # （指数有独立 `index_daily` 分支，不再误列为「无序列数据源」），顺手把同段说明压到
    # 原有行数——lines 639 → 638，`orm_queries` / `commits` / `max_func` 不动（0/0/30）。
    # 2026-12-14 #3625 收紧 638 → 637：走势叠加层的「累计分红折算」不在视图层做，
    # 编排下沉到 `services.timeline.trade_timeline.build_trade_timeline_for_request`（market 域取
    # 分红序列 + user 域取流水），视图只留 `_is_authenticated` 判定 + 调服务 + ValueError→400。
    # 明细浮动成因（不手工倒推）：import 由两行合成一行、服务调用改单行后净减 1 行。
    # 2026-12-16 形态二「市场背景」（**新增端点**，非放宽）：给 products 加
    # `GET /api/products/industry-profile/`（标的申万一级归属，股票/ETF 直查 sw1、
    # 指数经成分股聚合），视图侧只有「parse_query + 调 product_industry_profile +
    # 信封」；裸码对齐、覆盖率披露、「非指数官方行业权重」口径与空态全在 services，
    # `orm_queries` / `commits` / `max_func` 仍为 **0 / 0 / 30**。按 `--report`
    # 实测回写：products 637 → 656。
    # 2026-12-17 重取（#3719，**新增端点**，非放宽）：给 products 加只读
    # `GET /api/products/manager-tenures/`（净值图经理任期色带；按 code 返回任期段，
    # 本地优先 + fundfof 缺口兜底），视图侧只有「parse_query + 调
    # services.manager.manager_tenure_overlay + 信封」；本地/远端取舍、TTL 缓存、禁用、
    # 失败降级、共管/在任判定全在 services，`orm_queries` / `commits` / `max_func`
    # 仍为 **0 / 0 / 30**。按 `--report` 实测回写：products 656 → 672。
    # 2026-12-22 重取（**新增端点**，非放宽）：给 products 加只读
    # `GET /api/products/manager-score/`（经理详情页评分/画像，走用户通道）——
    # 视图侧只有「parse_query + 调 services.manager.manager_score.build_manager_score +
    # 信封」，用户连接门控、缓存优先、上游归一化、持久化/历史追加全在 services；
    # `orm_queries` / `commits` / `max_func` 仍为 **0 / 0 / 30**。按 `--report` 实测回写：
    # products 672 → 701。
    # 2026-12-23 经理深度分析 S3/S4（#4000 同批）：701 → 799 / max_func 30 → 35。
    # 增量是**两个新端点**（GET 深度分析 + POST/DELETE 市值档认定）的入参解析与组信封：
    # 分析编排全在 `services/manager/manager_deep_analysis`，认定的读写与留痕降级在
    # `services/manager/manager_cap_tier_override`（含「建议档取不到不挡保存」的 try/except，
    # 视图侧不留异常分支）。`orm_queries` / `commits` 仍为 **0 / 0** —— 视图不碰库，
    # 两个域各自开会话再调服务，跨域不 join。
    # 2026-12-24 经理「说与做一致性」P2（#4037）：799 → 830。增量是**一个新端点**
    # （GET manager-say-do）的入参解析与组信封：取数（含 `.OF` 后缀归一）、摘句定位、
    # 三档枚举映射、快照/负缓存/单飞锁/关停开关全在 `services/manager/manager_say_do.py`；
    # 视图只开会话、调服务、404 兜底。`orm_queries` / `commits` / `max_func` 仍为 0 / 0 / 35。
    # 2026-12-24 月度配额闭环（#4038）：830 → 826。把「市值档认定 + 按家庭配额 +
    # 分析」的跨域编排下沉到 `services/manager/manager_deep_quota.py::build_with_quota`，
    # 视图只合并两个 with 开会话、调编排、404 兜底，净减 4 行。`orm_queries` /
    # `commits` 仍 0 / 0；`max_func` 实测 34（≤35）。
    "backend/app/domains/products/views.py": {
        "lines": 826,
        "orm_queries": 0,
        "commits": 0,
        "max_func": 35,
    },
    # 2026-10-16：#2255 收敛合并带入 CNB 域 D 对账（duoduobei/fundmate#477/#486）代码，225→311 重取基线（守卫自述「确因合并需要重取基线」场景）
    # 2026-10-19：#541 域 E 由「只读列表」扩为「列表 + 补记」，311→390 重取基线。
    #   已按本守卫的正解先下沉业务规则：金额/日期解析与落库全在
    #   `services/dividend/dividend_tax_service.record_tax_from_payload`，视图只剩参数校验与组响应。
    #   增量是**两个新端点**（GET 扩字段 + POST 补记）的拆包与注释，不是业务规则回流。
    # 2026-11-08：第二轮补产品名时把「批量查名 + 差异列表取数口径」写进了视图，
    #   触发本守卫红线。按正解下沉到 `services/reconciliation/reconciliation_query.py`（视图只留
    #   入参解析 + 调服务 + 组响应），实测回写 390/2 → 381/1（只减不增）。
    # 2026-11-12：`get_ledger_snapshot_consistency` 下沉到 `services/reconciliation/reconciliation_consistency.py`
    #   （`services/reconciliation/reconciliation_service.py` 已顶 `guard_service_size` 冻结基线，新增 helper 无处可放）。
    #   视图因此多一行 import；同块内 `dividend_tax_service` 三个名字本是单行可容纳，
    #   现合并为一行（106 列），净减 3 行 ⇒ 379→378，仍只减不增。
    # 2026-11-15：差异出参加 `asset_type`（补录表单要判「能不能按金额 + 当日净值填」）。
    #   按正解把整段「份额换算 + 产品名 + 品种」下沉到
    #   `services/reconciliation/reconciliation_query.serialize_discrepancies`，视图只留入参解析与信封；
    #   实测回写 378→358，其余三维不动（只减不增）。
    # 2026-12-22 #3872：新增 `DELETE /discrepancies/<id>/ignore/`（撤销忽略）。为不撑厚视图，
    #   顺带把「忽略」的状态写入 + 审计（原在视图里直接掌 ORM）下沉到新文件
    #   `services/reconciliation/reconciliation_ignore.py`，两个 handler 只留入参解析 + 调服务 + 404；
    #   另抽 `_json_body()` 收掉四处重复的判空。实测 358→342、query 1→0、max_func 48→30。
    "backend/app/domains/reconciliation/views.py": {
        "lines": 342,
        "orm_queries": 0,
        "commits": 0,
        "max_func": 30,
    },
    # 2026-12-20：合并后 views.py 取的是 GitHub 侧 25 行 / max_func 7 的那份
    #   （2f7297b58 把 #3817 的 `page` 注释压回 docstring 一行、`page` 内联进调用），
    #   故基线回落到 25 / 7（`test_view_thickness_guard` 要求基线与实测**贴合**）。
    "backend/app/domains/search/views.py": {
        "lines": 25,
        "orm_queries": 0,
        "commits": 0,
        "max_func": 7,
    },
    "backend/app/domains/securities/views.py": {
        "lines": 72,
        "orm_queries": 1,
        "commits": 0,
        "max_func": 35,
    },
    # 2026-10-18 重取（#2131，**新增端点**，非放宽）：给 summary 加 `GET /summary/cleared-cycles/`
    # （清仓周期统计，账本对齐 A' 卡）——从流水聚合「首买→末卖」周期与跨周期汇总，
    # 计算全在 `services/analytics/cleared_cycles.py`，视图侧只有「入参解析 + 调服务 + 信封」，
    # `orm_queries` / `commits` 仍为 **0**、`max_func` 不变（31）。summary 245 → 272 行
    # （+27，含端点签名与 3 行 docstring——口径说明留在 service，视图不重复）。
    # 同 #2141「新增功能但视图变薄」先例：无可下沉的业务规则，按 `--report` 实测回写。
    # 2026-10-23 重取（#2134，**新增端点**，非放宽）：给 summary 加 `GET /summary/benchmark-excess/`
    # （账户/组合/家庭区间收益 vs 基准指数超额收益，账本对齐-D 卡）——三条口径（scope 区间
    # 收益 / 指数区间涨跌幅 / 超额）与全部降级原因全在 `services/analytics/benchmark_excess.py`，
    # 视图侧只有「入参解析 + 必填校验 + 调服务 + 信封」，`orm_queries` / `commits` 仍为 **0**、
    # `max_func` 不变（31；新端点 span 29 ≤ penetration 的 31）。summary 272 → 305 行
    # （+33：import 1 + 空行 2 + 装饰器/签名/docstring 9 + 编排 21；docstring 写清
    # 「互斥参数 / 诚实降级不造数」口径，同 #2141「口径 docstring 值得写清」之例）。
    # 同 #2131（账本对齐 A'，上一张同系列卡）先例：无可下沉的业务规则，按 `--report` 实测回写。
    # 2026-10-24 重取（#2135，**新增端点**，非放宽）：加 `GET /summary/pnl-attribution/`
    # （区间收益归因）——业务逻辑全在 `services/pnl/pnl_calendar.py`（`compute_range_attribution`），
    # 视图侧只有「入参解析 + 互斥校验 + 调服务 + 信封」，`orm_queries` / `commits` 仍 **0**、
    # `max_func` 不变（31）。含 #2134 端点在内按 `--report` 实测回写（rebase 两卡叠加后重测）。
    # 同 #2131 先例：新增端点但纯 HTTP 编排，按 `--report` 实测回写基线。
    # 2026-10-24 重取（#1173，**新增过滤参数**，非放宽）：给 summary 的 4 个端点
    # （`/summary/` `/summary/sankey/` `/summary/distributions/` `/summary/groups/`）
    # 加 `member_id` 查询参数——按家庭成员档案切片持仓与汇总。切片口径全在
    # `services/summary/`（「成员 → 账户集合」收口在
    # `services/family/family_member_service.ledger_ids_for_member`，持仓/资产/盈亏同一份集合），
    # 视图侧只有「入参解析 + 调服务 + 信封」，`orm_queries` / `commits` 仍 **0**、
    # `max_func` 不变（31）。
    # 增量构成：summary 327 → 334（+7 = import 2 + `MemberSliceQuery` 解析 4 + 注释 1）。
    # 参数校验走新增的 `domains/summary/schemas.py::MemberSliceQuery` + `parse_query`
    # （pydantic，非法值 → 422），与 positions 域 `PositionListRequest` 同一套惯例——
    # **不**在视图里手写 `int(request.args.get(...))`：非法值静默变成「不筛」会让用户
    # 以为筛了成员、实际看的是全量。
    # 解析语句必须放在 `try` **之外**：这 4 个端点的 `except Exception` 会把 abort(422)
    # 吞成 500（HTTPException 是 Exception 子类）。
    # 2026-10-25 重取（#2595，**新增查询参数 + 口径 docstring**，非放宽）：给
    # `GET /summary/penetration/` 加 `ledger_id` / `portfolio_id` 两个可选参数（互斥，
    # 均不传=家庭级）——口径解析、归属校验、成员账本继承全在
    # `services/common/scope.py`（唯一出口，穿透与归因共用），视图侧增量只有
    # 「两行入参解析 + 3 行 ValueError→400（与 pnl-attribution 同款，冲突参数必须
    # 回 400 而不是 500）+ 6 行 docstring 写清互斥与继承语义」。
    # `orm_queries` / `commits` 仍为 **0**——没有任何查询或事务边界回到视图，
    # 没有可下沉的业务规则。按 --report 实测回写：334 → 346、max_func 31 → 43
    # （穿透端点自身 span 43 ≤ 硬上限 60）。同 #2134 / #2135 先例。
    # 2026-11-23 账户可见性读路径（#3246 第三段 / D127）：443 → 445。`/summary/` 与
    # `/summary/distributions/` 各补一个 `visible_ledger_id_set(db)` 实参（+1 import 行、
    # +1 局部变量），聚合口径全在 `services/summary/` 与 `services/common/summary_scope.py`，
    # 视图仍零 ORM 查询、零事务（orm_queries / commits / max_func 三维实测不动）。
    "backend/app/domains/summary/views.py": {
        # 2026-11-28 重取（D135 组合快照，`/summary/snapshots/` 多一个可选 `portfolio_id`：
        # 解析 +1 行、实参同一行；docstring 压缩抵掉 ⇒ 450 → 448，真实收敛）。
        # 2026-11-28 重取（三期 D，**给既有端点补作用域**，非放宽）：445 → 450。
        # `pnl-calendar` / `cleared-cycles` 各多一个可选 `portfolio_id`（+2 行解析、+1 行实参、
        # docstring 互斥说明 +2）；成员 / 归属解析全在 services，视图仍零查询、零事务。
        # #2617 新增 GET /summary/position-structure/（持仓结构）后 346 → 379：
        # 该端点只做入参解析 + 调 services，无 ORM 查询、无 commit；
        # 业务口径全部在 services/position/position_structure.py，故只重取 lines。
        # 2026-10-26 重取（#2616，**新增端点**，非放宽）：379 → 403。新增
        # `GET /summary/cash-flow/`——`ledger_id` 必填校验、异常→HTTP 信封，业务口径
        # 全在 `services/cash/cash_flow_service.py`；`orm_queries` / `commits` 仍为 0，
        # `max_func` 43 不动（新端点函数体 21 行 ≤ 60）。与 #2134 / #2135 / #2617 同先例。
        # 2026-10-27 重取（#2681，**给既有端点补作用域**，非放宽）：403 → 407。
        # `GET /summary/cash-flow/` 增加 `portfolio_id`（与 `ledger_id` 二选一），视图侧
        # 增量只有「把必填校验换成两个可选参数 + docstring 写清互斥」；成员账本解析在
        # `services/common/scope.py::member_ledger_ids`、互转抵消在
        # `services/performance/cashflow_layers.py`，视图仍零查询、零事务。
        # 2026-10-27 重取（#2685，**新增只读清单端点**，非放宽）：407 → 421。新增
        # `GET /summary/benchmarks/` 只把常量 `BENCHMARK_INDICES` 摊平成 `[{code,name}]`，
        # 不含查询 / 事务 / 业务判断（前端下拉改为从这里取，删掉两处硬编码）；
        # 曲线计算在 `services/analytics/benchmark_excess.py::_build_cum_series`。
        # 2026-10-30 收紧（#2777 脱敏改造，**非放宽**）：16 处 5xx 分支改走
        # `core.exceptions.internal_error_payload`——信封组装属契约实现、不属视图职责，
        # 每处从 1~7 行压回 1 行，421 → 412；`orm_queries` / `commits` / `max_func` 不动。
        # 2026-10-31 重取（#2774，**给既有端点补区间参数**，非放宽）：412 → 419。
        # `GET /summary/cleared-cycles/` 增加 `start_date` / `end_date`（按末卖日裁剪），
        # 视图侧增量只有 2 行 kwargs、2 行 `ValueError`→400（格式错 / 起止倒置必须回
        # 400，不能静默当作「不过滤」）与 docstring；聚合与裁剪全在
        # `services/analytics/cleared_cycles.py`，`orm_queries` / `commits` 仍为 0，
        # `max_func` 43 不动（该端点函数体仍在 60 行硬上限内）。
        # 2026-10-31 重取（#2773，**给既有端点补可选参数**，非放宽）：419 → 423。
        # 同一个 `GET /summary/cleared-cycles/` 再加 `include_post_clear` 布尔参数，
        # 视图侧增量只有「多解 1 个 query 参数 + 多传 1 个 kwarg + docstring 一行指向
        # 服务层」；涨跌幅计算与四个状态码在 `services/analytics/cleared_cycles.py`，
        # 净值取数在 `NavService.get_navs_at_or_before`，视图零 ORM 查询、零事务，
        # `max_func` 43 不动。与 #2774 / #2681 同先例。
        # 2026-11-03 重取（首页「最新收益」卡，**新增只读端点**，非放宽）：423 → 441。
        # 新增 `GET /summary/today-pnl/`——只做 `get_family_id()` + 调
        # `services/pnl/today_pnl.py` + 异常→HTTP 信封；当日盈亏口径（`Σ 分项 ≡ 合计`、
        # 估值定格 / 官方净值的状态判定）全部在服务层复用 `pnl_calendar._compute_days`，
        # 视图零 ORM 查询、零事务，`max_func` 43 不动（新端点函数体 14 行 ≤ 60）。
        # 与 #2616 / #2617 / #2685 同先例。
        # 2026-11-07 收紧（D92 通用当日估值，**非放宽**）：441 → 438。
        # `GET /summary/today-pnl/` 补 `dimension` / `ledger_id` / `portfolio_id`
        # 三个可选入参，但端点 docstring 由 6 行压到 1 行、参数白名单下沉
        # `TodayPnlQuery`、分组与作用域解析全在 `services/pnl/today_pnl.py`，视图
        # 净减 3 行。orm_queries / commits / max_func 实测仍 0 / 0 / 43。
        # 2026-11-09 重取（资金流动 / 收益归因全周期复盘，**补 API 契约说明**，非放宽）：
        # 438 → 443。两个既有端点的 docstring 补 `start_date=inception`（投资以来）的
        # 起点解析、响应新增 `first_txn_date`，以及全周期归因强制逐日现算的耗时提示；
        # 视图零新增入参、零 ORM 查询、零事务，`orm_queries` / `commits` / `max_func`
        # 实测仍 0 / 0 / 43。口径实现全在 `services/cash/cash_flow_service.py` 与
        # `services/pnl/pnl_calendar.py`。与 #2774 / #2681 同先例。
        # 2026-12-07 重取（清仓轮次可下钻，**给既有端点补两个可选布尔参数**，非放宽）：
        # 448 → 450。`GET /summary/cleared-cycles/` 增加 `include_legs` / `include_open`，
        # 视图侧增量就是 **2 行布尔解析 + 2 行实参**，而 docstring 同时压缩了 5 行
        # （旧版为两个参数各写一段，新版一句话说清「默认关 + open_cycles 不进样本」）。
        # 轮内逐笔、FIFO 配对、进行中轮次的产出全在
        # `services/analytics/cleared_cycles.py::_aggregate`，视图仍零 ORM 查询、
        # 零事务，`max_func` 实测 43 **不动**（压缩后甚至比原来更短）。与 #2774 / #2773 同先例。
        "lines": 450,
        "orm_queries": 0,
        "commits": 0,
        "max_func": 43,
    },
    "backend/app/domains/temperature/views.py": {
        "lines": 140,
        "orm_queries": 0,
        "commits": 0,
        "max_func": 38,
    },
    # 2026-10-28 收紧（#2720，**下沉**而非放宽）：CSV 导出的取数 / 有效交易日排序 /
    # 逐行金额换算下沉到 `services/transaction/transaction_service.build_transactions_csv`，视图只留
    # 「取会话 → 调服务 → 包 Response」。顺带复用 `order_by_effective_day(descending=False)`，
    # 让导出与列表页共享同一份「有效交易日」口径——初版在导出里手抄了一份 coalesce，
    # 且单元格兜底写成 trade_date 单列，空交易日的行整批沉底（守卫之外的口径漂移）。
    # lines 138 → 85、max_func 60 → 25、orm_queries 2 → 1。
    # 2026-11-01 重取（**新增端点**，非放宽）：给 transactions 加 `GET /api/transactions/<id>/`
    # （交易流水页「行展开详情」按需取；列表页不再为每行预取溯源与持仓现状）。视图侧只有
    # 「调 build_transaction_detail + 404 + 组信封」，行组装与持仓现状查询全在 services；
    # orm_queries / commits / max_func 三项**实测不动**（1 / 0 / 25），无业务规则可下沉。
    # 按本文件既有先例以 `--report` 实测回写：lines 85 → 95。
    # 2026-11-01 再回写（**新增端点**，非放宽）：`GET /api/transactions/summary/` 是汇总条
    # 的数据源（设计 §四，净投入公式在 `services.build_transaction_summary`）。视图侧只
    # 「调服务 + 组信封」；筛选参数解析**下沉**为 `services.filters_from_args`（列表与汇总
    # 共用一份字段映射），views 因此净减 9 行。剩下 +14 = 端点 4 行 + `import` 从 1 行拆成
    # 6 行（ruff 行长限制，第五个符号放不下）。orm_queries / commits / max_func 三项
    # **实测不动**（1 / 0 / 25）。
    # ⚠️ 这已是同一文件两次因「再加一个只读端点」而回写基线。**下次再加端点前先拆模块**
    # （如 `transactions/read_views.py`），别再让 100 变成 110——基线只减不增的前提是
    # 「厚度来自业务规则」，而连续加薄端点会让它变成「视图像个收纳箱」。
    # 2026-11-23 账户可见性读路径（#3246 第三段）：100 → 105。同样**不是加端点**（上条告诫
    # 的正是「别再加薄端点」）：4 个既有端点在原调用里补 `visible_ledger_id_set(db)` 实参，
    # 过滤在 `transaction_service` 的 `_filtered_transaction_query` 单点收口，视图只多一行
    # import。orm_queries / commits / max_func 三维实测不动（1 / 0 / 25）。
    # 2026-12-24 收紧（#4017）：业务编排下沉 service（lines 105→98、max_func 25→18）。
    "backend/app/domains/transactions/views.py": {
        "lines": 98,
        "orm_queries": 1,
        "commits": 0,
        "max_func": 18,
    },
    "backend/app/domains/usage/views.py": {
        "lines": 68,
        "orm_queries": 0,
        "commits": 0,
        "max_func": 27,
    },
    "backend/app/domains/users/views.py": {
        "lines": 129,
        "orm_queries": 5,
        "commits": 0,
        "max_func": 35,
    },
    # 2026-11-03 收紧（#2850，**下沉**而非放宽）：把 `/enums/` 的载荷组装（十余张映射
    # 拼成响应体）下沉到 `services/common/enums_service.build_enums_payload`，视图只留
    # jsonify 信封。lines 128 → 107。
    # 不收紧会静默失效：基线停在 128 时，后续再加行也不会红。
    # 2026-12-12 收紧（#3592，下沉而非放宽）：确认日的 QDII 判定 + 日期计算 +
    # 净值日反推整块搬进 `services/fund/fund_confirm_date_service`，视图只留参数解析与信封。
    # lines 107 → 102 / max_func 38 → 32。
    "backend/app/domains/utils/views.py": {
        "lines": 103,
        "orm_queries": 0,
        "commits": 0,
        "max_func": 33,
    },
    # 2026-10-28 收紧（#2720，**下沉**而非放宽）：清仓「特别关注」的条件判定
    # （180 天 / 6 笔阈值 + 有效日期兜底）下沉到
    # `services/watchlist/watchlist_service.smart_prompt_conditions`，视图只留取数 + 组信封。
    # lines 622 → 570（orm_queries 14 / max_func 53 不动）。
    # #1864：`/trends/` 取数下沉到 `services/watchlist/watchlist_trends.py`（裸码 / 场所判据），
    # 视图只剩参数解析 + 组信封；合两侧 dev 后实测 604→570 行 /
    # 14→12 query / 53→46 max_func。
    # 2026-12-31 收紧（#4298，**下沉**而非放宽）：自定义分组拖拽排序的规则
    # （名称唯一校验 / 新建 sort_order=max+1 / 按 ordered_ids 落库）下沉到
    # `services/watchlist/watchlist_groups.py`，视图只留入参解析 + 调服务 + 组信封；
    # lines 仍为 570 / max_func 46 不动，orm_queries 12→10（分组相关 4 处直接查询移出视图）。
    # #4296（#3855 收尾）：下线 `/holding-gaps/` 与 `/reconcile/` 两个端点，
    # 合 dev（#4298）后实测回写：lines 570→531、orm_queries 12→10。
    "backend/app/domains/watchlist/views.py": {
        "lines": 531,
        "orm_queries": 10,
        "commits": 0,
        "max_func": 46,
    },
}

# 冻结的 legacy 视图集（#1606 批次 1 下沉后、2026-09-19 冻结时存在的 22 个路径；
# 2026-12-01 `domains/strategy/views.py` 随 /asset/tags 下线删除）。
# 这是「存量 / 新增」的分水岭：
#   - 在集内的走上面 BASELINE 冻结（只减不增）；
#   - 不在集内的（新增 / 改名后的文件）一律走 NEW_FILE_LIMITS，且**无视任何 BASELINE 条目**
#     —— 防有人给新文件塞 fat 基线（如 500 行）绕过 400 行上限（见 #1642 C 块）。
# 本集合必须与 BASELINE 的键**完全一致**，`test_baseline_covers_every_views_file` 强制校验，
# 故想给新文件开后门必须同时改这里 + BASELINE + 过评审，无法静默 gaming。
LEGACY_VIEWS: frozenset[str] = frozenset(
    {
        "backend/app/domains/assets/views.py",
        "backend/app/domains/auth/views.py",
        "backend/app/domains/families/views.py",
        "backend/app/domains/funds/views.py",
        "backend/app/domains/importers/views.py",
        "backend/app/domains/ledgers/views.py",
        "backend/app/domains/market/views.py",
        "backend/app/domains/ocr/views.py",
        "backend/app/domains/performance/views.py",
        "backend/app/domains/portfolios/views.py",
        "backend/app/domains/positions/views.py",
        "backend/app/domains/products/views.py",
        "backend/app/domains/reconciliation/views.py",
        "backend/app/domains/search/views.py",
        "backend/app/domains/securities/views.py",
        "backend/app/domains/summary/views.py",
        "backend/app/domains/temperature/views.py",
        "backend/app/domains/transactions/views.py",
        "backend/app/domains/usage/views.py",
        "backend/app/domains/users/views.py",
        "backend/app/domains/utils/views.py",
        "backend/app/domains/watchlist/views.py",
    }
)


def _rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def collect_metrics(path: Path) -> dict[str, int]:
    """AST 统计单个视图文件的四项指标（不用正则，避免注释 / 字符串误命中）。"""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    orm_queries = 0
    commits = 0
    max_func = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "query":
                orm_queries += 1
            elif node.func.attr == "commit":
                commits += 1
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            max_func = max(max_func, span)

    return {
        "lines": source.count("\n") + (0 if source.endswith("\n") else 1),
        "orm_queries": orm_queries,
        "commits": commits,
        "max_func": max_func,
    }


def _iter_views() -> list[Path]:
    return sorted(REPO_ROOT.glob(VIEWS_GLOB))


def _fmt(metrics: dict[str, int]) -> str:
    return " ".join(
        f"{k}={metrics[k]}" for k in ("lines", "orm_queries", "commits", "max_func")
    )


def _report(views: list[Path]) -> int:
    print("# 当前指标（可直接粘贴为 BASELINE；键按路径字典序）")
    print("BASELINE: dict[str, dict[str, int]] = {")
    for path in views:
        print(f'    "{_rel(path)}": {collect_metrics(path)!r},')
    print("}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="视图层厚度守卫（#1606）")
    parser.add_argument(
        "--report", action="store_true", help="打印当前指标与可直接粘贴的基线"
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="打印每个文件的指标"
    )
    args = parser.parse_args(argv)

    views = _iter_views()
    if not views:
        print(f"OK: 未找到待扫描的视图文件（{VIEWS_GLOB}）")
        return 0

    if args.report:
        return _report(views)

    violations: list[
        tuple[str, str, int, int, bool]
    ] = []  # (rel, metric, current, limit, is_baseline)
    seen: set[str] = set()
    measured: dict[str, dict[str, int]] = {}

    for path in views:
        rel = _rel(path)
        seen.add(rel)
        metrics = collect_metrics(path)
        measured[rel] = metrics
        is_legacy = rel in LEGACY_VIEWS
        baseline = BASELINE.get(rel) if is_legacy else None

        if args.verbose:
            mark = "基线(legacy)" if is_legacy else "新增"
            print(f"  [{mark}] {rel}  {_fmt(metrics)}")

        if is_legacy:
            # legacy 走冻结基线（只减不增）；缺失基线条目按配置错误上报
            if baseline is None:
                violations.append((rel, "missing_baseline", 0, 0, True))
                continue
            for metric, budget in baseline.items():
                if metrics[metric] > budget:
                    violations.append((rel, metric, metrics[metric], budget, True))
        else:
            # 非 legacy（新增 / 改名）一律走 NEW_FILE_LIMITS；即便有人往 BASELINE 塞了
            # fat 条目也忽略（防 gaming：给新文件塞 500 行基线绕过 400 行上限，见 #1642 C 块）。
            for metric, limit in NEW_FILE_LIMITS.items():
                if metrics[metric] > limit:
                    violations.append((rel, metric, metrics[metric], limit, False))

    stale = sorted(set(BASELINE) - seen)

    # 基线虚胖（非致命）：实测已低于基线却没回写 → 该维度的「只减不增」拦截实际上不起作用。
    loose: list[tuple[str, str, int, int]] = []
    for rel, budget_map in BASELINE.items():
        metrics = measured.get(rel)
        if metrics is None:
            continue
        for metric, budget in budget_map.items():
            if metrics[metric] < budget:
                loose.append((rel, metric, metrics[metric], budget))

    if not violations:
        remaining = {
            "lines": sum(m["lines"] for m in BASELINE.values()),
            "orm_queries": sum(m["orm_queries"] for m in BASELINE.values()),
            "commits": sum(m["commits"] for m in BASELINE.values()),
        }
        print(
            "OK: 视图层厚度无新增（基线存量："
            f"{len(BASELINE) - len(stale)} 个文件 / {remaining['lines']} 行 / "
            f"{remaining['orm_queries']} 次 query / {remaining['commits']} 次 commit；只减不增）"
        )
        if stale:
            print("提示：以下文件已不在基线中，请从 BASELINE 删除对应条目：")
            for rel in stale:
                print(f"  - {rel}")
        if loose:
            print(
                "提示：以下指标已低于基线，请用 `--report` 收紧 BASELINE（只减不增；不收紧该维度会静默失效）："
            )
            for rel, metric, current, budget in loose:
                print(f"  - {rel}: {metric} = {current}（基线 {budget}）")
        return 0

    print(
        "ERROR: 视图层变厚了——业务规则请下沉 `app/services/`，视图只做 HTTP 编排\n"
        "       判据：docs/spec/decisions.md（2026-09-19 视图层职责边界，#1606）\n"
        "       上限：单函数 ≤ 60 行；新增视图文件 lines ≤ 400 / query ≤ 10 / commit ≤ 5",
        file=sys.stderr,
    )
    for rel, metric, current, limit, is_baseline in violations:
        scope = "基线冻结（只减不增）" if is_baseline else f"新增上限 {limit}"
        print(f"  {rel}: {metric} = {current}（{scope}）", file=sys.stderr)
    print(
        "\n      缩小体积的正解是把业务规则搬到 services（视图只留入参解析 / 归属校验 / 调服务 / 组响应）；\n"
        "      确因合并需要重取基线：python scripts/check_view_thickness.py --report 并说明理由。",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
