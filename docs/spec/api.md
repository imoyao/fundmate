---
title: 核心 API 端点清单（api）
---

# 核心 API 端点清单（api）

本文件收录核心 API 完整端点清单（原 SPEC 第 8 章），属于**随代码演进**的事实标准。路由以 `backend/app/domains/*/views.py` 为准。

> **文档分工（#1611 修订，2026-09-19）**：本文件分两部分——
> ① **第 1 节「核心端点」**：人工维护，带功能说明，用于快速检索「这个能力由哪个接口提供」；
> ② **文末「全量端点清单」自动生成段**：由 `scripts/check_api_conventions.py --write` 从
> `app.url_map` **逐条生成**（131 条），是**全量且与实现一致**的权威清单。
> 此前该文件只列 30/131 条却自称「事实标准」，被 #1611 判定为**已滞后**；现由守卫
> （同名脚本，接入 CI + pre-commit）保证自动段与实现零漂移——改路由后重跑 `--write` 即可。

## 1. 核心端点（人工维护，带功能说明）

|方法|接口路径|功能说明|
|---|---|---|
|GET|/api/mcp/connections/|当前登录用户已连接的 MCP 服务（只含可展示字段，无 token）|
|POST|/api/mcp/connections/static/|保存用户自带 API Key（静态凭据型 MCP），按 user_id 隔离|
|DELETE|/api/mcp/connections/{provider}/|断开连接并尝试通知上游撤销|
|POST|/api/mcp/oauth/begin/|发起浏览器授权，返回授权 URL 与一次性 state|
|GET|/api/mcp/oauth/callback/|OAuth 回调（免登录），凭一次性 state 认领用户并落库|
|POST|/api/funds/redeem-fee/estimate/|预估基金赎回费用及费率分布，支持全仓与指定份额模式|
|POST|/api/funds/{fund_code}/fee-sync/|同步单只基金的申购/赎回费率信息|
|GET/POST|/api/positions/|持仓列表查询、新增持仓|
|PATCH/DELETE|/api/positions/{id}/|更新、删除单条持仓（支持 `delete_transactions` 参数）|
|**GET**|**/api/positions/{id}/transactions/**|**获取持仓的关联交易明细**|
|GET|/api/transactions/|交易流水分页筛选查询（行内附 `position_state`：`held`/`cleared`/`account`，由后端按 `ownership_status` + 持仓行是否存在判定，前端不自行按 `position_id` 推断）|
|**GET**|**/api/transactions/{id}/**|**单条流水详情**（交易流水页「行展开详情」**按需取用**）：在列表行全部字段之上追加 `import_hash` / `updated_at` / `plan_id` / `position`（当前份额、清仓时间）；`position_id` 悬空或为资金流水时 `position` 为 `null`。跨家庭与不存在同返 404（不区分「无权访问」，避免泄漏行是否存在）。**不要并进列表**——那些字段一次只看一行，并进列表等于每页 20 行各算一遍。|
|**GET**|**/api/transactions/summary/**|**交易流水汇总（汇总条数据源）**：与列表**同一组筛选参数**（`type` / `time_range` / `start_date` / `end_date` / `status` / `asset_type` / `symbol`），但**无分页**。返回 `{buy:{count,amount}, sell:{…}, dividend:{…}, fee, net_invested}`（金额单位元）。口径固定：`净投入 = 买入 + 手续费 − 卖出 − 分红`（手续费不摊进买入，四个数各自可核）；**分红按 `dividend` + `dividend_cash` 两码合计**（真机两码并存，只认一个会少算现金分红，且列表与汇总少的是同一批、看起来自洽）。与列表共用同一套 WHERE 与**独立聚合查询**——不要拿列表 `data` 求和：那是「这一页的 20 条」，会得到一个像总计的错数。|
|**GET**|**/api/transactions/export/**|**交易记录一键导出 CSV**（P2-15）：全家庭交易流水，列与导入模板对齐（交易日期/确认日期/资产类型/代码/名称/业务类型/账户/数量/价格/手续费/金额/状态/备注）；金额用 `Money` 精度换算分→元；响应 `Content-Type: text/csv` + `Content-Disposition: attachment; filename="transactions_{YYYY-MM-DD}.csv"`；需鉴权（JWT），非探市公开端点。|
|GET/POST|/api/assets/|通用资产负债查询（支持 `exclude` 参数排除负债）、新增|
|PATCH/DELETE|/api/assets/{id}/|更新、删除通用资产|
|**GET**|**/api/assets/summary/**|**新增轻量汇总接口**：返回 `cash/fixed/liability/receivable/insurance` 各资产大类汇总金额（`value`）及中文标签（`label`），用于"全面盘点"顶部卡片按需快速展示。|
|GET|/api/summary/|仪表盘总资产汇总数据|
|GET|/api/funds/search/|基金模糊搜索|
|GET|/api/funds/managers/search/|基金经理搜索|
|GET|/api/funds/advisors/{code}/holdings/|投顾组合当前持仓（#1468）：最新快照日的成分基金与占比，每只带 `in_local_db` 标注是否已收录本地 `funds` 表|
|GET|/api/funds/advisors/{code}/adjusts/|投顾组合调仓明细（#1468）：按调仓日倒序分组，`?limit=N`（缺省 10 上限 50）、`?date=YYYY-MM-DD` 精确取某日；且慢走官方 GraphQL（`source='qieman_official'`），计划型组合（且慢官方返回空）回退由持仓快照序列推导（`source='qieman'`）|
|GET|/api/securities/search/|证券股票搜索|
|GET/POST|/api/watchlist/items/|自选资产列表、新增|
|PATCH/DELETE|/api/watchlist/items/{item_id}/|更新、删除自选|
|GET/POST|/api/watchlist/groups/|自选分组列表、创建|
|PATCH/DELETE|/api/watchlist/groups/{group_id}/|更新、删除分组|
|POST/DELETE|/api/watchlist/items/{item_id}/groups/{group_id}/|资产绑定/解绑分组|
|GET/POST|/api/watchlist/tags/|标签列表、创建|
|DELETE|/api/watchlist/tags/{tag_id}/|删除标签|
|POST/DELETE|/api/watchlist/items/{item_id}/tags/{tag_id}/|资产绑定/解绑标签|
|POST|/api/funds/nav/|基金净值批量查询（响应格式为数组）|
|GET|/api/performance/xirr/|年化收益率查询（`scope` = position / portfolio / symbol / `ledger`；`ledger` 档按 `ledger_id` 只算该账户的流水与市值，#3287；响应含 `cashflow_basis` 口径标识，见 `cashflow-layers.md`）|
|**GET/POST**|**/api/portfolios/**|**组合列表（返回 id/name/purpose/created_at）、创建组合**|
|**GET/PATCH**|**/api/portfolios/{id}/**|**获取详情、更新组合**|
|**DELETE**|**/api/portfolios/{id}/**|**软删除组合（自动解绑关联账户）**|
|**GET**|**/api/portfolios/{id}/holdings/**|**组合持仓明细（聚合关联账户的 positions + assets）**|
|PATCH|/api/ledgers/{id}/|更新账户时已支持设置 `portfolio_id`、`linked_cash_ledger_id`、`fee_config`|
|**GET**|**/api/ledgers/overview/**|**账户资金全景（按类型分组市值、负债、净资产、已删除账户）**|
|**POST**|**/api/ledgers/{id}/migrations/**|**批量迁移持仓到同类型目标账户**|
|**GET**|**/api/temperature/overview**|**获取温度概览（含综合温度、单值指标、复合指标、多维列表数据如乖离率）** ✅ 已实现|
|POST|/api/agent/chat/|账本精灵对话。请求体：`message`（本轮输入）、`session_id`（可选，首轮不传由服务端开新会话）、`goal`（可选，仅新建会话时生效）、`turn_id`（可选，本轮请求 id，取消端点按轮定向取消）、`thinking`（可选，**深度思考档位**：`auto` 缺省=服务端默认 / `fast` 显式关思考、首字更快 / `deep` 显式开思考；非法值 422）。响应四态：`clarify`（信息不足需追问）/ `result`（含 `blocks` 结构化块）/ `error` / `cancelled`（该轮从未发生）。|
|POST|/api/agent/feedback/|消息赞踩反馈（#3758 P1）。请求体：`session_id`（必有，须归属当前用户）、`message_id`（服务端消息 id，2026-12-19 起；此前是前端本地 id，读回对不上）、`rating`（`like` / `dislike`，非法值 422）。幂等 upsert：同一用户对同一消息只一行，重复提交 / 换赞踩改这一行；他人会话 404（不泄露存在性）。|
|GET|/api/agent/feedback/?session_id=...|读回本人在某会话里已表态的赞踩（2026-12-19 用户「加上」）：一次返回 `{session_id, ratings: {message_id: rating}}`，供刷新 / 回放历史会话时回填按钮态。`session_id` 必有（缺 / 空 422）；归属校验与写入同口径（他人 / 不存在 404）。`message_id` 是**服务端**消息 id（`agent_session.messages[].id` / turn 信封的 `message_id`）。|
|DELETE|/api/agent/feedback/?message_id=...|撤销本人对某条消息的赞踩（用户 2026-12-19：误点一次也要能撤销）。`message_id` 必有（缺 / 空 422）。幂等：本来就未表态返回 `{message_id, withdrawn: false}`，不报 404；删除后该消息回到「未表态」，可再次 POST 重新表态。归属由 `user_id` 过滤收口（他人的行匹配不上，删不了）。|
|GET|/api/agent/memories/|本人长期记忆列表（D149）：`[{id, key, label, value, source, hit_count, last_used_at, created_at}]`；列表键的 `value` 为数组，单用户上限 20 条。|
|DELETE|/api/agent/memories/{id}/|删除单条长期记忆；不属于本人一律 404（不泄露存在性）。|
|DELETE|/api/agent/memories/|清空本人全部长期记忆，返回 `{deleted}`；空表返回 0（幂等）。**无写端点**——记忆只能从对话产生（D149）。|

> 注：`/api/portfolios/{id}/summary/` 组合概览端点计划在 P2 实现，当前不提供。

<!-- AUTO-ENDPOINTS:START（由 scripts/check_api_conventions.py --write 生成，勿手改） -->

全量端点清单（共 **436** 条）：由 `scripts/check_api_conventions.py --write` 从
`backend/app/domains/**/views.py` 的 `@<bp>.<method>(...)` 装饰器静态生成，**禁止手改**——
改路由后重跑该命令即可；CI 守卫会校验本段与实现逐条一致（不一致即红灯）。

| 方法 | 路径 | 处理函数 |
|---|---|---|
| GET | `/api/agent/capabilities/` | `agent_capabilities` |
| POST | `/api/agent/chat/` | `agent_chat` |
| POST | `/api/agent/chat/cancel/` | `agent_chat_cancel` |
| POST | `/api/agent/chat/stream/` | `agent_chat_stream` |
| DELETE | `/api/agent/feedback/` | `agent_feedback_withdraw` |
| GET | `/api/agent/feedback/` | `agent_feedback_list` |
| POST | `/api/agent/feedback/` | `agent_feedback_submit` |
| GET | `/api/agent/llm-configs/` | `llm_config_list` |
| POST | `/api/agent/llm-configs/` | `llm_config_create` |
| DELETE | `/api/agent/llm-configs/<int:config_id>/` | `llm_config_delete` |
| PUT | `/api/agent/llm-configs/<int:config_id>/` | `llm_config_update` |
| POST | `/api/agent/llm-configs/probe/` | `llm_config_probe` |
| POST | `/api/agent/llm-configs/test/` | `llm_config_test` |
| DELETE | `/api/agent/memories/` | `agent_memories_clear` |
| GET | `/api/agent/memories/` | `agent_memories` |
| DELETE | `/api/agent/memories/<int:memory_id>/` | `agent_memory_delete` |
| PUT | `/api/agent/model-selection/` | `agent_model_selection_set` |
| GET | `/api/agent/models/` | `agent_models_catalog` |
| GET | `/api/agent/sessions/` | `agent_sessions` |
| DELETE | `/api/agent/sessions/<session_id>/` | `agent_session_delete` |
| GET | `/api/agent/sessions/<session_id>/` | `agent_session_detail` |
| GET | `/api/agent/sessions/<session_id>/traces/` | `agent_session_traces` |
| GET | `/api/alerts/` | `list_family_alerts` |
| POST | `/api/alerts/` | `create_family_alert` |
| DELETE | `/api/alerts/<int:alert_id>/` | `remove_family_alert` |
| PATCH | `/api/alerts/<int:alert_id>/` | `patch_family_alert` |
| POST | `/api/alerts/batch/` | `apply_family_alert_batch` |
| GET | `/api/alerts/events/` | `get_alert_events` |
| PUT | `/api/alerts/events/` | `update_alert_events` |
| GET | `/api/alerts/events/target/` | `get_alert_event_target` |
| POST | `/api/alerts/events/target/` | `save_alert_event_target` |
| GET | `/api/alerts/overview/` | `family_alerts_overview` |
| POST | `/api/alerts/preset-apply/` | `apply_preset` |
| GET | `/api/alerts/target/` | `family_alert_target` |
| GET | `/api/asset-metadata/` | `list_asset_metadata` |
| PUT | `/api/asset-metadata/` | `upsert_asset_metadata` |
| GET | `/api/assets/` | `list_assets` |
| POST | `/api/assets/` | `create_asset` |
| DELETE | `/api/assets/<int:id>/` | `delete_asset` |
| PATCH | `/api/assets/<int:id>/` | `update_asset` |
| GET | `/api/assets/<int:id>/value-at/` | `get_asset_value_at` |
| GET | `/api/assets/<int:id>/value-events/` | `list_asset_value_events` |
| GET | `/api/assets/summary/` | `get_assets_summary` |
| POST | `/api/auth/logout/` | `logout` |
| GET | `/api/auth/me/` | `me` |
| POST | `/api/auth/resolve/` | `resolve_identifier` |
| GET | `/api/dividends/summary/` | `get_dividend_summary` |
| DELETE | `/api/dividends/target/` | `delete_dividend_target` |
| PUT | `/api/dividends/target/` | `put_dividend_target` |
| POST | `/api/e-account/attribution/` | `attribution` |
| POST | `/api/e-account/reconcile/` | `reconcile` |
| GET | `/api/e-account/reconciliation/` | `reconciliation` |
| POST | `/api/families/` | `create_family` |
| GET | `/api/families/<int:family_id>/members/` | `list_family_members` |
| GET | `/api/families/members/profiles/` | `list_member_profiles` |
| POST | `/api/families/members/profiles/` | `create_member_profile` |
| DELETE | `/api/families/members/profiles/<int:member_id>/` | `delete_member_profile` |
| PATCH | `/api/families/members/profiles/<int:member_id>/` | `update_member_profile` |
| POST | `/api/families/members/profiles/invite/` | `invite_member_profile` |
| GET | `/api/feedlog-token/` | `feedlog_token` |
| POST | `/api/feedlog-token/` | `feedlog_token` |
| GET | `/api/financial-plan/` | `get_financial_plan` |
| PUT | `/api/financial-plan/` | `put_financial_plan` |
| GET | `/api/funds/<string:fund_code>/fee-rates/` | `get_fund_fee_rates` |
| POST | `/api/funds/<string:fund_code>/fee-sync/` | `sync_fund_fees` |
| GET | `/api/funds/<string:fund_code>/nav/` | `get_fund_nav` |
| GET | `/api/funds/<string:fund_code>/nav/resolve/` | `resolve_fund_nav` |
| GET | `/api/funds/<string:fund_code>/similar/` | `get_similar_funds_view` |
| GET | `/api/funds/<string:fund_code>/style/history/` | `get_fund_style_history_view` |
| GET | `/api/funds/<string:fund_code>/style/latest/` | `get_fund_style_latest` |
| GET | `/api/funds/advisors/<string:code>/adjusts/` | `get_advisor_adjusts` |
| GET | `/api/funds/advisors/<string:code>/compare/` | `get_advisor_comparison` |
| GET | `/api/funds/advisors/<string:code>/holdings-history/` | `get_advisor_holdings_history` |
| GET | `/api/funds/advisors/<string:code>/holdings/` | `get_advisor_holdings` |
| GET | `/api/funds/advisors/<string:code>/industries/` | `get_advisor_industries` |
| GET | `/api/funds/advisors/<string:code>/style-compare/` | `get_advisor_style_compare` |
| GET | `/api/funds/compare/` | `get_fund_compare` |
| GET | `/api/funds/managers/search/` | `search_managers` |
| POST | `/api/funds/nav/` | `get_fund_nav_by_date` |
| POST | `/api/funds/nav/resolve/` | `resolve_fund_nav_batch` |
| GET | `/api/funds/overlap/` | `get_holding_overlap` |
| GET | `/api/funds/overlap/correlation/` | `get_holding_correlation` |
| GET | `/api/funds/portfolio-cost/` | `get_portfolio_cost` |
| GET | `/api/funds/portfolio-risk/` | `get_portfolio_risk` |
| POST | `/api/funds/redeem-fee/estimate/` | `estimate_redeem_fee` |
| GET | `/api/funds/search/` | `search_funds` |
| GET | `/api/funds/source-concentration/` | `get_portfolio_source_concentration` |
| GET | `/api/funds/style/portfolio/` | `get_portfolio_style` |
| GET | `/api/health` | `health_check` |
| POST | `/api/importers/aliases/` | `remember_aliases` |
| POST | `/api/importers/confirm/` | `confirm_import` |
| POST | `/api/importers/guess-codes/` | `guess_codes` |
| POST | `/api/importers/holdings/confirm/` | `confirm_holding_import` |
| POST | `/api/importers/holdings/parse/` | `parse_holding_file` |
| POST | `/api/importers/parse/` | `parse_file` |
| POST | `/api/importers/refresh-duplicates/` | `refresh_duplicates` |
| POST | `/api/importers/sell-gap/` | `check_sell_gap` |
| GET | `/api/importers/template/<template_type>/` | `download_import_template` |
| GET | `/api/insight/tips/` | `get_tips` |
| GET | `/api/ledgers/` | `list_ledgers` |
| POST | `/api/ledgers/` | `create_ledger` |
| DELETE | `/api/ledgers/<int:ledger_id>/` | `delete_ledger` |
| GET | `/api/ledgers/<int:ledger_id>/` | `get_ledger` |
| PATCH | `/api/ledgers/<int:ledger_id>/` | `update_ledger` |
| POST | `/api/ledgers/<int:ledger_id>/archive/` | `archive_ledger` |
| POST | `/api/ledgers/<int:ledger_id>/cash-like/reverse-repo/settle/` | `settle_reverse_repo_flow` |
| POST | `/api/ledgers/<int:ledger_id>/migrations/commit/` | `commit_migration` |
| POST | `/api/ledgers/<int:ledger_id>/migrations/preview/` | `preview_migration` |
| GET | `/api/ledgers/<int:ledger_id>/pending-estimate/` | `get_ledger_pending_estimate` |
| GET | `/api/ledgers/<int:ledger_id>/positions/` | `get_ledger_positions` |
| DELETE | `/api/ledgers/<int:ledger_id>/positions/<int:position_id>/` | `delete_ledger_position` |
| PATCH | `/api/ledgers/<int:ledger_id>/positions/<int:position_id>/` | `update_ledger_position` |
| GET | `/api/ledgers/<int:ledger_id>/summary/` | `get_ledger_summary` |
| GET | `/api/ledgers/<int:ledger_id>/transactions/` | `get_ledger_transactions` |
| PATCH | `/api/ledgers/<int:ledger_id>/transactions/<int:transaction_id>/` | `update_ledger_transaction` |
| POST | `/api/ledgers/<int:ledger_id>/unarchive/` | `unarchive_ledger` |
| GET | `/api/ledgers/fund-aggregation/` | `get_fund_aggregation` |
| DELETE | `/api/ledgers/orphan/` | `delete_orphan_data` |
| GET | `/api/ledgers/orphan/detail/` | `get_orphan_detail` |
| POST | `/api/ledgers/orphan/migrations/` | `migrate_orphan_data` |
| GET | `/api/ledgers/overview/` | `get_ledgers_overview` |
| PATCH | `/api/ledgers/reorder/` | `reorder_ledgers` |
| GET | `/api/ledgers/sales-institutions/` | `list_sales_institutions` |
| GET | `/api/ledgers/securities-aggregation/` | `get_securities_aggregation` |
| GET | `/api/market/asset/<asset_key>/history/` | `get_market_asset_history` |
| GET | `/api/market/blackhorse-candidates/` | `get_blackhorse_candidates` |
| GET | `/api/market/fund-pool/` | `get_fund_pool` |
| GET | `/api/market/industry-emotion/` | `get_industry_emotion` |
| GET | `/api/market/industry-pbroe/` | `get_industry_pbroe` |
| GET | `/api/market/manager-score-board/` | `get_manager_score_board` |
| GET | `/api/market/overview/` | `get_market_overview` |
| GET | `/api/market/qiangungun-industry/` | `get_qiangungun_industry` |
| GET | `/api/market/qiangungun-signal/` | `get_qiangungun_signal` |
| GET | `/api/market/qiangungun-stockbond/` | `get_qiangungun_stockbond` |
| GET | `/api/mcp/connections/` | `list_mcp_connections` |
| DELETE | `/api/mcp/connections/<provider>/` | `disconnect` |
| POST | `/api/mcp/connections/<provider>/accounts/` | `list_sync_accounts` |
| POST | `/api/mcp/connections/<provider>/cli-login/` | `start_cli_login` |
| GET | `/api/mcp/connections/<provider>/cli-login/<session_id>/` | `poll_cli_login` |
| POST | `/api/mcp/connections/<provider>/flows/commit/` | `commit_provider_flows` |
| POST | `/api/mcp/connections/<provider>/flows/detail/refresh/` | `refresh_provider_flow_detail` |
| POST | `/api/mcp/connections/<provider>/flows/preview/` | `preview_provider_flows` |
| POST | `/api/mcp/connections/<provider>/flows/preview/tasks/` | `preview_provider_flows_async` |
| GET | `/api/mcp/connections/<provider>/flows/preview/tasks/<int:task_id>/` | `flow_preview_task_status` |
| GET | `/api/mcp/connections/<provider>/links/` | `list_provider_links` |
| POST | `/api/mcp/connections/<provider>/links/` | `bind_provider_account` |
| DELETE | `/api/mcp/connections/<provider>/links/<group>/<upstream_account_id>/` | `unbind_provider_account` |
| POST | `/api/mcp/connections/<provider>/sync/` | `sync_provider_data` |
| GET | `/api/mcp/connections/<provider>/sync/<int:task_id>/` | `sync_task_status` |
| GET | `/api/mcp/connections/<provider>/tools/` | `list_provider_tools` |
| POST | `/api/mcp/connections/<provider>/verify/` | `verify_connection` |
| POST | `/api/mcp/connections/static/` | `connect_static_token` |
| POST | `/api/mcp/connectors/cli-callback/` | `cli_login_callback` |
| GET | `/api/mcp/ledgers/<int:ledger_id>/flow-options/` | `ledger_flow_options` |
| GET | `/api/mcp/ledgers/<int:ledger_id>/sync/` | `ledger_sync` |
| POST | `/api/mcp/oauth/begin/` | `begin_oauth` |
| GET | `/api/mcp/oauth/callback/` | `oauth_callback` |
| GET | `/api/mcp/providers/` | `list_providers` |
| GET | `/api/meta/asset-operations/` | `get_asset_operations` |
| GET | `/api/notifications/` | `list_notifications` |
| DELETE | `/api/notifications/<int:notification_id>/` | `delete_notification` |
| PATCH | `/api/notifications/<int:notification_id>/read/` | `mark_notification_read` |
| POST | `/api/notifications/<int:notification_id>/stop-rule/` | `stop_notification_rule` |
| POST | `/api/notifications/clear-archive/` | `clear_archive` |
| POST | `/api/notifications/read-all/` | `mark_all_read` |
| GET | `/api/notifications/unread-count/` | `get_unread_count` |
| GET | `/api/nt-signal/overview/` | `get_overview` |
| GET | `/api/nt-signal/subscription/` | `get_subscription` |
| PUT | `/api/nt-signal/subscription/` | `put_subscription` |
| POST | `/api/ocr/parse/` | `ocr_parse_text` |
| POST | `/api/ocr/recognize/` | `ocr_recognize` |
| GET | `/api/performance/money-fund-income/` | `get_money_fund_income` |
| GET | `/api/performance/twr/` | `get_twr` |
| GET | `/api/performance/xirr/` | `get_xirr` |
| GET | `/api/portfolios/` | `list_portfolios` |
| POST | `/api/portfolios/` | `create_portfolio` |
| DELETE | `/api/portfolios/<int:portfolio_id>/` | `delete_portfolio` |
| GET | `/api/portfolios/<int:portfolio_id>/` | `get_portfolio` |
| PATCH | `/api/portfolios/<int:portfolio_id>/` | `update_portfolio` |
| GET | `/api/portfolios/<int:portfolio_id>/holdings/` | `get_portfolio_holdings` |
| POST | `/api/portfolios/industry-map/refresh/` | `refresh_industry_map` |
| GET | `/api/positions/` | `list_positions` |
| POST | `/api/positions/` | `create_position` |
| DELETE | `/api/positions/<int:id>/` | `delete_position` |
| PATCH | `/api/positions/<int:id>/` | `update_position` |
| GET | `/api/positions/<int:id>/advisor-context/` | `get_position_advisor_context` |
| POST | `/api/positions/<int:id>/recompute/` | `recompute_position` |
| POST | `/api/positions/<int:id>/settle/` | `settle_bank_wealth_position` |
| GET | `/api/positions/<int:id>/transactions/` | `get_position_transactions` |
| POST | `/api/positions/<int:id>/transfer/` | `submit_venue_transfer` |
| POST | `/api/positions/allocate-value/` | `allocate_position_value` |
| POST | `/api/positions/bond-convert/` | `submit_bond_convert` |
| POST | `/api/positions/conversion/` | `submit_conversion` |
| POST | `/api/positions/conversion/estimate/` | `estimate_conversion` |
| POST | `/api/positions/preview/` | `preview_position` |
| GET | `/api/positions/transfer-todos/` | `list_transfer_todos` |
| POST | `/api/positions/validate/` | `validate_trade_order` |
| GET | `/api/products/advisor-profile/` | `advisor_profile` |
| GET | `/api/products/bond-profile/` | `bond_profile` |
| GET | `/api/products/compare/` | `product_compare` |
| GET | `/api/products/compare/trend/` | `product_compare_trend` |
| GET | `/api/products/etf-tracking/` | `etf_tracking` |
| GET | `/api/products/fund-checkup/` | `fund_checkup` |
| GET | `/api/products/fund-evidence/` | `fund_evidence` |
| GET | `/api/products/fund-holdings-detail/` | `fund_holdings_detail` |
| GET | `/api/products/fund-performance/` | `fund_performance` |
| GET | `/api/products/fund-profile/` | `fund_profile` |
| GET | `/api/products/fund-risk-ranking/` | `fund_risk_ranking` |
| GET | `/api/products/fund-risk-types/` | `fund_risk_types` |
| GET | `/api/products/index-catalog/` | `index_catalog_list` |
| GET | `/api/products/index-etf-compare/` | `index_etf_compare` |
| GET | `/api/products/index-profile/` | `index_profile` |
| GET | `/api/products/index-quotes/` | `index_quotes` |
| GET | `/api/products/index-returns/` | `index_returns` |
| GET | `/api/products/index-signals/` | `index_signals` |
| GET | `/api/products/index-weights/` | `index_weights` |
| GET | `/api/products/industry-profile/` | `industry_profile` |
| DELETE | `/api/products/manager-cap-tier-override/` | `manager_cap_tier_override_clear` |
| POST | `/api/products/manager-cap-tier-override/` | `manager_cap_tier_override_set` |
| GET | `/api/products/manager-career/` | `get_manager_career_view` |
| GET | `/api/products/manager-career/candidates/` | `get_manager_career_candidates_view` |
| POST | `/api/products/manager-career/confirm/` | `confirm_manager_career_view` |
| POST | `/api/products/manager-career/reject/` | `reject_manager_career_view` |
| GET | `/api/products/manager-compare/` | `manager_compare` |
| GET | `/api/products/manager-decision-card/access/` | `get_manager_decision_card_access_view` |
| POST | `/api/products/manager-decision-card/access/` | `request_manager_decision_card_access_view` |
| POST | `/api/products/manager-decision-card/review/` | `review_manager_decision_card_view` |
| GET | `/api/products/manager-deep-analysis/` | `manager_deep_analysis` |
| GET | `/api/products/manager-evidence/` | `manager_evidence` |
| GET | `/api/products/manager-holdings/` | `manager_holdings` |
| POST | `/api/products/manager-narrative/` | `manager_narrative_view` |
| GET | `/api/products/manager-profile/` | `manager_profile` |
| GET | `/api/products/manager-report-html/` | `manager_report_html_view` |
| GET | `/api/products/manager-report-snapshots/` | `list_manager_report_snapshots_view` |
| GET | `/api/products/manager-report-snapshots/<int:snapshot_id>/` | `get_manager_report_snapshot_view` |
| POST | `/api/products/manager-report-snapshots/<int:snapshot_id>/archive-ima/` | `archive_manager_report_snapshot_ima_view` |
| GET | `/api/products/manager-report-snapshots/<int:snapshot_id>/compare/` | `compare_with_previous_snapshot_view` |
| GET | `/api/products/manager-report-snapshots/<int:snapshot_id>/html/` | `manager_report_snapshot_html_view` |
| GET | `/api/products/manager-report-snapshots/compare/` | `compare_manager_report_snapshots_view` |
| GET | `/api/products/manager-report-snapshots/versions/` | `manager_report_versions_view` |
| GET | `/api/products/manager-report-tasks/` | `get_manager_report_task_view` |
| POST | `/api/products/manager-report-tasks/` | `create_manager_report_task_view` |
| GET | `/api/products/manager-say-do/` | `manager_say_do` |
| GET | `/api/products/manager-score/` | `manager_score` |
| GET | `/api/products/manager-series/` | `manager_series` |
| GET | `/api/products/manager-tenures/` | `manager_tenures` |
| POST | `/api/products/narrative/` | `product_narrative` |
| GET | `/api/products/pro-allocation/` | `pro_allocation` |
| GET | `/api/products/pro-diagnosis/` | `pro_fund_diagnosis` |
| GET | `/api/products/pro-insight/` | `pro_insight` |
| GET | `/api/products/pro-risk/` | `pro_risk` |
| GET | `/api/products/pro/` | `pro_status` |
| GET | `/api/products/related-symbols/` | `related_symbols` |
| GET | `/api/products/resolve/` | `resolve_product` |
| GET | `/api/products/stock-profile/` | `stock_profile` |
| GET | `/api/products/trade-timeline/` | `product_trade_timeline` |
| GET | `/api/products/trend/` | `product_trend` |
| POST | `/api/reconciliation/adjustments/` | `apply_adjustment` |
| GET | `/api/reconciliation/bond-conversions/` | `list_bond_conversions` |
| POST | `/api/reconciliation/bond-conversions/<int:bond_id>/<int:stock_id>/ignore/` | `ignore_bond_conversion` |
| POST | `/api/reconciliation/bond-conversions/apply/` | `apply_bond_conversion` |
| GET | `/api/reconciliation/bond-conversions/ignored/` | `list_bond_conversion_ignored` |
| DELETE | `/api/reconciliation/bond-conversions/ignored/<int:ignore_id>/` | `revoke_bond_conversion_ignore` |
| GET | `/api/reconciliation/dangling-refs/` | `list_dangling_refs` |
| GET | `/api/reconciliation/dangling-refs/delete-preview/` | `preview_dangling_delete` |
| POST | `/api/reconciliation/dangling-refs/delete-undo/` | `undo_dangling_delete` |
| POST | `/api/reconciliation/dangling-refs/delete/` | `delete_dangling_refs` |
| GET | `/api/reconciliation/dangling-refs/enrich-preview/` | `preview_dangling_enrichment` |
| POST | `/api/reconciliation/dangling-refs/enrich-undo/` | `undo_dangling_enrichment` |
| POST | `/api/reconciliation/dangling-refs/enrich/` | `enrich_dangling_refs` |
| GET | `/api/reconciliation/dangling-refs/mislink-preview/` | `preview_dangling_mislink` |
| POST | `/api/reconciliation/dangling-refs/mislink-undo/` | `undo_dangling_mislink` |
| POST | `/api/reconciliation/dangling-refs/mislink/` | `fix_dangling_mislink` |
| GET | `/api/reconciliation/dangling-refs/mislinked/` | `list_mislinked_refs` |
| GET | `/api/reconciliation/dangling-refs/preview/` | `preview_dangling_reattach` |
| POST | `/api/reconciliation/dangling-refs/reattach/` | `reattach_dangling_refs` |
| GET | `/api/reconciliation/dangling-refs/rebuild-batch-preview/` | `preview_dangling_rebuild_batch` |
| POST | `/api/reconciliation/dangling-refs/rebuild-batch-undo/` | `undo_dangling_rebuild_batch` |
| POST | `/api/reconciliation/dangling-refs/rebuild-batch/` | `rebuild_dangling_position_batch` |
| GET | `/api/reconciliation/dangling-refs/rebuild-preview/` | `preview_dangling_rebuild` |
| POST | `/api/reconciliation/dangling-refs/rebuild-undo/` | `undo_dangling_rebuild` |
| POST | `/api/reconciliation/dangling-refs/rebuild/` | `rebuild_dangling_position` |
| POST | `/api/reconciliation/dangling-refs/undo/` | `undo_dangling_reattach` |
| GET | `/api/reconciliation/dangling-refs/unowned/` | `list_unowned_flows` |
| GET | `/api/reconciliation/dangling-refs/unowned/preview/` | `preview_unowned_reattach` |
| POST | `/api/reconciliation/dangling-refs/unowned/reattach/` | `reattach_unowned_flows` |
| GET | `/api/reconciliation/dangling-refs/unowned/settle-cleared-batch-preview/` | `preview_settle_cleared_batch` |
| POST | `/api/reconciliation/dangling-refs/unowned/settle-cleared-batch-undo/` | `undo_settle_cleared_unowned_batch` |
| POST | `/api/reconciliation/dangling-refs/unowned/settle-cleared-batch/` | `settle_cleared_unowned_batch` |
| POST | `/api/reconciliation/dangling-refs/unowned/settle-cleared/` | `settle_cleared_unowned` |
| GET | `/api/reconciliation/dangling-refs/unowned/settle-cleared/history/` | `list_settle_cleared_history` |
| GET | `/api/reconciliation/dangling-refs/unowned/settle-cleared/preview/` | `preview_settle_cleared` |
| POST | `/api/reconciliation/dangling-refs/unowned/settle-cleared/undo/` | `undo_settle_cleared_unowned` |
| GET | `/api/reconciliation/discrepancies/` | `list_discrepancies` |
| DELETE | `/api/reconciliation/discrepancies/<int:discrepancy_id>/ignore/` | `undo_discrepancy_ignore` |
| POST | `/api/reconciliation/discrepancies/<int:discrepancy_id>/ignore/` | `ignore_discrepancy` |
| GET | `/api/reconciliation/dividend-buy-evidence/` | `list_dividend_buy_evidence` |
| GET | `/api/reconciliation/dividend-buy-evidence/preview/` | `preview_dividend_recompute` |
| POST | `/api/reconciliation/dividend-buy-evidence/recompute-undo/` | `undo_dividend_recompute_evidence` |
| POST | `/api/reconciliation/dividend-buy-evidence/recompute/` | `recompute_dividend_evidence` |
| GET | `/api/reconciliation/dividend-tax/` | `list_dividend_tax_pending` |
| POST | `/api/reconciliation/dividend-tax/ack/` | `dividend_tax_ack` |
| POST | `/api/reconciliation/dividend-tax/ack/revoke/` | `dividend_tax_ack` |
| POST | `/api/reconciliation/dividend-tax/record/` | `record_dividend_tax` |
| GET | `/api/reconciliation/freshness/` | `reconciliation_freshness` |
| GET | `/api/reconciliation/ghost-duplicates/` | `list_ghost_duplicates` |
| DELETE | `/api/reconciliation/ghost-duplicates/<fingerprint>/ignore/` | `undo_ghost_duplicate_ignore_by_fingerprint` |
| POST | `/api/reconciliation/ghost-duplicates/<fingerprint>/ignore/` | `ignore_ghost_duplicate` |
| GET | `/api/reconciliation/ghost-duplicates/ignored/` | `list_ghost_duplicate_ignores` |
| DELETE | `/api/reconciliation/ghost-duplicates/ignored/<int:ignore_id>/` | `undo_ghost_duplicate_ignore` |
| GET | `/api/reconciliation/ledger-consistency/` | `ledger_consistency` |
| POST | `/api/reconciliation/orphan-coverage/` | `cover_orphan_cash_flows` |
| POST | `/api/reconciliation/orphan-coverage/undo/` | `undo_orphan_cash_flows` |
| GET | `/api/reconciliation/orphan-ledger/` | `list_orphan_ledger` |
| POST | `/api/reconciliation/orphan-ledger/backfill/` | `backfill_orphan_ledger` |
| POST | `/api/reconciliation/orphan-ledger/undo/` | `undo_orphan_ledger_backfill` |
| POST | `/api/reconciliation/run/` | `run_reconciliation` |
| GET | `/api/reconciliation/share-integrity/` | `list_share_integrity` |
| GET | `/api/recurring-plans/` | `list_plans` |
| POST | `/api/recurring-plans/` | `create_plan` |
| GET | `/api/recurring-plans/<int:plan_id>/` | `get_plan` |
| PATCH | `/api/recurring-plans/<int:plan_id>/` | `update_plan` |
| POST | `/api/recurring-plans/<int:plan_id>/end/` | `end_plan` |
| POST | `/api/recurring-plans/<int:plan_id>/pause/` | `pause_plan` |
| POST | `/api/recurring-plans/<int:plan_id>/resume/` | `resume_plan` |
| GET | `/api/research/archive/` | `get_archive` |
| DELETE | `/api/research/ima/connection/` | `ima_disconnect` |
| GET | `/api/research/ima/connection/` | `ima_connection_status` |
| POST | `/api/research/ima/connection/` | `ima_connect` |
| POST | `/api/research/ima/import/` | `ima_import_material` |
| GET | `/api/research/ima/knowledge-bases/` | `ima_list_knowledge_bases` |
| GET | `/api/research/ima/knowledge/` | `ima_list_knowledge` |
| POST | `/api/research/ima/mirror/` | `ima_mirror_material` |
| DELETE | `/api/research/ima/target/` | `ima_clear_target` |
| PUT | `/api/research/ima/target/` | `ima_select_target` |
| GET | `/api/research/materials/` | `list_materials` |
| POST | `/api/research/materials/` | `create_material` |
| GET | `/api/research/materials/<int:material_id>/` | `get_material` |
| POST | `/api/research/materials/<int:material_id>/summarize/` | `summarize_material` |
| POST | `/api/research/snapshots/` | `create_snapshot` |
| GET | `/api/search/assets/` | `search_assets` |
| GET | `/api/securities/<symbol>/price-range/` | `get_price_range` |
| GET | `/api/securities/search/` | `search_securities` |
| GET | `/api/stocks/financials/` | `get_stock_financials_view` |
| GET | `/api/stocks/valuation/` | `get_stock_valuation` |
| POST | `/api/storage/blobs/` | `upload_blob` |
| GET | `/api/storage/blobs/<sha256>/` | `read_blob` |
| DELETE | `/api/storage/byo/` | `revoke_byo_storage` |
| GET | `/api/storage/byo/` | `get_byo_storage` |
| POST | `/api/storage/byo/` | `configure_byo_storage` |
| DELETE | `/api/strategy/allocation/` | `delete_allocation` |
| GET | `/api/strategy/allocation/` | `get_allocation` |
| PUT | `/api/strategy/allocation/` | `put_allocation` |
| GET | `/api/strategy/engine/behavior/` | `get_behavior_profile` |
| GET | `/api/strategy/engine/diagnosis/` | `get_holdings_diagnosis` |
| POST | `/api/strategy/engine/reminders/refresh/` | `refresh_reminders` |
| GET | `/api/strategy/engine/strategies/` | `list_engine_strategies` |
| GET | `/api/summary/` | `summary` |
| GET | `/api/summary/benchmark-excess/` | `benchmark_excess` |
| GET | `/api/summary/benchmarks/` | `benchmarks` |
| GET | `/api/summary/cash-flow/` | `cash_flow` |
| GET | `/api/summary/cash-like/` | `cash_like` |
| GET | `/api/summary/cash-like/flows/` | `list_flows` |
| POST | `/api/summary/cash-like/flows/` | `create_flow` |
| DELETE | `/api/summary/cash-like/flows/<int:txn_id>/` | `delete_flow` |
| PATCH | `/api/summary/cash-like/flows/<int:txn_id>/` | `update_flow` |
| GET | `/api/summary/cleared-cycles/` | `cleared_cycles` |
| GET | `/api/summary/distributions/` | `distributions` |
| GET | `/api/summary/fund-valuation/` | `fund_valuation` |
| GET | `/api/summary/ghost-duplicates/` | `ghost_duplicates` |
| GET | `/api/summary/groups/` | `position_groups` |
| GET | `/api/summary/penetration/` | `penetration` |
| GET | `/api/summary/pnl-attribution/` | `pnl_attribution` |
| GET | `/api/summary/pnl-calendar/` | `pnl_calendar` |
| GET | `/api/summary/position-structure/` | `position_structure` |
| GET | `/api/summary/sankey/` | `sankey` |
| GET | `/api/summary/snapshots/` | `list_snapshots` |
| POST | `/api/summary/snapshots/` | `create_snapshot` |
| GET | `/api/summary/today-pnl/` | `today_pnl` |
| GET | `/api/temperature/crowding-history` | `get_crowding_history` |
| GET | `/api/temperature/history` | `get_temperature_history` |
| GET | `/api/temperature/multi` | `get_multi_items` |
| GET | `/api/temperature/overview` | `get_temperature_overview` |
| GET | `/api/thermometers/` | `list_thermometers` |
| GET | `/api/thermometers/<key>/` | `get_thermometer` |
| GET | `/api/thermometers/portfolio-crowding/` | `get_portfolio_crowding` |
| GET | `/api/transactions/` | `list_transactions` |
| DELETE | `/api/transactions/<int:transaction_id>/` | `delete_transaction` |
| GET | `/api/transactions/<int:transaction_id>/` | `get_transaction` |
| GET | `/api/transactions/export/` | `export_transactions` |
| GET | `/api/transactions/summary/` | `get_transaction_summary` |
| GET | `/api/usage/<feature>/` | `get_usage` |
| GET | `/api/users/` | `list_family_members` |
| PATCH | `/api/users/me/` | `update_me` |
| GET | `/api/users/preferences/<key>/` | `get_preference` |
| PUT | `/api/users/preferences/<key>/` | `upsert_preference` |
| GET | `/api/users/record-stats/` | `record_stats` |
| GET | `/api/utils/config/` | `get_platform_config` |
| GET | `/api/utils/enums/` | `get_enums` |
| GET | `/api/utils/fund-confirm-dates/` | `calc_fund_confirm_date` |
| GET | `/api/utils/trading-days/<date>/` | `get_trading_day` |
| GET | `/api/watchlist/alerts/` | `list_alerts` |
| DELETE | `/api/watchlist/alerts/<int:alert_id>/` | `remove_alert` |
| PATCH | `/api/watchlist/alerts/<int:alert_id>/` | `patch_alert` |
| GET | `/api/watchlist/alerts/history/` | `alerts_history` |
| GET | `/api/watchlist/alerts/overview/` | `alerts_overview` |
| GET | `/api/watchlist/alerts/settings/` | `get_alert_settings` |
| PUT | `/api/watchlist/alerts/settings/` | `put_alert_settings` |
| GET | `/api/watchlist/favorites/` | `list_favorites` |
| GET | `/api/watchlist/groups/` | `list_groups` |
| POST | `/api/watchlist/groups/` | `create_group` |
| DELETE | `/api/watchlist/groups/<int:group_id>/` | `delete_group` |
| PATCH | `/api/watchlist/groups/<int:group_id>/` | `update_group` |
| PATCH | `/api/watchlist/groups/reorder/` | `reorder_groups` |
| GET | `/api/watchlist/home-summary/` | `home_summary` |
| POST | `/api/watchlist/import/<provider>/apply/` | `apply_import` |
| POST | `/api/watchlist/import/<provider>/detach/` | `detach_import` |
| POST | `/api/watchlist/import/<provider>/preview/` | `preview_import` |
| GET | `/api/watchlist/items/` | `list_items` |
| POST | `/api/watchlist/items/` | `create_item` |
| DELETE | `/api/watchlist/items/<int:item_id>/` | `delete_item` |
| PATCH | `/api/watchlist/items/<int:item_id>/` | `update_item` |
| GET | `/api/watchlist/items/<int:item_id>/alerts/` | `get_item_alerts` |
| POST | `/api/watchlist/items/<int:item_id>/alerts/` | `create_item_alert` |
| POST | `/api/watchlist/items/<int:item_id>/favorite/` | `toggle_favorite` |
| DELETE | `/api/watchlist/items/<int:item_id>/groups/<int:group_id>/` | `remove_item_from_group` |
| POST | `/api/watchlist/items/<int:item_id>/groups/<int:group_id>/` | `add_item_to_group` |
| GET | `/api/watchlist/items/<int:item_id>/smart-prompt-conditions/` | `get_smart_prompt_conditions` |
| DELETE | `/api/watchlist/items/<int:item_id>/tags/<int:tag_id>/` | `remove_tag_from_item` |
| POST | `/api/watchlist/items/<int:item_id>/tags/<int:tag_id>/` | `add_tag_to_item` |
| GET | `/api/watchlist/items/export/` | `export_items` |
| GET | `/api/watchlist/tags/` | `list_tags` |
| POST | `/api/watchlist/tags/` | `create_tag` |
| DELETE | `/api/watchlist/tags/<int:tag_id>/` | `delete_tag` |
| PATCH | `/api/watchlist/tags/<int:tag_id>/` | `update_tag` |
| GET | `/api/watchlist/trends/` | `list_trends` |

<!-- AUTO-ENDPOINTS:END -->
