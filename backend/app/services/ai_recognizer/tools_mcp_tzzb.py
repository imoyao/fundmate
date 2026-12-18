# -*- coding: utf-8 -*-
"""同花顺投资账本（tzzb）的 15 个只读工具白名单条目（2026-12-18，源 issue #1679）。

数据全是用户私有（账户 / 持仓 / 盈亏 / 流水）：``scope=USER_PRIVATE`` ⇒ ``resolve_token``
只认用户自己的 OAuth 凭据，用户没连时执行器给引导（不报 error）。

**为什么单独一个文件**：``tools_mcp.py`` 是体量守卫冻结的存量文件（只减不增），
把 15 条（约 50 行）搬出来，主文件只多一行 ``MCP_TOOLS.update(...)``。

工具名与上游 ``tools/list`` 逐字一致（2026-11-28 真机采样，见
``providers/tzzb.TOOL_CAPABILITIES``）；标签与摘要给人看，不参与调用。
"""

from typing import Tuple

#: (工具名, 短标签, 一句话语义) —— 顺序即清单顺序。
TZZB_TOOLS: Tuple[Tuple[str, str, str], ...] = (
    ('promptAccountSelection', '同步账户清单', '拉取你在同花顺投资账本的账户清单'),
    ('queryStockPosition', '股票持仓', '股票账户的持仓明细与总资产'),
    ('queryClearedPosition', '已清仓记录', '股票账户的历史清仓记录'),
    ('queryFundAccount', '基金持仓', '基金账户的汇总资产与持仓明细'),
    ('queryFundHoldingReturns', '基金持有收益', '基金持仓的日、周、月、年与累计收益'),
    ('queryPnlSummary', '盈亏汇总', '区间内资产变化、总盈亏与收益率，可对比大盘'),
    ('queryDayProfitSummary', '当日盈亏明细', '某交易日里每只股票、基金的盈亏'),
    ('queryDayCalendarSummary', '每日盈亏日历', '按月查看每天的盈亏走势与品种明细'),
    ('queryMonthCalendarSummary', '月度盈亏日历', '按年查看每个月的盈亏走势与品种明细'),
    ('queryMoneyHistory', '资金流水', '股票账户的资金交易流水明细'),
    ('queryFundSummaryHistory', '基金交易流水', '基金账户的历史交易流水'),
    ('queryAssetChangeSummary', '资金变动', '区间内股票、基金账户的资金进出汇总'),
    ('queryFundFeeRate', '基金费率', '基金申购、赎回的费率查询'),
    ('queryFundConfirmNav', '确认净值', '申购、赎回确认日的基金单位净值'),
    ('queryStockMarketRemark', '行情备注', '你在同花顺里记录的股票行情备注'),
)

__all__ = ['TZZB_TOOLS']
