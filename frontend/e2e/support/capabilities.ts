/**
 * 能力目录桩（2026-12-19）。
 *
 * ## 为什么需要
 *
 * `#3743` 把空态能力目录从前端硬编码（`agentQuickActions.AGENT_CAPABILITIES`）
 * 改成后端单一真源 `GET /api/agent/capabilities/`。而本仓 E2E 的既定取舍是
 * 「不依赖后端」（见 `playwright.config.ts` 头注释），于是没这份桩时目录恒为空：
 * `[data-cap]`、分组标题、「更多能力（N 项）」一个都渲染不出来，
 * `agent-capabilities.spec.ts` / `agent-chat.spec.ts` 从 12-18 起 nightly 连红。
 *
 * ## 桩的是形状，不是真源内容
 *
 * 真源（40 项、分组归属、label 从 `TOOL_LABELS` 派生、arg_mode 从 schema 派生）
 * 由 `backend/tests/services/ai_recognizer/test_capability_catalog.py` 与
 * `backend/tests/domains/test_agent_capabilities_api.py` 覆盖。这里只需一份
 * 「1 个主入口 + 3 个常用 + 6 个更多、两个分组」的最小清单，让**前端编排**
 * 可被验证：整行大卡 / 固定 3 槽 / 折叠分组 / 最近使用记忆。
 *
 * ⚠️ 清单一旦增删，`agent-capabilities.spec.ts` 里「更多能力（6 项）」这类
 * 计数断言要同步——这是刻意的：计数由桩决定，改桩就该看见断言红。
 */

import type { Page } from "@playwright/test";
import { API_ROUTE } from "./api-route";

/** 能力条目（与 `api/agent.ts` 的 AgentCapability 同构；e2e 不引别名路径，故本地声明） */
function cap(
  key: string,
  label: string,
  group: string,
  argMode: "none" | "inline" = "none"
) {
  return {
    key,
    label,
    hint: `${label}的说明`,
    group,
    arg_mode: argMode,
    arg_schema: argMode === "inline" ? { symbol: "fund_code" } : {},
    triggers: [label],
    source: "tool",
    boundary: "",
    is_new: false,
    icon_key: key,
    requires_flag: null,
    requires_connection: null,
    connection_name: null,
    connected: true,
    provider_name: null
  };
}

/**
 * 10 项清单，顺序即后端契约（按 group,key 排序）。前端据此派生：
 * - 主入口 = account 组首个 `arg_mode=none`（`get_assets_overview`）；
 * - 常用 3 槽 = 主入口之外**前 3 个**零参数能力（数组顺序决定）；
 * - 更多 = 余下 6 项，按 group 分「查我的账 / 查某只基金」两节（4 + 2）。
 *
 * 刻意保留 `get_market_temperature` 在常用位：`agent-capabilities.spec.ts`
 * 的第二个用例靠「点更多区的能力 → 它进常用首位、把市场温度挤出去」来验证
 * 最近使用记忆，需要这个被挤出的对象存在。
 */
export const CAPABILITY_FIXTURE = [
  // 主入口
  cap("get_assets_overview", "资产总览（含总盈亏）", "account"),
  // 常用 3 槽（默认）
  cap("get_portfolio_performance", "组合收益（XIRR）", "account"),
  cap("list_position_pnl", "持仓盈亏明细", "account"),
  cap("get_market_temperature", "市场温度与估值分位", "macro"),
  // 更多：account 4 项
  cap("list_transactions", "逐笔交易流水", "account"),
  cap("get_trading_behavior", "交易行为画像", "account"),
  cap("get_return_attribution", "收益归因", "account"),
  cap("get_watchlist_overview", "自选", "account"),
  // 更多：fund 2 项（inline：需就地填标的）
  cap("get_fund_profile", "档案", "fund", "inline"),
  cap("get_fund_nav", "净值", "fund", "inline")
];

/** 分组展示名（与后端 `GROUP_LABELS` 同值；前端只做 `groupLabels[group]` 查表） */
export const CAPABILITY_GROUP_LABELS: Record<string, string> = {
  account: "查我的账",
  fund: "查某只基金",
  macro: "看市场"
};

/** 主入口 key（断言用它定位整行大卡） */
export const PRIMARY_CAP_KEY = "get_assets_overview";

/** 常用 3 槽的默认 key（断言顺序用） */
export const PINNED_CAP_KEYS = [
  "get_portfolio_performance",
  "list_position_pnl",
  "get_market_temperature"
];

/** 「更多能力」区里被第二个用例点选的能力（点后应进常用首位） */
export const MORE_CAP_KEY = "get_trading_behavior";
export const MORE_CAP_LABEL = "交易行为画像";

/**
 * 注册能力目录桩。只需在 `page.goto` 前调用一次。
 *
 * 用 `API_ROUTE` 锚定本机后端（守卫 `guard_e2e_api_stub_host.mjs` 禁止
 * `[^/]+` 那种任意 host 写法，见 `support/api-route.ts`）。
 */
export async function stubCapabilities(page: Page): Promise<void> {
  await page.route(
    new RegExp(API_ROUTE.source + "agent/capabilities/$"),
    route =>
      route.fulfill({
        json: {
          data: {
            capabilities: CAPABILITY_FIXTURE,
            group_labels: CAPABILITY_GROUP_LABELS,
            summary: {
              count: CAPABILITY_FIXTURE.length,
              by_group: { account: 7, fund: 2, macro: 1 }
            },
            skills_enabled: false
          },
          message: "ok"
        }
      })
  );
}
