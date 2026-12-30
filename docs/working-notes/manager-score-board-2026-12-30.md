# 探市经理评分榜（2026-12-30 初挂「优选基金池」，同日迁至「黑马候选」档）

> 2026-12-30 迁移：owner 口径「基金的事放基金池，经理的事放黑马候选」，
> 经理评分榜已从 `ExploreFundPoolPanel.vue` 移入 `ExploreBlackhorsePanel.vue`
> （档内切换器：候选池 / 经理评分），`ExploreManagerScoreBoard.vue` 自持金银铜 CSS 变量，
> 不再依赖 `.fp-panel`。

## 解决谁的什么问题

华泰经理评分已全量铺库（`manager_score` provider=`htbr`，2026-12-30 起批量预取无每日上限，
见 [manager-score-batch-prefetch-2026-12-27](./manager-score-batch-prefetch-2026-12-27.md)），
但数据只在**经理详情页**能看，探市页无入口——用户想在探市页直接按综合评分与各能力维度
筛出「同类前 20%」的经理，并一眼看出谁「只有一腿长」（单维度高、其余差）。

## 口径（不要换）

- **数据源**：`manager_score` 表 `provider='htbr'` 的**当前快照**（每人一条，`as_of` 上游截止日）。
  `payload_json.dimensions` 是上游返回的 7 条并列记录：`overall`（综合评价）+ 6 个能力维度
  `profitability` / `stability` / `stock_selection` / `timing` / `risk_control` / `individual`。
- **`percent`** 是同类百分位 0~100（越高越靠前，`(1 − top/num) × 100`）。
  **纳入门槛 `TOP_PERCENT = 80.0`**：`percent >= 80` ⇔ 同类前 20%。
- **各维度同类池大小不同**（`peer_count` 不同），跨维度的绝对差不可比；
  `overall` 是上游独立记录，**不是**我们加权算出来的总分（禁止在前端或后端「自算总分」）。
- **缺失维度不参与该维度榜**（实测 `stock_selection` / `timing` 只有部分经理有），
  但仍出现在其余维度榜，行内 `scores` 该键为 `null`。
- **榜内排序**：按当前维度 `percent` 降序，tie-break：`overall` 降序 → `mgr_code` 升序。
- **「综合出一个，各项再出一个；分项里同时展示综合分，避免长腿将军」**（用户 2026-12-30 拍板）：
  共 7 张榜（`overall` + 6 维），每张榜的行都带全部 7 维 `scores`（含综合分）。

## 数据准入四问（AGENTS.md 强制）

1. **谁在用**：探市「黑马候选」档内的经理评分榜（初版挂优选基金池，同日迁移）；免登录页面；
2. **什么场景**：用户在探市页想「按经理能力维度发现好经理」，先看综合前 20%，再按单维度切换；
3. **缺了会怎样**：空态「暂无经理评分数据」，不影响记账 / 温度 / 其它榜单（降级可接受）；
4. **成本**：请求路径**只读本地 `manager_score` + `managers` + `fund_companies`**，
   零外部请求、零写入、零新表。全量后约 4,452 行、`limit` 截断后单榜最多 500 行。

## 后端 API 契约（只读）

`GET /api/market/manager-score-board/?limit=200`

- `limit`：每张榜返回的最大行数，默认 `200`，夹在 `[1, 500]`；非整数 → 400（`INVALID_PARAMS`）。
- 响应（`{data, message}` 信封同 `/api/market/fund-pool/`）：

```json
{
  "data": {
    "as_of": "2026-12-25",
    "stale": false,
    "threshold": 80.0,
    "total_scored": 638,
    "empty_message": "",
    "boards": [
      {
        "key": "overall",
        "title": "综合评分",
        "description": "同类百分位前 20%（≥ 80）",
        "total": 175,
        "managers": [
          {
            "mgr_code": "5cce9e0ed351",
            "manager_name": "梁辰",
            "company_name": "招商基金",
            "as_of": "2026-12-18",
            "scores": {
              "overall": 99.0,
              "profitability": 98.01,
              "stability": 98.96,
              "stock_selection": 91.05,
              "timing": 70.07,
              "risk_control": 67.67,
              "individual": 40.91
            },
            "overall_rank": 35,
            "overall_peer_count": 3513
          }
        ]
      }
    ]
  },
  "message": "success"
}
```

- `boards` 顺序固定为 `HTBR_ASPECTS` 顺序（`overall` 在前）；`title` 取 `HTBR_ASPECTS` 中文名。
- `total` 是该维度达标人数（**未截断**真实值）；`managers` 最多 `limit` 条。
- `as_of` 取当前快照 `MAX(as_of)`；`stale = 距今 > 45 天`（月度滚动刷新，30 天窗口 + 余量）。
- 无任何评分行：`as_of=None`、`stale=True`、`total_scored=0`、`boards=[]`、
  `empty_message='暂无经理评分数据'`。
- `managers` 表查不到对应经理时，`manager_name` / `company_name` 返回 `null`（不丢行、不造名）。
- 不新增免登录白名单（与 `/api/market/fund-pool/` 等探市只读接口同一策略）。

## 文件

- 后端服务：`backend/app/services/manager/manager_score_board.py`（新，纯只读装配）
- 后端路由：`backend/app/domains/market/views.py` 新增 `GET /api/market/manager-score-board/`
- 后端测试：`backend/tests/services/test_manager_score_board.py`（新）
- API 清单：`docs/spec/api.md` 自动段（`scripts/check_api_conventions.py --write` 重生成）
- 前端接口：`frontend/src/api/managerScoreBoard.ts`（新）
- 前端组合式：`frontend/src/views/explore/exploreView/useManagerScoreBoard.ts`（新）
- 前端榜单组件：`frontend/src/views/explore/exploreView/ExploreManagerScoreBoard.vue`（新，≤ 400 行）
- 前端挂载点：`frontend/src/views/explore/exploreView/ExploreBlackhorsePanel.vue`
  （档内切换器：候选池 / 经理评分；选中经理评分时渲染上面那个子组件，候选池表格逻辑不动）

## 前端要点

- 档内切换器追加「经理评分」（`SegmentedControl`，禁用 `el-segmented`）；
  候选池数据为空/失败时「经理评分」仍应可达（不被候选池空态挡住）。
- 「经理评分」榜内再放一组 7 项子切换（`overall` + 6 维，用 `board.title`）；
  每行展示：序号、基金经理（姓名 + 公司，点击走 `managerRoute(mgr_code)` 到经理详情页）、
  **综合评分**与当前维度分（其余维度列由设计取舍；缺失显示「—」不显示 0）。
- 头部显示 `as_of`（stale 时改用「数据截至」语气）与口径说明（同类百分位 ≥ 80 = 前 20%，
  按当前维度排序；`total` 与 `managers.length` 不一致时写明「共 N 位 · 展示前 M 位」）。
- 文案遵循 `frontend/design.md` 信息密度与禁硬编码 hex、禁 emoji；不写公式式解释；
  「同类百分位是什么」需要说明时放问号悬停（`BasisTip`），不占正文。
- 空态「暂无经理评分数据」，失败态「数据暂时取不到，请稍后重试」，不造样例数据。

## 验收判据

- 后端：`backend/tests/services/test_manager_score_board.py` 覆盖：
  空库、阈值过滤、排序与 tie-break、缺失维度、`limit` 截断（`total` 不截断）、
  经理信息缺失降级、接口信封与 `limit` 非法值 400；`ruff check` 通过；
  `scripts/check_api_conventions.py` 通过；`scripts/guard_service_size.py` 通过。
- 前端：新增单测（纯格式化 / 组合式）、`pnpm typecheck`、`eslint --max-warnings 0`、
  `prettier --check`、`node scripts/check_vue_size.mjs --mode fail` 通过。
- 走查：探市「黑马候选」档切到「经理评分」→ 7 张子榜可切、排序按当前维度、行内可见综合分、
  点经理名进经理详情页；优选基金池原有榜单行为不变且不再出现「经理评分」项。

## 回滚

- 纯新增只读接口与 UI 挂载点；回滚 = revert 该 PR（去掉 `ExploreFundPoolPanel.vue` 里
  「经理评分」选项与新增文件），不影响既有数据、表与调度。
