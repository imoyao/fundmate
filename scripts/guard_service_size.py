#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""守卫：services / core 层模块体量 / 复杂度软闸门（源 issue：用户要求「防 #2873 类上帝模块复发」）。

WHY
---
#2873 把 `position_service.py`（当时 2468 行）拆成多个单一职责模块，根因是**没有机器化
的体量闸门**：业务规则持续堆进同一个服务文件，直到它成为谁都不敢动的「上帝模块」。
`check_view_thickness.py`（#1606，视图层）已证明「冻结基线 + 只减不增 + 新增严上限」
这条路能堵住新增、又能按批次收敛存量，本守卫把同一套范式迁到 services 层。

**覆盖范围（2026-11-21 扩容）**：`backend/app/services/**` + `backend/app/core/**`。
扩到 `core/` 的原因是它当时**一个体量闸门都没有**——视图层守卫只扫 `domains/*/views.py`，
而全仓最大的三个文件恰在 `core/`（`migrations.py` 3014 / `db_factory.py` 1076 /
`database.py` 897）。基础设施层的大文件与「上帝服务」是同一种债务：没人敢改。

判据（AST 静态，纯标准库，零依赖）：

| 指标 | 含义 | 新增上限 |
|---|---|---|
| `lines` | 文件总行数（含空行 / 注释，按物理行） | 800 |
| `max_func` | 最长函数行数（含 docstring，`end - start + 1`） | 120 |
| `max_cc` | 函数最大圈复杂度（McCabe，按 AST 决策点计） | 20 |

为什么是这三个：
- `lines` 直接对应「上帝模块」的体量（#2873 那类 2000+ 行文件）；
- `max_func` 是单函数复杂度热点的代理（一个 200 行的函数往往塞了多个职责）；
- `max_cc` 直接量复杂度（圈复杂度 > 20 是 McCabe 经典「需要关注」阈值）——`max_func`
  只数行数、看不出分支密度，`max_cc` 补上这一维，正是用户说的「复杂度」。

存量按 `BASELINE` **冻结、只减不增**（只拦「比基线更厚 / 更复杂」，不拦维持现状）：

- 新增 / 改名后的服务文件走 `NEW_FILE_LIMITS`，超标即红；
- 存量文件任一指标超过基线即红（回潮拦截）；
- 基线里已消失的文件会被提示删除（避免基线虚胖）；
- **实测低于基线时打印「请收紧基线」提示**（本脚本不报错——正常收敛不该红掉校验）；
  但「基线必须与实测贴合」由 `scripts/tests/test_guard_service_size.py::
  test_baseline_matches_current_metrics` 强制：基线只减不增，而「减完不回写」会让该
  维度静默失效。收敛后请**同 PR 内**用 `--report` 回写 BASELINE。

为什么不是零容忍：services 层比视图层承载更多业务逻辑，131 个服务文件批量改写
风险远大于收益（同 #1606「先立边界、堵新增、再按批次收敛」的思路）——先把闸门立住、
堵住新增的上帝模块，存量按拆分节奏逐步收紧。

用法
----
    python scripts/guard_service_size.py              # 校验（CI / pre-commit）
    python scripts/guard_service_size.py --report     # 打印当前指标 + 可直接粘贴的基线
    python scripts/guard_service_size.py -v           # 一并打印达标项

退出码：0 = 通过；1 = 命中栅栏；2 = 拿不到输入（结论不可信，不得当成通过）。
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVICES_DIR = REPO_ROOT / "backend" / "app" / "services"
# 2026-11-21 扩到 core：`core/` 原本一个体量闸门都没有（视图层守卫只扫 domains/*/views.py），
# 而全仓最大的文件恰在这里（migrations.py 3014 / db_factory.py 1076 / database.py 897）。
# core 是基础设施层，体量膨胀的代价是「谁都不敢改」，与 services 同源，故并入同一套判据。
CORE_DIR = REPO_ROOT / "backend" / "app" / "core"
SCAN_DIRS = (SERVICES_DIR, CORE_DIR)

# 新增 / 改名服务文件的上限（判据本体）。要写更大的模块？先拆——这正是闸门的意义。
NEW_FILE_LIMITS = {
    "lines": 800,
    "max_func": 120,
    "max_cc": 20,
}

# 存量基线（首次落地时由 `--report` 全量采集，2026-11-04 冻结）。
# **只减不增**：不要手工调大——要走「把职责下沉 / 拆出子模块」的正当路径；
# 确实因合并等原因需要重取时，用 `--report` 生成新块并说明理由。
# `LEGACY_SERVICES` 直接由 BASELINE 的键导出（单一真相源），故两者不可能漂移。
# 首次落地说明：本仓库 services 层有若干历史大模块（position_service 2468 /
# pnl_calendar 2119 / watchlist_display 1772 / summary_service 1523 / daily_scheduler 1121 /
# fund_service 1058 / watchlist_service 999 等），均为 #2873 拆分前的存量；它们被冻结在
# 当前体量，只减不增——新增文件一律走 NEW_FILE_LIMITS，无法借存量基线开后门。
#
# 2026-11-08 D97 申购码防御报错按 --report 实测回写一项：position_buy_command.py
# 693→698——`_validate_buy_inputs` 的 lot 失败分支新增「申购段代码报『未解析上市
# 代码』而非『一手起买』」的必要路径（注释已压至 1 行），真实代码增长非放宽阈值。
# 2026-11-07 通用当日估值（D92）按 `--report` 实测值回写三项，理由留痕：
# `today_pnl.py` 由家庭级单视图泛化为「单资源 + dimension 分组」（379→553 行 /
# max_func 123→182 / max_cc 27→37），`pnl_calendar.py` 新增可选桶函数
# （2139→2166 / 654→681 / 101→106）——都是真实代码增长，不是放宽阈值：
# `test_baseline_matches_current_metrics` 要求基线与实测**逐项相等**，留余量同样判红。
# ⚠️ `today_pnl` 的 max_func 182 / max_cc 37 已超 NEW_FILE_LIMITS（120 / 20），
# 属存量冻结文件的功能性增长，作为拆分债务登记在 PR 风险里，不在此假装没发生。
# `asset_class.py` 因压缩 docstring 由 64 收紧到 63（只减不增）。
#
# 2026-11-08 招商证券交割单接入（D93/D96）按 `--report` 回写四个存量文件，理由留痕：
# `daily_scheduler.py` 1121→1128（`_NOT_SCHEDULED` 新增 securities_backfill 条目及
# 其不日跑的理由，注释已压到 3 行）、`importer/mappings.py` 239→306（按模块 docstring
# 的约定「新增平台只需添加一个字典」新增 CMS 业务名 / 中签事件 / 有意忽略三组声明，
# 注释已压过一轮）、`importer/registry.py` 63→65（import + `register_parser` 各一行，
# 注册点无法外移）、`sync/orchestrator.py` 818→822 / max_func 113→115（import、
# 新 job 注册各一行 + 一行注释）。四个增量都是「新增一家券商 / 一个新 job」的必要
# 接线，没有借此放大任何既有函数的职责；新增服务文件本身均在
# NEW_FILE_LIMITS（≤800 行 / max_func ≤120 / max_cc ≤20）之内。
#
# 2026-11-11 agent P&E 最小编排（D101）按 `--report` **收紧**一项，理由留痕：
# `ai_recognizer/agent_loop.py` 739→730（净减 9 行）——决策/执行/叙事/落 trace
# 四处改走等行替换调用 `plan_executor`，并删掉接线后已成死代码的
# `_tool_description`；编排逻辑全部下沉到新文件 `ai_recognizer/plan_executor.py`
# （211 行 / max_func 40 / max_cc 15，走 NEW_FILE_LIMITS）。基线是向下收紧，
# 不是放宽阈值；max_func 294 / max_cc 39 未变。
#
# 2026-11-12 冷集膨胀守卫进调度（#3078 / D110）按 `--report` 回写一项，理由留痕：
# `daily_scheduler.py` 1128→1136 / max_func 38→39（max_cc 10 未变）。增量全部是**接线**：
# 配置字段 `checks` 一行、`load_config` 一行、`_register_jobs` / `describe_status` 各一行
# 调用（各带 1 行注释），外加一行 import。注册细节（cron 解析 / id 命名 / 为何不受休市
# 跳过）与 `--status` 展示全部下沉到新文件 `local_checks.py`（178 行 / max_func 23 /
# max_cc 4），判定流程下沉到 `cold_set_check.py`（111 / 21 / 5），两者都走
# NEW_FILE_LIMITS。max_func +1 是 `describe_status` 多了那一行 `lines.extend`：
# 巡检的 status 是 `ok`/`bloated` 而非 `success`，不能复用日跑那行的
# `SyncLog.get_last_sync_time`，只能另起一行——这是判据要求的可见性，不是职责扩张。
#
# 2026-11-12 「分红送股静默空跑」（#3073）按 `--report` **收紧**两项，理由留痕：
# `job_base.py` 409→407 / max_func 109→106、`sync/orchestrator.py` 822→821。
# 前者新增 `requires_targets` 声明（3 行），但校验体下沉到新文件
# `sync/target_guard.py`（48 行，走 NEW_FILE_LIMITS），并压掉既有等价的注释行，
# 净减 2 行；后者加一行 `require_targets(...)` 调用、压掉两行注释，净减 1 行。
# 三个维度都只减不增；`dividend_split_job.py` 554 行与基线一致，max_func/max_cc 已下调（155/28 → 126/15）。
# ⚠️ 守住「贴合」不是多余：只把代码改瘦、不回写基线，`test_baseline_matches_current_metrics`
# 会判红（本 PR 首轮 CI 即因 `407 != 409` 失败），而该维度的「只减不增」也会静默失效。
#
# 2026-11-13 归置列（#3089 / D116）按 `--report` 实测回写六个存量文件，理由留痕：
# 每个文件只加 `covered_position_id IS NULL` 过滤（1~3 行）或列表回显字段，没有新增函数/分支：
# summary_service 1414→1420（三处口径 + 模块注释 + 公共别名）、ledger_write_service 663→665、
# money_fund_income 301→303、position_orphan_flows 423→425、
# sync/jobs/orphan_backfill_job 302→304 / max_func 64→66、transaction_service 492→501
# （列表行字段 + 详情按需查持仓名）。max_cc 全部未变。归置/撤销的全部新逻辑下沉到
# 新文件 orphan_coverage_service.py（245/47/9，走 NEW_FILE_LIMITS），未放大存量函数职责。
# 2026-12-02（#3394）：夜间回填重算改走 position_recompute_entry.recompute_if_safe,
# 主函数瘦身，max_func 66→64 按 --report 实测收紧。
#
# 2026-12-20（#3813）：ruff format 把 pro_allocation.py 的列表推导压成单行，
# lines 237→232 按 `--report` 实测收紧；max_func/max_cc 不变（纯格式，无行为变化）。
#
# 2026-12-23 经理深度分析 S1（风格坐标系）按 `--report` 回写两个存量 job，理由留痕：
# 两个文件都只**在目标清单里追加条目**，接口通用、无每指数特判，未新增函数或分支
# （max_func/max_cc 均未变：index_daily_job 54/14、index_constituent_job 35/11）：
# - index_daily_job 482→498：`TENCENT_INDEX_TARGETS` 追加国证风格族四条
#   （399370 国证成长 / 399371 国证价值 / 399372 大盘成长 / 399373 大盘价值），
#   供「成长−价值」风格腿做超额来源拆解；注释占大头，数据行只有 4 行。
# - index_constituent_job 119→124：`INDEX_TARGETS` 追加 932000 中证2000，
#   没有它市值档只能分到「中证1000 以内 / 以外」，「小盘」与「微盘」并成一档。
# 判档逻辑本身下沉在新文件 `services/manager/manager_cap_tier.py`（走 NEW_FILE_LIMITS），
# 未放大任何存量函数职责。
#
# 2026-12-23 指数日线换源（#4000）再回写一项，理由留痕：
# index_daily_job 498→535 / max_func 54→59 / max_cc 14→16。增量来自两个真实能力，
# 不是排版：① `_fetch_wind_mcp_targets`（批量取万得 11 只、共用会话，43 行）
# ② `_fetch_data` 增加万得预取分支（+5 行）。同时**删掉了**被批量版取代的
# `_fetch_wind_mcp_target`（36 行死代码），净增才只有 37 行。
# 另两个受影响文件**未回写**（改动后仍在基线内）：
# - `adapters/wind_index.py`：新增 `fetch_index_daily_many` 时把解析抽成 `_parse_records`
#   / `_call_kline`，单只与批量共用一处实现（原先两处各写一遍，上游一变只会修一处）；
# - `adapters/direct_feeds.py`：中证路丢周末占位行的过滤（`startDate` 被源当成数据行返回）。
#
# 2026-12-23 经理深度分析 S3 按 `--report` 回写一项：
# entitlement_check 109→113 —— `PRO_FEATURES` 白名单追加 `manager-deep-analysis`
# （付费功能从第一天就锁，不做先免费后收费：pricing-tier 准则 3）。只加一个功能键
# 与注释，max_func / max_cc 未变。分析编排本身在新文件
# `services/manager/manager_deep_analysis.py`（508 行 / max_func 67 / max_cc 10，
# 走 NEW_FILE_LIMITS），未放大任何存量函数职责。
#
# 2026-12-19 相关性与流水筛选按 `--report` 回写两项，理由留痕：
# pro_allocation.py 203→237 / max_func 91→94 / max_cc 11→13：候选集从「其余持仓」
# 扩为「其余持仓 ∪ 自选」（watchlist 并集 + is_holding/is_watchlisted 来源标记），
# 回答「哪个持有、哪个只是自选」，跳过/空态文案随之同步。
# transaction_service.py 457→464 / max_func 66→71 / max_cc 11→12：列表与汇总共用的
# filtered_transaction_query 增加按 ledger_id 过滤（与可见性条件 AND 叠加）。
#
# 2026-12-16 天天基金只读连接器（feat/ttfund-connector）按 `--report` 回写两个存量文件：
# auth.py 327→328（PUBLIC_EXACT 增加扫码回调应答路径 1 行，免 JWT 仅回执不落库）、
# db_factory.py 1091→1093（DATA_DOMAIN_REGISTRY 登记新表 connector_login_sessions 与
# connector_trade_cache 归 user 域各 1 行；详情缓存表避免预览反复烧上游每日配额）。
# 两处均为新表/新路由的必要接线，未新增函数或分支（max_func/max_cc 未变）；
# 登录会话存取/协议客户端/适配器/能力目录全部落在新建 services/connectors/（走 NEW_FILE_LIMITS）。
#
# 2026-12-15 国家队信号订阅按 `--report` 回写五个存量文件，全部是「新增一类通知 /
# 一个新 job / 一张新表」的必要接线，未放大任何既有函数职责（max_func/max_cc 全未变）：
# db_factory 1090→1091（表域注册 1 行）、message_specs 269→284（path builder + spec）、
# notification_categories 80→82（source_type 枚举 + 大类映射）、
# daily_scheduler 1232→1251（cron 常量 + 模板条目）、orchestrator 851→857（import +
# 顺序表 + job 实例化各一行）。新逻辑全部落在 services/nt_signal/ 三个新文件
# （source/derive/service，走 NEW_FILE_LIMITS），derive 初版 max_cc 32 已拆子函数降至 ≤20。
#
# 2026-11-14 补录后差异重算（#3106）按 `--report` **收紧**一项，理由留痕：
# `reconciliation_service.py` 453→442（max_func 121 / max_cc 15 未变；变基到
# #3105 后重取实测）。修复「补录一次没平却从待办队列消失」时，新增的
# 「是否轧平」判定一度把三个维度顶到 476/142/17；按守卫要求把该判定下沉到
# 新文件 `reconciliation_adjustment.py`（39/22/3，走 NEW_FILE_LIMITS），
# 并把 `apply_decision` 的设计说明压缩进新模块 docstring，主文件净减 11 行。
# 基线向下收紧，不是放宽阈值。
#
# 2026-11-15 对账可信度三处修复（域 C 陈旧卡 / 补录查重 / 悬空同标的闸门）按
# `--report` **收紧**一项：`reconciliation_service.py` 442→388、max_func 121→120
# （max_cc 15 未变）。修复本身只给 apply_decision 加一行闸门、给域 B 的 run 加两行
# 刷新；顶破基线的是随之带进来的判据，故按正当路径把「理论持仓口径」6 个函数整体
# 下沉到 `reconciliation_theory.py`（91/22/9）——补录闸门要判「这笔会不会与既有流水
# 重复」，必须与本体用同一份折算，抽成公共模块正好让两侧同源。基线向下收紧。
# 2026-12-02 确认日编辑入口（#3397）按 `--report` **收紧**一项：`ledger_write_service.py`
# 598→591（max_func 152 / max_cc 48 未变）。交易日/确认日补丁与「确认日 ≥ 交易日」终值守卫
# 下沉到 `domains/transactions/dates.py` 的 patch_txn_dates（解析与校验同源，服务层只把
# ValueError 转成对外 400）。基线向下收紧，不是放宽阈值。
# 2026-11-15 交易编辑审计按 `--report` **收紧**一项：`ledger_write_service.py`
# 665→586（max_func 152 / max_cc 48 未变）。审计本身只加了一个 4 行 facade，顶破基线的是
# 「活期+ 换绑」那 97 行——它与审计无关，只是同行者，故原样搬到 `ledger_fund_swap.py`
# （116/92/4，走 NEW_FILE_LIMITS）。基线向下收紧，不是放宽阈值。
# 2026-11-15 「无锚点差异」单列 no_anchor（#3125）按 `--report` **收紧**一项：
# `reconciliation_service.py` 388→293、max_func 120→113、max_cc 15→13。域 B 只是把
# 「有锚点才算数量差异」写进判据（净增 4 行就顶破 max_func），故按既定路径把整条
# 「就地裁决」链路下沉到新文件 `reconciliation_decision.py`（185/73/9，走
# NEW_FILE_LIMITS），主文件只留 `apply_decision` 转发壳；「写锚点」动作另起
# `reconciliation_anchor.py`（107/54/7）。裁决与「只读比对」本就是两件职责，
# 拆开后各自只有一条。基线向下收紧，不是放宽阈值。
#
# 2026-11-15 #3127 收口再**收紧**一项：`reconciliation_service.py`
# max_func 113→110、max_cc 13→12（lines 293 未变）。原因不是压缩字数，而是把
# 「流水净额 ≤ 0 却仍有份额 ⇒ 不是缺基准」的判据从主循环移到
# `reconciliation_theory.is_missing_baseline`，检测与写锚点动作共用同一份；
# 上述括号里的体量是**下沉当时**的记录，theory/anchor 因新增判据与防线分别长到
# 149/24/7 与 138/71/8，仍远低于 NEW_FILE_LIMITS（800/120/20）。
#
# 2026-12-02 对账分桶按归一身份（源 020106 实踩）按 `--report` **收紧**一项：
# `reconciliation_service.py` 293→270、max_func 110→87、max_cc 12→11。「第 1/2 步」
# （流水查询 + 字面量分桶 + 持仓 map）整体下沉到新文件
# `reconciliation_buckets.py`（168/50/12，走 NEW_FILE_LIMITS）——同一标的的写法变体
# （`020106` / `OTC:020106`）在字面量分桶下被拆进两个桶，理论份额各算到半批流水，
# 恒报假「数量差异」且每录一笔新流水差额跳动。主文件只留一行 `build_detection_buckets`
# 调用。基线向下收紧，不是放宽阈值。
#
# 2026-11-16 Wind EDB 工具名/参数名修复（#1502 步骤 1）按 `--report` **收紧**一项：
# `wind_edb.py` lines 153→152。上游已把 `search_economic_indicator` /
# `query_economic_indicator_data` 改名为 `economic_search_indicator` /
# `economic_query_indicator_series`、`beginDate` 改 `startDate`，而实现与测试白名单一起
# 写死旧名 ⇒ 换手率维度长期静默降级。修复只改名 + 补契约注释，净减 1 行来自压缩模块头
# 冗余段落。基线向下收紧，不是放宽阈值。
# 2026-12-02 工具清单紧凑签名式按 `--report` 收紧两项，理由留痕：
# `ai_recognizer/llm.py` 215→211——usage 记账三行收敛为 `usage_stats.record` 一处
# 调用（缓存命中归一见 usage_stats.py，新文件走 NEW_FILE_LIMITS）；
# `ai_recognizer/tool_budget.py` 157→117——编排/域表/渲染拆成三模块（tool_domains /
# catalog_render），各自变化原因不同；max_func 14 / max_cc 5 未变。
# 基线向下收紧，不是放宽阈值。
# 2026-12-02 会话续聊（G4 轮次闸软化 + loop_guard）按 `--report` 收紧两项，理由留痕：
# `ai_recognizer/agent_loop.py` max_func 302→299 / max_cc 38→37——轮次闸 raise 块改为
# 3 行软化逻辑、防打转拦截收口到新文件 `ai_recognizer/loop_guard.py`（enforce 内抛），
# 行数 795 未变（工具 label 字段全部并进既有物理行）。基线向下收紧，不是放宽阈值。
# 2026-12-02 LLM provider 适配层（llm_providers.py，新文件走 NEW_FILE_LIMITS）按
# `--report` 收紧两项：llm.py max_func 87→86 / max_cc 7→5——「上游是谁」的感知
# （路由/就绪检查/payload 裁剪）整体移出 call_llm，行数 211 未变（净行数 0 接线）。
# 基线向下收紧，不是放宽阈值。
# 2026-12-02 二次注入兜底（agent_decision.run_turn）按 `--report` 收紧一项：
# `ai_recognizer/agent_loop.py` max_func 303→302——决策轮 llm_call 内联块下沉为
# 一处委托，行数 795 未变；未放大任何既有函数职责。
# 2026-11-16 决策轮工具预算预筛按 `--report` 收紧一项、新增一项，理由留痕：
# `ai_recognizer/agent_loop.py` 730→726（净减 4 行）——「决策轮 system prompt 拼装」
# 整体下沉到新文件 `ai_recognizer/tool_budget.py`（157/14/5，走 NEW_FILE_LIMITS），
# 主文件只留 `_decision_system_prompt` 一行委托；没有借此放大任何既有函数职责
# （max_func 294 / max_cc 39 未变）。基线向下收紧，不是放宽阈值。
#
# 2026-12-13 「有失败零产出仍 success」假绿（#3547）按 `--report` **放大**一项：
# `advisor_portfolio_nav_job.py` 190→216（max_func 51 / max_cc 14 未变）。补
# `_decide_final_status`——基类 `failed >= total` 在本 job 漏判：抓到了但上游给空序列的
# 组合（empty_series）也计进 total，把分母抬高，4 个组合 3 个全挂变成 `3 >= 4` 不成立 ⇒
# 报绿；与同族 `advisor_portfolio_job` / `index_daily_job` 同口径。这是**放大**的少数情形：
# 判据只严不松（有 errors 且零落库才红），涨的 26 行里 20 行是 WHY 注释——同一段理由若
# 删掉，下一个人会把「与兄弟 job 同口径」当成随意约定而改回去。
# 2026-11-23 关键信息卡分层修复按 `--report` 收紧一项，理由留痕：`ai_recognizer/
# agent_loop.py` 的 max_cc 39→38——压缩成功后不再有 `if facts:` 分支（空 dict /
# 半空 dict 统一走 `merge_key_facts` 的「缺键保留、空值忽略、非空覆盖」），行数仍 726
# （新增的 import 与每轮维护各 1 行，被同文件内的两处收敛抵消）。语义逻辑下沉到新文件
# `ai_recognizer/key_facts.py`（走 NEW_FILE_LIMITS），未放大任何既有函数职责。
# 2026-11-23 历史栏可检索（#1719 后续）按 `--report` 一收一放，两边理由都留痕：
# - **收紧** `ai_recognizer/session_store.py` 125→89 / max_func 23→21 / max_cc 6→3：
#   「列表 / 搜索 / 标题派生」属读路径，整体下沉到新文件 `ai_recognizer/session_list.py`
#   （124/20/6），store 只留写入与归属校验并 re-export。
# - **放宽** `core/database.py` 897→902 / max_func 156→158：`agent_session.title` 是新列，
#   而 `create_all` 不替存量表加列、`_validate_schema` 会在缺列时拒绝启动，
#   故 `init_db` 与 `init_db_split` **两处** user 域都得登记迁移（+2 行调用 +1 行 import
#   +2 行注释），`init_db` 因此长 2 行。迁移本体不在 `core/migrations.py`（已 3014 行、
#   同受本闸门约束），而在新文件 `core/migrations_agent.py`（89/26/9，同样进基线）。
#   这是真实代码增长，不是放宽阈值。
# 2026-11-23 账户可见性（#3246 / D125）按 `--report` 放宽 `core/database.py` 一项，
# 理由留痕：902→908 / max_func 158→161。`ledgers` 新增 `visibility` / `owner_user_id`
# 两列，而 `create_all` 不替存量表加列、`_validate_schema` 缺列即拒绝启动，故 `init_db`
# 与 `init_db_split` **两处** user 域都得登记同一迁移（+1 import、+2×(2 行注释 + 1 行调用)），
# `init_db` 单函数因此长 3 行。迁移本体不在 `core/migrations.py`（3014 行、同受本闸门约束），
# 而在新文件 `core/migrations_ledgers.py`（55/11/4，走 NEW_FILE_LIMITS 并登记基线）。
# 2026-11-23 账户可见性接入（#3246 第二段）按 `--report` 放宽一项，理由留痕：
# `services/ledger_write_service.py` 586→598。`create_ledger` 新增 `visibility` /
# `owner_user_id` 两个入参（签名折三行 + 解包进 Ledger 构造），docstring 写明「scope 由
# 调用方解析、本函数不重复解析」——规则只留一份（domains/ledgers/visibility.py），
# 避免两处各写一遍必然漂移。`max_func` 152 / `max_cc` 48 均未变（`create_ledger` 仍 105 行，
# 最大值仍是 `update_ledger`）。这是真实接口增长，不是放宽阈值。
# 2026-11-23 账户可见性读路径（#3246 第三段）按 `--report` 放宽一项，理由留痕：
# `services/position/position_service.py` 638→639。`PositionService.build_position_list` 这个
# **facade 转发壳**新增 `visible_ids` 入参（签名 +1 行），实现全在
# `position_display.build_position_list_impl` 与 `domains/ledgers/visibility.restrict_visible`
# 里；`max_func` 61 / `max_cc` 13 未变。`position_display.py` 仍 248（删掉与
# `position_scope.active_holdings` 重复的 shadow 考据段，抵掉新增参数与调用），
# 属等量交换，未放宽阈值。
# `services/transaction/transaction_service.py` 501→509：`_filtered_transaction_query` 多一个
# `visible_ids` 入参并挂一次 `restrict_visible`（列表与汇总共用出口，改一处两边同时生效），
# `build_transaction_detail` 改成先建 query 再 restrict（+1 行）、`build_transactions_csv`
# 同样（+2 行），4 个函数签名各加一参同处不增行。`max_func` 69 / `max_cc` 10 未变——
# 新增的是参数传递，不是分支或职责。
# 2026-11-23 汇总双口径（#3246 第三段 / D127）按 `--report` 放宽两项、新增一项，理由留痕：
# - `services/summary_service.py` 1420→1495 / max_cc 17→18：新增 `family_scope` 对照块
#   （取数 + 组装）与 `get_summary_data` / `get_account_groups` / `get_distributions` 的
#   `visible_ids` 入参；max_cc +1 来自 `_per_ledger_buckets` 里「孤儿流水跳过不可见账户」
#   一处 `continue`——不跳过就是「持仓按可见算、孤儿现金按全家算」两种口径混在一个总资产里。
#   真正吃行数的是「成员 ∩ 可见性」这套作用域判断，它被四个调用点共用，故整体下沉到新文件
#   `services/common/summary_scope.py`（104/28/6，走 NEW_FILE_LIMITS 并登记基线），主文件只留
#   `_load_user_assets` 的两行 `apply_scope(...)` 调用。
# - `services/ai_recognizer/tools.py` 644→675：`_INTERNAL_CTX_KEYS`（可见账户集合不进工具
#   schema、由服务端强制注入、校验放行）+ `_server_visible_ids` + 两个工具接上过滤。
#   `max_func` 91 / `max_cc` 17 未变——新增的是「取注入值」，不是分支或新职责。
# - `services/ai_recognizer/tools.py` 675→723 / max_func 91→99 / max_cc 17→18（#3246 后半）：
#   其余 6 个涉及账户的工具接上可见性，分两类——集合型（XIRR / 交易行为 / 自选）传
#   `visible_ids` 各 +1 行；作用域绑死 family 的（基准对比 / 收益归因 / 调仓参考）进门控，
#   各 +2 行（`if blocked: return`）。max_cc +1 来自归因工具新增的那一个 `if`；max_func +8
#   是归因工具的口径说明（为什么不能在工具层过滤 items 再重算合计）。另有 8 行是 5 个工具
#   的 `description`——模型据此决定「说你的还是说全家的」「available=False 时怎么转述」，
#   去掉它等于把口径判断留给叙事轮去猜。判断逻辑本身下沉到新文件
#   `services/ai_recognizer/visibility_gate.py`（73/26/4，走 NEW_FILE_LIMITS）。
# - `services/performance/calculators.py` 577→585：`calculate_portfolio_xirr` 接 `visible_ids`，
#   流水与持仓两条 query 各包一层 `restrict_visible`（三行式，压缩后每处 +2）。max_cc 未变
#   ——三态判定在 helper 里。
# - `services/analytics/trading_behavior.py` 257→263 / max_func 96→99：`build_trading_behavior`
#   接 `visible_ids`，流水与持仓市值**同集合**收窄（换手率分子分母不能错配）；+3 行是
#   docstring 里那段为什么要同集合的说明。
# - `services/ai_recognizer/guards.py` 213→193（**收紧**，#3253）：全站 token 预算从模块内存
#   计数改为落库，实现整体下沉到新文件 `services/ai_recognizer/token_budget.py`（150/21/6，
#   走 NEW_FILE_LIMITS）；guards 只留一行转发 + 三处 `date.today()` → `today_shanghai()`。
#   删掉的是 `_token_used_today` / `_TOKEN_LOCK` / `_check_token_budget` / `_record_tokens`
#   四个模块级实现。留下的 `ARK_DAILY_TOKEN_BUDGET` 为旧兼容常量（原 ocr_service 门面已删）
#   （不参与判定）。净 213→194，max_func 与 max_cc 未变。
# - `services/watchlist/watchlist_service.py` 999→1024：`build_home_summary` 接 `visible_ids`。两处持仓
#   聚合各自下沉为 `_market_value_subq` / `_symbol_holding_stats`（max_func 124 未变，仍低于
#   上限）——先把新参数塞进 140 行的原函数会把它顶到 138 行，那是「函数变长」而不是「职责
#   变多」，拆开才对得上基线只减不增的语义。
# 2026-11-25 调仓聚合提醒（#3258 · L1）按 `--report` 放宽一项，理由留痕：
# `services/sync/jobs/advisor_portfolio_job.py` 669→677 / max_func 95 / max_cc 23 均未变。
# `_save_data` 落库后 diff「本轮新增调仓」并交给通知层——`before_dates` 快照必须在落库前
# 取（覆盖式落库会先删后插，事后无从区分「新增」与「更新」），这是落库方的固有职责、
# 无法下沉。聚合 / 通知 / watchlist 分组 / 日期集合查询全部下沉到新文件
# `services/rebalance/rebalance_alert.py`（走 NEW_FILE_LIMITS），job 只留 8 行接线（1 import +
# before 快照 + after diff + 一行分发）。max_func/max_cc 未变 = 纯接线增量，非职责膨胀。
# 2026-12-11 理财通接入 + 货基判定收窄（用户裁定「已确定是基金的不要改」），按 --report 回写：
# - 新文件 `importer/parsers/licaitong_fund.py`（274 行）与 `importer/asset_type_scope.py`
#   （55 行，基金类型判定从编排器整段摘出，走新增上限）；
# - orchestrator_parse.py 550→544：类型判定摘出后**净减** 6 行；
# - registry.py 65→67（import + register_parser 各一行：新来源注册是必要增量）；
# - core/constants.py 331→333（PositionSource 枚举 + 中文 label 各一行，来源单一真相源）。
# 2026-12-06 交易日 / 确认日口径统一：**以净减体量为主**，逐项留痕。
# - `importer/mcp_flow.py` 800→692：加到 819 就会撞「新增文件 800 行」硬上限，故把
#   「本地对齐判重」整簇（local_hashes / near_local_index / is_near_duplicate /
#   mark_duplicates / mark_already_recorded）下沉到 `importer/flow_dedup.py`（156 行，
#   走 NEW_FILE_LIMITS）——职责下沉，不是调阈值。
# - 其余各项均为**每处 1~3 行**的真实增量，没有新增分支堆积：
#   conversion_service 795→796、dividend_tax_service 527→528、orchestrator_holdings
#   1201→1202 各 +1（只多一行 `today_shanghai` 导入，替掉 `date.today()`）；
#   fund_service 1058→1060 / max_func 125→126（赎回费 FIFO 批次改用归属日）；
#   orchestrator_parse 557→560、parsers/standard 317→320（未来日期校验改判交易日）；
#   `importer/candidates.py` 96→120，但 **max_func 52→49、max_cc 21→15 双降**：新增
#   `_confirm_day` 把「缺确认日按 T+1 推算」从主流程摘出，主函数反而更短。
# 2026-12-21 D184（基金净值「解析不出」不许编 1.0）实测回写，方向是**收紧**：
# `position_buy_command.py` 697→665 —— 「净值缺失先记账」的定价规则整段下沉到新文件
# `services/fund/fund_nav_resolve.py`（走 NEW_FILE_LIMITS），主文件只留一行调用；
# `xalpha_adapter.py` 557（未增）—— 区间取数没有加进它，正是因为该文件已在冻结基线内、
# 只减不增，加一个方法就得靠压别的适配器逻辑来抵，代价大于把这点职责放进新文件。
# 2026-11-30 D139（导入回放不再套「申报」整手规则 + 科创板前缀 + 沪市 LOF 归类）实测回写：
# symbol_utils.py 478→484（`derive_security_type` / `_get_asset_type` 补 50xxxx=场内基金，
# 两处注释说明号段由来），trading.py 140→147 / max_func 28→34（`_get_rule` 先
# `strip_exchange_prefix` 再判号段，函数内 4 行注释解释「带前缀时 startswith 恒假」），
# position_buy_command.py 684→687（申购码判断上移到整手分支之外，否则跳过整手后
# 730xxx 会被落成持仓），orchestrator_parse.py 553→561（导入侧 `skip_lot_check` 恒真 +
# 说明为什么回放不套申报规则）。全部是判断逻辑与说明的真实增量，三项复杂度里只有
# trading.py max_func 随注释上升，max_cc 未变（仍是 10）；非放宽阈值：
# `test_baseline_matches_current_metrics` 要求基线与实测逐项相等。
# 2026-12-02 交易日期口径修正（#3396）按 `--report` **收紧一项复杂度**：
# `services/importer/orchestrator_parse.py` max_cc 35→34、lines 保持 561。预览行的
# `trade_date` / `confirm_date` 改用 `core.utils.iso_date_only`（原先各写一处
# `if ... .isoformat() else ''` 三元），少一个分支；解析不出时下发 `null`
# （前端 `ImportPreviewRow` 同步改为 `string | null`，消费侧均有假值判断）。
# 2026-11-30 目标配比组合作用域按 `--report` 一收一放、新增三项，理由留痕：
# - **收紧并拆分** `services/strategy_engine/allocation.py` 241→172 / max_cc 13→10
#   （max_func 49 持平）。给目标配比加 `portfolio_id` 后主文件涨到 348 行、顶破基线
#   +107，正解不是放宽而是按职责拆：`allocation_weights.py`（105/37/14）只做
#   「持仓 → 市值 → 占比」的纯计算，`allocation_reminders.py`（151/46/7）只做提醒的
#   措辞 / 去重 key / 落库；主文件只留目标读写与偏离编排。两块新文件均远低于
#   NEW_FILE_LIMITS，登记只为让「只减不增」立刻生效。基线**向下收紧**，不是放宽阈值。
# - **放宽** `core/database.py` 949→954 / max_func 179→181：`target_allocations` 新增
#   `portfolio_id` 列，而 `create_all` 不替存量表加列、`_validate_schema` 缺列即拒绝启动，
#   故 `init_db` 与 `init_db_split` **两处** user 域都得登记同一迁移（+1 import、
#   每处 +2 行接线）。其中 `init_db_split` 那处**此前是漏的**：生产 user 域是 Postgres，
#   双库路径先 `_validate_schema` 后迁移，漏登记就会「升级后起不来」。这是真实结构增长，
#   不是放宽阈值。迁移本体不在已冻结的 `core/migrations.py`，而在新文件
#   `core/migrations_strategy.py`（161/60/15，走 NEW_FILE_LIMITS 并登记基线）。
# 2026-12-01 D142（对话取消补三处漏点）按 `--report` 回写两条，理由留痕：
# - agent_loop.py 726→762 / max_func 294→**289**（向下收紧）/ max_cc 38→39：新增
#   「按本轮 turn_id 寻址」的取消谓词与检查点③（叙事返回后、persist 之前）。
#   顺手把「还原快照 + 拼 cancelled 信封」提到模块级 `_restore_and_cancel`、
#   把「取消谓词」收成 `_never_cancelled` 缺省值，最长函数因此**降了 5 行**；
#   max_cc 的 +1 就是检查点③那一个 `if`，不是分支膨胀。max_func 仍在基线以下。
# - cancellation.py 57→120 / max_func 12→16 / max_cc 4→5：注册表增加轮次级键
#   （`_TURNS` 归属登记 + `is_cancelled` + 过期清扫）。注册表本来就是该模块的
#   唯一职责，120 行仍远低于 NEW_FILE_LIMITS；没有往 agent_loop 塞第二套状态机。
# 2026-12-01 D143（取消的记忆层完整性 + 重试窗口 + 可观测性）按 `--report` 回写三条：
# - agent_loop.py 762→791 / max_func 289→319 / max_cc 39→42：新增「取消即落
#   cancelled trace」（`_cancel_now`）与两处 `LLMAborted` 兜底（决策轮 / 叙事轮）。
#   按守卫自己的建议做了下沉：快照与还原的原语移到 `cancellation.py`
#   （`snapshot_session` / `restore_session`），编排层只留「在哪儿打点」——
#   `_run_agent_impl` 因此只 +29 行，而不是把快照/还原/拷贝三段都留在编排层。
#   max_cc 的 +3 就是三处分支（一处 trace 写入 + 两处 except），不是状态机膨胀。
# - cancellation.py 120→166 / max_func 16（不变）/ max_cc 5（不变）：新增快照 / 还原
#   两个纯函数（取消的原语，与注册表同属「取消」职责；166 行远低于 NEW_FILE_LIMITS）。
# - llm.py 195→233 / max_func 109→120 / max_cc 13→16：新增 `should_abort` 取消谓词
#   与可中断退避（`_sleep_unless_aborted`），并补 LLMAborted 异常类型。**已到
#   NEW_FILE_LIMITS 的 max_func 上限 120**：`call_llm` 本身是历史长函数，后续若还要
#   加参数，应先把「重试 / 退避」整段下沉成独立函数，别继续往这个函数里塞。
#   同日修正：`_sleep_unless_aborted` 在没传谓词时**逐字走一次 `time.sleep(delay)`**
#   （不切片）——既有 test_llm_backoff 钉的正是「退避序列 [1.5, 3.0]」这个形态，
#   一律切片会打碎它，也改掉了无人传谓词时的旧行为。故 llm.py 233→240（+7 行，
#   多的是这段分支与说明），max_func / max_cc 不变。
# 2026-12-01 D145（思考开关逐轮交给用户）按 `--report` 回写一条：
# - agent_loop.py 791→803 / max_func 319（不变）/ max_cc 42（不变）：新增本轮的
#   思考档位接线（`run_agent` 收 thinking_mode → 绑定模型调用门面 → 决策轮 ×2 /
#   叙事轮 / 记忆压缩器四处共用同一个门面）。**按守卫自己的建议做了下沉**：
#   档位→上游两态的映射与门面全部落在新模块 `thinking.py`（唯一出口），
#   `llm.py` 因此**净零改动**（它的 max_func 已到 NEW_FILE_LIMITS 上限 120，
#   再加东西只能往新模块加）；叙事输出契约文案（三小节）也移到新模块
#   `narrative_prompt.py`，与解析侧 `narrative_blocks.py` 互为表里。
#   max_func / max_cc 不变是刻意的：门面把「四处各写一行 thinking=」收成一处，
#   编排层没有多出任何分支（档位判定全在新模块里）。
# 2026-12-01 D144（块级 SSE）按 `--report` **收紧**两条，理由留痕：
# - agent_loop.py 803→795 / max_func 319→303 / max_cc 42→38：编排层新增「叙事块
#   回调」接线（`run_agent` 收 on_block → 透传给叙事层），并把「决策轮 system
#   prompt 拼装 / 叙事轮模型调用 / 失败处置」三段**整体下沉**到新文件
#   `ai_recognizer/plan_executor.py` 之外的 `narrative_runner.py`（183/50/5）、
#   `ai_recognizer/llm_retry.py`（168/58/10）、`ai_recognizer/llm_stream.py`
#   （189/86/16）三个新模块（均走 NEW_FILE_LIMITS）。编排层只留「什么时候叙事、
#   结果怎么落库」，三项指标同时**下降**——基线向下收紧，不是放宽阈值。
# - llm.py 240→215 / max_func 120→87 / max_cc 16→7：`call_llm` 的失败处置（分类 /
#   退避 / 重试循环）整段下沉到 `llm_retry.py`，「流式分支」下沉到 `llm_stream.py`，
#   本体只留「打一次请求 + 组 payload + 记 token」。此前 llm.py 的 max_func 已到
#   NEW_FILE_LIMITS 上限 120（当时注释里写明「再加东西只能往新模块加」），本次
#   正是按那条提示下的沉。三项指标同时下降，基线向下收紧。
#   ⚠️ 新增的 5 个服务文件（chat_stream / llm_retry / llm_stream / narrative_runner /
#   narrative_stream）**不进 BASELINE**：非 legacy 文件一律走 NEW_FILE_LIMITS
#   （守卫本体对非 legacy 忽略基线条目，见 scripts/tests/test_guard_service_size.py
#   的说明），登记进基线反而能被当成「冻结额度」绕过新增上限。
# 2026-12-02 账本精灵跨会话长期记忆（D149）按 --report 回写三项，理由留痕：
# - `core/db_factory.py` 1081→1082：`DATA_DOMAIN_REGISTRY` 登记 `agent_memory`
#   （1 行，漏登记会被孤儿表守卫抓，不可省）；
# - `ai_recognizer/agent_loop.py` 795→800 / max_func 299→303：`_run_agent_impl`
#   接记忆（`prepare` + `touch` 两处调用）。**先写后读 + 异常降级**已收进
#   `agent_memory.prepare`，调用点只剩两行；这是真实功能增长，不是放宽阈值。
# 2026-12-01 策略诊断「状态跃迁预警 + 策略筛选 + 人话文案」按 `--report` 实测回写四项、
# 新增三个文件，理由留痕（三项是接线增量，一项是**向下收紧**，没有放宽任何阈值口径）：
# - `services/scheduler/specs.py` 1160→1188 / max_func 39 / max_cc 10 均未变：`strategy_signal`
#   是纯本地 job（读自己库、不算净值、不发外部请求），仍要占满四个注册点里的两个——
#   `_JOB_TEMPLATES` 一行（含 cron 默认值、开关变量、人话说明）与 `REST_DAY_JOB_NAMES`
#   一行（休市日也要判定「靠前一日净值发生跃迁」）。增量全是这两处常量表 + 三行注释，没有
#   新函数、也没有加分支。job 本体在新的 `sync/jobs/strategy_signal_job.py`（走 NEW_FILE_LIMITS）。
# - `services/sync/orchestrator.py` 827→851 / **max_func 120→107（向下收紧）**：`_register_jobs`
#   本来就 120 行、贴着基线顶格，再塞一个 job 只会让它更长。正解是把「纯本地、零外部请求」
#   的 job 注册整体拆到新函数 `_register_local_jobs()`，主函数只留一行委托——既装下
#   `strategy_signal`，又让最大函数从 120 降到 107。行数涨的是新函数的注释与
#   `build_execution_plan` 里的插序说明，属真实接线增长。
# - `core/db_factory.py` 1082→1083（+1，相对变基后的 dev）：`strategy_signal_states`
#   登记到 user 域。这是新表的必要接线（与 `periodic_review_reports` / `mcp_sync_tasks`
#   同款理由），无业务逻辑。
#   新表由 `create_all()` 建出，**没有**迁移条目，`core/migrations_strategy.py` 保持 161 行不动。
# 2026-12-11 温度计矩阵 / 红利温度计接入（#3600）按 `--report` 回写三项，共 +20 行：
# - `services/thermometer/jobs.py` 413→429（+16）：`_fetch_data` 增加一个数据源的调用位、
#   `_save_data` 增加 `single_history` 分桶与批量写。取数/回填策略已下沉到
#   `services/thermometer/southern_bonus.collect_records` 与 `history_store.save_single_series`
#   （两个**新文件**），jobs 只留接线——没有新增业务逻辑，涨的是「多一个源」的必然行数；
#   顺带把 `if/elif` 链改成字典分桶，`max_cc` 9→8（向下收紧）。
#   `thermometer/service.py` 677→679（+2）：同一天重跑时按「本条记录自己的日期」删旧行
#   （`as_date`），使「数据日期 ≠ 采集日」的源（红利温度滞后 1 个交易日）不撞唯一键。
#   历史序列批量写另走 `history_store.save_single_series`（新文件），没有再往本文件堆。
# - `core/auth.py` 322→327（+5）：`/api/thermometers` 进 `OPTIONAL_AUTH_PREFIXES`。
#   该白名单是「公共可读 + 登录后追加家庭数据」的唯一入口，不能放到 `PUBLIC_PREFIXES`
#   （那里一律匿名，登录用户也拿不到绑定，功能等于砍半），也不能下沉到别处。
#   `max_func` / `max_cc` 不变。
# - `core/notification_categories.py` 78→80（+2）：新增 `THERMOMETER_SHIFT` source_type
#   及其在 `STRATEGY` 域的归属登记。与 `STRATEGY_SIGNAL` 同款理由：枚举真相源单点登记，
#   全仓只此一处。
# - `core/notification_categories.py` 72→78（+6）：`STRATEGY` 域下新增 `STRATEGY_SIGNAL`
#   source_type（含「策略状态跃迁」单行注释）与 `CATEGORY_SOURCE_TYPES` 的枚举成员。
#   这是枚举真相源的单点登记，全仓库只此一处，不能下沉到别处。
# 新增文件 `services/strategy_engine/signal_state.py`（368/77/15）、
# `services/strategy_engine/signal_alerts.py`（321/52/13）、
# `services/sync/jobs/strategy_signal_job.py`（255/34/8）均走 NEW_FILE_LIMITS 并登记基线，
# 未放大任何存量函数职责（唯一变化是把一条既有职责拆得更细）。
# 2026-12-03 转换腿按「转换」展示（设计 §3.4）按 `--report` 回写三项，**全部向下收紧**，
# 并把汇总从 transaction_service 整体拆出（加字段不是变厚的理由）：
# - `services/transaction/transaction_service.py` 509→454 / **max_func 69→64**：`build_transaction_summary`
#   （96 行）连同口径 docstring 整体迁到新文件 `services/transaction/transaction_summary.py`
#   （120/96/7，走 NEW_FILE_LIMITS 并登记基线）；`_filtered_transaction_query` 改为公开
#   `filtered_transaction_query`（唯一 WHERE 出口，列表 / 汇总 / CSV 共用，两模块各持一份
#   必然漂）。行数与最大函数同时下降，是拆分结果，不是放宽。
# - `services/ledger_service.py` 699→697、`services/position/position_display.py` 257 持平：
#   两个序列化器要下发 `display_type` / `conversion`，改为展开
#   `conversion_fields(txn)`（一行），并顺手删掉重复的 `# -*- coding: utf-8 -*-`
#   与只含单名的括号 import——净减，不比基线厚。
# 2026-12-03 工具异常不再泄漏到前端（会话 3174963d 真机）按 `--report` **收紧**两条：
# - `services/ai_recognizer/tools.py` 723→719：`run()` 的 `except` 分支从「内联 5 行
#   logger.warning + 裸 `str(e)`」改为一行 `tool_errors.failure(name, params, started, e)`。
#   分类、日志、结构化返回值整体下沉到新文件 `services/ai_recognizer/tool_errors.py`
#   （110/22/6，走 NEW_FILE_LIMITS 并登记基线）。**方向是收紧**——原实现把 SQLAlchemy
#   的完整 repr（含 SQL 语句 / 表名 / 列名）拼进 `msg`，经 `persist()` 永久写进会话历史。
# - `services/ai_recognizer/agent_loop.py` max_func 303→302：重试轮那 3 行 f-string
#   拼装改成 `tool_errors.retry_hint(result)`（单行），最终失败的 `f'分析失败：{msg}'`
#   改成 `tool_errors.user_text(err_kind)`，行数不变但主循环函数短一行。
#   注：`plan_executor.py` 那处 `{**out, ...}` 是「不丢 err_kind」，行数 +2 在同一文件
#   的既有余量内（未触发基线回写）。
# 2026-12-04 截图名称-only 交易识别按 `--report` **收紧**两项，理由留痕：
# `ai_recognizer/catalog.py` 161→35 / max_func 91→6 / max_cc 20→2——逐条反查下沉到
# 新文件 `catalog_enrich.py`（含基金名称精确反查代码），门面只留会话边界与兼容别名；
# `ai_recognizer/recognizers/txn_recognizer.py` 200→42 / max_func 36→3 / max_cc 16→1——
# prompt / 正则 / 清洗校验下沉到新文件 `txn_fields.py`，类壳只做委托。两项都是向下收紧，
# 新文件走 NEW_FILE_LIMITS，未放宽任何既有阈值。
# 2026-12-04 叙事轮数据投影 + 持仓明细补检索参数（#3430）按 `--report` **收紧**一条：
# - `services/ai_recognizer/tools.py` 719→708：`list_position_pnl` 的行构造与
#   `symbol` / `limit` / `order` 三个检索参数整体下沉到新文件
#   `services/ai_recognizer/position_pnl.py`（116/24/9，走 NEW_FILE_LIMITS），
#   主文件只留「取哪些持仓」（清仓排除 + 可见账户收窄）与派发两行。
#   口径说明（盈亏为什么这么算）随实现一起搬走——留在主文件只能靠压注释腾行数，
#   那会让「实现在这儿、为什么这样算在那儿」变成两处真相。
#   同一 PR 另新增 `services/ai_recognizer/narrative_projection.py`（143/27/12，
#   走 NEW_FILE_LIMITS），`narrative_runner.py` +11 行仍在 NEW_FILE_LIMITS 内。
# 2026-12-04 相对时间归一化（D151）按 `--report` **收紧**一条：
# - `services/ai_recognizer/tools.py` 708→688：三个日期类工具的 `period` /
#   `start_date` / `end_date` schema 段落抽到新文件
#   `services/ai_recognizer/time_scope.py`（含归一化与 prompt 区间表，走 NEW_FILE_LIMITS），
#   主文件只留 `**time_scope.PERIOD_PARAMS` 一行 + `run()` 里一次归一化调用。
#   同一段文案此前在三个工具里各写一遍，改一处漏两处——抽出去同时消掉了这个漂移源。
# 2026-12-04 失败轮逐步落 trace 按 `--report` **收紧**一条（同一 PR 后续提交）：
# - `services/ai_recognizer/agent_loop.py` 800→796 / max_func 302→298：失败分支那段
#   「9 行 write_traces 调用」下沉为 `plan_executor.write_failure_traces` 一行调用；
#   失败轮为什么也要按步落 trace 的口径说明随之搬到该函数 docstring。
# 2026-12-09 单轮事务边界（agent 回合自锁，真机 `database is locked`）按 `--report` 放宽两条：
# - `services/ai_recognizer/agent_loop.py` 796→833 / max_func 298→314 / max_cc 37→38：
#   `run_agent` 新增 `checkpoint` 契约（本轮首个写点可提交、把 SQLite 写锁还回去），
#   `_run_agent_impl` 多一个 `_write_checkpoint` 内嵌函数（含 8 行 docstring）+ 一个
#   None 判断。**增加的全是事务边界打点与说明，决策链一行没动**（决策/工具/叙事/
#   落库的顺序与分支不变），故不做下沉：拆出去只会让「事务边界」离调用点更远。
# - `services/ai_recognizer/cancellation.py` 166→167：`restore_session` docstring 补上
#   「中途提交过时靠写回原值」的第二条路径——取消语义不再依赖「整轮不提交」。
# 2026-12-09 工具面「只算不写」按 `--report` 回写三项，理由留痕（真实代码增长，
# 不是放宽阈值）：
# - `services/ai_recognizer/tools.py` 676→699：新增 `_tool_session()` 上下文管理器
#   （14 行，含「为什么不能裸开会话」的口径说明），9 个工具体各换成一行调用；
#   新增工具一律走它，否则物化会绕过只读开关。
# - `services/pnl/pnl_snapshot_store.py` 455→491：新增 `disable_materialize` /
#   `materialize_enabled` 与会话级键——物化的持久化归会话，开关必须覆盖
#   `build_scope_excess` / `twr` / `insight` 等所有间接调用点，逐层透传参数
#   漏一处即静默常错（#1926 教训）；`load_days` 的口径换版自愈在只读会话里
#   跳过（清表也是写，一样抢锁）。
# - `services/pnl/pnl_calendar.py` 2325→2329：`build_daily_pnl_series` 的写回条件
#   多一个开关判断（1 行）+ docstring 说明（3 行），口径与算法零变化。
# 2026-12-11 `_run_agent_impl`（314 行单函数）按阶段拆分，按 `--report` 回写一条
# （**lines 增长、max_func / max_cc 大幅收紧**，代码总量未变）：
# - `services/ai_recognizer/agent_loop.py` 833→915 / max_func 314→**97** / max_cc 38→14。
#   单函数 314 行时「取消三检查点」与「决策重试窗口」各自埋在一条 300 行直线上，
#   改任一段都要通读全函数。拆成 `_TurnContext`（持有本轮可变状态，取消原语读对象
#   上的当前值——保留闭包会让重试窗口的 cancelled trace 读到旧 `tool_name` /
#   `llm_ms`）+ `_precheck_turn` / `_build_agent_prompt` / `_persist_reply` /
#   `_decide_and_execute` / `_narrative_tail` 五段，`_run_agent_impl` 只留编排。
#   **分支顺序、检查点位置、落库时机逐行等价**（原 `for...else` 的两次失败分支改为
#   成功即 return、落到函数尾部，语义不变）。行数涨的是 6 个新函数的签名、docstring
#   与函数间空行——真实逻辑一行没加，故不做「为压行数而合并函数」的倒退。
# 2026-12-11 `services/pnl/today_pnl.py` 按阶段拆分，按 `--report` 回写一条
# （max_func / max_cc 大幅收紧，行数小幅增长全是签名与 docstring）：
# - `services/pnl/today_pnl.py` 553→622 / max_func 182→**108** / max_cc 37→21。
#   `build_today_pnl` 原是 182 行 / cc37 的单函数：作用域裁剪、无价集合、
#   `_compute_days` 十参调用、「最近有价日」选取、逐桶出 groups、整卡状态、
#   classes 占比、家庭总资产占比、信封组装全在一条直线上。拆出
#   `_resolve_value_positions` / `_ordered_keys` / `_day_record`（含 `_compute_days`
#   十参调用与 target/rec 选取）/ `_build_groups`（逐桶遍历 + 三个分子同轮累加）/
#   `_overall_status` / `_invested_ratio`，主函数只留编排。桶循环的「Σ 分项 ≡ 合计」
#   仍由同一轮累加保证（`_build_groups` 一次返回 groups 与三个分子），口径零变化。
#   行数增量＝6 个新函数的签名、docstring 与空行，逻辑一行未加。
# 2026-12-11 `services/penetration.py` 出参组装拆出四个 helper，按 `--report` 回写一条
# （max_func 收紧、lines 增长，逻辑零变化）：
# - `services/penetration.py` 844→950 / max_func 180→**112** / max_cc 21（不变）。
#   `build_penetration` 的 180 行里约 100 行是一个大 dict 字面量（coverage /
#   direct_view / unpenetrated / notes 四段）+ 两处「7~9 元组解包」。拆成
#   `_industry_sections`（基金侧聚合 → 直持腿并入，一次返回后半段要用的中间量）、
#   `_coverage_block`（三层守恒金额 + coverage 段，附 `_Amounts` 一次性带出三个
#   共用金额，避免重复求和）、`_direct_view_block`、`_unpenetrated_rows`、`_notes`。
#   顺带删掉 `_accumulate_mapped_direct_and_build_industries` 返回值里**唯一调用方
#   从未使用**的 `direct_counts`（该计数在函数内部已写进 `industries[].direct_count`）。
#   行数增量＝新函数的签名、docstring 与函数间空行；口径、守恒关系与出参字段零变化。
# 2026-12-11 `core/database.py` 两条建库路径的存量迁移序列拆出共享 helper，按 `--report`
# 回写一条（max_func 大幅收紧，lines 净减）：
# - `core/database.py` 955→949 / max_func 183→**104** / max_cc 14（不变）。
#   `init_db` 183 行、`init_db_split` 147 行，各自内联一整段「create_all 之后的存量迁移
#   调用列表 + 为什么必须先于结构校验」的注释，且 market 段在两条路径**逐字重复**（13 个
#   调用两次登记）。拆出 `_migrate_market_schema`（两条路径共用，消掉重复登记）、
#   `_migrate_user_schema` / `_migrate_user_schema_split`（单库 / 双库各自一段，次序
#   不可调）、`_migrate_user_watchlist_keys`（结构校验后的唯一键回归，两条路径共用）。
#   用 AST 比对确认：两条路径实际执行的迁移调用**名称与顺序逐位一致**（52 / 50 个）。
#   已知漂移保持现状未动：`migrate_transaction_covered_position` 与
#   `migrate_portfolios_unique_name` 目前只在单库路径登记（`_migrate_user_schema_split`
#   docstring 已注明），收敛它们是行为变更，留待单独决策。
# 2026-12-14 场外基金分红品种（#3627）按 `--report` 回写两条，理由留痕：
# - `services/position/position_service.py` 650→652 / max_func 61 / max_cc 13（均不变）：
#   两处分红落库的 `_get_asset_type(data)` 换成 `_get_asset_type(data, fallback=<持仓品种>)`
#   （`_create_dividend_cash_txn` 与 `PositionService.process_dividend` 的既有持仓分支），
#   每个调用点各带一行「为什么以持仓为准」注释（口径只在 `_get_asset_type` docstring 写全）。
#   改的是**入参来源**，没有新增分支或函数。
# - `services/price/price_depth.py` 211→217 / max_func 72 / max_cc 18（均不变）：
#   `held_symbols` 新增 kwargs-only `require_shares`（只看 `quantity > 0` 的流水）——名录缺口
#   问的是「该不该有场内行情」，而场外基金分红流水恰好 0 份额，`asset_type` 一旦落错成
#   `stock` 就把整只基金算成缺口（本机 14 个假缺口）。增量为签名参数 + 4 行 docstring + 1 行 filter。
# - 经理详情页 B 阶段（seefundgo MCP 画像接入）四文件 lines 增长，max_func/max_cc 全未变：
#   `core/db_factory.py` 1100→1102（新表 manager_profile_cache 登记 market 域）；
#   `services/manager/manager_profile.py` 369→375（FOF 装配调用 + 出参展开，逻辑下沉新模块
#   `manager_profile_fof.py`）；`services/mcp/credentials.py` 106→109（seefundgo → FUNDFOF_MCP_TOKEN
#   映射）；`services/mcp/registry.py` 64→77（内置 provider 清单改为模块路径元组 + importlib 循环，
#   登记 seefundgo）。均为「一张新表 / 一个新 provider / 一个新能力」的必要接线，未放大任何函数。
# 2026-12-17 Agent 主链路接入 Skill 层（#3731）按 `--report` 回写两条，理由留痕：
# - `ai_recognizer/agent_loop.py` 915→968 / max_func 97→98 / max_cc 14（不变）：`use_skill`
#   动作分支 + L1 注入 + trace 字段接线；为控体量把追问收尾抽成 `_clarify_outcome`、
#   Skill 校验抽成 `_apply_skill_action`，决策循环改为「含 1 次 skill 加载、最多 3 次」
#   的 while（工具失败重试仍 1 次）。新增逻辑本身全在 `ai_recognizer/skills_bridge.py`（走新增上限）。
# - `ai_recognizer/tool_budget.py` 130→138 / max_func 15 / max_cc 7（均不变）：决策 prompt 在
#   工具清单之后拼 L0 目录块（`skills_bridge.build_skill_catalog_block()`，关闭/空目录时为空串，
#   prompt 逐字不变）；增量为多行 return 的换行与一行注释，未新增分支。
# 2026-12-18 港股基础数据 + K 线接入按 `--report` 实测回写，均为必要接线 / 注释，
# 取数逻辑下沉到新文件（adapters/akshare_adapter/hk_price.py、services/securities/hk_security_basics.py、
# services/sync/jobs/hk_security_job.py 走新增文件上限）：
# - adapters/akshare_adapter/__init__.py 57→60：新增 hk_price Mixin 的 import / 组合位 / docstring。
# - async_backfill.py 314→325：证券查询抽成 `_security_by_target_symbol`（max_cc 仍 13）。
# - daily_scheduler.py 1348→1364、sync/orchestrator.py 873→879：hk_security job 的 cron/env 与注册。
# - performance/calculators.py 585→598 / max_cc 24→23（双收紧）：形态归一抽成 `_security_ids_for_symbols`。
# - product_identity.py 286→289、stock_profile.py 200→206、watchlist_service.py 1012→1015：
#   三处证券查询各加形态归一（读取端兼容 HK00700 ↔ 00700.HK）。
# - sync/jobs/price_history_job.py 563→570：_get_security_map 归一查询、键回填目标池形态。
# 其余维度（max_func / max_cc）未变。
# 2026-12-20 组合维度 + 域外拦截（真机会话 58d779f5 / 371dbb26）按 `--report` 回写五项，
# 三项收紧、两项真实增长，理由留痕：
# - **收紧** `ai_recognizer/tools.py` 696→613（max_func 99 / max_cc 17 未变）：`get_portfolio_performance`
#   的入参（组合维度）、实现与元数据整体下沉到新文件 `tools_portfolio.py`（244/49/17，走
#   NEW_FILE_LIMITS）；P1 服务端上下文（`_INTERNAL_CTX_KEYS` / `apply_server_context` /
#   `_server_family_id` / `_server_visible_ids`）整体下沉到 `tool_context.py`（91/20/10），
#   tools.py 只留四个兼容 re-export（`framework_contract` 与测试按这些名字解析）。
#   为什么必须下沉：「组合清单 + 按组合算 XIRR」在冻结文件里加不下，且可见性三态语义
#   抄第二份必漂（D127）。
# - `ai_recognizer/agent_loop.py` 的追问出口：空正文兜底沿用 dev #3830 的
#   `fallback_replies.clarify_content`（不另起第二份话术），只在其外包一层
#   `agent_prose_labels.humanize`——追问正文同样不许漏 XIRR / net_invested。
#   验收走 `test_agent_prose_labels.test_clarify_outlet_humanizes_inner_identifiers`。
# - `ai_recognizer/registry.py` 98→102（max_func 9 / max_cc 4 未变）：新增域外类别的路由登记
#   （`CATEGORY_OUT_OF_SCOPE → ROUTE_STANDARD_REPLY`）——「凡路由到标准话术的类别都必须有
#   非空话术」这条一致性判据对它同样成立，不能靠「反正 check_input 已经拦了」省略。
# - `ai_recognizer/safety/__init__.py` 52→56（0/0）：导出新类别与话术（包根是唯一公开入口）。
# - `ai_recognizer/safety/intent_guard.py` 203→256 / max_func 26→**30** / max_cc 11→**12**：
#   新增域外（编程求助）线索与硬拦。这是**真实规则增长**，不是放宽阈值：域外提问不命中
#   任何工具域 ⇒ 预筛 fail-open 装全量清单（实测决策 prompt 30891 字符 ≈ 18k tokens/次），
#   而答案必然「不支持」；两条线索（编程语言名 / 求助句型）刻意窄，避免误伤「基金代码」。
#   max_cc +1 是 `check_input` 新增的早退分支；max_func +4 是 `classify` 的域外前置判断
#   与说明。两条新判据都由 `test_safety_intent_guard.py` 的正反用例钉住。
# 2026-12-18 回答溯源（D208）按 `--report` 实测回写：
# - `ai_recognizer/agent_loop.py` 966→969（max_func 95 / max_cc 14 均不变）：一行 import +
#   权威结果信封新增 provenance 字段（含注释）；提取逻辑全在新文件 `agent_provenance.py`
#   （走新增文件上限），未往编排函数里堆分支。
BASELINE: dict[str, dict[str, int]] = {
    "backend/app/services/__init__.py": {'lines': 4, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/adapters/__init__.py": {'lines': 14, 'max_func': 0, 'max_cc': 0},
    # 2026-12-16 qiangungun 投顾适配器接入：benchmark 加入 canonical（+1 行注释）+ 内置适配器
    # import（+1 行）；`_ensure_builtin_sources` 因此 16→17 行。真实接线增长，非放宽阈值。
    "backend/app/services/adapters/advisor_source.py": {'lines': 306, 'max_func': 17, 'max_cc': 4},
    # 2026-12-10 按域拆包：原单文件 2024 行 / 最长函数 90 / cc 23 → 同名包
    # `akshare_adapter/`（5 个域 Mixin + core）。`__init__.py` 只做组合与既有导入面
    # 的再导出，调用方 `from app.services.adapters.akshare_adapter import AkshareAdapter`
    # 不变。拆出的两个超 20 的函数顺带收敛：`fetch_security_catalog` 21→20（名录行
    # 采集与归一化各成方法）、`_parse_em_industry_payload` 23→19（选期与条目解析分家）。
    "backend/app/services/adapters/akshare_adapter/__init__.py": {'lines': 60, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/adapters/akshare_adapter/convertible_bond.py": {'lines': 202, 'max_func': 74, 'max_cc': 14},
    "backend/app/services/adapters/akshare_adapter/core.py": {'lines': 281, 'max_func': 21, 'max_cc': 7},
    "backend/app/services/adapters/akshare_adapter/corporate_action.py": {
        'lines': 251,
        'max_func': 55,
        'max_cc': 16,
    },
    "backend/app/services/adapters/akshare_adapter/fund.py": {'lines': 705, 'max_func': 73, 'max_cc': 19},
    "backend/app/services/adapters/akshare_adapter/index.py": {'lines': 295, 'max_func': 49, 'max_cc': 11},
    "backend/app/services/adapters/akshare_adapter/price.py": {'lines': 443, 'max_func': 90, 'max_cc': 20},
    "backend/app/services/adapters/base.py": {'lines': 78, 'max_func': 8, 'max_cc': 1},
    "backend/app/services/adapters/contract.py": {'lines': 120, 'max_func': 42, 'max_cc': 9},
    "backend/app/services/adapters/direct_feeds.py": {'lines': 330, 'max_func': 52, 'max_cc': 12},
    "backend/app/services/adapters/eastmoney_adapter.py": {'lines': 161, 'max_func': 43, 'max_cc': 13},
    "backend/app/services/adapters/fetcher_base.py": {'lines': 63, 'max_func': 10, 'max_cc': 1},
    "backend/app/services/adapters/howbuy_advisor_adapter.py": {'lines': 369, 'max_func': 61, 'max_cc': 20},
    "backend/app/services/adapters/index_weights.py": {'lines': 80, 'max_func': 37, 'max_cc': 8},
    "backend/app/services/adapters/jiucaishuo_adapter.py": {'lines': 388, 'max_func': 64, 'max_cc': 11},
    "backend/app/services/adapters/jsl_bond_adjust_adapter.py": {'lines': 276, 'max_func': 80, 'max_cc': 19},
    "backend/app/services/adapters/manager_tenure.py": {'lines': 238, 'max_func': 36, 'max_cc': 9},
    "backend/app/services/adapters/null_adapter.py": {'lines': 19, 'max_func': 2, 'max_cc': 1},
    "backend/app/services/adapters/qieman_advisor_adapter.py": {'lines': 474, 'max_func': 50, 'max_cc': 16},
    # 2026-12-10：V2 日期归一工具下沉到 app/utils/qieman_nav_dates.py，本文件 651→645（只减不增）。
    "backend/app/services/adapters/qieman_fetcher.py": {'lines': 645, 'max_func': 63, 'max_cc': 18},
    "backend/app/services/adapters/tiantian_advisor_adapter.py": {'lines': 434, 'max_func': 43, 'max_cc': 11},
    "backend/app/services/adapters/wind_edb.py": {'lines': 152, 'max_func': 52, 'max_cc': 15},
    "backend/app/services/adapters/wind_fund.py": {'lines': 344, 'max_func': 74, 'max_cc': 11},
    "backend/app/services/adapters/wind_index.py": {'lines': 192, 'max_func': 27, 'max_cc': 5},
    # 2026-12-20 #3804 区间校验改「下界开区间」：`_in_range` 内压掉一层 and 判断
    # （`low <= v <= high` → `low < v <= high`，仍是单行），`fetch_index_valuations`
    # 的 docstring 同时收掉一行 ⇒ max_func 98→97（收紧；lines 未变）。
    "backend/app/services/adapters/wind_index_valuation.py": {'lines': 227, 'max_func': 97, 'max_cc': 22},
    # 2026-12-08 278→279：改用 core.EXCHANGE_PREFIXES（多一行导入），去字面量。
    "backend/app/services/adapters/wind_stock.py": {'lines': 279, 'max_func': 69, 'max_cc': 18},
    # 2026-12-26 费率组装下沉 `adapters/fund_fee_fetch.py`（60/36/16），按 --report 收紧 399→378。
    "backend/app/services/adapters/xalpha_adapter.py": {'lines': 378, 'max_func': 50, 'max_cc': 14},
    "backend/app/services/advisor/advisor_nav.py": {'lines': 322, 'max_func': 51, 'max_cc': 14},
    "backend/app/services/advisor/advisor_position.py": {'lines': 90, 'max_func': 45, 'max_cc': 7},
    "backend/app/services/advisor/advisor_profile.py": {'lines': 175, 'max_func': 59, 'max_cc': 6},
    "backend/app/services/ai_recognizer/__init__.py": {'lines': 34, 'max_func': 0, 'max_cc': 0},
    # 2026-12-18 #3759 单轮用量元数据：四类出口的 attach 收进 `turn_usage` 模块，
    # 编排层只留 4 处一行调用 ⇒ lines 968→964（收紧；max_func/max_cc 未变）。
    # 2026-12-19 护栏幽灵轮次收拾：try/except 内联压掉原调用块 2 行、新增 1 行 import
    # ⇒ 964→963（收紧）；还原逻辑下沉新模块 `loop_guard_recovery.py`，本体不增函数。
    # 2026-12-20 #3830 兜底话术下沉 `fallback_replies.py`：替换 3 处调用 + 1 行 import，
    # 同步压掉失败出口 2 行注释 ⇒ lines 963 不变；`_decide_and_execute` 少 2 行 ⇒ max_func 97→95。
    # 组合叙事口径：追问出口多 2 行注释 + 1 行 import，改调 humanize(fallback_replies...)；
    # 最终基线由 `--report` 回写，不手填。
    "backend/app/services/ai_recognizer/agent_loop.py": {'lines': 969, 'max_func': 95, 'max_cc': 14},
    "backend/app/services/ai_recognizer/base.py": {'lines': 133, 'max_func': 20, 'max_cc': 10},
    "backend/app/services/ai_recognizer/cancellation.py": {'lines': 167, 'max_func': 16, 'max_cc': 5},
    "backend/app/services/ai_recognizer/catalog.py": {'lines': 35, 'max_func': 6, 'max_cc': 2},
    # 2026-12-19 OpenRouter 备用兜底：llm.py 211→208（按 --report 收紧）——
    # 失败分支下沉到 llm_backup.handle_non_stream_failure，非流式不再在 llm 内拼 SBException；
    # 请求头与 usage.charge 走 llm_providers/usage_stats 统一入口。纯减行，max_func/max_cc 未变。
    "backend/app/services/ai_recognizer/guards.py": {'lines': 194, 'max_func': 21, 'max_cc': 6},
    "backend/app/services/ai_recognizer/llm.py": {'lines': 207, 'max_func': 86, 'max_cc': 5},
    "backend/app/services/ai_recognizer/mcp_adapter.py": {'lines': 54, 'max_func': 20, 'max_cc': 4},
    "backend/app/services/ai_recognizer/mcp_server.py": {'lines': 82, 'max_func': 9, 'max_cc': 3},
    # 2026-12-18 Agent 表格展示质量：列头/枚举值映射与行变换下沉到新模块
    # agent_display_labels.py，解析器只剩「提取扁平行 + 调展示函数」，故 lines
    # 180→148 / max_cc 24→17（max_func 60 不变）。只减不增，收紧贴合实测。
    "backend/app/services/ai_recognizer/narrative_blocks.py": {'lines': 148, 'max_func': 60, 'max_cc': 17},
    "backend/app/services/ai_recognizer/recognizers/__init__.py": {'lines': 10, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/ai_recognizer/recognizers/holding_recognizer.py": {'lines': 42, 'max_func': 3, 'max_cc': 1},
    "backend/app/services/ai_recognizer/recognizers/txn_recognizer.py": {'lines': 42, 'max_func': 3, 'max_cc': 1},
    "backend/app/services/ai_recognizer/recognizers/watchlist_recognizer.py": {'lines': 63, 'max_func': 9, 'max_cc': 5},
    "backend/app/services/ai_recognizer/registry.py": {'lines': 102, 'max_func': 9, 'max_cc': 4},
    "backend/app/services/ai_recognizer/safety/__init__.py": {'lines': 56, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/ai_recognizer/safety/intent_guard.py": {'lines': 256, 'max_func': 30, 'max_cc': 12},
    "backend/app/services/ai_recognizer/safety/output_filter.py": {'lines': 217, 'max_func': 42, 'max_cc': 14},
    "backend/app/services/ai_recognizer/safety/repeat_tracker.py": {'lines': 114, 'max_func': 18, 'max_cc': 7},
    # 2026-12-04 持仓候选补 warnings 字段（名称-only 行要把「请补代码」带回前端）：
    # 契约改动落在唯一的候选行 TypedDict 上，无法下沉 ⇒ 104→106（+1 字段 +1 注释行）
    "backend/app/services/ai_recognizer/schemas.py": {'lines': 106, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/ai_recognizer/session_list.py": {'lines': 124, 'max_func': 20, 'max_cc': 6},
    "backend/app/services/ai_recognizer/session_store.py": {'lines': 89, 'max_func': 21, 'max_cc': 3},
    "backend/app/services/ai_recognizer/tool_budget.py": {'lines': 138, 'max_func': 15, 'max_cc': 7},
    # 2026-12-10 agent MCP 工具桥（design/agent-mcp-tool-bridge.md）：tool_catalog 全量
    # 口径适配懒加载（自有段预渲染 + MCP 段动态拼装），117→130 / max_func 14→15 /
    # max_cc 5→7；真实增长，非放宽阈值。桥本体在新文件 tools_mcp.py（走 NEW_FILE_LIMITS）。
    # B2（2026-12-10）：349→445——白名单 +26 条目（且慢扩容 10 + 万得直连三域 16，
    # 压缩单行条目）+ McpToolSpec.upstream 字段 + 执行器翻译 + 采样行按 upstream 名
    # 匹配（冒烟抓出的 bug 修复）；max_func/max_cc 未变。
    # 2026-12-18 OAuth 选路统一：传输构造/缓存下沉 tools_mcp_support，删冗余 import，
    # 445→432（--report 实测收紧，只减不增；函数内 import 按 ruff format 留空行）；max_func/max_cc 未变。
    # 2026-12-18 Agent 工具可见性分层：McpToolSpec 加 visibility 字段（1 行）+ 一条
    # tool_visibility import（1 行），lines 432→434；tzzb comprehension 补 visibility
    # 传参但仍单行。判定真源在新文件 tool_visibility.py，本文件不含判定逻辑；
    # max_func 34 / max_cc 19 均未变。按 --report 实测回写。
    # 2026-12-19 指数估值工具说明补「question 必带指数代码」警示（2026-12-19 真机误解析
    # 工业指数 882003.WI），ruff 格式把一行 summary 拆成 4 行，434→437；max_func/max_cc 未变。
    "backend/app/services/ai_recognizer/tools_mcp.py": {'lines': 437, 'max_func': 34, 'max_cc': 19},
    # 2026-11-11 Q3 再平衡参考工具（#3049/#3050）按 --report 实测回写一项：
    # tools.py 619→644（import / TOOLS_METADATA 一项 / register 一行，共 25 行必要接线）。
    # 纯计算与取数已下沉到 services/analytics/rebalance_reference*.py（新文件走
    # NEW_FILE_LIMITS），max_func 91 / max_cc 17 不变——没有放大任何既有函数职责。
    # 理由与实施边界见 docs/spec/agent-rebalance-reference-tool.md §12.6。
    # 2026-12-16 天天基金只读分析工具桥按 --report **收紧**一项：
    # tools.py 680→679（净减 1 行）——user_id 纳入内部上下文键、apply_server_context
    # 改为「先剔除伪造的内部键再注入」；天天基金 6 个只读工具的执行/元数据/参数契约
    # 全部落在新文件 tools_connector.py（走 NEW_FILE_LIMITS），max_func/max_cc 未变。
    # 2026-12-18 收益归因 instrument 分支补 account_name（展示层替代账户 ID），
    # 查询条件收敛为一行：lines 679 不变 / max_cc 18→17（只减不增）。
    # 2026-12-18 Agent 工具可见性分层：ToolExecutor.run 入口加 internal 工具
    # is_agent_visible 闸门（4 行注释+判断+拒绝）与一条模块级 import，lines 679→684；
    # 判定真源在新文件 tool_visibility.py（76/3/1，走 NEW_FILE_LIMITS），
    # max_func 99 / max_cc 17 均未变，未放大任何既有函数职责。按 --report 实测回写。
    # 2026-12-19 Agent 工具入参服务端规范化（#3801，https://github.com/imoyao/fundmate/issues/3801）：
    # ToolExecutor.run 在时间口径归一化后接入 tool_arg_normalizer.normalize（import +
    # 调用/返回一致性校验/低置信标记/note 透出共 12 行），lines 684→696；规范化匹配与
    # 校验本体全部落在新文件 tool_arg_normalizer.py（311/37/14，走 NEW_FILE_LIMITS），
    # max_func 99 / max_cc 17 均未变。按 --report 实测回写。
    "backend/app/services/ai_recognizer/tools.py": {'lines': 613, 'max_func': 99, 'max_cc': 17},
    "backend/app/services/analytics/__init__.py": {'lines': 39, 'max_func': 0, 'max_cc': 0},
    # 2026-12-11 行为画像拆事件流：`compute_behavior_stats` 194 行 / cc62 → 49 / 11，
    # 事件消费（FIFO 配对 + 窗口计数）下沉 `analytics/behavior_events.py`
    # （178/31/13，走 NEW_FILE_LIMITS）；lines 334→218，出参字段表与口径零变化
    # （19 项行为画像测试全绿）。
    # 2026-12-17 #013883 双口径持有天数：新增 holding_period_days 出参字段（2 行
    # 注释 + 1 行字段）与 compute 里 1 行调用，lines 218→222 / max_func 49→50；
    # 计算本体（持仓周期判定）下沉 `behavior_events.py` 的 holding_period_days，
    # max_cc 仍 11。口径新增的必要最小增量，按 --report 实测回写（25 项行为测试全绿）。
    "backend/app/services/analytics/behavior.py": {'lines': 222, 'max_func': 50, 'max_cc': 11},
    "backend/app/services/analytics/benchmark_comparison.py": {'lines': 296, 'max_func': 108, 'max_cc': 23},
    # #3107 收紧（409/130/29 → 407/128/28）：组合成员规范化下沉到
    # analytics/excess_members.py，`build_scope_excess` 的成员循环缩成一次调用。
    "backend/app/services/analytics/benchmark_excess.py": {'lines': 407, 'max_func': 128, 'max_cc': 28},
    # 三期 D（组合档）：清仓周期 + 浮亏计数接 `portfolio_id`；流水归属收口到
    # services/common/transaction_scope.py（新文件，走 NEW_FILE_LIMITS），本文件 747→754
    # 只是参数、作用域 kwargs 与两处调用；max_func / max_cc 不动。
    # 2026-12-07 重取（清仓轮次可下钻，**如实记账**）：754 → 953。
    # 增量三块，全在同一条 FIFO 流水线上，拆开会把「一个算法」切到多个文件：
    #   ① `_append_buy_leg` / `_append_sell_leg` / `_export_cycle`（轮内逐笔，~110 行）；
    #   ② `_aggregate` 由「只产已关闭周期」扩成「同时产进行中轮次」（+20 行，故
    #      max_func 153 → 155、max_cc 47 → 49——分支多了一条「卖出但队列未空」）；
    #   ③ 模块 docstring 补「两级模型 / 进行中轮次」两段（~40 行）。
    # 953 曾越过 `NEW_FILE_LIMITS` 的 800 行上限（上帝模块风险），已立 #3488。
    # 2026-12-07 同日收紧（#3488 两步）：953 → 764 → 679。
    #   第一步 764：把「清仓后涨跌幅」整块（`_aligned_pair` / `_exchange_pair` /
    #   `attach_post_clear_performance` / `_attach_post_clear`，含取数与口径注释
    #   194 行）拆到 `analytics/post_clear.py`（新文件，走 NEW_FILE_LIMITS）——
    #   那段要查 `daily_worth` / `price_history`，与「从流水 FIFO 聚合」不同源。
    #   第二步 679：把浮亏计数（`_position_identity` / `count_unrealized_losses`，
    #   87 行）拆到 `analytics/unrealized_losses.py`——它读 `positions` 与净值，
    #   只因「胜率要跟它并列读」才寄居在此。
    # 两次都只搬「不同表 / 不同源」的职责，FIFO 聚合主体一行没动，
    # 故 max_func / max_cc 仍是 155 / 49（逐笔助手与 `_aggregate` 同一条队列，不拆）。
    "backend/app/services/analytics/cleared_cycles.py": {'lines': 573, 'max_func': 148, 'max_cc': 44},
    "backend/app/services/analytics/correlation.py": {'lines': 119, 'max_func': 44, 'max_cc': 9},
    "backend/app/services/analytics/trading_behavior.py": {'lines': 247, 'max_func': 99, 'max_cc': 21},
    "backend/app/services/analytics/var.py": {'lines': 138, 'max_func': 35, 'max_cc': 9},
    "backend/app/services/asset/asset_class.py": {'lines': 63, 'max_func': 3, 'max_cc': 2},
    # 2026-12-20 指数搜索收口（#3817）：指数检索（码归一化 / 前缀码 / 空白归一 / 别名命中 /
    # 相关性定档）整体下沉到新增模块 `services/index/index_search.py`（#3802 的别名条件下沉到
    # `services/index_alias.alias_match_conditions` 一并由新模块 extend，本文件不再引用），
    # asset_search 只留 Provider 注册表与扇出编排；`page` 只透传给指数源（3 行分支），
    # 262→199（max_func 63→29 / max_cc 9→7 同步收紧）。收紧非放宽。
    "backend/app/services/asset/asset_search.py": {'lines': 199, 'max_func': 29, 'max_cc': 7},
    # - async_backfill.py 325→362（+37）：新增 `_backfill_scale_history`（源 CNB #1941
    #   「覆盖面扩大」）——按需回补季频规模史走既有回填闸门（写锁 / locked 重试 / in-flight
    #   去重）。max_func / max_cc 未变（新函数 35 行 / cc 8）。与 `_backfill_fund_nav`
    #   同一纪律，不做别的事；再长就该把它拆成 `services/fund_scale_backfill.py`。
    # 2026-12-26 费率回补下沉 `fund_fee_backfill.py`（49/30/5），压注释后 max_func 65→63（lines 362 不变）。
    "backend/app/services/bias/__init__.py": {'lines': 32, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/bias/calculator.py": {'lines': 506, 'max_func': 57, 'max_cc': 15},
    "backend/app/services/bias/constants.py": {'lines': 81, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/bias/job.py": {'lines': 221, 'max_func': 27, 'max_cc': 4},
    "backend/app/services/bias/provider.py": {'lines': 119, 'max_func': 53, 'max_cc': 9},
    "backend/app/services/bias/schemas.py": {'lines': 64, 'max_func': 19, 'max_cc': 2},
    # 2026-11-09 全周期复盘（资金流动 / 收益归因）按 `--report` 实测回写三项，理由留痕：
    # cash_flow_service.py 248→264（新增「投资以来」起点解析、区间前累计净投入接续、
    # first_txn_date 出参与口径 docstring；max_func 122→133 / max_cc 22→24 是同一处
    # 分支带来的真实增长），pnl_calendar.py 2274→2286（compute_range_attribution 接
    # inception / first_txn_date，并把 start 透传给 _positions 纳入历史 cleared；
    # max_func 681 / max_cc 106 未变），scope.py 123→167（新增公共 INCEPTION 哨兵与
    # first_investment_date，供资金流动、收益归因共用全周期起点；max_func 40 / max_cc 11
    # 未变）。都是真实代码增长，非放宽阈值：`test_baseline_matches_current_metrics`
    # 要求基线与实测逐项相等，留余量同样判红。
    # 2026-11-27 资金流动加家庭级：cash_flow_service.py 264→259 / max_func 133→129 /
    # max_cc 24→15 —— 三级作用域解析（scope 与 id 的自洽校验、家庭成员集合、日序列
    # 来源分叉）与「期末资产按作用域分档」整体下沉到新文件 `cash_flow_scope.py`
    # （165 / 25 / 16，走 NEW_FILE_LIMITS），本文件只留聚合，故三项同时**下降**。
    # scope.py 167→178 是新增公共 `family_ledger_ids`（家庭级成员集合的唯一出口，
    # 避免调用方各自手写查询漏掉 family 过滤）；max_func 40 / max_cc 11 未变。
    "backend/app/services/cash/cash_flow_service.py": {'lines': 259, 'max_func': 129, 'max_cc': 15},
    # 2026-11-19 #3182 收紧 cold_set_guard.py 235→224：审计写入下沉到
    # `sync_log.insert_audit_row`（时间参数须先格式化，Turso libsql 拒收 datetime 对象），
    # `record()` 因此少 11 行、max_func / max_cc 未变 ⇒ 基线只降不升。
    "backend/app/services/common/cold_set_guard.py": {'lines': 224, 'max_func': 52, 'max_cc': 8},
    "backend/app/services/common/cold_set_write_scope.py": {'lines': 140, 'max_func': 42, 'max_cc': 8},
    # 2026-12-10 架构审计批次 H（两次同文件拆分）：① submit_conversion 282 行拆为
    # 幂等预检 / 退款校验 / 三腿组装 / 响应体（max_func 282→167、max_cc 32→32）；
    # ② _compute_conversion 167 行按阶段拆为转出腿校验 / 转入基金解析 / 净值 /
    # 费用估算 / 退款选项（167→106，现最长是 submit_conversion）、max_cc 32→17；
    # lines 796→971 为方法签名与解包的结构成本（94 项转换测试全绿）。
    "backend/app/services/conversion/conversion_service.py": {'lines': 971, 'max_func': 106, 'max_cc': 17},
    # 2026-12-01 策略状态跃迁预警：1160→1188（`_JOB_TEMPLATES` / `REST_DAY_JOB_NAMES` 各加
    # 一条 + 三行注释，max_func/max_cc 未变），理由见文件头 2026-12-01 那段。
    # B2（2026-12-10）MCP 采样目录刷新轻量 cron：1188→1232（env 常量 + config 字段 +
    # _register_jobs 一段 + run/_run runner；非编排器 SyncJob，理由见文件头 B2 注释），
    # max_func/max_cc 未变。
    # 2026-12-16 基金池优选榜快照：1251→1270（_JOB_TEMPLATES 加 1 条 + env/cron 常量与
    # 理由注释；target_kind=None，整体拉取不逐标的）。纯接线，max_func/max_cc 未变。
    # 2026-12-17 #3716 基金经理画像三项季度回填：1270→1325（_JOB_TEMPLATES 加 3 条 +
    # env/cron 常量 + REST_DAY_JOB_NAMES 各一条与理由注释；此前三项只在 _NOT_SCHEDULED
    # 登记「季度/手动」却从未排期，真库 4309 位经理仅 14 行有规模/任期）。纯接线，
    # fund_manager/fund_scale 单次 HTTP、manager_tenure 限持仓∪自选池，未放大任何函数职责，
    # max_func/max_cc 未变。
    # 2026-12-17 #3718 黑马候选池：1325→1348（+23 全是季度 cron 常量、_JOB_TEMPLATES
    # 一条接线、休市照跑登记与 env 常量注释；业务规则全在 services 的新模块里）。
    # max_func/max_cc 未变。按 --report 实测回写，非放宽。
    # 2026-12-18 ETF 连接器第一批批量入库：新增 3 个 job 的开关/cron 常量、默认 cron 与
    # _JOB_TEMPLATES 条目，1364→1401。max_func/max_cc 未变。合法注册非放宽。
    # 2026-12-18 ETF 连接器第二批批量入库：再新增 3 个 job 的开关/cron/默认 cron/_JOB_TEMPLATES
    # 条目（盈利预测/风险指标/资金流），1401→1435。max_func/max_cc 未变。合法注册非放宽。
    # 2026-12-18 自选提醒扫描（源 CNB #1684）：新增 job 的开关/cron 常量、默认 cron 与
    # _JOB_TEMPLATES 条目 + REST_DAY_JOB_NAMES 一条，1435→1459。max_func/max_cc 未变。
    # 纯接线（扫描与判据全在 services/alerts/），合法注册非放宽。
    # 2026-12-20 指数名录排期（#3817）：新增 index_catalog 的开关/cron 常量、默认 cron、
    # _JOB_TEMPLATES 条目（原只在 _NOT_SCHEDULED 登记「月度 / 手动」，三个月无人执行）与
    # REST_DAY_JOB_NAMES 一条，1459→1486。max_func/max_cc 未变。同 PR 已把指数检索下沉到
    # services/index/index_search.py，services 层总体净减。纯接线（抓取/去重/白名单保留全在
    # jobs/index_catalog_job.py）。
    # 2026-12-20 万得系详情页填充：新增 index_wind_profile 月度 job 的常量 / 默认值 /
    # 模板 / 休市照跑登记（注册类改动，无法下沉；与 index_catalog 同类先例）。
    # 2026-12-23 基金经理变更事件提醒（#3982）按 `--report` 回写两项，理由留痕：
    # - db_factory.py 1123→1126（+3）：`DATA_DOMAIN_REGISTRY` 登记两张新表
    #   `watchlist_event_settings` / `watchlist_event_subscriptions`（user 域；事件提醒
    #   与阈值类规则分表，理由见 services/alerts/events.py 的模块 docstring）；
    # - daily_scheduler.py 1507→1509（+2）：`DEFAULT_MANAGER_TENURE_CRON` 改每日——季度
    #   刷新会让「换经理」晚 3 个月才被发现，事件提醒依赖任期行的新鲜度。
    # 2026-12-23 解释器退出钩子（先于 `_python_exit` 停调度器）与 `_stopping` 拦截
    # ——修 `flask run --debug` 重载后启动补跑向已关池提交抛
    # `RuntimeError: cannot schedule new futures after shutdown`；
    # 同轮 #1941 又加 `fund_scale_history` job 的四件接线（两个 ENV 常量 /
    # DEFAULT crontab 常量与理由 / `_JOB_TEMPLATES` 条目 / `REST_DAY_JOB_NAMES` 条目）。
    # 两项合计 1509→1563+24=1587 行；max_func / max_cc 未变（全部是常量与模板条目，
    # 无新增分支逻辑）。
    # 2026-12-24 #4035 新增个股估值 job 调度条目（env 常量 + 默认 cron + _JOB_TEMPLATES 一项）：
    # lines 1587→1602，max_func/max_cc 未变，真实功能增长非放宽阈值。
    # 2026-12-27 rebase 合并两侧接线：#4066 `fund_history_holdings` 月度补缺 job
    # （env 开关 + cron + 模板一项 + REST_DAY_JOB_NAMES 一项，壳内无新函数）与经理评分
    # 批量预取（manager_score_prefetch，华泰系统 Key 月度滚动：+2 ENV 常量 + 2 行默认
    # cron 常量 + _JOB_TEMPLATES 条目 + REST_DAY 名单条目与理由注释，全部是调度接线、
    # 无新增分支）；业务逻辑全在新模块 manager_score_prefetch.py /
    # sync/jobs/manager_score_prefetch_job.py。按 --report 实测回写：
    # lines 1641，max_func/max_cc 未变（39/10）。
    # 2026-12-27 #4150：新增 manager_report_hotset 的 env/cron 常量、_JOB_TEMPLATES
    # 与 REST_DAY_JOB_NAMES 登记，纯注册类增长 1641→1658；max_func / max_cc 未变。
    # 2026-12-29 #4197：`_NOT_SCHEDULED` 登记 manager_history（手动 / 默认热基金池）→
    # 1658→1661，max_func / max_cc 未变（39/10）。纯调度登记，逻辑全在
    # services/sync/jobs/manager_history_job.py（走 NEW_FILE_LIMITS）。
    # 2026-11-15 无归属卖出流水检出（GitHub #3126，CNB 侧镜像卡同主题）按 --report
    # 实测回写两项，理由留痕：
    # dangling_ref_remediation_service.py 539→563（enrich / delete 两条写路径放开
    # 「无归属卖出」行：4 处调用点传 include_unowned=True + _delete_warnings 按行
    # 条件分支替代对 unowned 行失实的统一措辞；max_func 58→59 是 _delete_warnings
    # 分支带来的真实增长），dangling_ref_service.py 585→599（_load_dangling_by_ids
    # 新增 include_unowned=False 安全默认值——7 个既有调用点行为零改动，仅
    # remediation 显式传 True；max_func 80 / max_cc 15 未变，没有放大任何既有函数
    # 职责）。都是真实代码增长，非放宽阈值：test_baseline_matches_current_metrics
    # 要求基线与实测逐项相等，留余量同样判红。
    "backend/app/services/dangling/dangling_ref_remediation_service.py": {'lines': 563, 'max_func': 59, 'max_cc': 11},
    # 2026-12-02 #3384：挂回的「写指针 + 按需重算 + 写审计 + 返回体」整体搬到
    # services/orphan/reattach_recompute.py（两条挂回路径复用），原地只留一行调用 ⇒
    # dangling_ref_service 599→578 行、max_func 80→59（原 reattach_transactions 的
    # 写库段整段外移，是真实瘦身不是放宽）；max_cc 15→14 同源。
    "backend/app/services/dangling/dangling_ref_service.py": {'lines': 576, 'max_func': 59, 'max_cc': 14},
    # #3126 新增「无归属卖出」只读检出服务（scan_unowned_flows），谓词复用
    # dangling_identity.unowned_condition，组结构复用 dangling_ref_service 的
    # _txn_brief/_shares/_net_min_units/_build_batches。实测 {174, 53, 12}，远低于
    # 新增上限 {800, 120, 20}；登记是为了让「只减不增」立刻生效（参照
    # orphan_ledger_service #2875 先例），而不是靠 800 行余量给未来堆职责。
    # 2026-12-02 `candidates` 裸传 ORM 导致端点 500（真机实测）：改走 `_pos_brief`
    # 序列化，顺带把 5 行的 import 折成 1 行 ⇒ 174→172，按 `--report` 实测收紧。
    "backend/app/services/dangling/dangling_ref_unowned_service.py": {'lines': 171, 'max_func': 53, 'max_cc': 12},
    "backend/app/services/dividend/dividend_service.py": {'lines': 465, 'max_func': 112, 'max_cc': 25},
    # 2026-11-08：货基免税判定（#1661）曾把服务推到 662 行 / cc 34，触发本守卫。
    #   纯规则拆到 `services/dividend/dividend_tax_rules.py`（`is_dividend_income` /
    #   `position_asset_types` / `resolve_asset_type`），实测回写 634→592、32→31。
    "backend/app/services/dividend/dividend_tax_service.py": {'lines': 528, 'max_func': 90, 'max_cc': 13},
    # 2026-12-23 109→75 / max_func 45→23 / max_cc 7→2：Pro 单档继承判据（源 #1941，
    # D196）下沉到新模块 `services/pro/pro_entitlement_tier.py`（门禁与状态位共用一份，
    # 不许两边各判一套）。原文件只留白名单 + 薄委托，三项**全部收紧**。
    # 同批本分支在 PRO_FEATURES 增 `manager-deep-analysis`（3 行注释+键）与
    # `pro-watchlist-capacity`（1 行）⇒ 75→79，max_func / max_cc 不变。
    "backend/app/services/etf/etf_compare.py": {'lines': 352, 'max_func': 99, 'max_cc': 27},
    "backend/app/services/etf/etf_scale_fee.py": {'lines': 460, 'max_func': 51, 'max_cc': 25},
    "backend/app/services/family/family_member_service.py": {'lines': 226, 'max_func': 33, 'max_cc': 6},
    "backend/app/services/fund/fund_benchmark.py": {'lines': 201, 'max_func': 26, 'max_cc': 9},
    "backend/app/services/fund/fund_company_backfill.py": {'lines': 187, 'max_func': 82, 'max_cc': 16},
    # 2026-12-16 基金池优选：详情页首访按需补基金基础行，三处 build service 各加
    # 1 行 import + 1 行 safe_ensure 调用（业务规则在 service，不回 view）；按 --report
    # 实测 lines 242→244 / 551→553，fund_profile 的 max_func 69→70（函数体内那一行调用）。
    # 仅为真实接线增量，max_cc 均不变（20/21/14），非放宽阈值。
    # 2026-12-27 持仓明细逐股补申万一级行业：加 1 行 import + 1 行 docstring 说明，
    # attach_sw1_industry 调用经 ruff format 展开为多行（244→249）；装配逻辑下沉到
    # 新文件 holding_industry.py（走 NEW_FILE_LIMITS），max_func / max_cc 未变（83/20），
    # 非放宽阈值。
    "backend/app/services/fund/fund_holdings_detail.py": {'lines': 249, 'max_func': 83, 'max_cc': 20},
    "backend/app/services/fund/fund_metrics.py": {'lines': 92, 'max_func': 49, 'max_cc': 10},
    "backend/app/services/fund/fund_nav_on_demand.py": {'lines': 159, 'max_func': 49, 'max_cc': 13},
    # 2026-12-26 桥接带入（源 CNB c8bd4a582 基金详情五维诊断雷达）：同类分位指标新增
    # `annual_return`（`_LOWER_IS_BETTER` 字典 1 个键），119→120；max_func / max_cc
    # 未变。指标字典必须登记完整才出分位，非放宽阈值。
    "backend/app/services/fund/fund_peer_rank.py": {'lines': 120, 'max_func': 42, 'max_cc': 14},
    # 2026-12-31 冷基金「准备中」透出（#4313）：触发调用改走统一入口
    # `fund_detail_pending.perf_backfill_pending`（判定/互斥/负缓存语义下沉新文件，
    # 走 NEW_FILE_LIMITS），本文件加 2 个 `nav_pending` 返回键 + 触发块换写法，
    # 按 --report 实测 553→559 / 110→116 / max_cc 不变（21）。非放宽阈值。
    "backend/app/services/fund/fund_performance.py": {'lines': 538, 'max_func': 108, 'max_cc': 21},
    # 2026-12-18 股票仓位接详情页（源 GitHub imoyao/fundmate#3700）：build_fund_profile
    # 增两个返回键（`equity_position` / `equity_position_period`）＋一行注释，实测
    # 171→174 / 70→73 / 14→15。纯接线增量（该列此前只写不读），不是放宽阈值。
    # 2026-12-22 基金详情页补「本页基金是不是经理代表作」（#1864）：`_managers_of`
    # 的 dict 拼装改列表推导、docstring 压两行，174→173（max_func / max_cc 未变）；
    # 判据本体在 `services/manager/representative_fund.py`，本文件只调一次。
    # 2026-12-26 规模季报兜底：逻辑下沉 `fund_scale_fallback.resolve_scale`（37/12/4），
    # 本文件只留一行调用 + 一个返回键，压注释后按 --report 收紧 173/73/15 → 172/72/14。
    # 2026-12-31 冷基金「准备中」透出（#4313）：`nav_pending` 判定下沉
    # `fund_detail_pending.profile_backfill_pending`（新文件），本文件加 1 行 import +
    # 1 个返回键 + 1 个 gate 表达式（只读工具路径不出网），实测 171→177 / 72→77 /
    # 14→15。非放宽阈值。
    "backend/app/services/fund/fund_profile.py": {'lines': 177, 'max_func': 77, 'max_cc': 15},
    "backend/app/services/fund/fund_risk_metrics.py": {'lines': 795, 'max_func': 130, 'max_cc': 25},
    # 2026-12-26 桥接带入（源 CNB c8bd4a582 基金详情五维诊断雷达）：`peer_percentiles_for`
    # 的 metrics 元组新增 `annual_return`（1 行），359→360；max_func / max_cc 未变。
    # 与 `fund_peer_rank._LOWER_IS_BETTER` 同批登记，非放宽阈值。
    "backend/app/services/fund/fund_risk_ranking.py": {'lines': 360, 'max_func': 84, 'max_cc': 16},
    # 2026-12-10 架构审计批次 5：投顾四个只读载荷（持仓 / 行业配置 / 历史快照 /
    # 调仓明细）连同 ADVISOR_SOURCE_KIND 常量整体搬到 fund_advisor_payload.
    # FundAdvisorPayloadMixin，FundService 改为继承；按 --report 实测 1060→788
    # （max_func / max_cc 未变：余下最长仍是 estimate_redeem_fee 126）。
    # 2026-12-22 #3923（累计净值不再被单位净值顶替）：落库规则整段下沉到新模块
    # `services/fund/fund_nav_persist.py`（走 NEW_FILE_LIMITS），`_persist_navs` 只留一行转发；
    # #3922（净值取值链统一）再把 `get_fund_nav_map` 的远程腿改走
    # `fund_nav_resolve.resolve_unit_nav_batch`（删掉本文件里的 ThreadPoolExecutor 循环）。
    # 合并两侧后按 --report 实测 788 → 775 → 769 回写（**方向是收紧**，不留余量——
    # `test_baseline_matches_current_metrics` 要求逐项相等）；max_func / max_cc 未变。
    "backend/app/services/fund/fund_service.py": {'lines': 648, 'max_func': 126, 'max_cc': 22},
    "backend/app/services/fund/fund_style_service.py": {'lines': 383, 'max_func': 150, 'max_cc': 32},
    "backend/app/services/fund/fund_utils.py": {'lines': 371, 'max_func': 53, 'max_cc': 16},
    "backend/app/services/ghost/ghost_duplicate_service.py": {'lines': 145, 'max_func': 50, 'max_cc': 6},
    # 2026-12-16 #IA 三档作用域（重叠度/相关性跟随复盘页口径）按 --report 收紧三项：
    # 函数签名收进一行 + docstring 压缩，行数/最长函数均下降，max_cc 未变。只减不增。
    "backend/app/services/holding/holding_correlation.py": {'lines': 196, 'max_func': 74, 'max_cc': 14},
    "backend/app/services/holding/holding_overlap.py": {'lines': 638, 'max_func': 86, 'max_cc': 22},
    # 2026-12-06 三值自洽校验（金额 ÷ 份额 ⇒ 成交净值）：
    # - import_records 189→196：StandardTransactionRecord 增 nav_basis / nav_warning
    #   两列（净值来源 + 三值矛盾提示），是记录契约的真实扩展，非放宽；
    # - orchestrator_parse 547→557 / 89→98：_rows_from_records 增「算 hash 之后、
    #   构造预览行之前」的校验调用与两列下发；顺序不可调（指纹含 nav），注释必须留在原地。
    # 三项复杂度只有 max_func 升，max_cc 持平——新增的是顺序与赋值，不是分支。
    # 2026-12-11 196→200（#3565 净值溯源，真实契约扩展）：同 dataclass 增 nav_source
    # （被容差覆盖前的源列净值），与 nav_basis 同族；max_func / max_cc 未动。
    "backend/app/services/importer/__init__.py": {'lines': 4, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/importer/base.py": {'lines': 215, 'max_func': 32, 'max_cc': 6},
    "backend/app/services/importer/candidates.py": {'lines': 120, 'max_func': 49, 'max_cc': 15},
    "backend/app/services/importer/linking.py": {'lines': 226, 'max_func': 50, 'max_cc': 16},
    "backend/app/services/importer/missing_symbols.py": {'lines': 20, 'max_func': 3, 'max_cc': 2},
    # 2026-12-14 新增（#3643 补码记忆层）：产品名称别名表读写收口。三级记忆链
    # （①别名表→②账本反查→③人工写回）的唯一实现处，orchestrator_parse /
    # orchestrator_commit / asset_search 各留 1~3 行接线（基线按下述条目回写）；
    # 模型在 domains/importers/models.py（不在本守卫扫描范围）。142/46/14 走
    # NEW_FILE_LIMITS 登记，max_func 46 是 record_import_aliases 的 upsert 主体。
    # 2026-12-14 #3647：142→151 / max_func 46→49 / max_cc 15。组合行进别名表：
    # record 写回带 asset_type（组合行 fund/portfolio 都记）、fill 命中组合别名时
    # 连品类一起改写——投顾组合没有公开代码可反查，别名是它唯一的自动识别来源。
    "backend/app/services/importer/name_alias.py": {'lines': 151, 'max_func': 49, 'max_cc': 15},
    "backend/app/services/importer/mappings.py": {'lines': 330, 'max_func': 10, 'max_cc': 2},
    # 2026-12-04 新增（010710 重复导入）：跨来源近似判重 + 落库前复核，从
    # orchestrator_parse / orchestrator_commit 各抽走一段去重逻辑（两个冻结文件
    # 因此收紧：parse 561→549 / 101→89 / 34→27，commit 563→562 / 217→213）。
    # 新增文件按 NEW_FILE_LIMITS 登记，max_cc 19 已贴近上限，后续再加分支需另拆。
    # 2026-12-14 导入来源透传 + 同额份额容差（ledger 15 重复导入）按 --report 回写两项，
    # 理由留痕：near_duplicate 264→270（判据 4 分档 + 常量）、orchestrator_parse 509→515
    # （来源白名单 + 条件下发，防空串/未知值被模型校验拒收整条记录）。
    # 2026-12-16 红利税重复导入修复（PR #3697）：落库保留 symbol、判重对无代码流水
    # 按标的名兜底并扩本地取数，实测 271→302 / 46→55 / 19→25（真实逻辑增长，按 --report 回写）。
    # 2026-12-31 转股腿按份额判重（PR #4281）：加 conversion 标记后收口实测 288 / 55 / 25（按 --report 回写）。
    "backend/app/services/importer/near_duplicate.py": {'lines': 288, 'max_func': 55, 'max_cc': 25},
    "backend/app/services/importer/orchestrator.py": {'lines': 35, 'max_func': 4, 'max_cc': 1},
    # 2026-12-04 按 --report 实测回写（559→563，真实代码增长、非放宽阈值）：AI 识别在预览
    # 表里补选代码后必须按新 symbol 重算 import_hash（旧 hash 是按空 symbol 算的），
    # 且补选前的「疑似重复」标记不得再据以丢行 —— 两条判据都落在 commit_from_preview 里。
    # 同日再次收紧 563→562 / 217→213：去重段下沉 near_duplicate 后长注释一并压缩。
    # 2026-12-06 562→563：_parse_row_date 的「今天」改用 today_shanghai（UTC 16-24 差一天），
    # 增量只有一行 import，业务日口径必须与全站一致。
    # 2026-12-08 563→568（真实增长、非放宽阈值）：`commit_from_preview` 补 venue 透传
    # （预览页可改的场所是本链路唯一能表达「场内 LOF」的信号，此前整段丢弃）；
    # 同批移除 #3504 的 `compatible_venue` 闸门 —— 它把用户显式确认的 fund+EXCHANGE
    # 判成「矛盾」并拒绝，而 LOF 本来就场内外都能买（D165）。max_func / max_cc 未动。
    # 2026-12-10 架构审计批次 H：commit 213 行拆为「循环 + 计数汇总」编排器 +
    # _commit_one_record（去重/分流）+ 现金类 / 扣税 / 债券兑付三个分支方法，
    # 用 _CommitOutcome 表达计数位；按 --report 实测 max_func 213→107、
    # max_cc 28→27；lines 568→587 为方法签名与 dataclass 的结构成本
    # （107 项导入落库测试全绿）。
    # 2026-12-10 commit_from_preview 107 行 / cc 27 → 40 行 / cc 4：预览行分流（_split_preview_rows）、
    # 转账闭环（_commit_transfer_rows）、行→记录映射（_preview_row_to_record）各成方法。
    # lines 587→615 是三个 helper 的签名与「透传纪律」docstring（venue/净额/配对组的踩坑史），
    # max_func 107→70、max_cc 27→16 均为实测收紧（导入落库 43 passed）。
    # 2026-12-11 615→619（#3565 净值溯源）：_preview_row_to_record 增 nav_basis /
    # nav_source 透传（预览行是唯一信号源，commit 侧必须带回）；max_func / max_cc 未动。
    # 2026-12-14 #3647：623→628 / max_func 70→71。balance-only 品类（投顾组合 /
    # 银行理财）豁免常规数量/价格校验（份额恒 0、市值靠金额），判据取
    # position_buy_command._BALANCE_ONLY_ASSET_TYPES，真正把关在写入侧。
    # 2026-12-16 红利税重复导入修复（PR #3697）：628→630，TAX 落库补传 symbol，
    # 让近似判重能按代码找到旧税行；max_func / max_cc 未动。
    "backend/app/services/importer/orchestrator_commit.py": {'lines': 627, 'max_func': 71, 'max_cc': 16},
    # 2026-12-10 架构审计批次 5：E 账户对账族（reconcile_holdings / _execute_cover /
    # attribute_holdings / get_reconciliation / _find_channel_position_id /
    # _build_conflict_item）整体搬到 orchestrator_reconcile.HoldingsReconcileMixin，
    # HoldingsMixin 改为继承它；按 --report 实测 1202→734 / 120→116 / 27→24。
    "backend/app/services/importer/orchestrator_holdings.py": {'lines': 736, 'max_func': 116, 'max_cc': 24},
    # 2026-12-04 收紧（非放宽）：精确指纹去重段整体下沉 near_duplicate.mark_duplicates，
    # 原地只留一行调用 ⇒ 561→549 / 101→89 / 34→27。
    # 2026-12-06 549→547：净值补齐改走 importer/nav_fill.navs_on_or_before（成交净值落在
    # 确认日或之前），原按 confirm_date 精确查净值的分支删除，行数净减。
    # 同日 547→557 / 89→98：接上三值自洽校验（见 import_records 上方注释）。增量是
    # 「一行调用 + 两行字段下发」与解释顺序不可调的注释，max_cc 未动。
    # 2026-12-08 560→542（收紧，非放宽）：净值三件套补齐整段下沉 importer/nav_fill
    # （`fill_missing_nav_and_shares`），本文件只留一行委托。起因是 AI 截图导入补不上
    # 净值：`daily_worth.fund_code` 存裸码，而候选行 symbol 可能是场内形态（SZ161725），
    # 净值/基金表查询双双零命中且不抛异常——口径与剥前缀一并收到 nav_fill。
    # 2026-12-11 544→564 / 103→106 / 27→28（#3565 净值溯源落库）：_rows_from_records
    # 增 nav_source 下发（与 nav_basis/nav_warning 同位）；_build_import_data 增 extra
    # 构造（nav_basis 非空的基金类行写 {'nav_basis', 'nav_source'} JSON，经写入层既有
    # extra 透传落库）。新增是一条 if 分支 + 一个 json.dumps，max_cc +1 与之对应。
    # 2026-12-14 564→509（#3611 按名称反查代码 N+1 治理）：逐条版 _match_fund_by_name
    # （持仓/自选/全库各查一次 + 逐条 @show_time）整体迁出至 importer/fund_name_match
    # 的批量版 match_funds_by_names，本文件只留一行委托；_fill_account_and_match_codes
    # 的 match_cache 逐条循环也换成一次批量调用。max_func/max_cc 未变（最大函数仍在
    # _rows_from_records / _build_import_data）。按 --report 收紧，只减不增。
    # 2026-12-14 缺码判据统一（导入重复匹配根因修复）：515→517（+2）——is_missing_symbol
    # 判据下沉到新文件 importer/missing_symbols.py（20/3/2，走 NEW_FILE_LIMITS 登记），
    # 本文件只留 1 行 import 与 1 行注释；base.py 原型实现整体撤回（215 不变），不重取基线。
    "backend/app/services/importer/orchestrator_parse.py": {'lines': 514, 'max_func': 106, 'max_cc': 28},
    "backend/app/services/importer/parsers/__init__.py": {'lines': 4, 'max_func': 0, 'max_cc': 0},
    # 2026-12-06 224→234（真实语义修复，非放宽阈值）：支付宝钱包账单只给「交易创建时间」，
    # 原实现把它塞进 confirm_date（把 T 日当确认日用）。改为 trade_date=创建时间、
    # confirm_date 按 T+1 推算（日历缺口退回交易日），并补两处注释与 import。
    "backend/app/services/importer/parsers/alipay_fund.py": {'lines': 234, 'max_func': 85, 'max_cc': 28},
    # 2026-12-06 238→239：确认日「不能晚于今天」改用 today_shanghai，增量仅一行 import。
    "backend/app/services/importer/parsers/alipay_pdf.py": {'lines': 239, 'max_func': 70, 'max_cc': 28},
    "backend/app/services/importer/parsers/e_account_holding.py": {'lines': 213, 'max_func': 50, 'max_cc': 18},
    "backend/app/services/importer/parsers/standard.py": {'lines': 320, 'max_func': 66, 'max_cc': 20},
    "backend/app/services/importer/parsers/ths_stock.py": {'lines': 511, 'max_func': 108, 'max_cc': 19},
    "backend/app/services/importer/parsers/tiantian_fund.py": {'lines': 131, 'max_func': 67, 'max_cc': 21},
    "backend/app/services/importer/registry.py": {'lines': 67, 'max_func': 6, 'max_cc': 3},
    "backend/app/services/importer/template_config.py": {'lines': 46, 'max_func': 6, 'max_cc': 2},
    "backend/app/services/importer/utils.py": {'lines': 195, 'max_func': 35, 'max_cc': 8},
    # 2026-12-19 #1767 详情页首屏锚点：compute_period_returns 补 close / day_change_pct，
    # 按 --report 实测回写 411→426 / max_func 69→82 / max_cc 14→15。新增的是首屏「最新点位 +
    # 当日涨跌」这两个字段的计算与 docstring，纯增量、非职责膨胀（同一函数内计算）。
    # 2026-12-20 万得系详情页收益填充：三段抓取下沉到 index_local_daily，
    # 本文件只留一次委托调用 + 测试 monkeypatch 锚点 import，426→421（净减）。
    "backend/app/services/index/index_metrics.py": {'lines': 421, 'max_func': 82, 'max_cc': 15},
    "backend/app/services/index/index_percentile.py": {'lines': 78, 'max_func': 36, 'max_cc': 12},
    # 2026-12-20：官方估值「最近一条非空行」回落逻辑下沉到
    # services/index/index_valuation_lookup.py（原内联使 lines 191 / max_func 84 /
    # max_cc 21 三值齐涨），主函数净减为 176 / 69 / 13，按只减不增收紧。
    # 2026-12-20 #3804 再把「官方缺失 → 本地 Wind 兜底」与乐咕分位现算一并下沉
    # 同一模块（主函数只留一次调用 + `**valuation`）⇒ 按 --report 实测回写
    # 176→146 / 69→43 / 13→9（三值齐降，继续收紧）。
    "backend/app/services/index/index_profile.py": {'lines': 146, 'max_func': 43, 'max_cc': 9},
    "backend/app/services/industry/industry_emotion_service.py": {'lines': 103, 'max_func': 57, 'max_cc': 4},
    "backend/app/services/industry/industry_pbroe_service.py": {'lines': 41, 'max_func': 19, 'max_cc': 3},
    "backend/app/services/insight/__init__.py": {'lines': 12, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/insight/engine.py": {'lines': 156, 'max_func': 27, 'max_cc': 6},
    "backend/app/services/insight/rules.py": {'lines': 255, 'max_func': 40, 'max_cc': 10},
    # 2026-11-12 两次修复均按 --report 实测回写，真实代码增长、非放宽阈值：
    # ① #3075 显示与可操作一致性：ledger_migration_service.py 794→798、
    #   ledger_service.py 697→699（随行下发 ledger_id）；
    # ② 孤儿数据根因修复：ledger_migration_service.py 798→806（孤儿交易判据
    #   抽成 _orphan_transaction_condition，明细 / 归入 / 清理三处共用）、
    #   trading.py 137→140 与 orchestrator_commit.py 557→559（写入汇点校验
    #   账本引用、现金分支不写悬空 id）。
    # 逐项相等仍由 test_baseline_matches_current_metrics 守住。
    "backend/app/services/ledger/__init__.py": {'lines': 2, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/ledger/ledger_category_guard.py": {'lines': 39, 'max_func': 14, 'max_cc': 5},
    "backend/app/services/ledger/ledger_cumulative_pnl.py": {'lines': 100, 'max_func': 25, 'max_cc': 6},
    "backend/app/services/ledger/ledger_fund_swap.py": {'lines': 116, 'max_func': 92, 'max_cc': 4},
    # 2026-12-10 services 按域目录化第二批：ledger_* 八文件纯搬入 services/ledger/，
    # 按 --report 实测回写，legacy 四项三项指标原样保留，未放宽阈值。
    # 2026-12-20 同一标的多写法收敛（txn_symbol_names.apply_unified_names）接入三处流水
    # 装配点，按 --report 实测回写，真实代码增长、非放宽阈值：
    # ledger_migration_service.py 806→809 / max_func 97→99（孤儿明细装配收尾多一行调用与注释）、
    # ledger_service.py 665→668、transaction_service.py 464→469（列表与详情各一行调用）。
    # 收敛判据与查询全部落在新文件 services/txn/txn_symbol_names.py（244/39/15，走 NEW_FILE_LIMITS）。
    "backend/app/services/ledger/ledger_migration_service.py": {'lines': 809, 'max_func': 99, 'max_cc': 18},
    "backend/app/services/ledger/ledger_presenter.py": {'lines': 82, 'max_func': 57, 'max_cc': 10},
    # 2026-12-02 D147 按 --report 实测收紧一项：接入摊薄成本时把总市值聚合的注释
    # 压回一行，max_func 120→119（只减不增，非放宽）。
    # 2026-12-06 #3455：货基「确认中」预估迁出至 money_fund_pending.py，697→665 收紧。
    # 2026-12-24 编辑交易分红方式：列表行新增 dividend_mode / reinvest_nav /
    # reinvest_shares 三个派生键 + position_id（判断能否再投）；批量回填一次查询
    # （+4 行，无新函数/分支）。
    "backend/app/services/ledger/ledger_service.py": {'lines': 666, 'max_func': 112, 'max_cc': 22},
    # 2026-12-14 账户页净值 N+1 修复按 --report 收紧一项：逐账户净值预热抽到
    # nav_prewarm.py（新文件走 NEW_FILE_LIMITS），本文件 81→65 / max_func 28→27，
    # 只减不增、非放宽阈值。
    # 2026-12-21 账户卡片「上游同步」角标（账户列表页删除「外部连接器目录」卡）按
    # `--report` 回写：65→72 / max_func 27→33 / max_cc 3→4。增量是「每请求一次」的
    # 批量取绑定（`bindings_by_ledger`，两条 `in_`/`group by` 查询，非 N+1）与
    # 逐项贴 `sync_link` 一行；查询本体落在新文件 `services/mcp/ledger_bindings.py`
    # （90 行，走 NEW_FILE_LIMITS），本文件的编排职责没有扩大——`sync_link` 是账户级
    # 事实（绑了哪个上游账户），与「摘要统计」同属列表装配的必要下发字段。
    "backend/app/services/ledger/ledger_summary_payload.py": {'lines': 72, 'max_func': 33, 'max_cc': 4},
    # 2026-11-07 收紧（非放宽）：P0 派生上移 + 压注释 665→664；随后把「分组↔口径
    # 一致性守卫」抽到 services/ledger_category_guard.py（新文件走 NEW_FILE_LIMITS），
    # update_ledger 由 4 行分支收成 1 行调用 ⇒ 664→663 / 154→152 / 49→48。
    # 按 `--report` 实测回写，三个维度都只减不增。
    # 2026-12-23 转托管生命周期修订：转托管腿编辑入口拦截（一行调用，文案在
    # services/transaction/transfer_group_service.py），591→595；max_func / max_cc 未变。
    # 2026-12-24 编辑交易分红方式：日期补丁的 try 内多一行 apply_edit 接线（+1 行，
    # 错误仍复用 ValueError → 400 转换；max_func / max_cc 未变）。
    # 2026-12-30 services 模块层收束：import 拆行后净减函数内空行，max_func 152→151 收紧。
    "backend/app/services/ledger/ledger_write_service.py": {'lines': 596, 'max_func': 151, 'max_cc': 48},
    # 2026-12-10 services 按域目录化试点（批次 6 第一步）：market_* / manager_* 八文件纯搬移，
    # 路径改为 services/market/ 与 services/manager/，按 --report 实测回写，三项指标均未变。
    "backend/app/services/manager/__init__.py": {'lines': 2, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/manager/manager_code.py": {'lines': 68, 'max_func': 15, 'max_cc': 3},
    # 2026-12-22 代表作口径统一（#1864）：代表作的「挑哪只」整体搬进
    # services/manager/representative_fund.py 一份（`_pick_representative_fund`
    # 68 行整段删除、manager_holdings 只留一次调用），357→306；
    # max_func（_build_style_labels 98）/ max_cc（30）未变。收紧非放宽。
    # 2026-12-23 重仓环比（feat/manager-holdings-delta）：增持/减持/新进的计算下沉到
    # services/manager/manager_holdings_delta.py（153 行，远低于新增上限 800），
    # manager_holdings 只留取数与拼装。按 `--report` 实测 lines 306→298，
    # max_func（98）/ max_cc（30）未变。只是收紧，没有任何放宽。
    "backend/app/services/manager/manager_holdings.py": {'lines': 298, 'max_func': 98, 'max_cc': 30},
    # 2026-12-23 任职基金区间收益（feat/manager-funds-table）：查询下沉到
    # services/manager/manager_fund_returns.py，build_manager_profile 只留取数与拼装，
    # 按 `--report` 实测 375→373、max_func 104→101、max_cc 16→14（三项同时收紧）。
    "backend/app/services/manager/manager_profile.py": {'lines': 373, 'max_func': 100, 'max_cc': 14},
    "backend/app/services/manager/manager_style.py": {'lines': 225, 'max_func': 40, 'max_cc': 8},
    "backend/app/services/market/__init__.py": {'lines': 2, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/market/market_history_service.py": {'lines': 181, 'max_func': 83, 'max_cc': 18},
    "backend/app/services/market/market_history_store.py": {'lines': 116, 'max_func': 43, 'max_cc': 10},
    # 2026-12-21 探市缺源补齐（#3817）：20 品种配置表（纯配置，~200 行）下沉到
    # services/market/market_asset_config.py，本文件只留取数/计算逻辑，736→524；
    # 新增 `eastmoney_direct` / `csindex_direct` 两条直连分支（境外指数 / 中证2000）。
    # max_func / max_cc 未变。
    "backend/app/services/market/market_service.py": {'lines': 524, 'max_func': 70, 'max_cc': 19},
    # 2026-12-21 探市快照命中修复（#3817 性能）：读组装（按资产取最新 + 只按可取资产判完整）
    # 拆到 services/market/market_overview_read.py，本文件只留写层与编排；随后又加了
    # 「降级结果不回写」判据（`is_degraded`），净额 246→161（max_func 54→31 / max_cc 12→9 收紧）。
    "backend/app/services/market/market_snapshot_store.py": {'lines': 161, 'max_func': 31, 'max_cc': 9},
    "backend/app/services/mcp/__init__.py": {'lines': 27, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/mcp/base.py": {'lines': 89, 'max_func': 12, 'max_cc': 1},
    "backend/app/services/mcp/call_log.py": {'lines': 202, 'max_func': 57, 'max_cc': 10},
    # 2026-12-18 #1679：resolve_token 的 note 压缩（逻辑改为经 token_policy 判归属），
    # lines 109 不变、max_func 23→20。按 --report 收紧基线（只减不增）。
    # 2026-12-18 ETF 数据连接器接入：_TOKEN_ENV 新增四家 provider 映射（htbr/efund/
    # etfirst/fsfund，各 1 行）+ 2 行注释，109→115。max_func/max_cc 未变。合法注册非放宽。
    "backend/app/services/mcp/credentials.py": {'lines': 115, 'max_func': 20, 'max_cc': 3},
    "backend/app/services/mcp/errors.py": {'lines': 274, 'max_func': 34, 'max_cc': 6},
    "backend/app/services/mcp/providers/__init__.py": {'lines': 2, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/mcp/providers/qieman.py": {'lines': 80, 'max_func': 10, 'max_cc': 2},
    "backend/app/services/mcp/providers/wind.py": {'lines': 328, 'max_func': 41, 'max_cc': 9},
    "backend/app/services/mcp/providers/wind_direct.py": {'lines': 129, 'max_func': 7, 'max_cc': 5},
    "backend/app/services/mcp/providers/wind_fund_data.py": {'lines': 56, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/mcp/providers/wind_index_data.py": {'lines': 65, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/mcp/providers/wind_stock_data.py": {'lines': 61, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/mcp/registry.py": {'lines': 77, 'max_func': 12, 'max_cc': 3},
    "backend/app/services/mcp/transport.py": {'lines': 369, 'max_func': 35, 'max_cc': 10},
    "backend/app/services/money_fund/money_fund_income.py": {'lines': 303, 'max_func': 63, 'max_cc': 13},
    "backend/app/services/money_fund/money_fund_yield.py": {'lines': 195, 'max_func': 84, 'max_cc': 19},
    "backend/app/services/notification/notification_presenter.py": {'lines': 192, 'max_func': 30, 'max_cc': 8},
    # 2027-01-02 批内去重抽到 notification_batch.dedupe_fresh，max_cc 8→6（收紧）。
    "backend/app/services/notification/notification_service.py": {'lines': 120, 'max_func': 22, 'max_cc': 6},
    "backend/app/services/notification/notification_batch.py": {'lines': 24, 'max_func': 11, 'max_cc': 3},
    # #2875 缺账本孤儿流水服务（只读暴露 / 显式回填 / 可撤销）。新增文件实测
    # {465, 48, 9}，远低于新增上限 {800, 120, 20}；登记是为了让「只减不增」立刻生效，
    # 而不是靠上限留 800 行的余量给未来堆职责。
    "backend/app/services/orphan/orphan_ledger_service.py": {'lines': 465, 'max_func': 48, 'max_cc': 9},
    # 2026-12-10 架构审计批次 4（P1）：build_penetration 拆为 8 个同模块辅助函数，
    # 按 --report 实测：max_func 404→180、max_cc 96→21 大幅收紧；lines 729→844
    # 来自 8 个函数签名、返回解包与分隔空行的结构成本（84 项穿透测试全绿）。
    # `#3287 B0`：门面两支共用的作用域参数收成 `**common` 字典（原先逐个写两遍，
    # 于是「新增 scope 维度」= 两处改动，漏一处就是静默错口径——`scope=ledger` 正是
    # 这样永远回家庭级的）。行数与最长函数都随之回落，按 --report 收紧。
    "backend/app/services/performance/__init__.py": {'lines': 80, 'max_func': 47, 'max_cc': 3},
    "backend/app/services/performance/calculators.py": {'lines': 598, 'max_func': 70, 'max_cc': 23},
    # 2026-12-06 #3454：日期窗口改 filter_by_confirm_range 后 max_func 105→104、max_cc 20→17 收紧。
    "backend/app/services/performance/cashflow_layers.py": {'lines': 381, 'max_func': 104, 'max_cc': 17},
    "backend/app/services/performance/fee_cash.py": {'lines': 100, 'max_func': 22, 'max_cc': 3},
    "backend/app/services/performance/twr.py": {'lines': 336, 'max_func': 76, 'max_cc': 15},
    # 2026-12-17 #013883 产品级 XIRR 认回 dividend 旧码：inflow_types 增 1 行，
    # lines 407→408 / max_func、max_cc 未变。红利再投分红入账此前被整笔丢弃
    # （只出不进），补回后累计收益与支付宝对齐（新单测 + 全量 xirr 测试绿）。
    "backend/app/services/performance/xirr_engine.py": {'lines': 408, 'max_func': 109, 'max_cc': 13},
    # 2026-11-09 收益日历历史复盘（已清仓账户）按 --report 实测回写两项，理由留痕：
    # pnl_calendar.py 2166→2274（新增按区间纳入 cleared 持仓的 _positions 分支、
    # _first_txn_date 起点归集、_has_computable_days 判据、空载荷携带起点及
    # 口径 docstring；max_func 681 / max_cc 106 均未变，没有放大任何既有函数
    # 职责），pnl_snapshot_store.py 447→450（CALIBER_VERSION 7→8 换版理由注释）。
    # 都是真实代码增长，非放宽阈值；test_baseline_matches_current_metrics
    # 要求逐项相等，留余量同样判红。pnl_calendar.py 继续变厚属 #2873 存量
    # 上帝模块拆分债务，不在本卡拆。
    # 2026-11-09 全周期复盘再 +12 行（inception / first_txn_date / start 透传），
    # 增长理由见 cash_flow_service.py 上方的本轮回写说明。
    # 2026-11-10 清仓残值口径修复按 --report 实测回写三项，理由留痕：
    # pnl_calendar.py 2286→2294（+8 行；max_func 681→688，max_cc 106 未变）。
    # 口径本体（残值记账 + 归因 / 分桶 + 「无份额但残值在动」判据）已下沉到新增叶子
    # `pnl_cleared_residual.py`（113 行，远低于新增上限），本文件只多一个值循环分支、
    # 一处状态分支与两行 import / 构造——残值必须与「市值 − 成本」同日同基准进水平值，
    # 挪出 `_compute_days` 会再造一条并行水平值链。pnl_snapshot_store.py 450→455
    # （CALIBER_VERSION 8→9 的换版理由注释）。均为真实代码增长，非放宽阈值
    # （test_baseline_matches_current_metrics 要求逐项相等，留余量同样判红）。
    # pnl_calendar.py 继续变厚仍属 #2873 存量上帝模块拆分债务，不在本卡拆。
    #
    # 2026-11-27 #875 周期报告（周/月/季/年报）第一步「粒度扩展 + category 枚举收敛」按
    # --report 实测回写 6 个存量文件，理由留痕（全部真实功能增长，非放宽阈值）：
    # - pnl_calendar.py 2294→2315（+21：_period_key 加 week/quarter 分支 + 5 个正向测试
    #   配套的 docstring 口径说明；max_func 688 / max_cc 106 未变）；
    # - daily_scheduler.py 1136→1160（+24：挂 periodic_review job 的 cron + REST_DAY_JOB_NAMES
    #   条目及注释；max_func 39 / max_cc 10 未变）；
    # - db_factory.py 1076→1077（+1：periodic_review_reports 登记到 user 域）；
    # - db_factory.py 1077→1078（+1：mcp_provider_tools 登记到 user 域，S5g）；
    # - db_factory.py 1078→1079（+1：mcp_sync_audits 登记到 user 域，#3304 同步审计）；
    # - dividend_tax_service.py 525→527（+2：category/source_type 枚举收敛）；
    # - strategy_engine/allocation.py 237→241（+4：同上枚举收敛）；
    # - sync/orchestrator.py 821→827 / max_func 115→120（+6：注册 periodic_review job）。
    # 新增文件 periodic_review_service.py（179）、periodic_review_notify.py（142）、
    # analytics/period_key.py 与 sync/jobs/periodic_review_job.py（148）均走 NEW_FILE_LIMITS，
    # 未放大任何存量函数职责。
    # 三期 D（组合档）：2315→2325（+10）。`portfolio_id` 贯穿 build_pnl_series /
    # build_daily_pnl_series / _positions / _first_txn_date / _empty_payload，物化旁路 1 行；
    # max_func 688→687 是真收敛（顶部算出的 inception 复用，少一次重复取数）。
    # 2026-11-28 S5g 工具目录：db_factory.py 1077→1078（+1：mcp_provider_tools
    # 登记到 user 域 —— 新表的必要接线，与 #875 periodic_review_reports 同款理由）。
    # 2026-11-29 异步同步：db_factory.py 1080→1081（+1：mcp_sync_tasks 登记到 user 域，
    # 同样是「新表登记」这一种必要接线，无业务逻辑；服务本体在 services/mcp/sync_task.py
    # 新文件，走 NEW_FILE_LIMITS）。
    # 2026-11-30 D140 返工：账户声明改为「审计行 + 摘要列」，**没有新增表**，
    # 故 db_factory.py 回到 1083（曾因 mcp_account_snapshots 短暂 +1，已撤回）。
    # 2026-12-10 架构审计批次 2（P1）：_compute_days 拆为同模块 6 个辅助函数 +
    # _PriceBook 状态对象；按 --report 实测收紧 2329→2293 / 687→247 / 106→28，
    # 三个维度全部下降，口径与对外契约不变（121 项盈亏测试全绿）。
    # 2026-12-11 批次 5：逐日循环再拆出 `_DayLoopState`（跨日基准 + 当日容器）与
    # `_compute_one_day`（估值→判定→出行→冻结），`build_daily_pnl_series` 的物化取行
    # 与 payload 拼装拆成 `_materialized_metas` / `_daily_payload`；按 --report 实测
    # max_func 247→165、max_cc 28→22，lines 2293→2373 为 5 个新函数签名 + 状态类的
    # 结构成本，非逻辑膨胀（124 项盈亏测试全绿）。
    # 2026-12-20 D98 现金腿（源 #3039）：新增叶子 `pnl_cash_leg` / `pnl_price_presence` /
    # `pnl_cash_invalidation` / `pnl_snapshot_invalidation`（均走 NEW_FILE_LIMITS），
    # 本文件只留接线 ⇒ 净减（2373→2323 / 491→393）。按 --report 收紧。
    "backend/app/services/pnl/pnl_calendar.py": {'lines': 2317, 'max_func': 165, 'max_cc': 22},
    "backend/app/services/pnl/pnl_cleared_residual.py": {'lines': 113, 'max_func': 18, 'max_cc': 5},
    "backend/app/services/pnl/pnl_fees.py": {'lines': 97, 'max_func': 17, 'max_cc': 6},
    "backend/app/services/pnl/pnl_service.py": {'lines': 211, 'max_func': 36, 'max_cc': 7},
    "backend/app/services/pnl/pnl_settle.py": {'lines': 34, 'max_func': 11, 'max_cc': 3},
    "backend/app/services/pnl/pnl_snapshot_store.py": {'lines': 392, 'max_func': 61, 'max_cc': 14},
    # 2026-12-23 #1943 portfolios.risk_profile：create/update 写路径各带一个字段，另加
    # 「显式传 null = 清空」的 model_fields_set 判据（D202）。真实字段增长，不是放宽阈值。
    "backend/app/services/portfolio/portfolio_service.py": {'lines': 524, 'max_func': 118, 'max_cc': 19},
    # 2026-12-16 #IA 三档作用域：_collect_rows 接 scope 唯一出口，docstring 收紧，
    # 624→610（max_func 163 未变 / max_cc 未变）。按 --report 收紧，只减不增。
    # 同日 Ruff 格式化后按 --report 再收紧：610→607 / 163→160（签名保持 Ruff 单行
    # 展开、压缩 NavService 注释块），max_cc 未变。只减不增。
    "backend/app/services/position/position_aggregation.py": {'lines': 607, 'max_func': 160, 'max_cc': 47},
    "backend/app/core/price_basis.py": {'lines': 84, 'max_func': 10, 'max_cc': 4},
    # 2026-12-23 转托管生命周期修订：历史回填已清仓目标时锚点前移（分支与日志），
    # 665→678；max_func 79 / max_cc 11 未变。
    "backend/app/services/position/position_buy_command.py": {'lines': 678, 'max_func': 79, 'max_cc': 11},
    # 三期 D：/positions/ 接 `portfolio_id`（显式覆盖继承），247→257、max_func 127→135、
    # max_cc 18→19（+1 个 if）。归属条件仍只来自 portfolio_service.portfolio_position_conditions，
    # 没有新写第二条归属规则。
    # 2026-12-24 编辑交易分红方式：持仓抽屉行补 position_id（判断能否再投），
    # 分红方式本身由 position_txn_read 批量回填，本文件只 +2 行。
    "backend/app/services/position/position_display.py": {'lines': 259, 'max_func': 135, 'max_cc': 19},
    "backend/app/services/common/position_presenter.py": {'lines': 84, 'max_func': 59, 'max_cc': 9},
    "backend/app/services/common/position_scope.py": {'lines': 103, 'max_func': 22, 'max_cc': 1},
    # 2026-12-02：类现金「本金」口径修正（发生金额含手续费）在
    # `_create_cash_transfer_transaction` 内加了 11 行判据/注释，425→436；
    # 职责未增，仍只是「一笔现金转移流水怎么落库」。
    # 同日晚 #3384：`_reattach_orphan_flows` 的手写循环换成 log_auto_reattach 一行调用
    # （清 entry_status + 写自动挂回审计），436→435。
    "backend/app/services/position/position_orphan_flows.py": {'lines': 435, 'max_func': 81, 'max_cc': 14},
    # 2026-12-02 #3384 新增：挂回后的份额对齐与自动挂回留痕（两条挂回路径复用）。
    # 登记即生效「只减不增」，不靠默认 800 行余量给未来堆职责。
    "backend/app/services/position/position_sell_command.py": {'lines': 362, 'max_func': 96, 'max_cc': 17},
    "backend/app/services/position/position_bond_command.py": {'lines': 269, 'max_func': 69, 'max_cc': 16},
    # 2026-12-04 按 --report 实测回写（200→204 / 44→46，真实代码增长、非放宽阈值）：
    # `_settle_non_positive` 补清仓日参数——份额归零时取「最后一笔流水确认日」，
    # 不再退墙钟。否则补录历史后重算会把已清仓的标的改成「今天清仓」（007450 实测：
    # 原 2025-07-23 被覆盖成 2026-12-04），持有天数与清仓日全错。max_cc 仍为 9。
    # 2026-12-19 按 --report 实测回写（207→212，真实代码增长、非放宽阈值）：
    # 重建持仓时 symbol 改取身份键规范写法（`canonical_symbol`），组内混写
    # `011341` / `SZ011341` 不再把最前一条的脏写法复制进新持仓。max_func/max_cc 未变。
    # 2026-12-20 #3813 修 ruff I001：两个函数内导入按字母序排、去掉中间空行，
    # 212→211（只减不增）；max_func/max_cc 未变。
    "backend/app/services/position/position_recompute.py": {'lines': 211, 'max_func': 46, 'max_cc': 9},
    # 三期 D：build_position_list 透传 portfolio_id，639→650（+11：11 个入参只能一参一行）
    # 2026-12-21 #3855 停用「持仓即自选」：两个静默副作用 helper 各加一行特征开关守卫、
    # 各自压掉两行旧 docstring，并把开关实现放到新文件 `services/watchlist/watchlist_auto_join.py`
    # （走 NEW_FILE_LIMITS），本文件净减 2 行 → 652→650。基线下调是收紧，不是放宽。
    # 2026-12-30 services 模块层收束：import 拆行后净减函数内空行，max_func 61→60 收紧。
    "backend/app/services/position/position_service.py": {'lines': 647, 'max_func': 60, 'max_cc': 13},
    "backend/app/services/position/position_snapshot_command.py": {'lines': 322, 'max_func': 63, 'max_cc': 14},
    # 2026-12-08 365→368：`_txn_effective_date` 改为委托 core 的 `txn_day`（实现只剩
    # 一处），docstring 记下「名字保留的原因」。max_func / max_cc 未动。
    "backend/app/services/position/position_write_support.py": {'lines': 368, 'max_func': 67, 'max_cc': 13},
    "backend/app/services/position/position_structure.py": {'lines': 259, 'max_func': 152, 'max_cc': 23},
    "backend/app/services/position/position_valuation.py": {'lines': 235, 'max_func': 95, 'max_cc': 16},
    # 2026-12-27 按 --report 收紧：217→214 / max_func 72→69（三 venue 手写循环改调
    # `symbol_identity_candidates`），max_cc 未变。
    "backend/app/services/price/price_depth.py": {'lines': 214, 'max_func': 69, 'max_cc': 18},
    "backend/app/services/price/price_range_service.py": {'lines': 209, 'max_func': 42, 'max_cc': 11},
    # 2026-12-19 按 --report 回写：持仓 ∪ 自选候选集 + 来源标记（真实代码增长、非放宽阈值）。
    "backend/app/services/pro/pro_allocation.py": {'lines': 183, 'max_func': 94, 'max_cc': 11},
    "backend/app/services/pro/pro_insight.py": {'lines': 68, 'max_func': 36, 'max_cc': 3},
    "backend/app/services/pro/pro_risk.py": {'lines': 187, 'max_func': 43, 'max_cc': 7},
    # 2026-12-07 重取（清仓后产品页断供修复）：267 → 286，max_func 116 → 134，max_cc 仍 29。
    # 增量只有一件事：`has_history`（家庭有没有这笔标的的流水），用来把「从没买过」
    # 与「买过但已清仓」分开——清仓后持仓行被删，只看 `has_position` 会让产品页
    # 「我的交易记录」整块消失。查询复用 `symbol_scope.build_transaction_symbol_conditions`
    # （与持仓侧同一套归一判据），没有新增分支，故 max_cc 不变；行数增量是
    # 一个 9 行查询 + 口径注释 + docstring 的入参说明，不拆函数。
    # 2026-12-25 #4060 经理码小写归一：职责下沉到 services/common/manager_symbol.py，
    # 本文件反而收紧 289→288 / 134→132 / 29→27。
    "backend/app/services/product/product_identity.py": {'lines': 288, 'max_func': 132, 'max_cc': 27},
    # 2026-12-23 84→88：MODULE_PHASES 增 `diagnosis`（phase 3）、AVAILABLE_MODULES 增
    # `diagnosis`（基金体检迁入付费框），module 注释两行。max_func / max_cc 未变。
    "backend/app/services/product/product_pro_status.py": {'lines': 88, 'max_func': 35, 'max_cc': 5},
    # 2026-12-21 386→388（#1864）：场外前缀剥离改走唯一入口 strip_exchange_prefix
    # （import + 一处调用）；max_func / max_cc 未动。
    "backend/app/services/product/product_trend.py": {'lines': 388, 'max_func': 116, 'max_cc': 15},
    "backend/app/services/reconciliation/reconciliation_service.py": {'lines': 270, 'max_func': 87, 'max_cc': 11},
    # 2026-12-26 #2504：关系类型元数据 / 品类侧别 / 标签与组装下沉到新模块
    # `services/relations/channel_link_types.py`（走 NEW_FILE_LIMITS），本文件只做编排；
    # 按 --report 实测收紧 132/57/7 → 76/22/6（基线向下收紧，非放宽）。
    # 2026-11-09 全周期复盘 +44 行（INCEPTION 哨兵 + first_investment_date 及口径注释），
    # 增长理由见 cash_flow_service.py 上方的本轮回写说明。
    # 2026-11-27 再 +11 行：`family_ledger_ids`（家庭级作用域的成员集合出口），
    # 理由同上；max_func / max_cc 未变。
    "backend/app/services/securities/securities_type_backfill.py": {'lines': 121, 'max_func': 59, 'max_cc': 12},
    "backend/app/services/stock/stock_profile.py": {'lines': 206, 'max_func': 106, 'max_cc': 28},
    "backend/app/services/strategy_engine/__init__.py": {'lines': 15, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/strategy_engine/allocation.py": {'lines': 166, 'max_func': 49, 'max_cc': 10},
    # 2026-11-30 目标配比组合作用域把 allocation.py 拆成三块，两块新登记（走 NEW_FILE_LIMITS，
    # 实测均远低于 {800, 120, 20}）：weights 只做「持仓 → 市值 → 占比」的纯计算，reminders
    # 只做「措辞 / 去重 key / 落库」。拆分理由见文件头 2026-11-30 那段。
    # 2026-12-21 配比条目补 asset_type（标的详情内链）：position_weights / build_items
    # 各增一个字段，实测 lines 105→113、max_func 37→44、max_cc 14→17，按 --report 回写。
    # 职责未变，仍只做「持仓 → 市值 → 占比」的纯计算。
    "backend/app/services/strategy_engine/allocation_weights.py": {'lines': 113, 'max_func': 44, 'max_cc': 17},
    "backend/app/services/strategy_engine/allocation_reminders.py": {'lines': 151, 'max_func': 46, 'max_cc': 7},
    # 2026-12-10 卖出时机拆分（docs/design/strategy-behavior-metrics-redesign.md §2.1/§4）
    # 按 --report 实测回写，理由留痕：behavior_profile 新增躲过/少赚 4 字段（第 4 项
    # 计算原地分桶，不新增循环）+ 总览聚合纯函数 early_exit_split_summary（diagnosis.py
    # 零余量冻结，拆分计算必须外置到这里）；diagnosis.py 仅 +2 行（update 一行 + 空表键）。
    "backend/app/services/strategy_engine/behavior_profile.py": {'lines': 512, 'max_func': 116, 'max_cc': 46},
    "backend/app/services/strategy_engine/contracts.py": {'lines': 175, 'max_func': 12, 'max_cc': 5},
    # 2026-12-19 多策略批次（长期持有/波段/价值投资）按 --report 实测回写：
    # data_provider +115 行是本地估值供给（`valuation_snapshot`：channel_links 映射 +
    # 乐咕月频基线现算分位/华泰分位列回退 + 请求内缓存），max_cc 16→18 来自估值加载
    # 分支、max_func 75 未变；diagnosis +15 行是 `_load_extras` 按策略声明供给估值并
    # 失败降级、默认供给增多 valuation（max_func/max_cc 未变）；strategies/__init__.py
    # +12 行是注册并导出 3 个新策略（新文件均走 NEW_FILE_LIMITS，远低于上限）。
    "backend/app/services/strategy_engine/data_provider.py": {'lines': 474, 'max_func': 75, 'max_cc': 18},
    "backend/app/services/strategy_engine/diagnosis.py": {'lines': 317, 'max_func': 59, 'max_cc': 20},
    "backend/app/services/strategy_engine/indicators.py": {'lines': 75, 'max_func': 17, 'max_cc': 8},
    "backend/app/services/strategy_engine/registry.py": {'lines': 56, 'max_func': 6, 'max_cc': 3},
    "backend/app/services/strategy_engine/strategies/__init__.py": {'lines': 25, 'max_func': 0, 'max_cc': 0},
    # 2026-12-19 趋势策略回测后增加卖出确认：默认连续 5 日跌破慢线才转 sell，
    # 新增 below_streak 扫描、确认阈值校验与回测口径注释；复杂度增长集中在 evaluate
    # 的确认分支（仍只做 buy/hold/reduce/sell 判定），未下沉。
    "backend/app/services/strategy_engine/strategies/trend.py": {'lines': 131, 'max_func': 78, 'max_cc': 14},
    # 2026-12-01：原 strategy_service.py（build_strategy_overview，123 行）随
    # /asset/tags 下线删除——唯一消费方只有那一页，条目一并从基线移除。
    # 2026-11-10 D94 桑基图收敛：get_sankey_data 及其 helper 下沉到 services/sankey_service.py
    # （新文件走 NEW_FILE_LIMITS，实测 {286, 56, 13}）；本文件顺带删除随函数一并消失的
    # 桑基节点常量（K_TOTAL/K_NET/K_LIABILITY 等），并加体量闸门约束注释，只减不增回写：1628→1417 / 221→107 / 53→17。
    # 2026-11-12 #3031 G4：五笔钱成员边界与分桶下沉到 allocation_breakdown.py
    # （资产行纳入 + 「未纳入」出口），并删除随实现消失的死常量 _DEFAULT_ALLOC；
    # 1417 → 1415 为真实缩减，按 --report 回写（只减不增）。
    # D135：快照三级口径（读写两侧唯一出口）+ 组合市值聚合。summary_service 调用它，
    # 不再自己实现 scope 过滤与 upsert。
    "backend/app/services/common/snapshot_scope.py": {'lines': 130, 'max_func': 31, 'max_cc': 11},
    "backend/app/services/common/summary_scope.py": {'lines': 104, 'max_func': 28, 'max_cc': 6},
    # 三期 D 第二版（D135）：净值快照长出组合维度。新逻辑下沉 `snapshot_scope.py`
    # （新文件，走 NEW_FILE_LIMITS），本文件只留调用 ⇒ 1488→1473、max_func 102→99
    # 为真实收敛（`_upsert_snapshot` 一并下沉 + 压掉并发写说明里可查的细节），按 --report 回写。
    # 2026-12-02 逆回购回款弹窗补「回购日期」：类现金明细的逆回购分组带逐笔本金流水
    # （`flows`，两处 breakdown 各加列查询 + 挂载 + 分转元），1473→1522 为真实功能增长；
    # max_func 99 不动（挂载逻辑抽成 `_append_flow`，两个 breakdown 函数仍 ≤99 行）。
    # 2026-12-02：类现金明细改用 ORM 实体遍历（不再列 10 列元组），
    # 1522→1496（净减 26 行），同 PR 用 --report 收紧。
    # 2026-12-27 按 --report 收紧：130→124 / max_func 36→32（两处三 venue 集合改调
    # `symbol_identity_candidates`），max_cc 未变。
    "backend/app/services/common/symbol_scope.py": {'lines': 124, 'max_func': 32, 'max_cc': 4},
    "backend/app/services/sync/__init__.py": {'lines': 4, 'max_func': 0, 'max_cc': 0},
    "backend/app/services/sync/bulk_ops.py": {'lines': 302, 'max_func': 86, 'max_cc': 11},
    "backend/app/services/sync/company_resolver.py": {'lines': 457, 'max_func': 69, 'max_cc': 13},
    "backend/app/services/sync/fund_type_resolution.py": {'lines': 126, 'max_func': 23, 'max_cc': 9},
    "backend/app/services/sync/jobs/__init__.py": {'lines': 4, 'max_func': 0, 'max_cc': 0},
    # 2026-12-16 benchmark 纳入 canonical 后补一行长度截断（列 String(50)），无新函数 / 分支。
    "backend/app/services/sync/jobs/advisor_portfolio_job.py": {'lines': 678, 'max_func': 95, 'max_cc': 23},
    "backend/app/services/sync/jobs/advisor_portfolio_nav_job.py": {'lines': 216, 'max_func': 51, 'max_cc': 14},
    "backend/app/services/sync/jobs/amac_institution_job.py": {'lines': 275, 'max_func': 37, 'max_cc': 8},
    "backend/app/services/sync/jobs/asset_snapshot_job.py": {'lines': 84, 'max_func': 31, 'max_cc': 4},
    # 2026-12-08 224→225：改用 core.EXCHANGE_PREFIXES（多一行导入），去字面量。
    # 2026-12-22（#1875）**收紧**（非放宽）：逐目标抓取/分桶/覆盖结论下沉到
    # `services/bond/bond_adjust_log_scan.py`（新文件，走 NEW_FILE_LIMITS），job 只剩循环与
    # 汇总；基线按 `--report` 实测收紧（225/49/14 → 171/21/7）。
    "backend/app/services/sync/jobs/bond_adjust_log_job.py": {'lines': 171, 'max_func': 21, 'max_cc': 7},
    "backend/app/services/sync/jobs/channel_link_job.py": {'lines': 213, 'max_func': 42, 'max_cc': 9},
    "backend/app/services/sync/jobs/convertible_bond_job.py": {'lines': 232, 'max_func': 46, 'max_cc': 14},
    # 2026-12-08 554→555：改用 core.EXCHANGE_PREFIXES（多一行导入），去字面量。
    "backend/app/services/sync/jobs/dividend_split_job.py": {'lines': 555, 'max_func': 126, 'max_cc': 15},
    "backend/app/services/sync/jobs/fund_company_backfill_job.py": {'lines': 153, 'max_func': 40, 'max_cc': 6},
    "backend/app/services/sync/jobs/fund_detail_enrich_job.py": {'lines': 251, 'max_func': 113, 'max_cc': 24},
    "backend/app/services/sync/jobs/fund_list_job.py": {'lines': 115, 'max_func': 52, 'max_cc': 12},
    "backend/app/services/sync/jobs/fund_manager_job.py": {'lines': 352, 'max_func': 114, 'max_cc': 31},
    # #2872：写入期冷集硬上限新增 1 处调用点（import + 注释 + 调用，共 4 行）。
    # 规则本体在 services/common/cold_set_write_scope.py，本文件只多一行调用，职责未增加；
    # 收紧方向仍成立——本文件的正常收敛不必因此停下。
    "backend/app/services/sync/jobs/fund_nav_job.py": {'lines': 190, 'max_func': 68, 'max_cc': 11},
    "backend/app/services/sync/jobs/fund_position_job.py": {'lines': 381, 'max_func': 73, 'max_cc': 12},
    "backend/app/services/sync/jobs/fund_rating_job.py": {'lines': 120, 'max_func': 40, 'max_cc': 11},
    # 2026-12-24 修 _upsert「一基金一行」契约：改为按基金删旧行再写新行，
    # 比逐条查 existing 更短，293→287（max_func/max_cc 不变）。
    "backend/app/services/sync/jobs/fund_risk_metrics_job.py": {'lines': 287, 'max_func': 81, 'max_cc': 9},
    "backend/app/services/sync/jobs/fund_scale_job.py": {'lines': 105, 'max_func': 34, 'max_cc': 8},
    "backend/app/services/sync/jobs/fund_style_job.py": {'lines': 278, 'max_func': 41, 'max_cc': 14},
    "backend/app/services/sync/jobs/fund_type_job.py": {'lines': 109, 'max_func': 34, 'max_cc': 13},
    "backend/app/services/sync/jobs/fund_valuation_reconcile_job.py": {'lines': 159, 'max_func': 44, 'max_cc': 11},
    "backend/app/services/sync/jobs/fund_valuation_snapshot_job.py": {'lines': 206, 'max_func': 50, 'max_cc': 17},
    # 2026-12-20 #3802 指数别名：+2 行（import + 名录重建后一行调用），34→35
    # （同一处调用）。派生 / 消歧逻辑在新文件 `services/index/index_alias.py`（走 NEW_FILE_LIMITS），
    # job 只留接线，不再内置规则。
    # 2026-12-21 境外指数名录（#3851）：加 7 条静态行（恒生/日经/富时/DAX/CAC/标普/纳指100），
    # 149→173、max_func 35→39（多一个列表推导）。纯配置，无新逻辑。
    "backend/app/services/sync/jobs/index_catalog_job.py": {'lines': 173, 'max_func': 39, 'max_cc': 7},
    "backend/app/services/sync/jobs/index_constituent_job.py": {'lines': 124, 'max_func': 35, 'max_cc': 11},
    # 2026-12-21 境外指数行情轨（#3851）：新增 OVERSEAS_INDEX_TARGETS（7 条）+ 显式
    # secid 映射表 + `_fetch_overseas_target` 一个取数分支，409→482 / max_func 53→54 /
    # max_cc 12→14。取数实现全在 `adapters/eastmoney_series.py`，这里只是接线。
    "backend/app/services/sync/jobs/index_daily_job.py": {'lines': 531, 'max_func': 59, 'max_cc': 16},
    "backend/app/services/sync/jobs/index_valuation_job.py": {'lines': 140, 'max_func': 35, 'max_cc': 11},
    "backend/app/services/sync/jobs/index_valuation_lg_job.py": {'lines': 137, 'max_func': 32, 'max_cc': 11},
    "backend/app/services/sync/jobs/industry_pbroe_job.py": {'lines': 90, 'max_func': 18, 'max_cc': 10},
    # 2026-12-18 #3733 全量落库多段任期：写入语义下沉到新文件
    # sync/jobs/manager_tenure_writer.py（180/42/7，走 NEW_FILE_LIMITS），job 只留编排壳。
    # 按 --report 收紧 238/111/14 → 148/18/7（只减不增）。
    # 2026-12-23 自选经理任期覆盖（#3982 后续）按 `--report` 回写一项，理由留痕：
    # manager_tenure_job.py 155→164 / max_func 24→28 —— 目标池并上「自选经理名下基金」
    # （services/manager/manager_fund_scope.py）。此前只抓持仓∪自选**基金**，跟了经理
    # 却没跟他的基金时他的任期行一条都不抓，基金经理变更提醒对这些人永不触发。
    "backend/app/services/sync/jobs/manager_tenure_job.py": {'lines': 164, 'max_func': 28, 'max_cc': 6},
    "backend/app/services/sync/jobs/market_asset_daily_job.py": {'lines': 80, 'max_func': 10, 'max_cc': 7},
    "backend/app/services/sync/jobs/nav_backfill_job.py": {'lines': 227, 'max_func': 53, 'max_cc': 15},
    "backend/app/services/sync/jobs/orphan_backfill_job.py": {'lines': 304, 'max_func': 64, 'max_cc': 11},
    # 2026-12-08 收紧 414→398：`refresh_position_prices_after_import` 的 docstring 与调用方
    # `orchestrator_commit.refresh_prices_best_effort` 逐条重复（同一份「为什么必须做 /
    # 为什么静默 / 边界」），改为指向调用方，删掉重复段。
    "backend/app/services/sync/jobs/position_price_job.py": {'lines': 398, 'max_func': 152, 'max_cc': 39},
    "backend/app/services/sync/jobs/price_history_job.py": {'lines': 570, 'max_func': 125, 'max_cc': 21},
    "backend/app/services/sync/jobs/security_industry_map_job.py": {'lines': 237, 'max_func': 40, 'max_cc': 11},
    "backend/app/services/sync/jobs/stock_list_job.py": {'lines': 104, 'max_func': 41, 'max_cc': 14},
    "backend/app/services/sync/name_match.py": {'lines': 351, 'max_func': 32, 'max_cc': 9},
    # 2026-12-01 策略状态跃迁预警：827→851，**max_func 120→107 向下收紧**——本地 job 注册
    # 拆到新函数 `_register_local_jobs()`，理由见文件头 2026-12-01 那段。
    # 2026-12-16 基金池优选榜快照：857→868 / max_func 107→111（import + 执行计划 1 条 +
    # _register_jobs 注册段 + SYMBOL_BACKFILL_JOBS「刻意不加入」说明）。max_func 仍在新文件
    # 上限 120 内，增加的全是接线注释，业务职责在新 job/provider/service 里。
    # 2026-12-17 #3718 黑马候选池：868→873（import + job 注册 + 3 行理由注释），
    # max_func 111→115 仍是 _register_jobs 的接线注释增长（未新增任何分支/业务判断，
    # max_cc 8 不变）。筛选/年化/代表作逻辑全在独立 service，按 --report 实测回写。
    # 2026-12-18 ETF 连接器第一批批量入库：imports + 3 个 job 注册（下沉到
    # _register_etf_jobs）+ 执行计划 3 项，879→901；build_execution_plan 增至 116 行。
    # 注册已按模块自身约定下沉，非靠压缩注释蒙过守卫。
    # 2026-12-18 ETF 连接器第二批批量入库：imports 3 个 + _register_etf_jobs 内再注册 3 个 job
    # （盈利预测/风险指标/资金流）+ 执行计划 3 项，901→911。注册继续下沉在 _register_etf_jobs，
    # max_func/max_cc 未变。纯接线，按 --report 实测回写。
    # 2026-12-18 自选提醒扫描（源 CNB #1684）：import 1 行 + _register_local_jobs 注册 1 行
    # + 执行计划 1 项，911→919。max_func/max_cc 未变。纯接线，按 --report 实测回写。
    # 2026-12-20 万得系详情页填充：注册 index_wind_profile（import + job 注册 +
    # _JOB_ORDER 接线，注册类改动无法下沉）；__init__ 116→119。
    # - sync/orchestrator.py 924→947（+23）/ max_func 119→120（+1）：#1941 的季频规模史 job
    #   接线——import 两条、`_register_scale_history_job` 新方法（下沉,因 `_register_jobs`
    #   已顶 120 行基线）、`SYMBOL_BACKFILL_JOBS` 一条（逐只 HTTP 必须限量）、
    #   `build_execution_plan` 一条（排 fund_scale 之后）。新方法只有一行赋值，无分支。
    # 2026-12-24 #4035 新增 StockValuationSyncJob 注册（import + _register_etf_jobs 一行注册）
    # 及 build_execution_plan 第二梯队一条（target_kind='stock' 吃 stock_targets）：
    # lines 947→953，max_func/max_cc 未变（注册下沉到 _register_etf_jobs 避免 _register_jobs 变长）。
    # 2026-12-27 rebase 合并两侧注册：#4066 `FundHistoryHoldingsJob` 注册（import + 独立
    # `_register_history_holdings_job` 下沉保持 `_register_jobs` 120 行不涨 +
    # SYMBOL_BACKFILL_JOBS + 执行计划一项）与经理评分批量预取注册（import +
    # _register_etf_jobs 一行注册 + build_execution_plan 一条 + 注释）。按 --report 实测回写：
    # lines 971，max_func/max_cc 未变（120/8）。
    # 2026-12-27 #4150：_register_local_jobs 注册 manager_report_hotset job
    # （纯本地动态表计算 + 系统 Key 受限预生成），971→974；max_func / max_cc 未变。
    # 2026-12-29 #4197：注册 manager_history job（import adapter/job + SYMBOL_BACKFILL_JOBS
    # 条目 + `_register_local_jobs` 一行注册及注释），974→982；max_func 120→123（`__init__`
    # 多 2 行注释 + 1 行注册），max_cc 未变（8）。新增的是注册接线，不是分支或职责。
    "backend/app/services/sync/orchestrator.py": {'lines': 982, 'max_func': 123, 'max_cc': 8},
    "backend/app/services/sync/pinyin_utils.py": {'lines': 28, 'max_func': 16, 'max_cc': 5},
    "backend/app/services/sync/snapshot.py": {'lines': 340, 'max_func': 83, 'max_cc': 16},
    "backend/app/services/thermometer/constants.py": {'lines': 119, 'max_func': 17, 'max_cc': 8},
    "backend/app/services/thermometer/fetchers.py": {'lines': 524, 'max_func': 86, 'max_cc': 18},
    # 2026-12-24 #1502 已获授权、恢复默认开：删去不再用的 _TRUTHY_ON 与止血注释（539→538）
    "backend/app/services/thermometer/fundfof_crowding.py": {'lines': 538, 'max_func': 81, 'max_cc': 22},
    "backend/app/services/thermometer/industry_crowding.py": {'lines': 1111, 'max_func': 105, 'max_cc': 19},
    # 2026-12-10 架构审计批次 H：_fetch_data 287 行 / cc32 拆为编排器 + 8 个 _fetch_*
    # 方法（单值 / 韭圈儿 / 行业恐贪 / 复合 / 乖离率 / 行业拥挤 / 赛道拥挤 / Wind 估值），
    # 按 --report 实测 max_func 287→53、max_cc 32→9；lines 386→413 为方法签名与空行的
    # 结构成本（与 penetration / trade_timeline 同口径留痕），取数顺序与 errors 累积
    # 零变化（199 项测温相关测试全绿）。
    # 2026-12-16 qiangungun guide 接入：取数/记录编排下沉到新文件 qiangungun_guide_collection.py，
    # jobs 只留 _fetch_data 的 2 行接线（局部 import + collect_records），无新函数 / 分支；
    # 432 为 ruff format 展开 1 行后的实测值。
    # 2026-12-20 中欧财富股债性价比打分接入：_fetch_data 增加一行采集编排调用
    # （职责已下沉到新文件 services/thermometer/qiangungun_stockbond_collection.py），
    # 432→438。max_func/max_cc 未变。纯接线，按 --report 实测回写。
    "backend/app/services/thermometer/jobs.py": {'lines': 438, 'max_func': 53, 'max_cc': 8},
    # #3568：综合温度回算下沉至 composite_history.py，get_history / _compute_composite_temperature 改为委托，净减 29 行
    "backend/app/services/thermometer/service.py": {'lines': 650, 'max_func': 99, 'max_cc': 17},
    "backend/app/services/thermometer/sw_industry_source.py": {'lines': 238, 'max_func': 30, 'max_cc': 12},
    # #4000 后续：首次全历史拉取下沉到 wind_edb_budget 按需窗口，取数包成 _fetch，
    # 本文件 145/40/9 → 145/36/7（按 --report 收紧，只减不增）。
    "backend/app/services/thermometer/wind_turnover.py": {'lines': 145, 'max_func': 36, 'max_cc': 7},
    # #4000 成本红线：index_kline 的 QPS 节流 / 额度熔断下沉到独立模块，
    # wind_index.py 194/30/5 → 192/27/5（只减不增）；新模块按 --report 实测登记。
    "backend/app/services/adapters/wind_index_budget.py": {'lines': 115, 'max_func': 23, 'max_cc': 6},
    "backend/app/services/thermometer/wind_valuation.py": {'lines': 122, 'max_func': 36, 'max_cc': 7},
    "backend/app/services/pnl/today_pnl.py": {'lines': 622, 'max_func': 108, 'max_cc': 21},
    # 2026-12-10 架构审计批次 H：build_trade_timeline 235 行 / cc35 拆为状态对象
    # _ReplayState + 取流水 / 推进资金流 / 写输出 / 汇总四个辅助函数，按 --report
    # 实测 max_func 235→87、max_cc 35→12；lines 497→587 为函数签名、解包与空行的
    # 结构成本（与 penetration 同口径留痕），口径与字段零变化（61 项相关测试全绿）。
    # 2026-12-14 详情页口径错位（#3625）把「单位换算 / 复权换算」与「回放编排」
    # 下沉成 trade_timeline_values.py / trade_timeline_replay.py 两个模块，本文件只剩
    # 取数 + 顶层编排；按 --report 实测收紧：lines 587→380、max_func 87→63、max_cc 12→10。
    # 两个新文件均远低于绝对上限（158/27/6 与 288/93/13），不额外登记基线。
    "backend/app/services/timeline/trade_timeline.py": {'lines': 380, 'max_func': 63, 'max_cc': 10},
    # 2026-12-19 按 --report 回写：filtered_transaction_query 增加 ledger_id 过滤。
    # 2026-12-19 同批按 --report 再回写 464→469：列表与详情各加一行
    # `apply_unified_names`（同一代码多写法收敛，判据在 services/txn/txn_symbol_names.py），
    # 真实代码增长、非放宽阈值；max_func / max_cc 未变。
    # 2026-12-24 编辑交易分红方式：编辑响应 / 列表 / 详情三处各多一行
    # attach_row_fields（+4 行，batch 一次查询；max_func / max_cc 未变）。
    "backend/app/services/transaction/transaction_service.py": {'lines': 473, 'max_func': 71, 'max_cc': 12},
    "backend/app/services/transaction/transaction_summary.py": {'lines': 136, 'max_func': 76, 'max_cc': 4},
    "backend/app/services/txn/txn_name_resolver.py": {'lines': 258, 'max_func': 64, 'max_cc': 31},
    # 2026-12-10 架构审计批次 3（P1）：_prefetch_all 拆成 9 个同文件 _prefetch_* 方法，
    # 按 --report 实测：max_func 239→174、max_cc 68→66 收紧；lines 1751→1779 为 9 个
    # 方法签名与分隔空行的结构成本，非逻辑膨胀（182 项 watchlist 测试全绿）。
    # 2026-12-11 批次 4：该文件升级为同名包 `services/watchlist_display/`（batch / fields /
    # holdings / rows / sort 五个模块 + 再导出 __init__），按 --report 实测单文件最大
    # 613 行 / 最长函数 78 行 / 最高 cc 18，**全部落在 NEW_FILE_LIMITS 内**，故整条基线
    # 删除、不另立新条目（存量基线只减不增，拆完就该退出基线）。
    # 2026-12-20 指数自选行价格链路（#3817 P3）：`compute_latest_quote` 末尾补一条
    # 「指数 → index_daily」兜底（映射与批量查询都下沉到新模块 `services/index/index_quote.py`，
    # 本文件只加 1 行调用 + 3 行注释 + docstring 1 行），1015→1023。max_func/max_cc 未变。
    # 2026-12-25 #4060：经理 symbol 归一与查重下沉到 services/common/manager_symbol.py，
    # 本文件行数收紧 1021→1018。
    # 2026-12-31 下线持仓缺口横幅（#3855 收尾）：删除无调用方的 get_holding_gaps，
    # 本文件行数收紧 1018→985（max_func/max_cc 未变）。
    "backend/app/services/watchlist/watchlist_service.py": {'lines': 985, 'max_func': 124, 'max_cc': 28},
    # ── core 层（2026-11-21 并入，全部按首次实测冻结；见 CORE_DIR 注释）─────────────
    # 为什么整层进基线而不是只挑超标的三个：判据要覆盖**全体**（新增 core 文件同样受
    # NEW_FILE_LIMITS 约束），零星登记会让「新建一个 900 行的 core 模块」漏判。
    # 超标存量（max_func > 120 或 lines > 800）：migrations 3014/131/24、
    # db_factory 1076/63/15、database 897/156/14 —— 冻结在此，按批次收敛，只减不增。
    "backend/app/core/__init__.py": {'lines': 4, 'max_func': 0, 'max_cc': 0},
    "backend/app/core/akshare_lazy.py": {'lines': 27, 'max_func': 15, 'max_cc': 3},
    "backend/app/core/allocation_rules.py": {'lines': 156, 'max_func': 39, 'max_cc': 5},
    "backend/app/core/allocation_source_stamp.py": {'lines': 62, 'max_func': 12, 'max_cc': 2},
    # 2026-11-23 重取（#3232 固定资产收敛，非放宽）：新增 FIXED_HISTORICAL_MAJOR_CATEGORIES /
    # FIXED_CATEGORIES 常量、normalize 增 fixed 分支、expand_major_category() 展开 helper。
    # lines 198→222、max_func 12→15、max_cc 3→7（两处父大类展开分支 + 去重推导是功能本身复杂度）。
    "backend/app/core/asset_types.py": {'lines': 222, 'max_func': 15, 'max_cc': 7},
    # 2026-12-31 M29/P1 操作注册表（#4289）：core 层新文件首次登记基线，
    # 实测 {501, 29, 7}；登记只为让「只减不增」立刻生效。
    # M29/P3：声明数据（OperationSpec/SPECS）拆到 operation_specs.py，逻辑层只剩校验/查询/标注。
    "backend/app/core/asset_operations.py": {'lines': 108, 'max_func': 29, 'max_cc': 7},
    "backend/app/core/operation_specs.py": {'lines': 537, 'max_func': 29, 'max_cc': 1},
    # M29/P1/P3：导入操作名 → canonical 操作码（别名索引独立模块）。
    "backend/app/core/operation_alias.py": {'lines': 59, 'max_func': 27, 'max_cc': 13},
    # M29/P3：按 ledger_type（手动记账页）的注册表视图（前端数据驱动的唯一来源）。
    "backend/app/core/operation_catalog.py": {'lines': 60, 'max_func': 17, 'max_cc': 6},
    # 2026-12-17 自选体检登记可选登录前缀（+4 行：元组合拆多行 + 注释）。
    "backend/app/core/auth.py": {'lines': 334, 'max_func': 47, 'max_cc': 10},
    "backend/app/core/cache.py": {'lines': 255, 'max_func': 22, 'max_cc': 8},
    # 2026-12-09 #3507 后续：`_to_float`（14 份）/ `_iso`（6 份）收成 core 里唯一的
    # 值转换入口，本文件是那批实现的新家（86 行，无业务逻辑）。它不是「放宽阈值」，
    # 而是把散在各服务的同族实现搬进一个可被守卫看见的位置。
    "backend/app/core/coerce.py": {'lines': 86, 'max_func': 15, 'max_cc': 4},
    "backend/app/core/config.py": {'lines': 20, 'max_func': 0, 'max_cc': 0},
    # 2026-12-21 境外指数命名空间（#3851）：MARKET_LABELS 补 JP/UK/DE/FR 四个市场标签，
    # 333→338。纯数据，无逻辑。
    "backend/app/core/constants.py": {'lines': 284, 'max_func': 0, 'max_cc': 0},
    "backend/app/core/data_sources.py": {'lines': 73, 'max_func': 10, 'max_cc': 3},
    # 2026-12-11 #3581：Date 列写入口全局守卫（TolerantDate + coerce_date），
    # 新文件按实测量登记进基线，防 #2873 类上帝模块复发。
    "backend/app/core/date_column_guard.py": {'lines': 86, 'max_func': 14, 'max_cc': 5},
    # D135 唯一一处「因接线而增」：`init_db` 的单库 / 双库两条路径各多一行迁移调用
    # （+ 按字母序的 import）。迁移本体在 `core/migrations_snapshots.py`（新文件）——
    # 不能再往 `migrations.py` 里塞（它已 3000+ 行冻结在基线）。908→913 / 161→163。
    # #3315 再因接线而增（913→916 / 163→165）：mcp_sync_audits.ledger_id 落点迁移
    # （#3315 阶段②），本体在 `core/migrations_mcp.py`（新文件，MCP 域迁移归口）。
    # 916→918 / 165→167：mcp_sync_tasks 同账户 running 唯一索引的接线（注释 + 调用各一行）。
    # 只在启动时补，是因为 `create_all` 不替存量表建索引——缺了它去重会静默退回「先查后插」。
    # 2026-11-29 mcp_sync_tasks.started_at 补列接线：918→929 / 167→170
    # （单库 +4 import 改多行/+3 行注释与调用，双库 +4 行登记同组 MCP 迁移）；
    # 模型加了列而 create_all 不替存量表补，漏挂就会被 _validate_schema 拒绝启动。
    # 2026-11-29 再 +4 / +2（929→933 / 170→172）：mcp_sync_tasks.force 删列迁移的
    # 接线（1 行 import + 单库/双库各 1 行调用 + 1 行注释）。本体在
    # `core/migrations_mcp_sync_task.py`——不能塞进 `migrations_mcp.py`，它已冻结在
    # 121 行 / cc 3，加 60 行必然顶破闸门。删列是「存量库那列还是 NOT NULL，
    # 不带它的 INSERT 直接 500」的唯一修法：create_all 只增表不改表。
    # 2026-11-30 uq_txn_import_hash（D137）：create_all 不给存量库补唯一索引，
    # init_db 与 init_db_split 两处 user 域都得登记迁移（+1 import、+2×(注释+调用)），
    # `init_db` 单函数因此长 3 行。迁移本体在新文件 core/migrations_transactions.py
    # （走 NEW_FILE_LIMITS）。真实代码增长，不是放宽阈值。
    # 2026-11-30 D140/D141：上游声明两列 + 清理被推翻的旁路表。939→949（import 块 3 行、
    # 2×(注释+调用) 共 6 行，其余是 format 折行），`init_db` 单函数因此长 4 行（175→179）。
    # 迁移本体在新文件 `core/migrations_mcp_ledger_sync.py`（走 NEW_FILE_LIMITS）——
    # 不能塞进 `migrations_mcp.py`，它冻结在 121 行。真实代码增长，不是放宽阈值。
    # 2026-12-10 agent MCP 工具桥：init_db 两条路径各注册一个迁移调用（+1 行导入），
    # 949→953 / max_func 181→183。真实接线增长，不是放宽阈值。
    # 2026-12-10 watchlist 迁移族搬到 `core/migrations_watchlist.py`：原 `from app.core.migrations`
    # 分组导入里挪走 6 个名字（-6），新增一组 6 个名字的括号导入（+8），953→955。
    # 调用点与 init_db 函数体一行没动，不是新增职责。
    # 2026-12-17 黑马候选表健康度迁移挂接（+3 行：import、调用、注释）。
    # 2026-12-18 ETF 批量入库：import + 调用 index_valuations 补列迁移，958→962。
    # 2026-12-29 #4197：`_migrate_market_schema` 挂接 managers.person_id 补列迁移
    # （import 1 行 + 2 行注释 + 1 行调用），968→972；迁移本体在新文件
    # `core/migrations_manager_identity.py`（走 NEW_FILE_LIMITS），未放大任何函数职责。
    # 2026-12-23 #1943 穿透股债暴露目标区间：portfolios 加 risk_profile 列，单库 / 双库两条
    # 建库路径各登记一次迁移调用（+1 import + 2×(注释+调用) 共 6 行），`init_db` 单函数因此
    # 变长；迁移本体在新文件 core/migrations_portfolios.py（走 NEW_FILE_LIMITS）。
    # 真实接线增长，不是放宽阈值。合并 GitHub dev（自选同步 S1 迁移接线）后按 --report 实测
    # 回写 109（两侧各自基线 110 / 106 都不贴合合并后代码）。
    "backend/app/core/database.py": {'lines': 972, 'max_func': 109, 'max_cc': 14},
    # 自选同步 provenance 迁移（S1）：新文件按实测值入基线，此后只减不增
    "backend/app/core/migrations_watchlist_sync.py": {'lines': 41, 'max_func': 13, 'max_cc': 4},
    "backend/app/core/migrations_agent.py": {'lines': 89, 'max_func': 26, 'max_cc': 9},
    # 2026-12-19 #3760 轮次消息 id 回填：migrations_agent.py 冻结在 89 行，
    # 独立成模块（同 migrations_agent.py 自己的理由）；实测 {91, 21, 6}。
    "backend/app/core/migrations_agent_messages.py": {'lines': 91, 'max_func': 21, 'max_cc': 6},
    # 2026-11-30 目标配比组合作用域：target_allocations 加 portfolio_id + 唯一键扩三列。
    # 独立成模块（migrations.py 冻结在 3014）与 snapshots / ledgers 同范式；实测 {161, 60, 15}。
    "backend/app/core/migrations_strategy.py": {'lines': 161, 'max_func': 60, 'max_cc': 15},
    # 2026-12-01 持仓标签表下线：删表迁移 + 域级入口（migrations_strategy.py 冻结在 161 行，
    # 塞进去必顶破闸门；聚合入口让 database.py 只换函数名、行数零增长）。实测 {84, 18, 5}。
    "backend/app/core/migrations_strategy_cleanup.py": {'lines': 84, 'max_func': 18, 'max_cc': 5},
    # D135：asset_snapshots 组合维度（加列 + 重建唯一键）。独立成模块而不是塞进
    # migrations.py（后者 3000+ 行冻结），与 migrations_ledgers / migrations_agent 同范式。
    "backend/app/core/migrations_snapshots.py": {'lines': 87, 'max_func': 35, 'max_cc': 9},
    "backend/app/core/migrations_ledgers.py": {'lines': 55, 'max_func': 11, 'max_cc': 4},
    # 2026-12-23 #1943 portfolios.risk_profile 补列迁移（独立成模块：migrations.py 已冻结在基线行数）。
    # 实测 {33, 10, 3}，远低于 NEW_FILE_LIMITS {800, 120, 20}；登记只为让「只减不增」立刻生效。
    "backend/app/core/migrations_portfolios.py": {'lines': 33, 'max_func': 10, 'max_cc': 3},
    # 2026-11-30 uq_txn_import_hash 唯一索引（D137）：create_all 不给存量库补索引，
    # 本体独立成模块（migrations.py 已 3000+ 行冻结）。实测 {168, 49, 10}，远低于
    # NEW_FILE_LIMITS {800, 120, 20}；登记只为让「只减不增」立刻生效。
    "backend/app/core/migrations_transactions.py": {'lines': 168, 'max_func': 49, 'max_cc': 10},
    # 2026-12-10 watchlist 域迁移归口（#2469 / #1286 / #1362 / #1491 / #1508 / #2689 一批）。
    # 从 `migrations.py` 搬出（后者 3014→2525），与 ledgers / snapshots / transactions 同范式；
    # 实测 {542, 73, 15}，低于 NEW_FILE_LIMITS {800, 120, 20}。注释里的行号与调用顺序
    # 语义一并搬走，`init_db` 的登记次序不变。
    # 2026-12-19 提醒中心增强：watchlist_alerts 新增 step_pct / last_triggered_value
    # 两列（持有收益率步进状态机）并加宽 alert_type；走既有 _add_columns_if_missing
    # 双引擎通道，542→564，max_func/max_cc 未变（73/15）。真实列迁移增长，非放宽阈值。
    # 2026-12-21 `watchlist_alerts` 业务键迁移（#3854）搬到新模块 `core/migrations_watchlist_alert.py`：
    # 加列 / 回填 / item_id 可空去 FK / 建索引四类动作塞进本文件会顶破基线，
    # 故按仓内范式放新文件（走 NEW_FILE_LIMITS：346 行 / 最长函数 52 / cc 18）。
    # 本文件因此**净减行**：564 → 536（去掉 `_WATCHLIST_ALERT_COLUMNS` / `_add_watchlist_alert_columns`
    # 与 alert 索引本体，只留两个导出名与一次调用）。基线下调是收紧，不是放宽。
    # ⚠️ 这条下方两条基线是**实测贴合值**（`--report` 回写），`test_baseline_matches_current_metrics`
    # 会拦「低于基线却不收紧」——以后收敛了要跟着往下调。
    "backend/app/core/migrations_watchlist_alert.py": {'lines': 346, 'max_func': 52, 'max_cc': 18},
    "backend/app/core/migrations_asset_metadata.py": {'lines': 173, 'max_func': 51, 'max_cc': 11},
    "backend/app/core/migrations_watchlist.py": {'lines': 536, 'max_func': 73, 'max_cc': 15},
    # 2027-01-02 身份表 market 契约化迁移（独立成模块：migrations_watchlist 冻结在 536 行）。
    "backend/app/core/migrations_identity_market.py": {'lines': 96, 'max_func': 35, 'max_cc': 13},
    # #3315：mcp_sync_audits.ledger_id 落点列（加列走 _add_columns_if_missing 通道）。
    # 39→99 / 21→25：mcp_sync_tasks 唯一索引迁移（`_ensure_index` 通道 + 建索引前
    # 合并重复 running 行）。同一域、同一归口，不新开文件；拆成独立模块只会让
    # 「MCP 迁移在哪」多一个答案。
    # 2026-11-29 started_at 补列迁移：99→121（新函数 + 「不回填」考据），
    # 仍走 _add_columns_if_missing 双引擎通道；max_func/max_cc 未变。
    # 2026-12-10 mcp_provider_tools.input_schema 补列（agent MCP 工具桥，
    # #3326「只信上游 schema」落库）：121→139，max_func/max_cc 未变。
    "backend/app/core/migrations_mcp.py": {'lines': 139, 'max_func': 25, 'max_cc': 3},
    # #3324 mcp_sync_tasks.force 删列（对账不写账本后该列已是死列，而存量库把它建成了
    # NOT NULL ⇒ 建任务必 500）。独立成模块因为它要做「删不掉就退化为解除 NOT NULL」
    # 的分支，塞回 migrations_mcp 会顶破 121 行 / cc 3。实测 {92, 38, 5}，远低于新增上限
    # {800, 120, 20}；登记是为了让「只减不增」立刻生效，而不是靠 800 行余量给未来堆职责。
    "backend/app/core/migrations_mcp_sync_task.py": {'lines': 92, 'max_func': 38, 'max_cc': 5},
    # OAuth DCR 注册集合迁移（补列）：migrations.py 冻结区不塞，另开文件登记基线。
    "backend/app/core/migrations_mcp_oauth_registry.py": {'lines': 28, 'max_func': 8, 'max_cc': 3},
    # D141 账本同步（补列 + 清理被推翻的旁路表）。塞回 migrations_mcp 会顶破 121 行；
    # 实测 {85, 32, 5}，远低于新增上限 {800, 120, 20}。登记是为了让「只减不增」生效。
    "backend/app/core/migrations_mcp_ledger_sync.py": {'lines': 85, 'max_func': 32, 'max_cc': 5},
    # 2026-12-31 M29/P1 流水操作标注五列迁移（#4289）：独立成模块（migrations.py 冻结区
    # 不塞），实测 {33, 13, 3}，远低于新增上限；登记只为让「只减不增」立刻生效。
    "backend/app/core/migrations_operations.py": {'lines': 33, 'max_func': 13, 'max_cc': 3},
    # M29/P2：convertible_bond_terms 转股期/强赎/摘牌日期列迁移（独立模块，避免堆厚 migrations_operations）。
    "backend/app/core/migrations_bond_terms.py": {'lines': 33, 'max_func': 13, 'max_cc': 3},
    # #3315（1079→1080）：mcp_account_links 登记到 user 域（绑定表，含 user_id）。
    # 2026-11-29 MCP 应用市场：1081→1083（+2：`ruff format` 把三张 MCP 表的单行登记
    # 展开为三行；纯格式，max_func/max_cc 不变，无业务逻辑增长）。
    # 2026-12-01：1083→1081（-2：strategy_tags / position_strategy_tags 两行域登记
    # 随表删除；纯登记缩减，无逻辑变化）。
    # 2026-12-02 dev（D149）：1081→1082（+1：`agent_memory` 登记到 user 域）。
    # 2026-12-01（PR #3399，变基后）：1082→1083（+1：strategy_signal_states 登记到
    # user 域，新表由 create_all() 建出、无迁移条目；--report 实测 1083/63/15）。
    # 2026-12-14 转股候选（#3644）：1089→1090（dev 侧 #3646 已 +3，本 PR +1：把
    # `bond_conversion_ignores` 登记到 user 域，FamilyScopedMixin 含 family_id）。
    # 与上面几条同款——新表必须登记，否则 `_validate_schema` 拒绝建库；纯接线，
    # 无业务逻辑。新服务 `services/bond/bond_conversion_candidates.py` 走 NEW_FILE_LIMITS
    # （实测 267/45/13）。
    # 2026-12-16 异步流水预览（本 PR）：1093→1094（+1：把 `mcp_flow_preview_tasks`
    # 登记到 user 域，含 user_id）。与上面新表登记同款——纯接线、无业务逻辑；
    # 新模型 `models/mcp_flow_preview_task.py` 与新服务 `importer/flow_preview_task.py`
    # 走 NEW_FILE_LIMITS。
    # 2026-12-16 基金池优选榜快照：1094→1097（+3：把 fund_leaderboard_snapshots 登记为
    # market 域，含 2 行理由注释）；纯接线、无业务逻辑，max_func/max_cc 未变。
    # 2026-12-17 #3718 黑马候选池：1097→1100（+3：blackhorse_candidates 登记 market 域
    # 及理由注释）；纯接线，max_func/max_cc 未变。按 --report 实测回写。
    # 2026-12-18 ETF 批量入库：DATA_DOMAIN_REGISTRY 登记 etf_pcf_daily/fund_dividends，
    # 1102→1105。两表均为公开市场数据（market 域，无 user_id/family_id）。
    # 2026-12-18 ETF 第二批入库：再登记 index_earning_forecast/capital_flow_daily/
    # fund_risk_metrics_ext 三表，1105→1109。均为公开市场数据（market 域）。
    # 2026-12-18 #3758 账本精灵消息赞踩：1109→1110（+1：`agent_feedback` 登记到 user 域，
    # 含 user_id）。与 `agent_memory` 同款——新表必须登记，否则 `_validate_schema`
    # 拒绝建库；纯接线、无业务逻辑。新服务 `ai_recognizer/agent_feedback.py`
    # （84/40/7）与新视图端点走 NEW_FILE_LIMITS，max_func/max_cc 未变。
    # 2026-12-19 AI 模型 BYOK：再登记 user_llm_configs（user 域，含 user_id、密钥密文），
    # 1110→1111。纯新表登记、无业务逻辑，max_func/max_cc 未变（63/15）。
    # 2026-12-19 跨源 ID 映射缓存：登记 external_id_mapping（market 域，公开解析缓存、
    # 无家庭字段），1111→1114（+3：含 2 行理由注释）。纯新表登记、无业务逻辑，
    # max_func/max_cc 未变（63/15）。按 --report 实测回写。
    # 2026-12-20 #3802 指数别名：登记 index_aliases（market 域，公开名录派生数据），
    # 1114→1115（+1，纯新表登记、无业务逻辑）；max_func/max_cc 未变（63/15）。
    # 2026-12-21 #3855 资产元数据：登记 asset_metadata / asset_metadata_groups /
    # asset_metadata_tags（user 域，业务键归属的标签/备注/分组/特别关注）。
    # 1115→1119（+4 = 3 行表名 + 1 行理由注释）：数据域硬规则要求「新增表必须先登记」，
    # 登记本身只能加行；纯新表、无业务逻辑，max_func/max_cc 未变（63/15）。
    # 2026-12-22（#1875）：再登记 convertible_bond_adjust_coverages（market 域，下修回填
    # 覆盖标记）→ 1119→1120（+1 行表名）；同 #3394 惯例，表域注册是新表唯一允许的既有
    # 文件增量，读/写逻辑全在新服务模块；max_func/max_cc 未变（63/15）。
    # 2026-12-22 经理评分：登记 manager_score / manager_score_history（market 域，公开市场
    # 参考数据、无家庭字段）→ 1120→1123（+2 行表名 + 1 行理由注释）；数据域硬规则要求新表
    # 必须登记，读/写/归一化逻辑全在新模块 services/manager/manager_score*.py；max_func/max_cc 未变。
    # 2026-12-23 P1：`fund_scale_history` 登记 market 域（3 行：键 + 注释）。
    # 2026-12-24 #4035 登记 stock_valuations 归 market 域（+1 行）。
    # 2026-12-24 #4037 登记 manager_say_do_cache 归 market 域 → 1137→1141（+1 行表名 + 3 行理由：
    # 为何不并进 manager_analysis_cache——那张表按本地数据指纹失效、本表按季报 TTL 失效）。
    # 表域注册是新表唯一允许的存量文件增量，读写/编排/structure 逻辑全在新模块
    # services/manager/manager_say_do.py（672 行 / max_func 65 / max_cc 18，走 NEW_FILE_LIMITS）；
    # max_func/max_cc 未变（63/15）。
    # 2026-12-25 #4082：DATA_DOMAIN_REGISTRY 登记 content_blob / blob_acl 两表
    # （全局 SHA-256 内容池与私有读 ACL，均属 user 域）1141→1143，纯注册类增长；
    # max_func / max_cc 未变。
    # 2026-12-25 #4083：再登记 user_storage_configs / research_material 两表（均属
    # user 域，BYO 授权与研究档案主记录）1143→1146（+2 表名 + 1 行理由注释）；
    # 纯注册类增长，max_func / max_cc 未变。
    # 2026-12-25 #4084：DATA_DOMAIN_REGISTRY 登记 research_snapshot 表
    # （append-only 认知快照、零存储状态列，属 user 域）1146→1147，纯注册类增长；
    # max_func / max_cc 未变。
    # 2026-12-27 rebase 合并两侧登记：#4144 登记 user_ima_target_kb 表（用户自选 IMA
    # 目标知识库，属 user 域）与经理评分批量预取登记 manager_score_fetch_state /
    # provider_daily_usage（均 market 域，公开市场数据无 user_id；读写逻辑全在新模块
    # services/manager/manager_score_prefetch.py 与 services/etf_connectors/usage_ledger.py）。
    # 纯注册类增长，按 --report 实测回写：lines 1152，max_func / max_cc 未变（63/15）。
    # 2026-12-27 #4148：DATA_DOMAIN_REGISTRY 登记 manager_narrative_cache 表
    # （判断层叙事缓存，无 user/family 字段，与 manager_analysis_cache 同属 market 域）
    # 1152→1155，纯注册类增长；max_func / max_cc 未变。
    # 2026-12-27 #4150：登记 manager_report_hotset（market）与 manager_report_task（user）
    # 两张新表，纯注册类增长 1155→1158；max_func / max_cc 未变。
    # 2026-12-27 #4157：登记 manager_decision_card_access 与 manager_decision_card_audit
    # 两张 user 域表（私人决策卡数据库授权与审核留痕），纯注册类增长 1158→1160。
    # 2026-12-27 #4168：登记 manager_report_snapshot（user 域报告交付快照），
    # 纯注册类增长 1160→1161；max_func / max_cc 未变。
    # 2026-12-29 #4197：登记经理职业生涯身份层 5 张新表（manager_persons / manager_stints /
    # manager_fund_history / manager_identity_candidates / manager_identity_audits，均 market 域，
    # 无 user_id/family_id），1161→1168（5 行表名 + 2 行理由注释）；max_func / max_cc 未变。
    # 2026-12-31 黑马候选池分批续跑：登记 blackhorse_candidate_runs（market 域，无家庭字段），
    # 1168→1170（1 行表名 + 1 行理由注释）；max_func / max_cc 未变。
    "backend/app/core/db_factory.py": {'lines': 1170, 'max_func': 63, 'max_cc': 15},
    "backend/app/core/db_utils.py": {'lines': 169, 'max_func': 53, 'max_cc': 8},
    "backend/app/core/decorators.py": {'lines': 39, 'max_func': 29, 'max_cc': 2},
    "backend/app/core/exceptions.py": {'lines': 135, 'max_func': 22, 'max_cc': 3},
    "backend/app/core/file_lock.py": {'lines': 63, 'max_func': 26, 'max_cc': 4},
    "backend/app/core/identity_duplicates.py": {'lines': 65, 'max_func': 22, 'max_cc': 10},
    "backend/app/core/instance_guard.py": {'lines': 259, 'max_func': 50, 'max_cc': 8},
    "backend/app/core/investment_tiers.py": {'lines': 154, 'max_func': 13, 'max_cc': 3},
    "backend/app/core/jitter.py": {'lines': 90, 'max_func': 15, 'max_cc': 4},
    "backend/app/core/logging_config.py": {'lines': 227, 'max_func': 55, 'max_cc': 8},
    "backend/app/core/markets.py": {'lines': 110, 'max_func': 11, 'max_cc': 4},
    "backend/app/core/migrations_positions_market.py": {'lines': 51, 'max_func': 15, 'max_cc': 5},
    # 2026-12-10 watchlist 一族（补列 / 唯一键两步升级 / venue 回填 / 名称快照 / 提醒索引）
    # 整体搬到 `core/migrations_watchlist.py`，本文件 3014→2525。归置不新增职责：
    # 语义与调用顺序都没变，`database.py` 改为从新模块导入。max_func/max_cc 未变（131/24）。
    # 2026-12-17 黑马候选表健康度补列迁移（+22 行，仅加列；max_func/max_cc 未变）。
    # 2026-12-18 ETF 批量入库：新增 migrate_index_valuation_htbr_columns（十列全可空），
    # 2547→2579。max_func/max_cc 未变。
    "backend/app/core/migrations.py": {'lines': 2579, 'max_func': 131, 'max_cc': 24},
    # 2026-12-29 #4197：`managers.person_id` 补列迁移独立成模块（migrations.py 冻结区不塞）。
    # 实测 {30, 9, 3}，远低于 NEW_FILE_LIMITS {800, 120, 20}；登记只为让「只减不增」立刻生效。
    "backend/app/core/migrations_manager_identity.py": {'lines': 29, 'max_func': 9, 'max_cc': 3},
    "backend/app/core/money.py": {'lines': 182, 'max_func': 16, 'max_cc': 4},
    # #875 周期报告：站内通知 category/source_type 收敛成枚举的真相源（新文件，core 层须冻结）。
    # 2026-12-01 策略状态跃迁预警：72→78（+6：STRATEGY_SIGNAL source_type 及枚举成员登记）。
    # 2026-12-27 #4150：新增 MANAGER_REPORT_READY 与 _manager_report_path 落地页，
    # 284→300（+16），纯契约登记；max_func / max_cc 未变。
    "backend/app/core/message_specs.py": {'lines': 300, 'max_func': 15, 'max_cc': 6},
    # 2026-12-27 #4150：新增 MANAGER_REPORT_READY source_type 并归入 REPORT 大类，
    # 82→85（+3），纯枚举登记；max_func / max_cc 未变。
    "backend/app/core/notification_categories.py": {'lines': 85, 'max_func': 6, 'max_cc': 3},
    "backend/app/core/ratelimit.py": {'lines': 51, 'max_func': 21, 'max_cc': 7},
    # 相对时间口径唯一定义处（D151）：resolve 纯函数 + PERIOD_KEYS/LABELS。
    "backend/app/core/relative_time.py": {'lines': 253, 'max_func': 63, 'max_cc': 19},
    "backend/app/core/request_context.py": {'lines': 32, 'max_func': 17, 'max_cc': 5},
    "backend/app/core/request_memo.py": {'lines': 57, 'max_func': 12, 'max_cc': 3},
    "backend/app/core/requests_patch.py": {'lines': 174, 'max_func': 33, 'max_cc': 6},
    "backend/app/core/retry.py": {'lines': 51, 'max_func': 26, 'max_cc': 5},
    "backend/app/core/schema_drift.py": {'lines': 167, 'max_func': 38, 'max_cc': 14},
    "backend/app/core/sensitive_word_guard.py": {'lines': 150, 'max_func': 26, 'max_cc': 9},
    "backend/app/core/supabase_admin.py": {'lines': 110, 'max_func': 32, 'max_cc': 6},
    # 2026-12-08 484→511（真实增长、非放宽阈值）：#3506 给 `symbol_identity` 的 venue 来源
    # 补一层「symbol 已落形态自证」（7 行 why 注释 + 1 行表达式）；#3508 收进
    # `EXCHANGE_PREFIXES` 与 `bare_code`（前缀元组散落 17 处、裸码抽取两处各写一行）。
    # max_func / max_cc 未动（新函数都短于既有最长函数）。
    # 2026-12-16 511→520（真实增长、非放宽阈值）：退市可转债 404xxx 归一特例
    # （搜特退债 404002 保留裸码 + CN_A/bond），derive_security_type 同步认 bond。
    # 2026-12-27 读侧候选身份枚举从 `symbol_utils.py` 拆出（`symbol_identity_candidates`）：
    # 原文件冻结在 538 行不动，候选枚举单列模块并首次登记基线（65 行 / max_func 29 / max_cc 9）。
    "backend/app/core/symbol_candidates.py": {'lines': 65, 'max_func': 29, 'max_cc': 9},
    # 2026-12-21 520→538（#1864）：`strip_exchange_prefix` 认 `OF.` / `OF` 前缀
    # （场外基金唯一剥离入口，此前只有三处各自 startswith('OF.') 而它不认）。
    # max_func 82 / max_cc 23 未动（--report 实测）。
    "backend/app/core/symbol_utils.py": {'lines': 538, 'max_func': 82, 'max_cc': 23},
    "backend/app/core/txn_identity.py": {"lines": 56, "max_func": 34, "max_cc": 2},
    # 2026-12-08 43→63（真实增长、非放宽阈值）：新增 `latest_weekday`——原来在
    # thermometer 两个模块各写一遍，且都用进程本地 `date.today()`（UTC 机器上
    # 08:00 前判错缓存新鲜度）。max_func / max_cc 未动。
    "backend/app/core/time_utils.py": {'lines': 63, 'max_func': 19, 'max_cc': 3},
    # 2026-12-12 #2139 按 `--report` **收紧**一项：max_func 34→33（`next_trading_day`
    # 去掉按 `delta_days*7` 预估覆盖的前置判定，改为循环内逐日判，函数变短）。
    # lines 保持 170（新增说明与删除的预估调用等量交换），max_cc 5 未动。
    "backend/app/core/trading_calendar.py": {'lines': 170, 'max_func': 33, 'max_cc': 5},
    "backend/app/core/utils.py": {'lines': 289, 'max_func': 24, 'max_cc': 7},
    "backend/app/core/v8_guard.py": {'lines': 339, 'max_func': 48, 'max_cc': 7},
    "backend/app/core/validation.py": {'lines': 52, 'max_func': 14, 'max_cc': 4},
    # 2026-12-08 195→272（真实增长、非放宽阈值）：收进 ETF/LOF 代码段定义
    # （`is_etf_code` / `is_lof_code` / `is_exchange_listed_fund_code`，ai_recognizer 与身份键
    # 共用一份）+ `venue_of_symbol_form`（身份键只读 symbol **已落形态**的前缀，与「猜交易所」
    # 严格区分）。同日移除 #3504 的 `compatible_venue`：fund+EXCHANGE 是合法的场内 LOF，
    # 不是矛盾（D165）。max_func / max_cc 未动。
    "backend/app/core/venues.py": {'lines': 272, 'max_func': 35, 'max_cc': 7},
}

# 冻结的 legacy 服务文件集（与 BASELINE 键完全一致，由 BASELINE 派生，见上方说明）。
LEGACY_SERVICES: frozenset[str] = frozenset(BASELINE)


def _rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def _cyclomatic_complexity(func_node: ast.AST) -> int:
    """McCabe 圈复杂度（按 AST 决策点计）：基础 1 + 各分支。

    计数对象：if / for / while / except 子句 / with / assert / 三元 / 布尔运算
    （`and`/`or` 每多一个操作数 +1）/ 推导式（每个 comprehension +1，其内每个 `if` 再 +1）。
    只数函数体内的决策点——嵌套函数 / 方法各自独立计数，取全局最大。
    """
    cc = 1
    for node in ast.walk(func_node):
        if isinstance(
            node,
            (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler,
             ast.With, ast.AsyncWith, ast.Assert, ast.IfExp),
        ):
            cc += 1
        elif isinstance(node, ast.BoolOp):
            cc += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            cc += 1 + len(node.ifs)
    return cc


def collect_metrics(path: Path) -> dict[str, int]:
    """AST 统计单个服务文件的三项指标（不用正则，避免注释 / 字符串误命中）。"""
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
    except SyntaxError as exc:  # pragma: no cover - 语法错误由 ruff/CI 先行拦截
        raise RuntimeError(f"{path}: 语法错误（{exc}）—— 请先过 ruff") from exc

    max_func = 0
    max_cc = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            max_func = max(max_func, span)
            max_cc = max(max_cc, _cyclomatic_complexity(node))

    return {
        "lines": source.count("\n") + (0 if source.endswith("\n") else 1),
        "max_func": max_func,
        "max_cc": max_cc,
    }


def _iter_modules() -> list[Path]:
    """扫描清单 = services/** + core/**（core 于 2026-11-21 并入，见 CORE_DIR 注释）。"""
    files: list[Path] = []
    for root in SCAN_DIRS:
        if root.is_dir():
            files.extend(root.rglob("*.py"))
    return sorted(files)


def _fmt(metrics: dict[str, int]) -> str:
    return " ".join(f"{k}={metrics[k]}" for k in ("lines", "max_func", "max_cc"))


def _report(services: list[Path]) -> int:
    print("# 当前指标（可直接粘贴为 BASELINE；键按路径字典序）")
    print("BASELINE: dict[str, dict[str, int]] = {")
    for path in services:
        print(f'    "{_rel(path)}": {collect_metrics(path)!r},')
    print("}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="services / core 层体量 / 复杂度软闸门")
    parser.add_argument(
        "--report", action="store_true", help="打印当前指标与可直接粘贴的基线"
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="打印每个文件的指标"
    )
    args = parser.parse_args(argv)

    services = _iter_modules()
    if not services:
        print(
            f"❌ 拿不到输入：未找到 {[d.name for d in SCAN_DIRS]} —— 本轮结论不可信，不得当成通过"
        )
        return 2

    if args.report:
        return _report(services)

    violations: list[tuple[str, str, int, int, bool]] = (
        []
    )  # (rel, metric, current, limit, is_baseline)
    seen: set[str] = set()
    measured: dict[str, dict[str, int]] = {}

    for path in services:
        rel = _rel(path)
        seen.add(rel)
        metrics = collect_metrics(path)
        measured[rel] = metrics
        is_legacy = rel in LEGACY_SERVICES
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
            # fat 条目也忽略（防 gaming：给新文件塞 800+ 行基线绕过新增上限）。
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
            "max_func": max((m["max_func"] for m in BASELINE.values()), default=0),
            "max_cc": max((m["max_cc"] for m in BASELINE.values()), default=0),
        }
        print(
            "OK: services / core 层体量 / 复杂度无新增（基线存量："
            f"{len(BASELINE) - len(stale)} 个文件 / {remaining['lines']} 行；"
            f"最长函数 ≤ {remaining['max_func']} 行 / 最高圈复杂度 ≤ {remaining['max_cc']}；只减不增）"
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
        "ERROR: services / core 层变厚 / 变复杂了——请把职责下沉或拆出子模块（视图/其它层复用 services 是合法边）\n"
        "       判据：services / core 层体量 / 复杂度软闸门（防 #2873 类上帝模块复发）\n"
        "       上限：新增文件 lines ≤ 800 / 最长函数 ≤ 120 / 圈复杂度 ≤ 20",
        file=sys.stderr,
    )
    for rel, metric, current, limit, is_baseline in violations:
        scope = "基线冻结（只减不增）" if is_baseline else f"新增上限 {limit}"
        print(f"  {rel}: {metric} = {current}（{scope}）", file=sys.stderr)
    print(
        "\n      缩小的正解是把职责下沉到更细的服务 / 子模块（services 内部互相调用是合法边）；\n"
        "      确因合并需要重取基线：python scripts/guard_service_size.py --report 并说明理由。",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
