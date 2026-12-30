# -*- coding: utf-8 -*-
"""账本精灵·逐笔交易流水工具（账户域）。

为什么单独一个模块
------------------
``tools.py`` 被 ``scripts/guard_service_size.py`` 冻结在 699 行，新增账户级工具
塞进去必然顶破基线；与 ``tools_fund`` / ``tools_advisor`` 同源，装配统一走
``tools_domain.install_domain_tools``。

补的是什么洞
------------
工具面此前只有 ``get_trading_behavior``（统计画像）与 ``list_position_pnl``
（逐持仓**当前**盈亏），没有任何工具能返回**逐笔买卖**。用户问「协鑫集成
那 12 笔分别什么时候买的、成本多少」，模型手里只有这两把尺子，于是把
「最亏的一只持仓」当成「流水明细」答，还说「数据里没有」。库里其实 3,043 条
流水、字段齐全，页面 API 也能查——缺的是 agent 工具面这一层。

三条硬纪律
----------
1. **严格只读**：复用页面同一条 ``build_transaction_list``，零写路径；会话走
   与工具面一致的只读语义（关掉收益日历快照物化，避免工具抢写锁）。
2. **同源口径**：family_id / 可见账户由服务端注入，符号/日期/类型筛选经
   ``filters_from_args`` 映射到同一套 WHERE；排序用 ``order_by_effective_day``，
   与页面、汇总条逐字一致。金额是**元**（服务层已过 Money），不是分。
3. **出参即契约**：返回 ``items`` 行数组，叙事块解析器（``narrative_blocks``）
   与投影层（``narrative_projection``）直接消费；只保留叙事需要的列，
   最多 ``_MAX_ROWS`` 行，防止把 3,000 条流水整包塞进 prompt。
"""

from __future__ import annotations

from typing import Callable, Dict, List

from app.services.ai_recognizer import time_scope
from app.services.ai_recognizer.tool_session import tool_session
from app.services.transaction.transaction_service import build_transaction_list

#: 叙事轮逐笔明细上限：够回答「哪几笔 / 什么时候 / 多少钱」，再多也没人逐条读。
#: 投影层另有 HEAD/TAIL 摘录，这里先收窄到 40 行，避免后端白组装 3,000 行。
_MAX_ROWS = 40

#: 流式工具的行裁剪列：与 ``narrative_blocks.COLUMN_CONTRACT`` 的键对齐
#: （symbol / name / type / quantity / price / amount / account_name），
#: 缺列就不要硬塞——叙事块按首现顺序补尾。
_KEEP_KEYS = (
    'symbol',
    'position_name',
    'type',
    'trade_date',
    'confirm_date',
    'quantity',
    'price',
    'amount',
    'account_name',
    'status',
)


def _tool_list_transactions(params: dict) -> dict:
    """逐笔交易流水：按有效日倒序，可按标的 / 类型 / 区间筛选。

    消费方必须守住的两条：
    - ``total`` 是筛选后的**全量**笔数，``items`` 是最多 40 条摘录——不要把
      ``items`` 当成全部，回答「一共多少笔」用 ``total``；
    - 金额单位是**元**（与页面一致），日期是 ``YYYY-MM-DD``；``confirm_date``
      可能为 None，归属日按 ``dates.txn_day()`` 口径（确认日优先）。
    """
    family_id = params.get('family_id') or 1
    try:
        family_id = int(family_id)
    except (TypeError, ValueError):
        family_id = 1
    limit = params.get('limit') or _MAX_ROWS
    try:
        limit = max(1, min(int(limit), _MAX_ROWS))
    except (TypeError, ValueError):
        limit = _MAX_ROWS

    # 与页面 filters_from_args 同一套映射：symbol / op_type / 有效日区间。
    # 显式日期已由 time_scope.normalize 从 period 换算好（本工具登记在 DATE_TOOLS）。
    filters = {
        'symbol': params.get('symbol'),
        'op_type': params.get('op_type'),
        'start_date': params.get('start_date'),
        'end_date': params.get('end_date'),
    }
    visible_ids = params.get('visible_ledger_ids')
    if visible_ids is not None:
        try:
            visible_ids = {int(v) for v in visible_ids}
        except (TypeError, ValueError):
            visible_ids = None

    # 与其余工具共用同一只读会话守卫（关掉收益日历快照物化，不抢写锁）。
    with tool_session() as db:
        payload = build_transaction_list(db, family_id, 1, limit, filters, visible_ids)

    rows = payload.get('data') or []
    items = [{k: row[k] for k in _KEEP_KEYS if k in row} for row in rows]
    return {
        'items': items,
        'total': payload.get('total', 0),
        'count': len(items),
    }


_TRANSACTION_TOOL_FUNCS: Dict[str, Callable[[dict], dict]] = {
    'list_transactions': _tool_list_transactions,
}

TRANSACTION_TOOLS_METADATA: List[dict] = [
    {
        'name': 'list_transactions',
        'description': '逐笔交易流水明细：按有效交易日倒序列出每一笔买入/卖出/分红/'
        '转换等记录（日期、标的、数量、价格、金额、账户、状态）。'
        '当用户问「XX 什么时候买的 / 买了几笔 / 花了多少钱」「逐笔流水 / 交易明细 / '
        '交割单」「最近买了什么 / 卖了什么」「这笔是哪天确认的」等**逐笔**问题时使用；'
        '只问总笔数与买卖频率的统计用 get_trading_behavior，问当前持仓盈亏用 '
        'list_position_pnl，两者都不是逐笔明细。'
        '返回 items 是最多 40 条摘录，total 才是筛选后的总笔数——问「一共多少笔」'
        '必须读 total，不要把 items 的条数当总数；金额为元，日期为 YYYY-MM-DD。'
        '统计范围是当前账号有权查看的账户',
        'parameters': {
            'type': 'object',
            'properties': {
                'family_id': {
                    'type': 'integer',
                    'description': '家庭 id（服务端自动注入，调用方无需提供）',
                },
                **time_scope.PERIOD_PARAMS,
                'symbol': {
                    'type': 'string',
                    'description': '限定单个标的代码（如 SZ002506、110011），缺省查全部',
                },
                'op_type': {
                    'type': 'string',
                    'enum': ['buy', 'sell', 'dividend', 'convert', 'transfer'],
                    'description': '限定交易类型，缺省查全部',
                },
                'limit': {
                    'type': 'integer',
                    'minimum': 1,
                    'maximum': 40,
                    'description': '最多返回几条逐笔明细，缺省 40；总笔数读 total',
                },
            },
        },
    },
]


def install_transaction_tools(register: Callable[[str, Callable], None], metadata: List[dict]) -> None:
    """把逐笔流水工具接进 ``tools.py`` 的注册表与元数据清单。"""
    for name, func in _TRANSACTION_TOOL_FUNCS.items():
        register(name, func)
    metadata.extend(TRANSACTION_TOOLS_METADATA)


__all__ = ['TRANSACTION_TOOLS_METADATA', 'install_transaction_tools']
