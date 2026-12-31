# -*- coding: utf-8 -*-
"""每日调度器：调度时间默认值、常量与锁文件路径。"""

from pathlib import Path

DEFAULT_TIMEZONE = 'Asia/Shanghai'
# 温度计：集思录中位 PB / 韭圈儿 / 行业拥挤度盘后即出
DEFAULT_TEMPERATURE_CRON = '0 20 * * *'
# 基金净值：场外净值 19:00~24:00 陆续公布
DEFAULT_NAV_CRON = '30 21 * * *'
# 收盘估值定格（#2141）：工作日 15:15 / 19:15 / 21:15 三时点捕捉
# 收盘估值快照（源端净值公布后即清空 GSZ，错过即无意义）。
# 时点错开现有 17:10 / 17:30 / 18:00 / 18:20 / 20:00 / 21:00 /
# 21:30 / 21:45 / 22:00 / 22:15。
# ⚠️ 星期必须写 `mon-fri` 而不是数字：APScheduler 的 `day_of_week`
# 是 **0 = 周一**，与 crontab 的 0 = 周日相反——实测 `* * 1-5`
# 排出来的是周二~周六；`mon-fri` 是单条 cron 表达「工作日」
# 的唯一正确写法。
DEFAULT_VALUATION_CRON = '15 15,19,21 * * mon-fri'
# 预估→正式对照（#2142）：fund_nav 有 T-1 硬护栏（#824，丢弃 date >= today），
# day-D 官方净值最早 D+1 21:30 落库 ⇒ 对照排在其后：晚 22:30 对照当晚净值，
# 晨 08:30 兜底（休市日 catch-up、源延迟恢复）。零外部请求的纯 DB job。
DEFAULT_VALUATION_RECONCILE_CRON = '30 8,22 * * *'
# 净值缺失流水回填（pending_nav → 官方净值重算份额/成本）：与对照同吃 T-1 落库
# 节奏（#824，day-D 官方净值最早 D+1 21:30 落库），排在对照之后 5 分钟；
# 晨 08:35 兜底（休市日 catch-up、源延迟恢复）。纯 DB 零外部请求。
DEFAULT_NAV_BACKFILL_CRON = '35 8,22 * * *'
# 资产快照落账（#2132 / D63）：纯本地计算、零外部请求，但**时刻是硬约束**——
# 它要拍的是「当日收盘后的账面值」，所以必须晚于所有会改动账面值的 job：
#   fund_nav 21:30（当日净值）→ position_price 22:15（现价回写）→
#   nav_backfill 22:35（pending_nav 重算）→ orphan_backfill 23:30（孤儿流水挂回，
#   影响类现金与总资产）。
# 又**不能晚于 24:00**：跨零点落库会让 `snapshot_date` 变成次日，标签日与
# 「当刻状态」错位（那正是 D62 禁止的「标签非时点」）。
# 故取 23:45——排在当日最后一个落库类 job 之后，且不跨日。
DEFAULT_ASSET_SNAPSHOT_CRON = '45 23 * * *'
# 定期复盘报告（#875）：纯本地计算，但「就绪判定」要看最后交易日净值是否已落库
# （fund_nav 21:30），故排在净值落库之后 15 分钟。job 内幂等（已生成的期间跳过），
# 每日触发一次检查即可——周期结束（周末/月末/季末/年末）的那几天自然会命中就绪。
DEFAULT_PERIODIC_REVIEW_CRON = '45 21 * * *'
# 策略状态跃迁预警（#2225 P1）：**必须晚于当日所有净值类 job**（净值 21:30 / 现价 22:15 /
# 回填 22:35）——它判定的就是「按今天这份净值，某只标的是否跨进了减仓/离场区间」；
# 早了会用到昨天的净值（`as_of` 停在 T-1，跃迁要等到次日才提醒）。
# 又**必须早于资产快照 23:45**：快照锁「当日最终账面值」，而本 job 只读净值、不改账面值，
# 插在它前面既不影响口径，也不会让两条 job 抢同一个 DB 会话。
DEFAULT_SIGNAL_ALERT_CRON = '45 22 * * *'
# 国家队信号订阅：fundfof dashboard 为 T+1（收盘后生成），次日早间扫一次即可捕捉
# 新异动；排在晨间类 job 之间，错开净值梯队。零写账面值，只读订阅表 + 写通知。
DEFAULT_NT_SIGNAL_CRON = '50 8 * * *'
# 自选提醒扫描（到价 / 单日跌幅 / 回撤）：**必须晚于净值与现价落库**
# （fund_nav 21:30 → position_price 22:15），否则判的是昨天的价；又**早于资产快照 23:45**。
# 取 22:20，错开现有梯队（22:00 / 22:15 / 22:30 / 22:35 / 22:45）。
DEFAULT_WATCHLIST_ALERT_CRON = '20 22 * * *'
# 基金池优选榜单：源端为日更第三方榜单，晚间净值陆续落库后抓一次（21:50，错开 21:30
# fund_nav 与 22:00 投顾组合）；不逐标的，单次请求换全部 13 榜。休市日照跑——榜单本身
# 周末也可能更新，stale 交给读侧按 as_of 判断。
DEFAULT_FUND_LEADERBOARD_CRON = '50 21 * * *'
# 场内日线（#1104）：A 股 15:00 收盘，日线数据盘后发布（ETF 两源当日 K 线常要次日才齐，
# 由缺口回补在下一次运行时补齐）。**必须早于持仓现价回写**——后者读的就是这里落库的收盘价。
DEFAULT_PRICE_HISTORY_CRON = '30 17 * * *'
# 港股名录补录（纯本地零请求）：必须早于 price_history 17:30 —— price_history 按
# securities.symbol 查映射，港股没有名录记录就被静默跳过。17:00 跑，缺口当天即补。
DEFAULT_HK_SECURITY_CRON = '0 17 * * *'
# 持仓现价回写（#1104）：净值走 daily_worth、场内走 price_history，故**必须晚于两者**。
# 与投顾组合（22:00）错开 15 分钟，避免两个 job 同时抢同一个 DB 会话与磁盘。
DEFAULT_POSITION_PRICE_CRON = '15 22 * * *'
# 指数日线（#275 / #861）：本机调度原先**不含**本任务，index_daily 只在 CI / 手工
# `grab.*` 时更新——实测数据停在 2026-09-08（陈旧 23 天）。
# A 股 15:00 收盘、腾讯日线盘后即出，排在 17:30 场内日线之后、20:00 温度计之前：
# 与两者都无依赖关系，只是错开 DB 会话与外部请求窗口（同一出口同时打两路易成突发指纹）。
DEFAULT_INDEX_DAILY_CRON = '0 18 * * *'
# 万得系指数档案：**每月一次，不进每日**。发布机构/基期/基点几乎不变，成份数按季度
# 调样，日更等于每天打 18 次 Wind MCP 换同一批数据（额度是真实成本）。排在指数名录
# （每月 1 日 03:30）之后 5 分钟：名录重建新增/下架的万得码，下一次档案补取即覆盖。
# 月度触发日撞周末/节假日照跑（与 index_catalog 同口径，见 REST_DAY_JOB_NAMES）。
DEFAULT_INDEX_WIND_PROFILE_CRON = '35 3 1 * *'
# 指数名录（#3817）：**每月一次，不进每日**。名录是三源（新浪 / 中证 / 国证）+ 万得静态行
# 的整体重建，条目日变更量极小（新发指数按周/月出），每日跑等于每天打三次上游换同一批数据；
# 但「准静态」不等于「不用跑」——它此前只登记在 _NOT_SCHEDULED，结果三个月无人执行，
# 万得系 18 条静态名录（#2217）始终没进库，用户搜「万得全A」零命中。
# 选每月 1 日 03:30：与其它月度 job（基金风格箱 2 日 22:30 / 经理 1、4、7、10 月 02:05）错开，
# 且排在当日行情类 job 之前——名录是它们的引用基础。
DEFAULT_INDEX_CATALOG_CRON = '30 3 1 * *'
# 投顾组合：排在净值之后——且慢调仓快照带当日净值占比，且调仓多发生在盘后，
# 排在净值前会用到前一日口径。且慢官方调仓（`/alfa/v1/graphql`）由本 job 一并抓，
# 快照推导只作为计划型组合（`LONG_WIN` 等）的降级路径。
DEFAULT_ADVISOR_CRON = '0 22 * * *'
# 投顾组合净值序列：排在投顾快照之后（22:30）。两者都用且慢 MCP，错开半小时既避开
# 同一时段的会话/限流窗口，也保证序列里已包含当日净值（组合净值 T+1 发布，
# 若当日尚未发布，本 job 拉到的是上一交易日，属正常）。
DEFAULT_ADVISOR_NAV_CRON = '30 22 * * *'
# 基金持仓明细 + 行业配置（#870）：**每周一次，不进每日**。
# 持仓是季报数据，日变更量恒为 0——每日跑 133 只 × 2 次请求纯属浪费外部请求，
# 还叠加东财限流风险（#1403 的原始形态）。选周一 23:00：排在净值（21:30）与投顾
# （22:00）、持仓现价（22:15）之后，避开同一时段抢 DB 会话。
# ⚠️ 星期必须写 `mon` 而不是数字：APScheduler 的 `day_of_week` 是 **0 = 周一**，
# 与 crontab 的 0 = 周日**相反**——实测写 `* * 1` 排出来的是周二。
DEFAULT_FUND_HOLDING_CRON = '0 23 * * mon'
# #4066 后续：历史季报持仓 / 行业配置「只补缺期」低频任务，**每月 1 日 03:00**。
# 新季度的最新一期已由每周 fund_position 自动滚入；本 job 只补目标池里缺历史期次的基金
# （先查库判定缺期，无缺期零外部请求；只写两张明细表、不写 funds.equity_position）。
# 月度触发日撞周末/节假日需照跑（否则要等 2 个月），故登记 REST_DAY_JOB_NAMES。
DEFAULT_FUND_HISTORY_HOLDINGS_CRON = '0 3 1 * *'
# 基金风格箱（#2478）：**每月一次，不进每日**。
# 上游（韭圈儿 get-style-history）按月更新：月末点 + 当月最新点，日变更量为 0，
# 每日跑纯属浪费（同 fund_position 的季报逻辑，只是频率换成月）。
# 选每月 2 日 22:30：确保当月首个时点（上游约月中刷新）已被覆盖，且错开
# 22:00 advisor / 22:15 position_price 的窗口。job 内按复合键去重做增量，
# 漏跑的日子下次全量去重自愈（但断档时点永久缺失，见 job docstring）。
DEFAULT_FUND_STYLE_CRON = '30 22 2 * *'

# --- #1934：四个「已注册却从未被调度」的 job 的默认 cron ---
#
# 为什么现在才排期：它们都在编排器与全量执行计划里，却不在本机调度清单，
# 于是「看起来做了」但真库从未执行过（#1397 / #1400 / #1460 / #1179 的实证）。
# 时点全部**错开**现有 7 项（17:30 price_history / 18:00 index_daily / 20:00
# temperature / 21:30 fund_nav / 22:00 advisor / 22:15 position_price / 周一23:00
# fund_position），避免同时抢 DB 会话与上游限流。
#
# 17:10 探市快照：场内收盘后（15:00）尽早落库，让 overview 读库优先生效；
# 不联网（NullAdapter，只读已落库的指数/基金数据），无请求风暴风险。
DEFAULT_MARKET_ASSET_DAILY_CRON = '10 17 * * *'
# 18:40 行业 PB-ROE（#2481）：韭圈儿上游随收盘更新（ROE 为 TTM、PB 随价），
# 排在 index_valuation(18:20) 之后、temperature(20:00) 之前，错开同时段；
# 探市行业比较读库即回，上游侧只此一次请求/天。
DEFAULT_INDUSTRY_PBROE_CRON = '40 18 * * *'
# 18:20 指数估值：中证官方收盘后约 1 小时下发，排在 index_daily(18:00) 之后
# 拉当日日线，再取同日估值，避免拿到「昨日日线 + 今日估值」的错配口径。
DEFAULT_INDEX_VALUATION_CRON = '20 18 * * *'
DEFAULT_STOCK_VALUATION_CRON = '45 18 * * mon-fri'  # Wind 问句较慢（23 只约 53s），收盘后工作日跑
# ETF 数据连接器（工作日收盘后；分红是公告数据、周频足够）
DEFAULT_ETF_PCF_DAILY_CRON = '30 16 * * mon-fri'
DEFAULT_INDEX_EARNING_FORECAST_CRON = '0 18 * * sun'  # 周频，预测值不天天变
DEFAULT_FUND_RISK_EXT_CRON = '0 18 * * mon-fri'
DEFAULT_CAPITAL_FLOW_DAILY_CRON = '0 20 * * mon-fri'
DEFAULT_ETF_INDEX_VALUATION_CRON = '0 17 * * mon-fri'
DEFAULT_FUND_DIVIDEND_CRON = '0 9 * * 1'
# 21:00 可转债条款：集思录收盘后更新，排在 fund_nav(21:30) 之前，
# 让「强赎计数」与当日净值同晚就绪（#1393 的列依赖它）。
DEFAULT_CONVERTIBLE_BOND_CRON = '0 21 * * *'
# 21:45 分红送股：公告类，增量为主（按 import_hash 幂等去重），
# 排在 fund_nav 之后错峰。
DEFAULT_DIVIDEND_SPLIT_CRON = '45 21 * * *'
# 23:30 孤儿交易回填（#950）：纯本地查库、不联网，排在当日**最后一个**落库类 job
# （周一 23:00 fund_position）之后跑最保险——那时刻持仓与分红拆分行都已就位，
# 回填看到的是当天最终状态，不会因「持仓尚未建好」把本可挂上的流水留在孤儿态。
# 错开 30 分钟同样是为了不与fund_position 抢 DB 会话（与 position_price 的错峰同理）。
DEFAULT_ORPHAN_BACKFILL_CRON = '30 23 * * *'

# #3716：基金经理画像三项季度回填。错开在每季度首月（1/4/7/10 月）2 号凌晨依次跑：
# fund_manager（单次 HTTP 拿全市场经理档案）→ fund_scale（单次 HTTP 全市场规模）
# → manager_tenure（持仓∪自选池逐只 F10，限量）。选 2 号而非 1 号，给跨月/跨季
# 的源侧数据发布留一天缓冲；三项均登记进 REST_DAY_JOB_NAMES —— 季度触发日若撞
# 周末/节假日，skip_non_trading_day 会整日跳过，一年就漏掉一次，故必须休市照跑。
DEFAULT_FUND_MANAGER_CRON = '5 2 2 1,4,7,10 *'
DEFAULT_FUND_SCALE_CRON = '20 2 2 1,4,7,10 *'
# #3982：任期回填**每日**跑（其余两项仍季度）——基金经理变更事件的唯一判据就是
# `manager_tenures` 落没落库，季度刷新会让「换经理」晚 3 个月才被看见。仍按持仓∪自选限量。
DEFAULT_MANAGER_TENURE_CRON = '35 2 * * *'
# #3718：黑马候选池季度预计算，排在同一季度窗口最后（50 2 2 1,4,7,10 *），
# 让 #3716 的 fund_manager / fund_scale / manager_tenure 三项先把本地数据补齐；
# 候选粗筛读的就是 managers.sum_scale / appointment_date。休市照跑（理由见下）。
DEFAULT_BLACKHORSE_CANDIDATE_CRON = '50 2 2 1,4,7,10 *'
# 2026-12-27 经理评分批量预取：每日 02:10（错峰、与交易日无关），每人刷新间隔 30 天
# （月度滚动），单日最多 400 次调用、受 500/日整把 Key 配额台账约束（交互预留 100）。
DEFAULT_MANAGER_SCORE_PREFETCH_CRON = '10 2 * * *'
# #4150 经理深度报告热集：每周日 03:00 重算动态表并离线预生成叙事缓存（预算受限）
DEFAULT_MANAGER_REPORT_HOTSET_CRON = '0 3 * * 0'
# #1941：季频规模史（`fund_scale_history`）季度回填。**东财 F10 `gmbd` 一次请求给全史**，
# 但仍是逐只（持仓∪自选实测 ~240 只 ⇒ ≈2–4 分钟），故按目标池限量、不每日跑
# （季报数据一年只变 4 次）。取季度窗口最末（`50 2 2 1,4,7,10 *` 之后 `55`）：
# 让 #3716 三项先把「基金 / 经理 / 规模」的当期数据补齐，本 job 补时序；
# 也与 `fund_scale`（单次 HTTP 全市场规模，20 2 2）错开，不与它抢 DB 会话。
# 休市照跑（`REST_DAY_JOB_NAMES`）：季度窗口 3 个月才一次，撞周末整日跳过就再等 3 个月。
DEFAULT_FUND_SCALE_HISTORY_CRON = '55 2 2 1,4,7,10 *'

# backend/ 目录（app/services/scheduler/specs.py → parents[2]）
BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_LOCK_FILE = BACKEND_DIR / 'data' / 'daily_scheduler.lock'

# 启动补跑的默认延迟：给应用启动/重载让路，避免与启动期 IO 抢资源
DEFAULT_STARTUP_DELAY_SECONDS = 180
# 错过触发时刻的宽限：笔记本合盖过夜、早上唤醒时仍补上当天那一次；超过则跳过（下一天再来）
MISFIRE_GRACE_SECONDS = 6 * 3600
