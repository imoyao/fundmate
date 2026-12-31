# -*- coding: utf-8 -*-
"""外部候选行（AI 识别）→ 导入预览行的**纯转换**（#1642 B 块，从 ocr 视图下沉）。

WHY 落在 importer 家族
    ``ImportOrchestrator.preview_records`` 的文档即「外部候选记录（如 AI 识别）→ 与
    ``parse_and_preview`` 相同的预览行」——本模块是该接缝的**输入侧**：把候选 dict 映射为
    ``StandardTransactionRecord``，并在预览行上回填展示字段（行结构与 ``parse_and_preview`` 一致），
    复用 importer 家族自己的 ``mappings`` 与共享件 ``import_records``。

边界（为什么只做纯转换）
    - **不建会话、不调 orchestrator、不读请求上下文**（``request`` / ``g`` / ``get_family_id``）：
      「开会话 + 调 orchestrator」是视图层编排（``decisions.md`` D26：视图只做入参解析 /
      调服务 / 组响应），故留在 ``domains/ocr/views.py``；
    - 纯函数 → 无 I/O、无 DB、无 Flask 上下文，可脱离 HTTP 栈直接单测；
    - 对外 API 契约零变更（``conventions.md`` §2.4）：转换口径与下沉前逐字段一致。
"""

from decimal import Decimal

from loguru import logger

from app.core.constants import PositionSource
from app.core.time_utils import today_shanghai
from app.core.utils import get_confirm_date
from app.core.venues import OTC, asset_types_of_venue
from app.domains.transactions.dates import as_day
from app.services.common.import_records import StandardTransactionRecord
from app.services.importer.mappings import OP_TYPE_LABEL

# 支持的业务类型（AI 识别范围：基金申赎为主，股票买卖；与 TxnRecognizer 对齐）
SUPPORTED_OP_TYPES = {'buy', 'sell', 'dividend_cash', 'dividend_reinvest'}

# 场外品种（`core/venues` 的同一张表）：份额 T+1 登记，确认日 ≠ 申请日。
_OTC_ASSET_TYPES = asset_types_of_venue(OTC)


def _confirm_day(trade_date, asset_type: str):
    """缺确认日时定确认日：场外按 T+1 推算、场内当日登记、连申请日都没有就落今日。

    为什么不再用「申请日当确认日」：截图只给一个日期时，旧实现让 `confirm_date`
    等于 T 日，份额变动被记早一天，跨快照日时会落到锚点的另一侧（多算或漏算）。
    日历未覆盖目标年份（`CalendarCoverageError`）时退回申请日并告警——预览阶段
    宁可少一天精度也不阻断导入，但必须留痕，不能让「推算失败」长得像「事实如此」。
    """
    if trade_date is None:
        return today_shanghai()
    if asset_type not in _OTC_ASSET_TYPES:
        return trade_date  # 场内当日登记（买卖当天份额就动）
    try:
        return get_confirm_date(trade_date)
    except ValueError:  # 含 CalendarCoverageError：日历缺该年份
        logger.warning(f'确认日推算失败（申请日 {trade_date}），退回申请日')
        return trade_date


def txn_candidates_to_records(items: list) -> list:
    """交易候选行 → StandardTransactionRecord 列表（``business_type`` 不在 SUPPORTED_OP_TYPES 的丢弃）。

    候选行字段（TxnRecognizer 输出，enrich 后）：code / name / business_type(buy|sell|dividend_*) /
    trade_date / confirm_date / amount / shares / nav / fee / symbol / type / market / venue。
    日期口径：确认日优先；**缺确认日不拿申请日顶替**——场外品种按 T+1 推算（见
    :func:`_confirm_day`），两者都缺才落东八区今日；
    金额缺失但份额 + 净值齐 → 推算（净值 × 份额），保证 amount > 0 可通过校验。
    """
    if not items:
        return []

    records = []
    for it in items:
        op_code = it.get('business_type', '')
        if op_code not in SUPPORTED_OP_TYPES:
            continue

        asset_type = it.get('type') or 'fund'
        trade_date = as_day(it.get('trade_date'))
        # 截图通常只有申请日（T 日）。旧实现 `confirm_date or trade_date` 把 T 日直接
        # 当确认日写进去：场外基金份额 T+1 才登记，锚点切分 / 现金流归属整体早一天
        # （与天天基金 CSV 同族，见 domains/transactions/dates.resolve_trade_date）。
        confirm_date = as_day(it.get('confirm_date')) or _confirm_day(trade_date, asset_type)

        amount = it.get('amount') or 0
        if amount <= 0 and it.get('shares') and it.get('nav'):
            amount = float(it['shares']) * float(it['nav'])

        records.append(
            StandardTransactionRecord(
                confirm_date=confirm_date,
                trade_date=trade_date,
                asset_type=asset_type,
                symbol=it.get('symbol') or it['code'],
                name=it.get('name') or '',
                business_type=op_code,
                amount=Decimal(str(round(amount, 2))),
                account_name='',
                shares=Decimal(str(it['shares'])) if it.get('shares') else None,
                nav=Decimal(str(it['nav'])) if it.get('nav') else None,
                fee=Decimal(str(it.get('fee') or 0)),
                # AI 识别没有「券商原文」：business_type 是归一化英文枚举，塞进 raw_op_type
                # 会让预览行「券商原文」显示 buy/sell（与操作列重复）；hash 不含它，留空安全。
                raw_op_type='',
                source=PositionSource.AI_TXN.value,
            )
        )
    return records


def apply_row_display_fields(rows: list, items: list) -> list:
    """在预览行上回填前端表格所需展示字段（与 ``parse_and_preview`` 行结构一致）。

    ``warnings`` 按候选行的 code / symbol / name 反查（候选 code 是裸码，预览行 symbol 可能被
    catalog 归一成场内形态 ``SZ161725``）；``op_type_label`` 走 ``OP_TYPE_LABEL``，``trade_date`` 缺失补空串。
    """
    warnings_by_code = {k: it.get('warnings') or [] for it in items for k in (it['code'], it.get('symbol'))}
    out = []
    for row in rows:
        row['op_type_label'] = OP_TYPE_LABEL.get(row.get('op_type', ''), '')
        row['warnings'] = warnings_by_code.get(row.get('symbol', ''), []) or warnings_by_code.get(row.get('name'), [])
        row['trade_date'] = row.get('trade_date') or ''
        out.append(row)
    return out
