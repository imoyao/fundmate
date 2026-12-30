# 跨渠道关联第 3/4 层 + A/C 份额关联（#2504）口径与匹配规则

> 对应 GitHub #2504（设计原稿：`watchlist-type-dimensions-design-2026-09-10.md` §3.8 的「后期 / 远期」三块）。
> 实现落点：`backend/app/services/sync/channel_link_layers.py`（层 3 + 份额）、
> `backend/app/services/stock/stock_fund_links.py` + `adapters/eastmoney_fund_holders.py`（层 4）、
> `backend/app/services/channel_link_types.py`（读侧品类/侧别/标签单一真相源）。

## 一、先把覆盖率口径定死（「宁缺毋滥」）

三块全部沿用既有原则：**关系错了比不显示更糟**——无关联保持 `—`，不报「0 个」，
也不下发容易被读成完整性的覆盖率数字。

| 层 | 关系类型 | 数据源 | 实测口径（backend/invest.db，2026-12-26） | 落点 |
|---|---|---|---|---|
| 层 3 | `index_otc` 指数→场外指数基金 | 本地 `funds` 名称 × `index_catalog`（复用既有匹配器） | 候选 4920，命中 **3140（63.8%）**，闸门拒绝 102 | `channel_link` job（auto，覆盖式重建） |
| A/C 份额 | `share_class` 同基金不同份额 | 本地 `funds` 名称（复用 `parse_share_class` 后缀口径） | **10261 组**多份额基金 → **14064 对** | 同上 |
| 层 4 | `stock_fund` 股票→持股基金 | 东财数据中心「基金持仓明细」（新增数据源） | 按需取，取**持股市值前 20** 只基金 | 详情页按需写缓存（`source='ondemand'`） |

## 二、层 3 匹配规则（被动 vs 增强分型 + 两道闸门）

- **候选**：名称含「指数 / 联接 / 增强」或基金大类=指数型（`fund_variety_id=3`）的**场外**基金；
  排除非联接 ETF（场内 ETF 已由层 1 覆盖）；「ETF 联接」是场外基金，纳入（补齐
  `指数 ←→ 场内 ETF ←→ 场外联接/指数基金` 闭环）。
- **匹配**：复用 `ChannelNameMatcher.match_index`（归一化 + 最长核心名 + 同长度后缀对齐）。
- **闸门（2026-12-26 实库实测后新增）**：
  1. **纯数字核心名拒绝**：`index_catalog` 的「中金300」归一后只剩 `300`，会把
     「平安 300ETF 联接」「国金 300 指数增强」全错配到中金 300；
  2. **地域词一致**：基金名含「美国 / 全球 / 标普 / 纳斯达克 / 恒生 / 港股 / 富时 …」时，
     命中的指数名必须含同词——否则「广发美国房地产」错配境内「房地产」(931775)、
     「易方达标普医疗保健」错配「医疗保健」(H30178)。
  拒绝样本逐条复核均为错配 / 疑似错配（宁缺毋滥）。
- **分型**：名称含「增强」→ `match_type='otc_enhanced_core'`，读侧分组叫「指数增强基金」；
  其余 `otc_passive_core` → 「场外指数基金」。
- **含字母指数代码修正（2026-12-27 首次实跑发现）**：`index_catalog` 有 896 个含字母代码
  （`H30182` / `NDX` / `SPX` / `FTSE`），建链 job 旧的 `_validate_data._digits()` 会剥字母
  （`H11054`→`11054`，含字母的 index_etf 早已如此）或整条丢弃（`NDX`→空），实跑 19916 候选
  只写入 19815（丢/改写 101：index_otc 84 + index_etf 17）。已改为保留 ASCII 字母数字，
  读侧用 `code_variants`（原样 / 去 CSI·CNI·SH·SZ·BJ·HK 前缀 / 裸数字）匹配，`CSIH30182`、`NDX` 均可命中。

## 三、A/C 份额关联规则

- 复用 `manager_correlation.parse_share_class`：单个大写字母 + 可选「类/份额」，
  前面不能是字母数字（避免把 `ETF`/`FOF` 尾字母当份额）。
- **按基础名分组**（不按 `company_id`）：实库 `funds.company_id` 稀疏且同一基金的 A/C
  可能一侧为空（实测「易方达天天理财货币」A/D 为 None、B/C 有值），按公司会劈开同一只基金。
- 组内**至少两个不同份额字母**才算多份额；组内**两两成链**（组规模实测最大 6）——
  只做「主份额→其他」会让 C 份额看不到 E/I 等兄弟。
- 标签：`同基金其他份额`（自选列短称 `份额`）。

## 四、层 4：股票 → 持股基金（新增数据源 · 按需取 + 缓存 + 可降级）

### 数据源选型（实测）

| 候选 | 结论 |
|---|---|
| akshare `stock_report_fund_hold` | 只给**股票维度汇总**（持有基金家数），且日期拼接有 bug（发出 `date=2026--0-9-30` 报 `TypeError`）→ 不用 |
| akshare `stock_report_fund_hold_detail` | 只按**基金代码**查明细 → 方向反了，不用 |
| **东财 datacenter `RPT_MAINDATA_MAIN_POSITIONDETAILS`** | **按 `SECURITY_CODE + REPORT_DATE + ORG_TYPE_CODE="1"` 过滤可用**：2026-06-30 贵州茅台 1697 只基金、2026-09-30 季报亦有数据 → 采用 |

- 只取**前 20**（`sortColumns=HOLD_MARKET_CAP desc`，一次请求）：贵州茅台 1697 只基金在持，
  全量铺进关系表既无展示价值也撑爆详情页；
- 报告期不猜：季末日期倒序试，取第一个有数据的报告期；
- 缓存写 `channel_links`（`link_type='stock_fund'`，`source='ondemand'`），TTL 7 天；
  上游失败 → 有旧缓存用旧缓存，无缓存返回空（前端 `—`）；「确认无人持有」的负结果进程内短缓存 6h；
- **股票端存完整 symbol**（`SH600519`）：实测 1147 只被基金持有的股票里 **195 只与基金裸码同号**
  （000001 平安银行 vs 华夏成长混合A）——其余品类统一裸码，读侧靠 `channel_link_types.side_rules`
  按品类隔离；股票端多做一层存储隔离，撞码时也不会误命中。
- 反向（基金重仓股票）不在「关联标的」区块展示（`FROM_ONLY_TYPES`）：那不是同义标的。

## 五、读侧品类隔离（#2504 新增维度）

- `channel_link_types.LINK_TYPE_SIDES` 单一真相源：`link_type → (from 品类, to 品类)`；
  读侧三处共用（详情页 `related_symbols` / 自选 `watchlist_display`）。
- 同一 `link_type` 标签随**本标的角色**变化（如 `index_otc`：指数侧=「场外指数基金 / 指数增强基金」，
  基金侧=「跟踪指数」）；自选列组标题同样按行品类取视角（`linkGroups.defsFor`）。
- 详情页 `/api/products/related-symbols/` 新增可选 `asset_type`：传了按品类筛侧别，
  **缺省退回旧口径**（仅 `index_etf` / `etf_feeder`，旧调用方行为不变）；前端详情页已传。

## 六、已知边界（不在这张卡里硬凑）

- 层 3 覆盖率 63.8%：跨境 / 商品类名称、名录缺精确指数名、纯数字/地域闸门拒绝的保持 `—`；
- 层 4 只展示持股市值前 20；季报口径只含前十大重仓股，基金覆盖数随报告期变化；
- 份额关联不比较费率 / 规模 / 近 1 年（浮层字段仍只列名称+代码，设计 §3.8 的浮层增强另议）；
- 重建关联需要跑一次 `pdm run sync --job channel_link`（auto 行覆盖式重建；`ondemand` 缓存不受影响）。
