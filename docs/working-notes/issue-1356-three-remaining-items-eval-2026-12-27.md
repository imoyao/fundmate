# #1356 剩余三项评估与接入方向（2026-12-27）

> 关联卡：https://github.com/imoyao/fundmate/issues/1356（【智能助手】持仓分析等功能的思考，open，M7）
> 承接 2026-12-20 NPC 逐条评估（issue 评论 `7895298837`），本轮做**代码实证 + 数据源真机探针**，回答三项剩余的方向与可行性。
> 结论速览：三项里 ①② 属「好做但要定口径」，③「个股→概念板块映射」缺合规数据源、当前接不了。
> 12-27 用户拍板后，①② 已按口径落地（见 §6），③ 保持数据源阻塞记录；申万行业维度核查确认已完整落地、无需新接。

## 0. 历史与现状（代码实证）

- 10-25 从 #1356 拆出的 #2603（组合风格暴露接纪律规则）、#2604（组合内持仓重叠度）均已 closed。
- 12-20 NPC 评估：5 项设想 3 项已落地（②风格/风险标签、③相似基金、⑤账本精灵），①估值解读「能力在、只差挂页面」，④概念板块「仅部分支持、缺个股→概念映射」。
- 12-20 → 12-27 复核：`git log` + 代码 grep 确认三项剩余**无新增实现、无新开承接卡**。
- 原卡两处前提已过时：后端已独立部署 + LLM 走 BYOK，协议为 PolyForm NC 1.0.0。

## 1. 产品页叙事（对应设想①「挂到详情页」）

### 1.1 定位：要和详情页已有数据区分开

详情页是「区块栈 + 各区块自取数」（`frontend/src/views/product/components/ProductDetailSections.vue`），已有 20+ 客观区块：净值/收益/回撤（`ProductPerformanceSection`）、前十大持仓与行业（`ProductHoldingsSections`）、风格箱（`ProductStyleSection`）、行业×拥挤度（`ProductMarketContextSection`）、追踪指数与跟踪偏离（`ProductIndexSection` / `ProductEtfTracking`）、关联标的（`ProductRelatedSection`）等。**全部是确定性算法输出，带「客观参考」徽标，不下买卖方向。**

已有 AI 入口是「问这个」`ProductAskButton.vue`（2026-12-25）：跳账本精灵页 `auto=1` 自动作答，回答存 `agent_session`，**不回写详情页**。

所以「产品页叙事」不是把这些客观指标再念一遍，而是**跨区块关联后的一段综合解读**。可关联的现成数据关系：

| 关联轴 | 已有数据（全在库） | 能讲什么 |
|---|---|---|
| 持仓 ↔ 行业/风格 | `fund_holdings` + `fund_industry_allocs` + `fund_style_exposures` | 重仓集中在哪些行业、风格是否漂移、与同类的偏离 |
| 基金 ↔ 追踪指数 | `channel_links`（`index_etf`/`index_otc`，覆盖率约 66%）+ `index_constituents` + `fund_benchmark.py` 类别代理基准 | 跟踪的是哪个指数、持仓与指数成分的重合度、跟踪偏离来源 |
| 产品 ↔ 我的持仓 | `positions` + `getSymbolXirr` + `holding_overlap`（#2604） | 这只在我组合里的权重、与其他持仓基金是否重仓同一批股 |

### 1.2 与客观数据的分层（沿用本仓已验证范式）

仓库已有两处成熟分层可照搬，不必另造：
- `research_material.ai_summary` 与 `note` 分列，「AI 生成 · 待核对」徽标（`ResearchMaterialCard/index.vue`），绝不混成「我的判断」。
- `periodic_review_reports.payload` + `caliber_version` 口径版本 + 幂等快照（`periodic_review_service.py`、`periodic_review_job.py`）。

落到产品页叙事：独立端点（如 `GET /api/products/narrative/`）+ 独立快照列/表（带 `caliber_version`、`as_of`）+ 独立区块 + 「AI 生成 · 待核对」徽标 + 「客观参考」算法卡分开；复用 `narrative_runner.run_narrative` 的【结论】/【明细】/【风险提示】三小节与 `safety.filter_output`，禁预测/归因/买卖方向，数字归各客观区块、叙事只做关联与解释。

### 1.3 要讨论拍板的四件事
1. 触发方式：按需「生成解读」vs 定时预生成（仿 `periodic_review_job`，零点击延迟但要定池子与配额）。
2. 覆盖范围：只做基金，还是含指数/ETF/股票（追踪指数关联主要在指数/ETF/场外指数基金有意义）。
3. 与「问这个」的分工：页内结构化关联解读 vs 跳转对话自由追问，不合并；叙事卡可留「继续追问」入口。
4. 成本与护栏：走后端 BYOK + 配额、免责、证据可回溯到具体客观区块。

工作量中等（一张 M 卡），叙事轮与 6 个基金级工具（`tools_fund.py`）现成，无新 LLM 通道。

## 2. 重仓股涨跌贡献拆解（对应「今天涨的钱是哪些重仓股挣的」）

### 2.1 口径先定死，否则会算错

「前三大重仓股贡献了今日涨幅的 60%」有硬口径问题：
- `fund_holdings` 权重是**季报/半年报滞后快照**（最新报告期，非今日真实权重），且 `holding_basis` 分 `full` / `top10` 不可混算。
- 前十大通常只占 40–60% 仓位，现金/债券/非重仓/QDII 时差都未计入 ⇒ `权重 × 个股当日涨跌` 只能得**近似估算**，不能当确定性因果。
- 场外基金盘中只有天天估值（`FundValuationLast` / `fund_valuation_daily`），非真实净值。

因此第一版应明确选一条：
- **A（推荐先做）只陈述事实**：列前十大重仓股各自当日涨跌幅 + 权重（来自最近报告期），不做「贡献占比」，规避伪精确；
- **B 近似贡献拆解**：`权重 × 个股当日涨跌` 归一化出占比，必须带「估算 / 持仓滞后 / 覆盖率不足」标注。

注意 #2618「收益贡献归因工具」是登记卡（`暂不实施`），且其口径是**组合区间收益按权重归因**，与「个股当日涨跌对基金当日涨幅的贡献」不是一回事，勿混。

### 2.2 需不需要当日 / 分钟级行情？自选实时怎么接？

自选页实时行情是**纯前端 JSONP 直连**（`frontend/src/composables/useRealtimeQuotes.ts` + `utils/realtimeDataSources.ts`）：30s 轮询（15/30/60/90 可选）、交易日 9:30–15:00 门控、单飞锁，基金走天天 `FundValuationLast` / `fundgz`，股票/ETF/转债走腾讯 `qt.gtimg.cn`（`parts[32]` 涨跌幅），指数分时走东财 `push2his .../trends2/get`（每分钟一行）。**后端不落分钟级行情、无统一实时行情端点**，最新价读日频表（见 `alert-intraday-scan-eval-2026-12-22.md`）。

- **当日涨跌幅：现成、够用**。腾讯批量 spot 一次可取多只重仓股当日涨跌（前端 `batchFetchQuotes` 已封装），不需要分钟级。
- **分钟级：不建议引入**。对「贡献拆解」无增量价值，反而引入口径噪声、东财 push2 封禁风险与容量成本（12-22 评估已定「实时行情底座先不做」）。
- 接入两条路：
  1. **前端算（最轻，推荐第一版）**：产品页复用 `batchFetchQuotes` 取前十大重仓股当日涨跌，渲染「重仓股今日表现」事实卡，零后端改动、零新数据源、盘中实时。
  2. **后端算（若要进叙事）**：加一个按需只读工具取个股当日涨跌（仿 `price_range_service.fetch_tencent_price_range()` 调 `qt.gtimg.cn`，不落库），并带估算口径；须先过「实时行情底座」决策。

## 3. 个股 → 概念板块映射（2026-12-27 真机数据源探针）

**结论：当前没有合规、稳定、可落库的概念板块数据源，这一项接不了，需先定数据源方向。**

| 候选源 | 真机实测 / 代码证据 | 判定 |
|---|---|---|
| 东财 push2 `clist?fs=m:90+t:3`（概念板块榜） | 本轮 curl 空响应；同法 `t:2` 行业榜亦空；多份注释记「IP 级突发配额、分钟级以上封禁」（`security_industry_map_service.py:20-25`、`direct_feeds.py:18`） | 不可依赖 |
| 东财 F10 `RPT_F10_CORPTHISCONCEPT` | 返回「报表配置不存在」 | 不可用 |
| 东财 `stock/get` `f100`/`f128` | `f128` 仅地域板块（如「贵州板块」），`f100` 单个所属行业名，均非概念列表 | 字段不匹配 |
| 同花顺 F10 `concept.html` | 可达、含常规/新兴/其他概念结构，但 `ledger-alignment-review-2026-10-13.md:64` 判「同花顺数据接口逆向已判死，越合规边界」 | 合规不允许 |
| Wind MCP `get_stock_basicinfo` | 只回申万一级 + 证监会门类（`adapters/wind_stock.py:57-62`），无概念字段 | 字段不匹配 |
| akshare `stock_board_concept_*` | `pyproject.toml` 有依赖但本机未装；其底层同样抓东财 push2 | 同受封禁 |
| 库内已有 | 只有 `security_industry_maps`（`csrc` / `sw1` 行业归属），无概念表 | 只有行业，无概念 |

三个可选方向（待拍板）：
1. **降级到申万行业维度**：`security_industry_maps(sw1)` + 行业指数日 K（`get_index_kline`，含概念指数如 `884045.WI`）+ 行业拥挤度已全在库，可支撑「重仓股所在行业/板块」关联分析，放弃「概念/题材」标签。零新数据源、可立即做。
2. **另找合规概念源**：需先做数据源探针（如持牌数据商、且慢/天天主题选基连接器 tier=evaluation 未接白名单），确认稳定合规后再建表 + job。
3. **暂搁**：本项标记数据源阻塞，#1356 留作汇总卡不关。

## 4. 关于「关卡」

#1356 为讨论/汇总卡。按 12-20 评估，三项剩余有价值，本卡**暂不关闭**；12-27 用户拍板后 ①② 已落地（§6），③ 仍阻塞于数据源，三项未全部收口，故继续不关。

> 权限说明：`gh` 未登录，但本机 Git 凭据管理器（GCM）已存 `imoyao` 凭据，`git push` / `git ls-remote` 可用（12-27 实测）；此前「无写令牌」判断有误，已更正。issue 评论 / 关卡走 GitHub API 时需从 GCM 取 token。

## 5. 落地清单（按优先级）

| 序 | 事项 | 前置决策 | 状态（12-27） |
|---|---|---|---|
| 1 | 产品页「重仓股今日表现」事实卡（复用前端 `batchFetchQuotes`） | 口径 A | ✅ 已落地 |
| 2 | 产品页页内解读区块（`POST /api/products/narrative/` + 「AI 生成 · 待核对」） | §6 拍板 | ✅ 已落地 |
| 3 | 个股→概念板块映射 | §3 三选一 | ⛔ 数据源阻塞，记录待后续 |

## 6. 12-27 用户拍板口径与本轮落地（代码实现）

用户原话口径四条：
1. **按需生成**：基金 / 股票 / 指数 / ETF 四类都做（不做 manager / portfolio / bond）。
2. **业内解读**：只做本页已有客观数据的页内关联解读，不做自由输入框、不新增外部观点。
3. **自由追问**：跳 Agent（`ProductAskButton` / `agentAskQuery`），共用同一套大模型额度。
4. **重仓股贡献拆解**：按口径 A（只并列报告期权重与当日涨跌，不硬算贡献占比）；个股概念板块做不了先记下来；申万行业维度核查数据全不全，把有价值且无歧义的都做完。

### 6.1 已落地（价值明确、无歧义）

**① 产品页页内解读（端点 + 服务 + 区块）**
- 后端只读服务 `backend/app/services/product/product_narrative.py`：`build_page_facts` 按四类逐块投影本页客观事实，`_safe_fact` 逐块降级（缺口如实暴露、不补 0），`run_page_narrative` 复用 `narrative_runner.run_narrative` + `fallback_replies.ensure_narrative` + `safety.filter_output` + `narrative_blocks.parse_narrative_blocks`（【结论】/【明细】/【风险提示】三小节）。新增 `_PAGE_L1_TRUTH` 在通用 L1 铁律上钉死「只依据本页 facts、禁预测/禁因果归因/禁买卖方向」。`NARRATIVE_LABEL = 'AI 生成 · 待核对'`、`CALIBER_VERSION = 1`。
- 独立蓝图 `backend/app/domains/products/narrative_views.py`（`POST /api/products/narrative/`），在 `llm_user_scope.user_llm_scope(..., allow_text=True)` 内执行，与账本精灵共用大模型额度（BYOK 优先、未配置走系统试用、BYOK 失败 fail-loud）；`schemas.py` 追加 `ProductNarrativeRequest`（`extra='forbid'`、`asset_type` 限四类）；`main.py` 注册蓝图；`docs/spec/api.md` 自动段在合并最新 `dev`（含 #4148 / #4150 / #4154 / #4158）后重生成到 **413** 条。
- 前端 `frontend/src/api/products/narrative.ts` + `api/products.ts` barrel（契约网 `productsBarrel.spec.ts` 合并后 42 个函数 / 17 个子域）；`ProductNarrativeSection.vue`（按需「生成解读 / 重新解读」、展示 `label`/`as_of`/三小节块、「继续追问 →」跳 Agent）；`ProductDetailSections.vue` 对四类渲染并挂锚点 `id="nav-narrative"`；`useProductPageNav.ts` 登记「页内解读」。
- 单测 `backend/tests/services/test_product_narrative.py`（10 passed），覆盖逐块降级、品类分流、L1 铁律、三小节解析、schema 校验。

**② 重仓股当日表现事实卡（口径 A）**
- `frontend/src/views/product/components/ProductHoldingTodaySection.vue`：复用自选页同一条 `batchFetchQuotes` → 腾讯 `qt.gtimg.cn` 盘中实时链路，只并列前十大重仓股的「报告期权重」与「当日涨跌」，脚注明确二者口径不同、不代表当日真实收益贡献；不引入分钟级、不落库。
- 接入 `ProductHoldingsSections.vue`（`v-if="detail.has_holding"`），共用同一份 `detail`、不二次请求后端。

**③ 申万行业维度核查结论：已完整落地，无需新接**
- `security_industry_maps(scheme='sw1')` 由 `SecurityIndustryMapSyncJob` 全量刷 31 个申万一级行业；`/api/products/industry-profile/` + `ProductMarketContextSection.vue` + `useMarketContext.ts` 已覆盖股票/ETF 直查、基金按 `fund_holdings` 穿透、指数按 `index_constituents` 聚合，并与行业拥挤度按裸六位码对齐。数据全且在产品页有消费，无歧义项已齐备。

### 6.2 仍阻塞（记账，不接）
- **个股→概念板块映射**：§3 真机探针全源不成立（东财 push2 封禁、同花顺越合规边界、Wind/akshare 无概念字段、库内仅行业表）。按用户「做不了先记下来」保留数据源阻塞记录，待后续确定合规概念数据源再议。

### 6.3 验证收口
- 后端：ruff check / format、pytest（`test_product_narrative.py` + `test_fund_holdings_detail.py` 共 30 passed）、`create_app()` 路由、`guard_layer_direction`、`guard_service_size`、`guard_error_envelope`、`guard_pro_endpoint_registry`、`check_api_conventions`（合并后 413 路由）全绿。
- 前端：ESLint、stylelint、`tsc --noEmit` + `vue-tsc --noEmit`、vitest（产品域/样式相关 78 passed；合并后 `productsBarrel.spec.ts` 43 passed）、8 项前端守卫全绿。
- 合并最新 `dev`（`b7bbfd481` #4148 → `a293a3225` #4150 → `f87bef650` #4154/#4158）后解决机械冲突：`backend/app/main.py` 同时保留 `manager_narrative_bp` / `manager_report_task_bp` / `manager_report_html_bp` / `product_narrative_bp` 注册；`frontend/src/api/__tests__/productsBarrel.spec.ts` 取并集 42 个函数 / 17 个子域（含 `generateManagerNarrative`、`createManagerReportTask`、`getManagerReportTask`、`fetchManagerReportHtml` 与 `generateProductNarrative`）；`docs/spec/api.md` 重生成到 413 条。
- 分支已推送并开 PR **#4153** 到 `dev`（base=`dev`，功能分支 PR 唯一合法 base）。
- #1356 未关卡：③概念板块仍数据源阻塞，待后续确定合规概念数据源。
