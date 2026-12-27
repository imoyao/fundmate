---
title: 设计哲学与决策记录 (ADR)
---
## 说明

* **核心受众**：未来的你、可能的技术合伙人

* **解决的痛点**：忘了当初为什么要“一张表”存所有资产，为什么死活不做自动同步。

* **建议内容**：

    * **核心设计原则**：数据主权、合规第一、极简架构。

    * **关键决策记录**：以“问题 -> 方案 -> 理由”格式记录。

        * **为什么用“一张表”存储所有资产？**（源于你 `国内投资记账现状.md` 和旧代码的思考）。

        * **为什么坚决不做自动抓取数据？**（合规红线）。

        * **自选功能为什么设计为“首页轻量+独立页”？**（直接把你 `自选功能的设计.md` 里的思考放进去）。

        * **为什么现在用 APIFlask 而不是直接上 FastAPI？**（务实迁移策略）。

    * **特点**：这是你**产品的灵魂**，让你未来做决策时不重蹈覆辙。

---

## 设计资产索引（design assets）

| 文档 | 内容 | 状态 |
|:---|:---|:---|
| `navigation-ia.md` | 导航信息架构：按**财务动作**切四个顶级（资产概览 / 资产管理 / 记账中心 / 账本精灵）；菜单 4 字规则与豁免；面包屑改读菜单树（`route.matched` 因路由拍平而恒错）与去掉过渡动画的实证；单子项模块拍平（禁止 `showParent`）；守卫清单与反向约束 | 定稿（2026-10-30） |
| `brand-v1.7.md` | 主站 + 落地页品牌视觉语言（v1.7 终稿：深海叙事 + 珊瑚红镜头转场 + /about 独立页 + 四生物插画映射） | 终稿 |
| `ocean-invest-ecology-illustration-v0.1.md` | 海洋投资生态图鉴插画规范（8 生物 archetype、超椭圆容器、双色、颜色双账） | 规范 v0.1，绘制/互动后置 |
| `about-page-proposal.md` | `/about` 品牌故事页方案评估（推荐轻量排版骨架 + 标准工程件补齐，四拍板已落地） | 提案已采纳 |
| `transaction-flow-redesign.md` | 交易流水桌面端重设计：三条横带（页头 / 汇总条 / 筛选+列表）、表格 11 列 + 流水线 7 列栅格、账户轴与月轴、持仓三态语义（`held`/`cleared`/`account`）与「已清仓」胶囊取代「已删除」+ 整格置灰、状态静默化、改动映射与 12 条验收判据。原型 `transaction-flow-redesign-prototype.html`（可交互单文件） | **已实施（v1.2，2026-11-01）**：三条横带全部落地——汇总条接 `GET /api/transactions/summary/`（净投入公式在文档 §四，前端零求和），行展开详情按需取（`GET /api/transactions/{id}/`） |
| `product-detail-drawer.md` | 产品详情抽屉统一规范：唯一外壳（`components/ProductDrawer`）、720px 单宽、24/14/13 三档数字、13/500 区块标题（不复用 `SectionHeader`）、唯一出口在 sticky footer、内容删减 6 项 / 合并 7 项、组合详情页成分基金行栈 | 定稿并已实施（2026-11-01） |
| `components.md` | 组件使用规范（设计语言**实现层**）：强制复用清单、组件 props / 阈值 / 栅格类名 / 页面级约束；`frontend/design.md` 只留令牌与全局原则，二者分工不重叠 | 基线（随实现更新） |
| `font-design.md` | 网站字体规范 v1.2（方案 B：Inter + Mi Sans）：符号归属、`@font-face` 热切换机制（预留给阿里巴巴普惠体 3.0 做 A/B 对比）、方案回切协议 | 评审后待工程落地 |
| `trade-rules.md` | 交易规则引擎决策 v1.0：买入合并校验、北交所 / 可转债规则、一手规则（100 份 vs 10 张）的判定链 | 决策基线（2026-06-13） |
| `si-bi-qian.md` | 「四笔钱」为何要扩成「五笔钱」：期权 / 虚拟币等高波动博弈类资产的风险来源与资金管理属性不同，不能并入「长期投资」 | 结论已采纳 |
| `account-dialog-form.md` | 账户类表单弹窗**宽度档位与滚动契约**：四个宿主（创建 / 编辑 / 导入向导建账户 / 资产录入建账户）共用 `--dialog-width-form` / `--dialog-width-compact` / `.form-dialog`；含改前量测基线与档位判定 | 已实施（2026-11-08） |
| `import-ui-unification.md` | 导入页 UI 统一（文件导入 × 连接器流水导入）：按钮两档判定（40/32px）、状态标签共享组件、错误行补录出口、`guard_import_ui` 基线守卫 | 已实施（2026-12-16，PR #3677/3678/3679） |
| `ocr-import-redesign-spec.md` | AI 批量导入弹窗重构规格：按 design.md v2.3.4 统一分段软按钮选中态、token 对照、单环焦点、40px 按钮与窄屏响应式；配套高保真预览 `ocr-import-redesign-preview.html` | 已实施（PR #3790/#3791） |
| `error-row-prefill.md` | 错误行补录预填：源头是 `raw` 而非结构化字段（错误行数量为 0）、不替用户猜操作类型（避免第二套映射口径）、一次性 sessionStorage 快照（#2305 先例）、数值严格解析（0/负/非数字不带） | 设计定稿（2026-12-16，独立卡） |
| `mcp-reconcile-ux.md` | 外部账户对账页 UX 重做：从「数据瀑布」到「行动清单」——行动序分组/一致项摘要化/行三列对齐，二次打磨删 `@` 简写、指标卡片墙收成一行、去冗余色条；附「不与 E 账户对账中心合并」的循证结论 | 已实施（2026-12-16） |
| `reconcile-workbench-redesign.md` | 对账中心重构（第一版）：根因是信息架构按后端域编号组织 + 数据库字段直渲；按财务动作重排、P0+P1+P2 一轮做完 | 已实施（2026-11-07，PR #2974） |
| `reconcile-workbench-redesign-v2.md` | 对账中心第二轮（用户视角）：单条待办内的上下文 / 术语 / 口径与长列表交互；右侧抽屉 + 队列分页已拍板，落地结果以 §11 为准 | 已实施（2026-11-07） |
| `my-favrivate.md` | 自选功能设计（对话体原始稿）：自选放首页还是独立页的取舍依据、股票 / ETF / 可转债 / 指数与「基金经理」追踪的分类 | 设计输入（#807 跟踪） |
| `welcome-greeting-spec.md` | 首页欢迎语位置规范 v1.5：内容 / 状态 / 交互；不做数据复读机（总资产、投资以来收益、XIRR 已在底部卡片），只放底部没有、用户可控、无情绪压力的数据 | 规范 v1.5 |
| `ledger-merge-design.md` | 账本合并（批量迁移持仓）**数据正确性**：预览→确认→提交、守恒校验、回滚；账户模型本身以 `docs/working-notes/ledger-channel-category-redesign-2026-08-28.md` 为唯一权威（本文不定义模型） | 待实现（#1089） |
| 主站实现（`landing.html` / `about.html` / `story.html`） | 按 brand-v1.7 落地的静态营销三页：落地页含 eco 无缝横幅；about 章节结构与 `docs/about.md` 对齐（文案可润色）；story 为深海叙事页。共享令牌源 `site/style.css`（镜像 frontend `colors.css`）。构建：`scripts/build-landing.mjs` + `landing.content.yml` | ✅ 已落地（2026-08-05，about-us 页已删除，footer 含意见反馈/隐私政策链接） |
| `asset-value-history-design.md` | 资产值变动记录（房贷 / 欠款余额、房产估值）：D99 双时间戳补录边界、D100 锚点业务日期；两笔账共用事件表且只存 `delta`，锚点由 `amount − Σdelta` 派生，纠错追加冲销；含数据准入四问与 A1–A12 验收 | 设计定稿，待实现 |
| `allocation-governance.md` | 配置目标数据治理（#3031）：五笔钱成员边界只算可投资资产端、分母两阶段、现金归活钱、来源标记 `allocation_source`、归置规则单一真相源、G0→G6 批次与 dry-run/回滚纪律；含 222 笔账外类现金流水对账核实结论（跨账本重复 0 组，真问题是 162 行来源不可追溯） | 方案冻结（2026-11-10，[#3031](https://github.com/imoyao/fundmate/issues/3031)） |
| `agent-tool-context-budget.md` | Agent 决策轮上下文预算：预筛实测（方舟缓存不可依赖 / DeepSeek 口径）、成本模型 `cost = r·hit + 1·miss`、工具清单 JSON→紧凑签名式（8155→5089，−37.6%）、能力全景常驻与二次注入兜底；含 24 条 GOLDEN 的 A/B（零退化）与失败尝试记录 | 方案已实现（PR #3386 / #3387） |
| `llm-provider-adapter.md` | LLM provider 适配层：agent 档按 `AGENT_LLM_PROVIDER` 路由（DeepSeek 顶 429 停摆的 glm）、能力矩阵裁决（DeepSeek 静默忽略 thinking ⇒ 不发）、错误六类归类（为用户自带 key 预埋）；OCR 档因图片硬约束永远 ARK；llm.py 净行数 0 接线 | 方案已实现（feat/llm-provider-adapter） |
| `llm-user-selection-byok.md` | 用户模型选择与 BYOK：OpenRouter 免费档（过滤 + 缓存 + 备用兜底）、`user_preferences` 每轮选择（`agent-model-selection`）、自定义 OpenAI 兼容厂商加密配置（SSRF 校验 / Fernet / 掩码）、每用户每日免费配额、输入区快捷选择与 `/settings/ai-model` 设置页 | 已实现（feat/llm-openrouter-byok，2026-12-19） |
| `agent-session-continuity.md` | Agent 会话续聊：G4 轮次闸软化（超限强制压缩后续聊，不再封死会话）、loop_guard 两层确定性指纹防打转（按轮结算、is_retry 不累计）、能力全景改派生渲染（手写版已实测漏 XIRR 工具）、enum 参数渲染硬约束；长期记忆占位与三条触发条件 | 方案已实现（feat/agent-session-continuity） |
| `strategy-config-dashboard-spec.md` | 策略配置管理看板规格：11 节（IA / 内容 / 视觉 / token / 组件 / 布局 / 交互 / 验收 / 复盘页外延 / 实现交接）；阈值实证 5pp、按钮按 design.md `--radius-sm`、vue 实现移交其他 Agent；配套 `strategy-config-dashboard-preview.html` 高保真预览 | 规格已交付，vue 实现待接手 |
| `watchlist-quick-view-drawer-v2.md` | 自选速览抽屉 v2：提醒默认收起（生效摘要 + 展开输入）、数字四层 24/18/14/13（KPI 两格放「赚多少 / 值多少」）、五品类信息矩阵（基金回撤 / 转债条款 / 指数估值 / 组合业绩）、头部切换器与备注添加理由；9 节规格 + 5 屏高保真预览，附 e2e 契约保留清单 | 规格已交付，代码落地中（feat/quickview-drawer-v2） |
| `rebalance-interpretation-paid-feature.md` | 调仓解读付费功能：L1 聚合提醒 → L3 跨组合对比 → L4 LLM 深度解读（「说的 vs 做的」分歧识别）；对比口径=基金代码级重合（非股票穿透）、权益边界按 fund_type 剔货基/债基、合规只陈述客观事实；§7.1 L3 设计已对齐 | L3 已实施（PR #3257），L1/L4 待实现 |
| `strategy-signal-alert-design.md` | 策略状态跃迁预警（增量）：新表 `strategy_signal_states` 与「跃迁才通知」判定表（8 条不通知场景）、`strategy_signal` job 走每日调度 22:45 的准入论证与四处注册点、多家庭 keyset 遍历 + 逐家庭事务、请求/调度两条事务边界与「先通知后快照」顺序、诊断页策略多选与「只看需关注」的竞态与行显示规则 | 设计定稿（2026-12-01），待实现 |
| `agent-target-resolution.md` | Agent ??????P1???????**??**???????fund/manager/index/stock/opaque/???????????? ??/??/???????????????????????????????????????????????`resolve_target` ???? + ???????????? 6 ??????`text` ????????????????? 15/MCP 160? | ????feat/agent-target-resolution?PR #3845? |
| `agent-relative-time.md` | Agent 相对时间归一化：相对时间词由模型只选 `period` 枚举、服务端纯函数算绝对区间；口径表（`last_3_months` 日历月 vs `last_90_days`、自然月/季度/年、ISO 周、月末钳位）；四条裁决（period 优先、只给日期降级 custom、缺一端保留全期、非法不静默截断）；缓存契约（区间表在日期行之前）与 4 个变异探针 | 已实现（feat/relative-time-normalization） |
| `notifications-ia.md` | 站内消息四层信息架构（首页一行 / 铃铛浮层 / `/notifications` 单栏 / 落地页即详情）：`MessageSpec` 注册表把 `source_type` 升级为契约（拒绝无落地页的消息）、已读三入口且界面不出现「已读」二字、折叠 + TTL 过期在查询时派生（零迁移）、名称与代码的取名规则 | 已实施（feat/notification-ia） |
| `strategy-behavior-metrics-redesign.md` | 卖出时机重设计：early_exit 逐笔分桶（躲过/少赚双正数）+ 总览聚合纯函数 `early_exit_split_summary`、`window_end` 基准日显性化、前端双桶方向词展示（带符号契约保留不删）、`MetricLabel` 口径解释 Teleport 浮层（单例互斥 + Escape/点外/滚动三关闭通道）、总览横条改指标卡网格；守卫基线增量申报与验收判据 7 条 | 已实现（feat/strategy-metrics-redesign，PR #3549） |
| `user-prefs-cloud-sync.md` | 用户偏好云端同步（方案 B）：`useSyncedPreference` 骨架（本地先行 + pickNewer 合并 + 单向收敛 + 竞态守卫）、`preferenceKeys.ts` 云端键唯一登记表、四处偏好统一收口；通道两条契约（value 必须 JSON 对象、updated_at 补 +08:00 防 GMT 错位虚增 8h）与三种历史本地形态兼容 | 已实现（feat/prefs-cloud-sync，PR #3676） |
| `overlap-compare-redesign-2026-12-16.md` | 持仓重叠度筛选与 1:1 对比抽屉重设计：入口「1:1 对比」→「重叠度分析」并放行需留意档、筛选条改决策分层+0值禁用、抽屉对决条按指标含义判优劣（方向复用 SORTABLE_METRICS）、接近阈值 5%、备注 5→2 条；循证纠正「只有一个重叠」实为金额闸门把 1176 对压进弱提醒 | 已实施（PR #3710） |
| `fund-compare-design.md` | 产品对比统一框架（源 CNB #1969）：对比篮子（加入对比 → 底部浮栏 → `/compare/:assetType`）+ 新端点 `GET /api/products/compare/?type=&symbols=`（行×列信封、三品类组装器、块级降级）+ 基金/指数/基金经理各品类维度清单+ 数据来源逐个落到已有服务 + 待拍板 D1–D10；原型 `fund-compare-prototype.html`（四屏：基金/指数/经理/篮子）；§10 体验升级（2026-12-25：页内搜索加入、ALL 区间、`--cat-*` 配色、走势高亮、表格对齐、经理代表作内链/代理走势、TOC、内联经理对比下线） | 已实施 v1；§10 体验升级已落地（feat/compare-page-ux：页内搜索、ALL 区间、`--cat-*`、高亮、判优对齐、经理代表作、吸顶/热力图、TOC；费率在线与 A/C 平衡天数评估见 §10.7） |
| `fund-compare-ux-review-2026-12-25.md` | 产品对比页体验复核与改造（2026-12-25）：分位态「同类分位」表头与绝对值参考行、复用 `usePageNav` + `PageTocMenu`、`/compare/trend/` 走势增量刷新、吸顶名称网格与表格共享 `--compare-label-col`、持仓股票/现任经理新标签页内链、A/C 平衡天数详情页费率格与缺数原因 | 已实施（D1–D4 拍板并落地） |
| `explore-overview-l0-v2.md` | 探市概览 L0 改版：温度卡 featured → sm 入口卡（去冗余进度条）、新增国家队 ETF 锚点卡（护盘红/减持绿 + P1/P2 徽章 + 结论行，点击切 ?view=etf）、`GET /api/nt-signal/overview/` 只读缓存绝不回源、缓存缺失 data=null 空态 | 已实现（feat/prefs-cloud-sync，PR #3676） |
| `strategy-diagnosis-in-notifications.md` | 策略诊断进消息流：`/notifications` 顶部「当前策略信号」区块（实时只读 `getEngineDiagnosis()`，独立三态、不入分段计数）、首页「近期动态」换实时信号并拆出 `WelcomeSignalFeed`、产品详情 `ProductSignalSection`（`nav-signal`）+ `?section=` 深链（`watch(items)` 触发，不靠延时）、消息中心 UI 对齐 §7.3/§8 并删掉无端点支撑的「标为未读」；含收录排序规则、`productRoute` 失败回退与 7 条单测判据 | 已实现（feat/notify-diagnosis-feed，2026-12-19） |
| `manager-homogeneity-ux-review-2026-12-25.md` | 经理页「在管基金同质性」重构与页内口径说明归位：实证三个指标口径（同质性=持仓相关性=本地 Pearson，重叠度=重仓股重合）、同基金 A/C 份额排除与基金中文名下发、矩阵/列表双视图、全页口径脚注归位到表头 BasisTip | 已实施（fix/manager-homogeneity-ux） |
| `manager-report-product-design.md` | 基金经理深度报告产品设计：可证伪的条件 + 倾向性产品推荐（禁「买多少/分几笔/买哪个」）、事实层/LM 判断层/渲染层三层、Vue 在线阅读 + 单文件 HTML 交付 + `@media print` PDF 定稿、异步任务与缓存优先、热集=关注度∩数据完备（不按收益排）、数据库层独立权限门槛（与付费解耦）、样张改版、外部观点双向互证与「定性带时间维度」三层证据、配色对齐系统色板；§9.9/§9.10 特别关注「标的复盘档案」（多类型自动分流 + AI 摘要 / 我的备注 / append-only 认知快照 / 成长时间线 / 反收藏夹三处隔离 / 按 user 私有隔离 + 视觉与 WCAG AA 规范）；§9.11 素材存储/可见性/模型额度/管理台口径（私有公有两态 + 全局 SHA-256 去重、BYO R2/S3 单目标写入、断链保留记录、BYOK 优先 + ENV 保守额度、薄 S3 适配 + 官方 Dashboard）；§9.12 IMA 授权接入与内容读取/写入边界（账号级静态凭证 + 用户独立连接、目标库由用户自选并持久化可改、服务端白名单为唯一信任边界、单目标平铺库镜像、fundmate 为权威、公共知识库独立 opt-in，#4126/#4144）；LM 判断层真实生成与报告页接线（QC 降级、叙事缓存与事实缓存分离、私人决策卡未授权前 403，#4148）；异步任务状态机与热集离线预生成（缓存命中秒读、站内就绪通知、动态周算不按收益排，#4150）；单文件 HTML 交付渲染器与 `@media print` PDF 派生（零外链、内联 ECharts SVG、服务端确定性渲染，#4154）；§7.1 私人决策卡数据库授权与审核留痕（与付费解耦、env 审核人白名单、三处 private 出口统一 fail-closed）与代表作 `manager_funds` 事实在线核对（F10 在管清单进指纹、QC 收紧、lm-v2，#4157）；对齐 IMA `design.md` 的页面交互与组件（四段式 IA、分页/滚动双模式、联动与高亮、名词卡/判断卡/观点地图，Vue 页与单文件 HTML 同步，#4167）；报告交付档案化（user 域内容哈希快照 + 按需重渲染、上期对比、多版本并列、显式 opt-in 归档 IMA 目标库，#4168）；配套交互原型 `road-not-taken-research-archive-prototype.html` | 讨论稿 v1.8（2026-12-27），持续修订 |
| `road-not-taken-research-archive-prototype.html` | 未竟之蹊 / 标的复盘档案交互原型（#4069 / #4086、§9.9–§9.11 v1.0 口径）：顶部诗句与吸顶、小红书式最短列瀑布流（封面按真实曲线能力设计、经理/组合隐藏编码、基金/股票/转债显示名称与可复制编码）、右侧抽屉「记一次复盘 / 增加线索」（方向四胶囊、一句话结论 60 字、当时依据 2000 字、自动识别默认 + 手动来源折叠、「谁可以看这条线索」）、私有/公有两态与「系统 / 我的私有存储」、BYO 连接与未连接态、断链占位卡（记录/摘要/备注/快照全保留，仅原件不可见）、置顶现行一句话结论不覆盖历史、移出特别关注后复盘与线索保留；`...prototype.html#broken` 直达断链态 | 设计稿正式入库（2026-12-26，替代 #4086 原「未跟踪、不进主干」口径） |

### 设计文档 ↔ issue 反链（2026-08-08 triage）

| issue | 主题 | 象限 | 状态 | 对应设计文档 |
|:---|:---|:---|:---|:---|
| [#807](https://github.com/imoyao/fundmate/issues/807) | 自选页面实时估值功能设计文档 v2.0 | **Ⅰ 重要且紧急** | 部分实现 / 偏离文档（三组件缺失） | 设计正文在 issue 内；关联 `my-favrivate.md`、`docs/features/watchlist.md` |
| [#782](https://github.com/imoyao/fundmate/issues/782) | 资产简记和投资记录页面设计 | Ⅱ 重要不紧急 | 设计文档基线 | 设计正文在 issue 内；关联 `docs/features/holding-record.md` |
| [#808](https://github.com/imoyao/fundmate/issues/808) | 「探市」体验版设计文档与任务计划 | Ⅱ 重要不紧急 | 设计文档基线 | 设计正文在 issue 内；关联 `docs/spec/temperature-architecture-plan.md` |
| [#817](https://github.com/imoyao/fundmate/issues/817) | 鹦鹉螺 nautilus 作为 logo | Ⅳ 不重要不紧急 | 部分实现（正式稿未产出、清晰度待验证、跨站未统一） | `brand-v1.7.md` §5 / §实现对齐清单 |
| `agent-mcp-tool-bridge.md` | 账本精灵 × MCP 工具桥：白名单只读工具接入 agent 工具面（真源=采样表、inputSchema 落库、懒加载+TTL、审计与截断），策展目录/能力映射与 agent 能力面解耦 | B1 已实施（2026-12-10，PR #3530）；B2（万得接入/定期刷新/白名单扩容）另开卡 |

> **维护约定（文档↔issue 双向交叉引用）**：设计文档须回链其跟踪 issue，issue 评论区须标注对应文档路径；两侧描述不一致时按「文档↔历史差异必须拉平」处理——要么改文档、要么开 issue 跟踪，不留悬空描述。反链总表见 `docs/spec/roadmap.md` §3。
>
> **注意**：#807 / #782 / #808 的设计正文目前**只存在于 GitHub issue**，尚未沉淀为 `docs/design/` 下的文档；待其落地或定稿后再迁入本目录并在上表回填文件名。

> 关联：about 页的生态装饰条、未来空状态/新手引导插画均以 `ocean-invest-ecology-illustration-v0.1.md` 为生物隐喻唯一来源；视觉约束（超椭圆、双色、禁 3D）与 `brand-v1.7.md` §5/§9 一致。插画实际绘制与互动开发按该规范 §八 排期后置。盈亏语义走独立色板，品牌珊瑚红不得承担涨跌（见插画规范 §六 颜色双账、brand-v1.7 §3.1）。
