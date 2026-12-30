# xiaciyiding24 投资类 Skill 全景评估与集成意见

> 日期：2026-12-22　性质：**评估报告（只评估，不含实现代码）**
> 输入：[xiaciyiding24/fund-xray](https://github.com/xiaciyiding24/fund-xray) · [xiaciyiding24/xiaciyiding24](https://github.com/xiaciyiding24/xiaciyiding24)（29 Skill 合集）
> 关联 Issue：#1941（总评估）· #1942（基金证据卡）· #1943（结构体检）· #1944（指数/ETF/情景）· #1945（经理对比）· #1946（财报红旗）
> 评估基线：本仓 `frontend/src/views/product/detail.vue` / `ProductDetailSections.vue`、`backend/app/services/`、`backend/app/domains/products/views.py`

---

> 背景：用户反馈「现有基金详情页能力还不够」，并给出 [xiaciyiding24/fund-xray](https://github.com/xiaciyiding24/fund-xray) 与 29-Skill 合集 [xiaciyiding24/xiaciyiding24](https://github.com/xiaciyiding24/xiaciyiding24)。
> 本文是**只读评估 + 集成方案**，不含实现代码；目的是避免把十几个 Skill 逐个复制进 Agent 造成口径分裂。
> 评估基线：本仓 frontend/src/views/product/detail.vue + ProductDetailSections.vue + backend/app/services/ + domains/products/views.py。

## 0. 结论先行

1. **我们的基金详情页在「客观数据厚度」上并不弱，甚至强于 fund-xray**：区间收益、回撤/波动/夏普/索提诺/卡玛/溃疡指数、同类分位、基准 TE/IR/上下行捕获、风格箱+月度漂移、行业配置+持仓明细、重叠度、穿透、相关性、BIAS/VaR、账户级 XIRR 与行为画像、指数估值分位/拥挤度都已有确定性实现。
2. **真正缺的是「把已有事实组织成决策证据」的那一层**：统一的红旗信号清单、基准偏离三层拆解、持有成本折算、情景分布/定投回测、以及面向「买之前/持有中」的客观体检视角。fund-xray 的价值主要在**分析角度与阈值体系**，不在数据源。
3. **不建议逐个复制 12 个 Skill**（逐维度深度对比见 §3A）。它们各自带数据源、缓存、评分、免责声明与「买卖建议」措辞，直接塞进 Agent 会破坏本仓「数值由代码算、模型只选工具」「口径唯一」「不做投资建议」三条铁律。建议**只移植纯计算算法到后端一个聚合服务**，外部数据按需走既有 MCP 客户端且遵守 external-source-policy。
4. **合规边界必须保留**：fund-xray 的「清仓/换仓/加仓至 10%/强烈推荐」属于指令性投资建议，本仓不移植；只移植**事实信号 + 阈值 + 证据链 + 数据新鲜度**（与 docs/spec/agent-rebalance-reference-tool.md D112「客观参考，非投资建议」一致）。

---

## 1. 现有基金详情页能力基线（已具备）

| 能力 | 出口 / 实现 | 说明 |
| --- | --- | --- |
| 身份与资料 | ProductIdentityCard.vue、ProductFundSection.vue / services/fund/fund_profile.py | 净值/日涨跌/规模/仓位/经理/风险等级/晨星评级/申赎费率阶梯，按需建档 fund_profile_on_demand |
| 业绩与风险 | ProductPerformanceSection.vue / services/fund/fund_performance.py、fund_risk_metrics.py | 区间收益、最大回撤、年化波动、夏普/索提诺/卡玛/溃疡指数/UPI/胜率、当前回撤与熬坑天数 |
| 同类与基准 | services/fund/fund_risk_ranking.py、fund_benchmark.py | 同类分位、同类风险榜、类别→基准指数代理、年化超额/TE/IR/上下行捕获 |
| 行业与持仓 | ProductHoldingsSections.vue / services/fund/fund_holdings_detail.py | csrc/gics 分区行业配置、季报 top10 / 半年报 full 持仓明细、口径标签 |
| 风格与漂移 | ProductStyleSection.vue / services/fund/fund_style_service.py | 晨星式 8 分类风格箱、月度漂移信号、组合加权暴露 |
| 市场背景 | ProductMarketContextSection.vue | 行业分布 + 拥挤度 + 探市行业情绪下钻 |
| 账户级洞察 Pro | ProductProSection.vue / pro_insight.py、pro_risk.py、pro_allocation.py | XIRR、行为画像、BIAS、VaR、相关性；**pro_risk.py 明确 Phase 2 不含蒙特卡洛** |
| 组合结构 | holding_overlap.py、penetration.py、analytics/correlation.py | 持仓重叠（jaccard + weighted）、底层行业/个股穿透、净值相关性 |
| 事实体检 | domains/products/fund_checkup_views.py / services/fund/fund_checkup.py | 6 类事实异常标签（大仓位浮亏/浮亏拖累/回撤大/规模偏小/同类靠后/任期短），零外部请求 |
| 客观参考信号 | analytics/rebalance_reference_rules.py | 单标的占比、行业集中度、历史均值偏离、估值分位；明确不生成买卖建议 |
| 我的账户 | ProductPositionSection.vue、ProductTransactionSection.vue、ProductClearedSection.vue | 持仓成本/收益、交易流水、清仓轮次复盘 |

---

## 2. fund-xray 逐模块对比（分析角度评估）

| fund-xray 模块 | 我们现状 | 差距判定 | 建议 |
| --- | --- | --- | --- |
| 六维综合评分（业绩30/经理20/持仓15/基准偏离10/舆情10 − 红旗≤15，五档结论） | 无总分；有分项指标与同类分位、经理评分雷达（华泰 7 维 / 天天画像） | **角度有价值，结论形式不可直接用** | 不移植「强烈推荐/回避」档位；可移植「缺维度归一 + degraded 标注」的评分透明机制，改为**证据饱满度/信号密度** |
| 8 类红旗（RF1 经理180天变更、RF2 规模暴增、RF3 清盘<0.5亿、RF4 赎回难/净值异常、RF5 高TE+负IR漂移、RF6 内部/机构撤离、RF7 处罚/负面、RF8 长期跑输） | 只有体检 6 类事实标签，无结构化红旗清单与跟踪 | **P0 真实缺口** | 优先移植本地可算的 RF1/RF2/RF3/RF5/RF8（用 fund_managers/funds.scale/fund_benchmark/daily_worth 现算），RF4/RF6/RF7 依赖外部舆情/持有人结构，按数据可得性降级 |
| 基准偏离三层拆解（仓位偏离、CR10 集中度偏离、TE+IR） | 已有 TE/IR/上下行捕获；**无仓位偏离与 CR10 偏离**；基准按 fund_type 映射而非解析合同文本 | **P0/P1 角度缺口** | 补「实际股票仓位 vs 基准权益权重」「持仓 CR10 vs 宽基参考」两层；fund_benchmark.py 明确记载「合同基准自然语言解析不可靠」，故**不替换**类别代理，而是作为附加视角并列并标注两种口径 |
| 股吧持有人评价 + 媒体舆情情感/异常情绪 | 无 | **P1 数据缺口** | 若接，须走授权源 + MCP 客户端规范；不作为详情页首屏刚需 |
| 持有成本折算（年度持有成本、组合加权年化费率 bp、年费用拖累金额、赎回费档位、A/C 平衡点） | 有 `fee_rates.purchase/redeem` 原始阶梯，但未折算「实际付出」；**管理费/托管费/销售服务费未入库**（`Fund` 表无列、`fee_ratios` 只落申购/赎回；akshare `fetch_fund_detail` 返回 `management_fee` 但 job 丢弃；Wind 适配器可查管理/托管费，销售服务费来源未确认） | **P0 部分（赎回档 / A-C 平衡）/ P1 部分（年度持有成本需先补费率字段）** | 赎回费档与 A/C 平衡可用现有 purchase/redeem 计算；年度持有成本与组合加权费率须先新增管理/托管/销售服务费字段与同步，缺数如实降级 |
| 蒙特卡洛（20日块 Bootstrap → p5~p95 + 亏损概率） | 无（pro_risk.py 明确未含） | **P1 高价值、纯计算** | 移植块 Bootstrap 到 services/analytics/，复用 fetch_product_trend 同源序列，补「历史分布外推」口径提示 |
| 止盈策略 / 择时 / 定投回测（目标收益、移动止盈、估值分位、动量、体制过热 + 分批方案） | 有 BIAS 分档与再平衡客观参考；无完整多信号框架与定投回测 | **P1 角度缺口** | 只移植**客观信号**（是否触及目标/回撤/估值高位、定投 vs 一次性历史回测），输出「条件与事实」，不输出「分批卖出/买入指令」 |
| 调仓建议引擎（清仓/换仓/加减仓目标权重与金额、7天惩罚费、分批节奏） | 明确不做方向性建议（D112 / 护栏 B2） | **不移植（合规边界）** | 以 rebalance_reference_rules 为唯一出口扩展信号，不新增买卖动作 |
| 持仓盈亏与平台收益交叉校验 | 账户级 XIRR/持有收益已有；「平台收益 vs 重算」校验无 | **P1 小缺口** | 可在导入/AI 记账侧做校验，详情页非必需 |
| 组合历史快照与权重漂移 | 有持仓快照/交易时间线；详情页无「权重漂移」直观出口 | **P2** | 复用现有快照，增加权重漂移视图 |
| 上传持仓 OCR / 六格式报告 / 知识库 / 36 MCP 工具 | 已有 AI 记账（截图/自然语言→交易草稿，人工确认）、报告/导出与 MCP 基础 | **能力重叠，不重复建** | 不引入第二套上传与知识库链路 |

---

## 3. xiaciyiding24/xiaciyiding24 投资类 Skill 全景与集成方式

合集共 29 个 Skill；与投资/理财直接相关的 10 个（01 分类）+ 2 个数据与舆情周边（02 分类）逐一评估：

| Skill | 核心能力 | 与我们的关系 | 集成方式 |
| --- | --- | --- | --- |
| **fund-xray** | 单基金 360° 评分 + 8 红旗 + 调仓/止盈/费用/定投 | **主参考** | §2 逐项移植纯算法，不复制脚本与数据源 |
| **fund-portfolio-checkup** | 集中度/HHI/有效基金数、**同一经理或同一管理人「同源集中」**、穿透股债暴露、重仓重叠、跨基金主题集中、波动率与费率拖累、红黄绿评分 | 我们已有 holding_overlap/penetration/pro_allocation，**缺「同源集中」与「穿透主题集中」及阈值诊断** | **移植指标定义**（references/metrics-and-thresholds.md）到组合体检/资产全景，不跑 Node 脚本 |
| **index-advisor** | 264 指数+1644 ETF：估值分位/ERP、三因子预期收益、Monte Carlo、跟踪偏离三层、ETF 折溢价与流动性、同指数选基、A/C 平衡、估值分位定投回测、核心卫星方案 | 我们已有指数估值分位、ETF 对比与规模费率；**缺预期收益/MC/定投回测/折溢价/联接 A-C** | **移植纯计算模块**（quant_montecarlo、quant_backtest、etf_feeder.ac_balance、strat_signal 客观部分）；预期收益含预测假设，仅作参考区间且须标注 |
| **licai-guardian** | 27 条销售话术红旗、基金 5 红 7 黄旗、经理背调、**三笔账（最坏账/流动性账/成本账）**、A/C 临界、风险画像 | 与详情页「买之前先看」互补，**「三笔账」与「话术红旗」最贴合我们的 Agent 对话场景** | 移植规则表与「三笔账」计算；27 条话术红旗作为账本精灵的防坑引用知识，不进详情页数值区 |
| **skill-my-fund-manager** | 99 位经理画像 + 4,418 人索引、风格蒸馏、季报观点、经理对比、业绩归因 | 我们有 manager_profile/manager_score/tenure_overview；缺**风格蒸馏与经理横向对比**的内容层 | 仅借鉴维度与对比结构；种子画像不是实时持仓，且第一人称模拟**不得冒充本人观点**，不直接引入 |
| **cn-financial-scraper** | 60+ 财经媒体舆情、2334 机构名单、A 股公告研报、115 MCP 工具 | 唯一能补「舆情/公告」外部信号的候选 | **默认不接**：需先按 external-source-policy 确认授权与源白名单；若接，走现有 MCP 客户端 + TTL 缓存 + age_note + 一键关停，不内嵌爬取脚本 |
| **negative-sentiment-monitor** | 45 采集位负面舆情 + 投诉草稿 | 面向消费维权，与基金详情页弱相关 | **不接** |
| **stock-researcher** / **stock-valuation-screener** / **report-analyst** | 个股多源投研、A 股估值偏离扫描、上市公司财报五维评分与财务红旗 | 可用于详情页「穿透后重仓股」的二期点缀（重仓股估值/财务红旗） | **二期评估**，不进一期主轴，避免详情页从「基金维度」漂移成「行情终端」 |
| **gold-advisor** | 黄金多资产八因子预测 | 非基金详情页主轴 | **不接**（黄金 ETF 可在资产层单点评估） |
| **skill-ssq-predictor** | 双色球预测 | 无关 | **不接** |

---

## 3A. 逐维度深度对比（按用户反馈补充：基金经理 / 持仓结构体检 / 组合 / 指数 / A 股估值 / 定期报告）

> 上一版偏重基金单基维度。以下按 **xiaciyiding24/xiaciyiding24 全部投资类 Skill** 逐一与我们现有代码做事实比对，明确「已有 / 缺口 / 不接」。

### 3A.1 基金经理分析：skill-my-fund-manager vs 我们 —— **数值层我们更强，缺横向对比与观点档案**

| 维度 | skill-my-fund-manager | 我们已有（代码证据） | 判定 |
| --- | --- | --- | --- |
| 经理档案与任期 | 99 位知名经理种子画像 + 4,418 人公募索引、名单上限 100 | `services/manager/manager_profile.py`（身份/公司/规模/任职回报/在管列表）、`manager_tenure_overlay.py`（多段任期）、`manager_profile_on_demand.py` | 我们覆盖全量且可按需建档；对方种子库是静态画像 |
| 评分 / 画像 | 4 维能力评分（选股35/择时25/风控20/稳定20）、简化 Brinson 归因、6 维风格雷达、KMeans 聚类、风格漂移（欧氏阈值15） | `manager_score.py` + `manager_score_sources.py`（华泰柏瑞恒生聚源 7 维雷达 + 天天基金画像，走**用户自己的通道**、快照持久化+历史）；`manager_style.py`（3 维可复算风格标签，全库分位标定，数据不足回空） | **不移植**：对方能力评分与归因含硬编码行业收益率近似（`performance_attribution.py` 的 `INDUSTRY_BENCHMARK` 写死「科技 8.0」等），且 SKILL.md 自承集中度/换手分支混用 `total_ratio` 存在口径失真；我们精度与口径纪律更高 |
| 代表作与重仓 | 实时抓取十大重仓、季度调仓快照 | `representative_fund.py`（唯一代表作选择逻辑，三处复用）+ `manager_holdings.py`（代表作前十大，与 `penetration` 同源口径） | 我们已闭环 |
| **经理横向对比** | 2–4 位经理并排：风格 DNA、区间业绩、重仓股重叠度、风险、规模资历 | 仅有 1:1 基金对比 `fund_compare.py`，**无经理间对比** | **真实缺口（P1）**，可复用 `fund_compare` 与 `holding_overlap` 口径做 2–4 位经理对比 |
| **季报观点 / 投资框架内容层** | 99 位画像含选股标准、组合构建、风控框架、标志性话术；Sub-H~O 玩法、言论指纹、观点时序 | 无 | **可选缺口（P2）**：只可作为「公开资料提炼」的引用知识，明确标注「知识库画像 ≠ 实时持仓」、第一人称模拟**不代表本人观点** |
| 风格漂移 | 经理级风格漂移检测 | 仅基金级风格箱月度漂移 `fund_style_service.py` | 可在经理维度复用基金风格箱序列聚合，无需引入对方算法 |

### 3A.2 基金持仓结构体检 / 组合分析：fund-portfolio-checkup vs 我们 —— **重叠度/穿透我们更严谨，缺「同源集中」与「穿透主题集中」**

| 维度 | fund-portfolio-checkup | 我们已有（代码证据） | 判定 |
| --- | --- | --- | --- |
| 集中度 | 单只最大权重、前三、HHI、有效基金数 | `analytics/rebalance_reference_rules.py`（单标的占比 20/35% 关注/警示）、`summary_service` 分布 | 部分已有，HHI/有效基金数可在组合体检补 |
| **同源集中（经理 / 管理人）** | 按 `managerName` 合计 >40% 红 / >25% 黄；按 `company` 合计 >60% 红 / >40% 黄 | **无**：`fund_managers` 与 `funds.company_id` 都在，但组合层未做分组汇总 | **P0 真实缺口**，零新数据源，直接补 |
| 穿透股债暴露 | `Σ w_i × equityRatio_i` vs 风险偏好目标区间（保守20–40 / 平衡40–65 / 进取65–90） | `penetration.py` 有底层行业/个股穿透，`funds.equity_position` 有股票占净值比，但未做「组合加权权益暴露 vs 风险偏好」诊断 | **P1 缺口** |
| 基金间重仓重叠 | `Σ min(hA, hB)` 两两重叠 | `holding_overlap.py`：jaccard + weighted_overlap + 重叠金额（分）+ **A/C 份额重复识别** + `holding_basis` 不混算 + 分级 | **我们更严谨，不移植** |
| 穿透个股暴露 | `Σ w_i × h_ik`，>10% 红 / >6% 黄 | `penetration.py` 已出底层个股层，且有覆盖率硬上限与未穿透 `reason`、不归一化到 100% | 已有底座，补阈值诊断即可 |
| **跨基金主题集中** | 把重仓股映射到主题（白酒/半导体…），按穿透汇总主题暴露 >40% 红 / >25% 黄；披露 `unlabeled` | **无**：个股层有、已有申万一级行业映射（`security_industry_maps`），但无「股票→主题」映射与跨基金主题汇总；且对方口径也要求 Agent/人工回填 `stockThemes`，本身不是全自动 | **角度有价值，但不是零成本**：主题映射需确定性来源（先用申万二级/三级或自建主题表）；不能把 Agent 语义映射当数值口径 |
| 组合波动率 | nav-correlation；缺序列时用 `assumed-correlation`（同类 0.8 / 跨类 0.2）与类别默认波动率 | `analytics/correlation.py` + `pro_allocation.py`（60 个同期交易日门槛、零方差降级），不做假设填充 | **明确拒绝假设值**：`assumed-correlation` 撞本仓「不补 0、不近似」纪律 |
| 费率拖累 | `Σ w_i × (管理费+托管费)`，>1.5% 红 / >1.0% 黄 | 有 `fee_rates` 阶梯但未折算（见 §2 P0-3） | 合并进「持有成本账」 |
| 红黄绿评分 | 红 −15、黄 −5（黄封顶 25 防同源风险重复扣分）→ A/B/C/D | 有 `fund_checkup` 事实标签，无组合级结构化清单与评分 | **黄项封顶 25 与去重思路值得借鉴**；评分只作「结构偏离阈值诊断」，不得转成收益预期或买卖建议 |

### 3A.3 指数分析与指数投资量化顾问：index-advisor vs 我们 —— **数据底座我们更扎实，缺衍生策略层**

| 维度 | index-advisor | 我们已有（代码证据） | 判定 |
| --- | --- | --- | --- |
| 指数名录 / 日线 | 264 指数 + 1644 ETF 目录 | `index_catalog_api.py`（4.2k 名录 + 行情码）、`index_daily_on_demand.py`（用户选中才按需回填）、`index_metrics.py`（中证官网 + 国证两路日线/十大权重） | 我们覆盖更广且遵守「用户触达范围」红线 |
| 估值分位 | 乐咕 21 年全历史 + 蛋卷快照双源 | `index_profile.py` + `index_percentile.py` + `index_valuation_lookup.py` + `index_valuation_pool.py`：中证官方优先、Wind 逐字段回落、乐咕月频**近 5 年窗口**现算、方向硬约束、0 值按缺失、目标池严格限于用户触达 | 口径各有取舍：我们 5 年窗口是 #1407 拍板口径，对方支持更长历史窗口；可考虑「窗口可选」扩展，不改默认口径 |
| **ERP 股债性价比** | 1/PE − 10Y 国债，历史分位按月对齐 | 无 | **P1 缺口**（纯计算，可复用 `index_valuation_baselines`） |
| **成份股质量** | CR5/10/20 + HHI + 前 20 大权重加权 ROE/净利增速 | 有 `index_metrics` 十大权重，但无 CR/HHI 与基本面加权 | **P2 缺口**（依赖财报数据，与 3A.5 联动） |
| **Bogle 三因子预期收益** | 股息率 + 盈利增长×0.7 收缩 + 估值回归三情景 | 无 | **P2**：只做带假设与 caveats 的客观区间，不给目标价 |
| **跟踪偏离三层拆解** | 费率拖累 / 残差 / 折溢价扰动；TE 净值+场内价双轨 | `etf_compare.py` + `etf_scale_fee.py`（跟踪差、规模、费率，沪深交易所官方源）；有基准 TE/IR 但**无 ETF 偏离三层拆解** | **P1 缺口**，纯计算 |
| **ETF 折溢价 / 流动性 / 同指数选基评分** | 折溢价率、成交额、规模≥2亿硬门槛 + TE/费率/规模/流动性加权评分 | 有成交额与规模费率展示，无折溢价与选基评分 | **P1/P2**：评分只作「客观对比排序」，不输出「买哪只」 |
| **联接基金 A/C 平衡与联接层损耗** | `t* = 折后申购费 / 销售服务费`、联接 vs ETF 年化损耗 | 有 `fee_rates` 原始阶梯，无 A/C 平衡与联接层损耗 | 合并进 §2 P0-3「持有成本账」 |
| **估值分位定投回测** | 扩展窗口分位档位倍数（防未来函数），对比定额 | 无 | **P1 缺口**（与 §2 定投信号合并） |
| 核心卫星方案 / 账户分流 | 风险档 → 股债金比例 + 核心卫星 + 有/无股票账户分流 | 有 `allocation_breakdown.py` 五笔钱配置与 `strategy_engine`，但无「按账户类型生成标的方案」 | **不接**：属配置建议/投顾范畴，撞合规边界 |

### 3A.4 A 股估值：stock-valuation-screener vs 我们 —— **后端已有接口但未产品化，不集成**

- **我们已有（后端）**：`GET /api/stocks/valuation/`（`services/stock/stock_valuation_service.py` + `adapters/wind_stock_valuation.py`）给出 **PE/PB 当前值 + 近 5 年历史分位**；Wind 股票域固定问句经真机验证、3 只/批、超界拒收、不落库、需用户配置 Wind Token；目标池严格限定 `active 持仓 ∪ 自选`（`conventions.md` §16.2 要求抓取目标池必须来自用户触达范围或核心池，禁止空 targets 静默退化为全库）。`strategy_engine/strategies/value_investing.py` 已用估值分位 30/70 档做信号。
- **关键限制**：复核发现该端点目前**没有前端页面或 Agent 工具消费**（仅 API + 测试存在），属于「能力已建但未产品化」；不能直接说成「A 股估值页面已有」。
- **对方多做**：全市场扫描、6 类估值偏离（多倍数 / 历史 PE 中位数×EPS 与两阶段 DDM 简化估值 / 价值陷阱过滤、同板块相对低估、历史分位、舆情事件、ETF 折溢价、高股息）、四件套研报与命中跟踪闭环。
- **结论**：**估值计算能力后端已有，不集成 screener**；不做全市场扫描是有意的合规与成本边界，不是缺口。若后续要产品化，优先把现有 `/api/stocks/valuation/` 接到股票详情/自选，并只在用户触达股票上扩 PEG / 股息率 / ROE 与增速过滤。

### 3A.5 上市公司定期报告解读：report-analyst vs 我们 —— **确实没有，但属二期**

- **对方**：三大报表 + 主要指标 + 业绩预告/快报 + 公告链接 + 新闻舆情；30+ 财务指标（营收/归母/扣非/毛利率/ROE/杜邦/周转/净现比/FCF）；纵向同比环比/CAGR/异动雷达；横向同业分位；五维 0–100 评分（盈利30/成长25/偿债15/营运15/现金流15）+ A+~D；财务红旗（经营现金流连续为负、净现比背离、应收/存货异常、商誉过高、非标审计、分红）；六格式导出 + 11 类知识库 + 批量与历史。
- **我们现状**：只有个股估值分位、个股资料/行情与持仓穿透，**无三大报表入库、无财务指标计算、无财报评分/财务红旗、无财报事件提醒**（`docs/working-notes/product-roadmap-audit-2026-08-09.md` 已将「重大事件提醒（除权除息/财报）」记为 ❌，#883 仍在看板 Todo）。
- **结论**：**确实缺失**，但它是「上市公司基本面」维度，不是基金详情页主轴。建议**二期**以「持仓穿透后的重仓股 / 自选 A 股」为入口，移植最有价值的**财务红旗与关键指标**（现金流背离、应收存货异常、商誉/非标审计、ROE/增速/净现比），与 3A.3 的成份股质量共用一套财报底座；**不移植**六格式报告/11 类知识库/批量排行（与宿主重复），且严格复用用户触达范围与确定性取数纪律。

---


## 4. 建议落地：一个「基金诊断」聚合服务，而不是 N 个 Skill

### 4.1 架构原则
- **一个入口、一份口径**：在 backend/app/services/ 新增基金诊断聚合（或扩展 pro_insight 契约），只从本仓既有真相源取数：fund_risk_metrics / fund_performance / fund_benchmark / fund_holdings_detail / fund_style_exposures / fund_profile.fee_rates / positions + transactions / index_valuation_baselines。**不新增第二套抓取、缓存或评分库**。
- **工具不膨胀**：在 Agent 现有 9 个只读工具之上**只加 1 个** get_fund_diagnosis（带排他描述「何时用/何时不用」），避免重演工具变多导致误选的问题（D118 及工具可见性治理）。
- **外部数据走既有 MCP 客户端**：舆情/公告等确有需求时按 docs/working-notes/external-source-policy-2026-09-30.md 先过授权审查，再接入 services/mcp/，带来源标注、新鲜度与关停开关。
- **合规输出**：只输出 flags / deviations / cost_impact / scenario / evidence，每块带 available / reason / source / as_of / age_note，缺失一律 null 不补 0；固定「客观参考，非投资建议」，禁止「买入/卖出/强烈推荐/目标价」。

### 4.2 分期建议

**P0 · 零新数据源、直接复用现有表**
1. **红旗信号清单（8 大类 / 含 RF1b 共 9 条 → 本地可算 5+）**：经理 180 天变更、规模迷你/暴增、高 TE + 负 IR 风格漂移、长期跑输基准、成立不足 1 年；与 fund_checkup 的既有事实标签建立映射表，避免同页两套说法。
2. **基准偏离三层拆解**：在现有 FundBenchmark 上增补 position_deviation（股票占净值 vs 基准权益权重，复用 funds.equity_position）与 concentration_deviation（CR10 vs 宽基参考），明确与「类别代理基准」并列标注。
3. **持有成本账**：赎回费档位（含 7 天惩罚提醒）与 A/C 份额平衡天数可先用现有 `purchase/redeem` 阶梯；单只年度持有成本、组合加权年化费率(bp)、年费用拖累金额需先补管理费/托管费/销售服务费字段与同步（当前库内没有），缺数逐项 null。

**P1 · 纯计算移植，复用既有净值序列**
4. **块 Bootstrap 情景分布**：20 日块重采样输出 p5~p95 与亏损概率，挂进 pro_risk（填补其注释中明确的 Phase 2 缺口）。
5. **定投/止盈客观信号与回测**：估值分位档位、动量、回撤位置、目标收益/移动止盈触发事实、定投 vs 一次性历史回测；只给事实与条件，不给动作指令。
6. **组合「同源集中」与「穿透主题集中」**：复用 fund_managers 与 holding_overlap/penetration，输出同一经理/管理人合计权重、穿透后单一主题暴露与覆盖率下限提示。

**P2 · 需外部数据或跨页改造**
7. 舆情/公告情感信号（先过授权审查）；组合历史快照权重漂移在详情页的可视出口；底层重仓股估值/财务红旗（引用 stock-researcher / report-analyst 维度）。

### 4.3 详情页信息架构建议

> **2026-12-23 修订（D194）**：owner 要求「基金体检放到付费框、能力再扩大一下」——该卡不再挂公共区块 `nav-diagnosis`，迁入「高级洞察 Pro」成为模块 `diagnosis`（权益位 `pro-diagnosis`，端点 `/api/products/pro-diagnosis/`），顺序仍是 红旗 → 偏离拆解 → 费用账 → 情景分布；未开通家庭看到权益未开通态。

在「高级洞察 Pro」内承载**「基金体检 / 证据卡」**（顺序：红旗 → 偏离拆解 → 费用账 → 情景分布），与 ProductSignalSection、fund_checkup 共用同一标签词表；不新增 13-tab 平铺，守住宿主现有的「表现 → 归因 → 风险 → 配置」动线。

---

## 5. 验收标准

- 诊断接口四块（flags / deviations / cost_impact / scenario）均带 available / reason / source / as_of / age_note；缺数不补 0、不静默降级为「健康」。
- **同源一致性**：诊断输出的夏普、TE、IR、最大回撤与 /api/products/fund-performance/ 完全相同（0 误差），不许出现第二套日收益算法。
- 新增服务满足 scripts/guard_service_size.py 基线；纯函数单测覆盖阈值边界与缺数降级；文案通过 scripts/guard_user_facing_copy.py 与 Agent 护栏 B2（无指令性措辞、无接口路径）。
- 与 fund_checkup 的标签映射有单测锁定，避免同一基金在自选页与详情页出现互相矛盾的结论。
- 不新增外部抓取链路；若未来引入舆情源，必须先有授权结论与 external-source-policy 合规记录。

## 6. 参考链接

- [xiaciyiding24/fund-xray](https://github.com/xiaciyiding24/fund-xray)（SKILL.md、references/scoring_system.md、scripts/single_redflag.py、single_benchmark.py、portfolio_cost.py、quant_advanced.py）
- [xiaciyiding24/xiaciyiding24](https://github.com/xiaciyiding24/xiaciyiding24)（29 Skill 合集，01 投研与理财 10 个）
- 仓内：frontend/src/views/product/components/ProductDetailSections.vue、docs/spec/agent-rebalance-reference-tool.md、docs/working-notes/external-source-policy-2026-09-30.md、docs/working-notes/fund-detail-second-expansion-2026-10-10.md

## 7. 评估意见（Owner 决策参考）

### 7.1 总体判断

**这组 Skill 值得吸收的是「分析角度与阈值体系」，不是「代码与数据源」。**

把 29 个 Skill 按与宿主的关系分四档，结论非常清晰：

| 档位 | Skill | 处理方式 |
| --- | --- | --- |
| A · 角度值得补、算法可移植 | fund-xray、fund-portfolio-checkup、index-advisor、licai-guardian | 只移植纯计算与阈值，收口到后端一个聚合服务 |
| B · 维度值得借鉴、数值不移植 | skill-my-fund-manager | 仅补「经理横向对比」「公开资料观点档案」；自算评分/归因精度低于我方 |
| C · 已有基础能力，不集成 | stock-valuation-screener（A 股估值）、stock-researcher | 我方已有 PE/PB 现值+近 5 年分位与用户触达红线；全市场扫描是有意边界 |
| D · 确实缺失但属二期 | report-analyst（定期报告解读） | 二期以穿透重仓股/自选 A 股为入口，只移植财务红旗与关键指标 |
| E · 不接 | cn-financial-scraper（默认）、negative-sentiment-monitor、gold-advisor、skill-ssq-predictor | 授权/相关性不足 |

### 7.2 为什么不建议「逐个复制/统一挂载」

1. **口径分裂风险**：每个 Skill 自带取数、缓存、评分、免责声明和默认阈值；同时挂在 Agent 里会出现「同一只基金在两个 Skill 里夏普/评分不同」且无法追溯，直接违反本仓「数值由代码算、模型只选工具」「口径唯一」两条铁律。
2. **精度未必更高**：`skill-my-fund-manager` 的能力评分与简化 Brinson 归因含硬编码行业收益率；`fund-portfolio-checkup` 的 `assumed-correlation` 用同类 0.8 / 跨类 0.2 假设填充；`stock-valuation-screener` 的 DCF 是 `intrinsic_margin_pct` 代理。这些在我方真实库与确定性口径面前是**降级而非升级**。
3. **合规边界冲突**：fund-xray 的「清仓/换仓/强烈推荐」、index-advisor 的核心卫星配置方案、licai-guardian 的推荐池，均属指令性投资建议，撞 D112「客观参考，非投资建议」与 Agent 护栏 B2。
4. **工程重复**：六格式报告、11 类知识库、持仓上传 OCR、MCP Server 在本仓都已有对应实现，再引一套只会增加维护面。

### 7.3 建议的落地顺序（按投入产出比）

| 优先级 | Issue | 内容 | 为什么先做 |
| --- | --- | --- | --- |
| P0 | #1942 | 红旗信号清单 + 基准偏离三层拆解 + 持有成本账（**2026-12-23 已落地并迁入 Pro 付费框，见 D194；情景分布随同批上线**） | 红旗与偏离拆解零新数据源；持有成本账中赎回档/A-C 可用现有阶梯，年度费率部分需先补管理/托管/销售服务费字段（见复核记录 §8） |
| P0 | #1943 | 同源集中 + 跨基金穿透主题集中 + 穿透股债暴露 | 组合层最有解释力的两个盲区（「以为分散、实则同经理/同赛道」），零新数据源 |
| P1 | #1944 | ERP + 跟踪偏离三层 + 块 Bootstrap + 定投回测 + A/C 平衡 | 纯计算移植，复用既有净值/估值序列，填补 `pro_risk` 明确的 Phase 2 缺口 |
| P1 | #1945 | 2–4 位经理横向对比 + 经理级风格漂移 | 复用 `manager_style` / `manager_score` / `holding_overlap`，无新口径 |
| P2 | #1946 | 上市公司财报红旗与关键指标底座 | 确实没有，但需财报取数与入库，且非基金详情页主轴，与 #883 联动推进 |

### 7.4 不可妥协的四条边界

- **一个入口、一份口径**：诊断能力收口到后端聚合服务 + 1 个只读工具，不把 12 个 Skill 塞进 Agent；
- **用户触达范围**：指数/个股估值与财报延续 `conventions.md` §16.2，禁止空池退化成全市场扫描；
- **缺数诚实降级**：每块带 `available / reason / source / as_of / age_note`，缺值 `null`，不补 0、不做假设相关；
- **只给证据不给指令**：输出信号、阈值、证据链与数据新鲜度，固定「客观参考，非投资建议」，禁止「买入/卖出/强烈推荐/目标价」。

### 7.5 风险提示

- 基金经理/基金持仓数据为季度披露，风格与主题集中度有天然滞后，页面须带报告期与覆盖率下限说明；
- 块 Bootstrap 与定投回测是历史分布外推，利率中枢或市场制度变化下会失效，须带假设与 caveats；
- 舆情/公告类外部信号（`cn-financial-scraper`）在未完成授权审查前**保持关闭**，不因竞品有而抢接；
- 若未来新增诊断工具，必须同步补排他边界描述，防止工具变多引发误选（D118 教训）。


---

## 8. 独立复核记录（2026-12-22）

对上一轮结论逐条回到代码复核后，**主结论成立，但修正以下 5 处事实/口径**：

1. **「零新数据源」不成立的部分**：场外基金管理费/托管费/销售服务费**尚未入库**（`Fund` 表无列，`fee_ratios` 只落申购/赎回，`fund_detail_enrich_job` 丢弃了 akshare 返回的 `management_fee`）。A/C 平衡与赎回费档可直接用现有阶梯；年度持有成本/组合费率需要先补字段与同步（Wind 适配器可查管理/托管费，销售服务费来源未确认）。
2. **「穿透主题集中」不是零成本**：本仓只有股票→申万行业映射（`security_industry_maps`），没有「股票→主题」映射；对方 Skill 本身也要求 Agent/人工回填 `stockThemes`。若要做，必须确定确定性映射来源（申万二级/三级或自建主题表），不能用 Agent 语义判断充当数值口径。
3. **「A 股估值已有」需限定为后端接口**：`/api/stocks/valuation/` + 单测存在，但前端与 Agent 工具均未消费，且依赖用户 Wind Token；结论「不集成分 screener」不变，但产品化是另一件事。
4. **两处表述纠偏**：① 我们经理侧是「华泰 7 维雷达 / 天天画像」，不存在「经理五维评分」；② screener 的简化估值是「历史 PE 中位数 × EPS + 两阶段 Gordon DDM」，不是单一 `intrinsic_margin_pct` 代理。
5. **指数估值窗口**：对方支持乐咕 2005 年起全历史 + 蛋卷双源，我们是拍板的近 5 年窗口；这是口径取舍而非精度高低，可考虑「窗口可选」扩展。

其余复核通过：fund-xray 五维加权 + 红旗封顶 15 扣分（RF1b 共 9 条）、fund-portfolio-checkup 阈值与同源集中口径、报告五维权重、我方 `fund_performance` 指标字段、`holding_overlap` / `penetration` 的严格口径、`fund_benchmark` 不解析合同基准文本、财报三大报表/评分/红旗在当前代码库确实缺失。
