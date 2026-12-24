# 经理「说与做一致性」P2 落地记录（#4037 · 2026-12-24）

## 一、接口契约（真机复核）

| 入口 | 用法 | 实测 |
|---|---|---|
| Web API（本实现采用） | `GET https://www.fundfof.com/api/funds/<code>.OF/manager-consistency`（带 `Referer`） | 002863.OF 58 条 / 012920.OF 28 条 / 021179.OF 12 条 |
| MCP | `sfg_fund_profile(fund_code='<code>.OF', sections=['style_drift'])` | 同上数据，但一次回包约 562K 字符（混带风格漂移 + 微盘洞察） |

**必须带 `.OF` 后缀**：裸码返回空列表。2026-12-24 曾据裸码结果误判「上游没有原文」，
把卡面范围改成「持仓行为温差」；带后缀复测后恢复原范围（更正留痕见评论 `8019862665`）。
选 Web API 不选 MCP 的理由：只要一个块的数据，MCP 会把 500K+ 无关内容一并拖回来。

## 二、字段真实语义（决定实现形态）

| 字段 | 实际是什么 | 实现怎么用 |
|---|---|---|
| `content` | 季报「报告期内基金投资策略和运作分析」全文 | 只用于**摘句 + 定位**，**不落库** |
| `manager_view` | 上游对「小作文」的**改写摘要**（实测不是原文子串） | 原样透传，字段名 `statement`，另标 `statement_verbatim` |
| `consistency_status` | `一致` / `不一致` / `隐形看好` / `隐形看空` | → 三档枚举（前者一致，其余有温差） |
| `action_tag` | `知行合一增持` / `反向清仓` / `悄悄建仓` … | 原样展示，供人复核标签 |
| `analysis_detail[]` | 每行业一条，含 `industry_data` / `stock_data` | 计数与标签的**唯一来源** |

上游另有 `mentioned_industry_count` / `consistent_count` / `inconsistent_count`：本实现
**不采信**，一律从节点重算（两套计数并存必然出现「5 个行业但列了 4 条」），原值只留在
`upstream_counts` 供对账。

## 三、引句定位算法（确定性，无模型）

1. 按 `。！？；` + 换行切句（保留标点，引句要能原样贴回原文）；
2. 先找**行业名**：一级 / 二级 / 括号内细分（`电子（元件/半导体）` 拆出 `电子`、`元件`、`半导体`）；
3. 找不到再用 `manager_view` 与候选句的**最长公共子串**（≥4 字），并剔除
   `_GENERIC_PHRASES`（「行业配置」「结构性机会」这类空话——命中只说明句式相同）；
4. 两步都不中 ⇒ `quote=None` + `quote_reason`，**不编引句**。

真机覆盖（最新一期）：002863.OF 4/5、012920.OF 2/2、021179.OF 5/5 = **11/12**；
唯一未命中的是「隐形持仓」那条（原文本来就没提，正确为空）。

## 四、成本与失效边界

- 独立端点 `/api/products/manager-say-do/`，**不并进** `manager-deep-analysis`：
  并进去等于让「打开经理页」变成一次外部请求（聚合那层的硬规则是请求链路零跨网络）。
- 快照 TTL 7 天（季报频）；负缓存 30 分钟；单飞锁 + 全局 1s 最小间隔；`MANAGER_SAY_DO_ENABLED=0` 一键关停。
- 只落「摘句 + 枚举标签 + 报告期」，**不落原文全文**（不做第二套会过期的原文库）。
- 刷新失败回退旧快照并标 `stale`：十天前的对账比一句「取不到」有用。

## 五、验收对照

| 卡面判据 | 证据 |
|---|---|
| 至少 1 位真实经理跑通「原文 → 引句 → 枚举标签」，引句可定位 | 三位真机通过（黄飙 002863 / 郑希 012920 / 杨宗昌 021179），`quote_offset` 全部命中 `content` |
| 标签与 `analysis_detail` 的 `action_tag` 语义一致 | `upstream_status` + `action_tag` 同行展示，映射表在 `_STATUS_TO_LABEL` |
| 页尾含 FundFOF 出处 | `DeepSayDo` 页脚 + `mda__foot` 双处强制输出 `source_note` |
| 失败降级与负缓存有单测 | `backend/tests/services/test_manager_say_do.py`（33 条）、`test_manager_say_do_endpoint.py`（5 条） |
| 不破坏现有 `deepModel` 与门禁测试 | `test_manager_deep_analysis*` 全绿；`deepSayDo.spec.ts` 8 条源码守卫 |
