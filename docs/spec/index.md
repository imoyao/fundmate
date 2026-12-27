---
title: 多多贝 项目规范体系（文档枢纽）
---

# 多多贝 项目规范体系（文档枢纽）

**版本**: v4.5.9
**最后更新**: 2026-08-01
**状态**: 原单一 `SPEC.md` 已于 2026-08-01 拆分为本多文件体系，`docs/spec/` 为项目唯一事实标准。

## 核心原则

本项目为**个人 / 家庭使用、云端权威 + 本地缓存、完全合规**的投资记账工具。

> **存储架构（2026-08-18 定稿）**：项目**架构必须上云**——核心账本（用户域）生产落 Supabase，市场数据（市场域）生产落 Turso；「永不上云」旧承诺已取消（D3，2026-08-07）。详见 `docs/dev/db-data-domain.md`。合规红线不变：严禁用户券商/平台持仓自动登录/爬取/同步、不荐股不跟单不预测。

## 文档定位

本目录（`docs/spec/`）取代原根目录 `SPEC.md`，作为项目**唯一事实标准**，所有开发必须严格遵守，禁止私自变更规则。

拆分目的：将「法律级硬约束」「随代码演进的中频内容」「易腐烂的进度 / 技术债 / 决策」分离，降低单文件维护负担、避免编辑事故（如曾出现的重复第 13 章编号错位）。

> 章节编号（如 §2.1、§5.7）沿用原 SPEC v4.5.x 体系，便于历史引用对齐。

## 文件导航

| 文件 | 职责 | 变更频率 | 约束级别 |
|------|------|---------|---------|
| [index.md](./index.md) | 本文档，导航与体系说明 | 低 | — |
| [conventions.md](./conventions.md) | 全局强制规范、UI 红线、编码守则、AI 约束 | 极低（冻结区） | 🔒 冻结 |
| [architecture.md](./architecture.md) | 项目概述、第三方数据适配层、高级能力、暗色模式、断点续传 | 中 | 硬约束 |
| [data-model.md](./data-model.md) | 核心数据模型完整规范 | 随代码演进 | 事实标准 |
| [api.md](./api.md) | 核心 API 端点清单 | 随代码演进 | 事实标准 |
| [frontend-ui.md](./frontend-ui.md) | 通用业务组件规范、前端区域布局与交互规范 | 随前端演进 | 硬约束 |
| [roadmap.md](./roadmap.md) | 四象限定义 + 里程碑映射 + issue 反链 | 低（导航层，不含进度） | 查「某编号对应哪张卡」 |
| [tech-debt.md](./tech-debt.md) | 技术债务历史归档（发现过程 / 决策依据 / 实测证据），状态已迁出 | 低 | 历史归档 |
| [tech-debt-register.toml](./tech-debt-register.toml) | 技术债务状态唯一权威（状态机 / 判据 / 复核日期） | 随状态变更 | CI 判定：`scripts/guard_tech_debt_register.py` |
| [decisions.md](./decisions.md) | 重要决策完整记录表 | append-only | 永久回溯 |
| [pricing-tier.md](./pricing-tier.md) | 付费/免费分层规范（判定准则、功能归属、双层估值开关、前端直连约束） | 低频 | 事实标准 |
| [data-strategy.md](./data-strategy.md) | 数据策略（L1~L4 分层、数据准入四问、表/列/job 准入细则） | 低频 | 硬约束 |
| [changelog.md](./changelog.md) | 版本更新记录与文档结束语 | 版本驱动 | 追溯 |

## 专题与子文档索引

上表列「体系级」核心文档；`docs/spec/` 下另有按主题成文的子文档，一并登记于本节。

> **维护规则（防孤儿文档）**：在 `docs/spec/` 下**新增或删除** `.md` 文件，必须同步更新本节——只落文件不登记，等同制造孤儿文档（2026-09-11 盘点发现 11 篇未登记，其中 1 篇全仓零引用）。登记时须注明**性质**（决定其约束力与是否会腐烂），不得只写文件名。

| 文档 | 职责 | 性质 |
|------|------|------|
| [importer-architecture.md](./importer-architecture.md) | 导入系统可扩展架构与社区贡献规范（导入类 issue 的「宪法」，解析器/持仓导入/去重/OCR 复用均须遵循） | 硬约束 |
| [frontend-naming.md](./frontend-naming.md) | 前端命名规范（`conventions.md` §2.7 的前端补充细则） | 事实标准 |
| [realtime-data-sources.md](./realtime-data-sources.md) | 自选/持仓**前端直连外部数据源**的权威归集（JSONP 源、字段约束）；与 `api.md`（后端自有端点）互补 | 事实标准 |
| [site-architecture-and-traffic-routing.md](./site-architecture-and-traffic-routing.md) | 站点架构与导流方案（域名/子站职责边界、身份互通、数据隔离） | 事实标准 |
| [frontend-naming-audit.md](./frontend-naming-audit.md) | 前端命名不规范点清单（执行层待办，只定位不即改） | 待办（易腐烂） |
| [integrations-plan.md](./integrations-plan.md) | 用户凭证与第三方集成规划（自持 API Key、加密存储、家庭共享、审计日志） | 规划基线（未实现） |
| [realtime-data-source-switching.md](./realtime-data-source-switching.md) | 多数据源切换与优选的设计参考（萃取自 jigu 复盘） | 参考（未实现） |
| [temperature-architecture-plan.md](./temperature-architecture-plan.md) | 温度模块 + 投资概览页的评估与排期（2026-08-02） | 排期（易腐烂） |
| [watchlist-column-defs.md](./watchlist-column-defs.md) | 自选表格 `columnDefs` 数据驱动设计（#995 前置，#990/#992/#993 的地基） | 设计依据 |
| [watchlist-category-views.md](./watchlist-category-views.md) | 自选页「品类视图统一表」：按品类重排默认列与列序、经理/基金/可转债核心指标口径、预留卡槽与批量补算（2026-12-23） | 设计依据 + 事实标准（列模板唯一真相源） |
| [launch-priority-baseline.md](./launch-priority-baseline.md) | 基础可用版上线优先级基线（四象限对齐） | 基线（易腐烂，待核实） |
| [ai-review.md](./ai-review.md) | AI 代码审查链路机制与配置事实（配置分层、配额截断、降噪结论、排障指引） | 事实标准（依据包源码实测） |
| [release-readiness.md](./release-readiness.md) | `dev → main` 发版判据：机械闸项、**语义闸中间态识别判据**、Closes 写法规则（base=main 时原生生效）、分叉修法 | 硬约束（发版前必读） |
| [cashflow-layers.md](./cashflow-layers.md) | 资金流水分层口径（L1 外部资金流 / L2 资产转换 / L3 收益实现 / L4 估值），净投入与现金残差定义、内部划转配对、账户口径与降级 | 事实标准（#2615 起 XIRR 与资金流动视图的唯一口径入口） |
| [net-worth-caliber.md](./net-worth-caliber.md) | 净资产口径（`net_worth`）与现金腿：账户 / 家庭净资产的**存量**定义、现金只存一处、`linked_cash_ledger_id` 只做展示、日历口径范围、历史余额回放与缺数据降级 | 事实标准（#3039 起收益日历分母与现金口径的唯一入口） |
| [data-refresh-inventory.md](./data-refresh-inventory.md) | 数据自动更新清单（各数据项的分层 / 来源 job / 建议频率 / 实测现状 / 调度缺口） | 事实标准（现状列易腐烂，引用前先重跑诊断） |
| [fund-risk-metrics.md](./fund-risk-metrics.md) | 基金风险收益指标调研（UI / UPI / 夏普 / 卡玛 / 波回比 / 拟涨幅的口径与参考源实证结论、我们的底数可行性、缺口与待决项） | 调研记录（**未实施**，易腐烂待核实） |
| [fund-risk-metrics.md](./fund-risk-metrics.md) | 基金风险收益指标调研（UI / UPI / 夏普 / 卡玛 / 波回比 / 拟涨幅的口径与参考源实证结论、我们的底数可行性、缺口与待决项） | 调研记录（**未实施**，易腐烂待核实） |
| [fund-nav-retention.md](./fund-nav-retention.md) | 基金净值数据保留期与瘦身（冷热分层保留：热集留全历史 / 冷集留 1 年；自算 vs 上游拉的承重关系；先补后清的执行顺序） | 数据策略决策（**已拍板**，现状数字易腐烂待核实） |
| [soft-banner.md](./soft-banner.md) | 「柔性提示条」（页面顶部非阻断警示）通用组件 `SoftBanner` 的 API、variant 色表、迁移映射与**未完成批次**（#2716；v1 实现已落地，§7 三项仍待做） | 设计依据 + 事实标准（迁移进度列易腐烂，引用前回 `origin/dev` 复核） |
| [account-detail-depth-analysis.md](./account-detail-depth-analysis.md) | 账户详情页「持仓集中度 / 行业分布」占位卡处置（#2739）：能力已上线的事实取证、四页面对照矩阵、独立冗余评估与方案对比（B′ 就地内嵌缺失两块 vs 入口卡 vs 删除 vs 照搬整页）；§11 记 #2943 账户级风格面板的价值判断（判定不做） | 历史记录（2026-12-16 IA 决策已取代：分析归复盘、详情瘦身为配置+深链；文首注明，按新边界看 `ledgerAnalysisBoundaryGuard.spec.ts`） |
| [account-detail-depth-analysis-eval.md](./account-detail-depth-analysis-eval.md) | 上述文档的证据附录：聚合页 / 账户详情页 / 组合详情页 / 复盘页的分析块对照矩阵与「同源组件 ≠ 功能冗余」的独立评估 | 事实标准（§1 是实现前快照，落地后状态见文末 §5；矩阵易腐烂，引用前回 `origin/dev` 复核） |
| [position-structure-view-by-ledger-type.md](./position-structure-view-by-ledger-type.md) | 持仓结构视角由账户类型（`ledger_type`）决定、不由用户切换：两个账户类型字段的职责边界、ETF 归权益侧与货基走类现金的口径细则、组合/家庭级为何保留切换 | 口径依据（**已实现**，§2 的字段选择与 §3 的实测数据是判据依据） |
| [agent-paradigm-selection.md](./agent-paradigm-selection.md) | 账本精灵推理范式选型（ReAct / Plan-and-Execute / Reflection + 不改范式第四方案）：第一性区分、12 条已验收约束盘点、决策树、代价对比与裁定留痕 | 选型分析（**已裁定，D115**；§1~§11 为判定依据，P&E 最小编排已落地，§13 记裁定与落地事实） |
| [agent-rebalance-reference-tool.md](./agent-rebalance-reference-tool.md) | 账本精灵「持仓再平衡参考」工具设计（#3049 Q3 专题）：只读计算型工具 `get_rebalance_reference` 的目标/边界/数据底座/计算逻辑/输出 schema/护栏集成点，与 P&E/A′ 正交 | 设计依据（**v1 + v2 已实施，D115**；§12 记 v1、§13 记 v2；行号绑定历史提交，引用前复核） |
| [manager-report-series.md](./manager-report-series.md) | 经理报告页图表序列端点契约（#4056）：与 `manager-deep-analysis` 的派生关系（不缓存、不扣额度）、请求参数、响应两态、累计净值/共同交易日对齐/异常点剔除口径 | 事实标准 |
| [manager-report-lm-contract.md](./manager-report-lm-contract.md) | 经理研究报告 LM 判断层输出契约（#4066 后续）：结构化 JSON v1、`fact_refs` 点分路径、质检三道（数字命中/自相矛盾/禁写措辞与可证伪条件）、缓存键含 `prompt_version`、按 `audience` 裁剪 `representative_products` | 契约 v1（2026-12-27） |
| [internal-index.md](./internal-index.md) | 内部资产 / 备忘索引（钩子清单） | 索引页（`srcExclude`，不参与构建） |

## 视觉设计语言（权威入口）

- 亮色模式：[`../../frontend/design.md`](../../frontend/design.md)（v2.3.2）
- 暗色模式：[`../../frontend/design.dark.md`](../../frontend/design.dark.md)（v1.4）

所有色彩、字阶、间距、token 以这两份为准；本体系仅记录与业务 / 技术架构有交集的强制决策。

## 冻结区说明

`conventions.md` 为 🔒 冻结区：其内的强制 / 红线 / 永久锁定类规则变更，须先在 `decisions.md` 记录决策，禁止随手修改。
