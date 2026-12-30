# 自选体检重构方案（2026-12-17）

> 状态：**方案定稿，代码在 `fix/fund-checkup-redesign` 分支落实**。用户 2026-12-17 反馈：① 体检结果"没体检出有意义的东西"；② 入口是页面内文字按钮 + 下拉展开，太临时，应移到顶部图标区，点开走抽屉或深度页；③ 头部说"有风险指标 120 只"但眼前 10 行全是"风险指标数据不足"，自相矛盾。用户拍板：**深度页面 + 默认只列异常、其余折叠**。
> 取证方式：主仓 `dev`（8f7bdd8b6）+ 真实库 `backend/invest.db` 跑 `build_checkup` 复现数字，非读码推测。

---

## 1. 三层失效诊断（实证）

用户看到的"矛盾 + 没意义"不是一件事，是三层独立问题叠加。

### 1.1 覆盖数字与可见列表不是同一批（"120 只却看不到"）

| 环节 | 证据 | 后果 |
|---|---|---|
| 覆盖数是全量统计 | `backend/app/services/fund/fund_checkup.py:209-213`，`with_metrics` 统计全部 `codes` | `coverage.with_metrics=120` 描述的是全量 210 只，不描述眼前列表 |
| 排序按基金代码升序 | `fund_checkup.py:63` `sorted(source)[:MAX_ITEMS]` | 前 10 条恰好都是 `000xxx` 开头的货基/债基，正是 `acc_nav` 快照覆盖不到的那批 |
| 前端硬截前 10 条 | `frontend/src/views/asset/watchlist/components/FundCheckupCard.vue:58` `data.items.slice(0, 10)`，无翻页 | 120 只"有指标"的全被埋在代码序后面，一屏永远看不到 |

真实库复现（family 1）：`coverage={requested:210, with_metrics:120, missing:90}`；前 11 行逐条核对，第 1~11 条 `data_status=missing`（博时安盈债券C / 易方达易理财货币A / …），第 12 条 `000850` 才 `ok`。**"头部 120"与"眼前全缺"两句话同时为真，只是说的不是同一批基金。**

### 1.2 标签恒亮——体检"没意义"的根因（单位 bug）

风险快照的存储单位是**百分数**：`backend/app/services/fund/fund_risk_metrics.py:201` `(nav-peak)/peak*100`、`:164` 年化也 `*100`。实测 `000850.max_drawdown=-22.8238` 表示 -22.82%。

但体检卡的阈值按**小数**设：

| 阈值 | 代码 | 正确口径 | 实测后果 |
|---|---|---|---|
| `DRAWDOWN_WARN=0.30` | `fund_checkup.py:27,136` | 30（百分数） | `abs(22.82)>=0.30` 恒成立 → 120 只有指标的基金里 **119 只**被标"近三年最大回撤较大"，标签作废 |
| `PEER_WARN=0.20` | `fund_checkup.py:31,142` | 20（分位是 0~100） | `percentile_rank` 返回 `0~100`（`fund_peer_rank.py:63-72`），只有分位恰好为 0 才触发 → 实测仅 6 只，几乎永不亮 |
| `SCALE_WARN=2.0` | `fund_checkup.py:29` | 2.0（亿元）✅ | 无问题，实测 5 只触发 |
| `TENURE_WARN_DAYS=365` | `fund_checkup.py:33` | 365（天）✅ | 无问题，实测 25 只触发 |

### 1.3 有数值的行会显示成荒谬数字（第二个单位 bug）

`FundCheckupCard.vue:31-34` `formatRate(value)` 做 `value * 100` 再加 `%`。但后端 `metrics` 直接给快照百分数（`fund_checkup.py:179` → `_risk_snapshot` → `_number`）。年化 5.3533 会显示成 **+535.3%**。同类优选表格的正确口径是 `v.toFixed(2)` 直接用百分数、不乘 100（`frontend/src/views/asset/fund-ranking/rankingCells.ts:20-25`）。

此 bug 被 1.1 的"前 10 条全 missing"掩盖——用户从未看到有数值的行。

### 1.4 修正后的真实异常分布（反向压测）

把两个阈值改对口径后重跑真实库：

| 分类 | 数量 |
|---|---|
| 有任一异常标签（回撤大 / 规模小 / 同类靠后 / 任期短） | **98 / 210** |
| ├ 其中有指标 | 75 |
| └ 其中无指标（仅凭任期/规模也能判异常） | 23 |
| 无指标且无异常标签（纯"数据不足"） | 90 |
| 有指标且无异常标签（正常） | 22 |

各标签触发：任期短 47、回撤大 45、同类靠后 34、规模小 7。

**纠正上一轮口头压测**：曾估"修完阈值只剩十几只"，实测 98 只，一屏放不下。故"默认只列异常、其余折叠"**仍需分页**；折叠掉的是 112 只（90 纯缺数据 + 22 正常），不是把分页变成伪需求。

---

## 2. 方案

### 2.1 口径修正（P0，先于容器）

1. `DRAWDOWN_WARN: 0.30 → 30`（与快照百分数口径一致）。
2. `PEER_WARN: 0.20 → 20`（与 `percentile_rank` 的 0~100 一致）。
3. 前端 `formatRate` 去掉 `*100`，改为百分数直接格式化（对齐 `rankingCells.ts`）：`${value > 0 ? '+' : ''}${value.toFixed(1)}%`。max_drawdown 以负数存储，不加 `+`。
4. 测试同步：`backend/tests/services/test_fund_checkup.py:41` `_seed_metrics(max_drawdown=-0.35)` 是小数口径，配合旧阈值才通过——改为 `-35`，否则修完阈值测试必挂（这是"测试固化了错口径"，不是改测试凑绿，是改测试数据到正确口径）。
5. 排序改为**异常优先**：后端 `build_checkup` 产完 items 后按 `(是否有异常标签, 标签数, 是否有指标, 代码)` 降序排；前端不再 `slice(0,10)`。
   - 判据：修正后第 1 条应是 `000960`（回撤大+同类靠后）这类真异常，不再是 `000085`（纯缺数据）。

### 2.2 数据结构（P1）

- `FundCheckupItem` 增加 `is_abnormal: boolean`（有任一"事实异常标签"= true；`风险指标数据不足` 是数据状态标签，**不算**异常）、`abnormal_labels: string[]`（异常标签子集，供默认视图展示）。
- coverage 增加 `abnormal` 计数（前端分组标题与折叠按钮用）。
- 契约测试 `frontend/src/api/__tests__/productsBarrel.spec.ts` 只校验导出函数名清单，字段扩展不破契约。

### 2.3 容器：深度页面（P1）

- 新路由 `watch.ts`：`path: '/asset/fund-checkup'`，`name: 'AssetFundCheckup'`，组件 `@/views/asset/fund-checkup/index.vue`，`meta` 含 `title/icon/rank/keepAlive`（对齐同类优选 `fund-ranking` 的 203，本页用 204）。**`showLink: false`**——入口走自选页图标按钮，不进侧边栏（避免多一个导航项，用户要的是图标区入口）。
- 新页面结构（严守 `.vue ≤ 400 行`、`check_view_thickness`、`vue_size` 守卫）：
  ```
  views/asset/fund-checkup/index.vue              # 骨架 + 区块编排
  views/asset/fund-checkup/composables/
    useFundCheckup.ts                             # 取数 + 分组 + 分页状态
  views/asset/fund-checkup/components/
    CheckupSummaryBar.vue                         # coverage 汇总条
    CheckupTable.vue                              # el-table + el-pagination
    checkupModel.ts                               # 纯函数：分组/格式/排序
  ```
- 表格列：基金名（可跳详情）/ 异常标签 / 年化 / 最大回撤 / 同类分位 / 规模 / 经理任期 / 数据状态。
  - 涨红跌绿（A 股惯例）；`—` 表示口径不一致或缺数，不写 0。
  - 点基金名跳详情：复用 `fund-ranking` 的深链契约，不新造。
- **默认视图 = 异常组**（98 只，分页 20/页）；"其余 112 只"折叠在 `<el-collapse>` 里，展开后分"正常（22）"与"数据不足（90）"两组，同样分页。
- 排序/筛选控件：异常类型多选 + 数据状态（全部/有指标/缺指标），纯前端派生，不重打接口。

### 2.4 入口迁移（P1）

- `WatchlistHeadPrimary.vue:113-159` 图标区（`icon-tool-btn`：刷新 / 导出 / AI 导入 / 实时估值）新增一个按钮 `<IconifyIconOffline icon="ep:data-analysis" />`，tooltip "自选体检"，点击 `router.push({ path: '/asset/fund-checkup' })`。
- 删除 `watchlist/index.vue:86` 的 `<FundCheckupCard />` 与 `:151` 的 import；删除 `FundCheckupCard.vue` 文件（新页面完全替代）。
- 入口不新开侧边栏项（`showLink:false`），符合"放图标区"的诉求。

### 2.5 测试判据（先证必败，再证通过）

| 判据 | 验证方式 |
|---|---|
| 回撤阈值错口径必败 | `git checkout origin/dev -- backend/app/services/fund/fund_checkup.py` 跑新用例：造 `max_drawdown=-35`（百分数），旧代码阈值 0.30 会……也亮（假绿）。故判据要造 **-5** 这种"不该亮"的：旧代码 `abs(5)>=0.30` 仍亮 → 必败；新代码 `5<30` 不亮 → 通过 |
| 同类分位错口径必败 | 造 `percentile=25`（0~100 口径，不该亮"靠后"）：旧代码 `25<0.20` false 不亮（假绿），新代码 `25<20` false 也不亮——要造 `percentile=15`：旧 false、新 true → 必败 |
| 前端显示单位 | 单测 `checkupModel.formatRate(5.35) === '+5.4%'`（不是 '+535%'），`formatRate(-22.82) === '-22.8%'` |
| 异常优先排序 | 造缺数据基金代码在前（`000001`）、有异常基金代码在后（`999999`），断言 `items[0].symbol === '999999'` |
| 默认折叠 | e2e 断言默认只渲染异常组、折叠区 `aria-expanded=false`；点开后渲染"数据不足"分组 |
| 三守卫 | `check_vue_size --threshold 400 --mode fail --baseline` / `check_view_thickness` / `guard_service_size` 只减不增 |

### 2.6 回滚

- 单 commit 原子回滚：`git revert <sha>`；或整分支放弃（worktree 删除不影响 dev）。
- 口径修正与容器迁移可分 2 个 commit：① 后端口径+排序+测试；② 前端页面+入口。任一半出问题可单独 revert。

---

## 3. 不做

- 不做抽屉版（用户已选深度页）。
- 不改风险快照本身的存储单位（牵动全站榜单/详情页，爆炸半径过大）；只在消费端修正口径。
- 不把"数据不足"当异常——它是数据状态，不是基金的问题。
- 不引入 `any`、`position:fixed`、新 CSS 令牌（守卫零容忍）。
