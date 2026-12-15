# -*- coding: utf-8 -*-
"""连接器上游流水 → 导入预览行（P2：先接 ``ttfund``，模式可扩展）。

## 为什么独立于 ``importer/mcp_flow.py``

``mcp_flow`` 是现有 MCP 服务（同花顺/盈米）的映射：上游是通用工具 JSON（股票
列表/基金月表），指纹与操作名映射都按那套字段写。连接器上游（如天天基金
``TRADE_QUERY``）是**结构化确认单**：有交易号、确认份额/净值/确认日/费用，
幂等可以直接用交易号，无需沿用「上游无流水号 → 内容指纹」那套近似。硬塞进
``mcp_flow`` 会让两种契约混在一起，且该文件已接近 800 行上限。

## 复用边界（不另写落库）

- 预览行字段与 ``mcp_flow`` 完全同构（``trade_date/confirm_date/type/symbol/
  name/op_type/quantity/price/amount/fee/account_name/ledger_id/import_hash/
  source/is_duplicate/error/flow_mode``），落库继续走既有 ``commit_flows`` →
  ``commit_import_rows`` → ``ImportOrchestrator``，不写第二套写库逻辑；
- 期初建仓防叠加闸门复用 ``mcp_opening_guard``；
- 指纹用**上游交易号**（``provider + tradeId + 腿标识``）：上游有稳定唯一号时
  可靠地幂等，也避免把「同日同标同额的两笔真实成交」误折叠；转换两腿与活期宝
  分红子基金各带独立腿标识 / 子交易号。

## 上游不支持项的显式口径（不伪造、不静默吞）

- 投顾 ``tg``：详情接口不可用（抽样 12/12 失败）→ 不生成导入行，响应
  ``unsupported`` 汇总条数，前端提示；
- 活期宝 ``hqb`` 非每日分红（``businessCode != 743``）：上游详情固定「网络不给力」
  → 同样进 ``unsupported`` 汇总（这些多为现金侧腿，基金侧有独立流水）；
- 未确认/失败/撤单：详情阶段确认后跳过，计入 ``skipped_failed``，不生成导入行；
- 单笔详情缺失/异常：生成带 ``error`` + ``raw`` 的错误行（用户可见原始数据与原因）。
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from app.core.constants import PositionSource
from app.services.connectors import ttfund_data
from app.services.connectors.errors import ConnectorAuthError, ConnectorError
from app.services.connectors.registry import get_connector
from app.services.importer.flow_errors import FlowPreviewError
from app.services.importer.mappings import BusinessType
from app.services.importer.mcp_flow import (
    MODE_HISTORY,
    MODE_OPENING,
    assign_hashes,
    mark_duplicates,
    start_or_end,
)
from app.services.importer.mcp_opening_guard import (
    filter_rows_after_opening,
    guard_history_preview,
)

__all__ = [
    'commit_connector_flows',
    'preview_connector_flows',
    'map_ttfund_trade',
]


def _counts(rows: List[Dict[str, Any]]) -> Dict[str, int]:
    errors = sum(1 for r in rows if r.get('error'))
    duplicates = sum(1 for r in rows if r.get('is_duplicate') and not r.get('error'))
    return {
        'total': len(rows),
        'new': len(rows) - errors - duplicates,
        'duplicate': duplicates,
        'error': errors,
    }


def _fingerprint(*parts: Any) -> str:
    joined = '|'.join(str(p) for p in parts)
    return hashlib.md5(joined.encode('utf-8')).hexdigest()[:32]


def _num(value: Any) -> Decimal:
    """上游金额/份额/净值字符串 → Decimal（去千分位与「元/份/%」等单位，空/占位符→0）。"""
    text = str(value or '').strip()
    if not text or text in ('--', '-', '/', '—', 'None', 'nan'):
        return Decimal('0')
    cleaned = re.sub(r'[^0-9.\-]', '', text.replace(',', ''))
    if not cleaned or cleaned in ('-', '.', '-.'):
        return Decimal('0')
    try:
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return Decimal('0')


def _day(value: Any) -> Optional[str]:
    """``yyyy-MM-dd`` 或 ``yyyy-MM-dd HH:MM:SS`` → ``yyyy-MM-dd``；非法返回 None。"""
    text = str(value or '').strip()[:10]
    try:
        return datetime.strptime(text, '%Y-%m-%d').date().isoformat()
    except ValueError:
        return None


def _row(
    *,
    trade_date: Optional[str],
    confirm_date: Optional[str],
    asset_type: str,
    symbol: str,
    name: str,
    op_type: str,
    quantity: Decimal,
    price: Decimal,
    amount: Decimal,
    fee: Decimal,
    account_name: str,
    ledger_id: int,
    import_hash: str,
    error: Optional[str] = None,
    raw: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    row = {
        'trade_date': trade_date or '',
        'confirm_date': confirm_date or '',
        'flow_mode': MODE_HISTORY,
        'type': asset_type,
        'symbol': symbol,
        'name': name,
        'op_type': op_type,
        'quantity': float(quantity),
        'price': float(price),
        'amount': float(amount),
        'fee': float(fee),
        'account_name': account_name,
        'ledger_id': ledger_id,
        'import_hash': import_hash,
        'source': PositionSource.BROKER_TIANTIAN.value,
        'is_duplicate': False,
        'error': error,
    }
    if raw:
        row['raw'] = raw
    return row


def _bad_row(
    trade: Dict[str, Any],
    message: str,
    *,
    account_name: str,
    ledger_id: int,
    detail_error: str = '',
) -> Dict[str, Any]:
    raw = dict(trade)
    if detail_error:
        raw['detail_error'] = detail_error
    return _row(
        trade_date=_day(trade.get('tradeTime')),
        confirm_date=None,
        asset_type='fund',
        symbol=str(trade.get('fundCode') or ''),
        name=str(trade.get('fundName') or ''),
        op_type='',
        quantity=Decimal('0'),
        price=Decimal('0'),
        amount=Decimal('0'),
        fee=Decimal('0'),
        account_name=account_name,
        ledger_id=ledger_id,
        import_hash='',
        error=message,
        raw=raw,
    )


# ── 业务类型 → 本地操作 ──
#: 单腿业务码（非转换拆腿）；只登记真机详情成功样本（2026-12-15 实测）。
#: 815/830 等转换由 convertDetail 决定拆腿，未落在本表；hqb 743 在专用分支。
_CODE_OPERATION: Dict[str, BusinessType] = {
    '22': BusinessType.BUY,  # 活期宝转入基金 → 详情 businessType=买入
    '39': BusinessType.BUY,  # 活期宝转入定投 → 详情=定投买入
    '24': BusinessType.SELL,  # 卖出回银行卡
    '142': BusinessType.SELL,  # 强行赎回
    '143': BusinessType.DIVIDEND_REINVEST,  # 红利再投资
    '861': BusinessType.DEPOSIT,  # 活动发放（份额奖励，无现金流出，同「转入」口径）
    '8151': BusinessType.SELL,  # 卖出回活期宝(极速等)
    '830': BusinessType.BUY,  # 超级转换份额调增
    '831': BusinessType.BUY,  # 份额调增（hqb，详情上游多不可用）
    '832': BusinessType.SELL,  # 份额调减（hqb）
}


def _trade_dates(trade: Dict[str, Any], detail: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    trade_day = _day(detail.get('tradeTime')) or _day(trade.get('tradeTime'))
    confirm_day = _day(detail.get('confirmDate'))
    return trade_day, confirm_day


def _fund_names(trade: Dict[str, Any], detail: Dict[str, Any], symbol: str) -> str:
    list_code = str(trade.get('fundCode') or '')
    org_code = str(trade.get('orgFundCode') or '')
    if symbol and symbol == list_code:
        return str(trade.get('fundName') or '')
    if symbol and symbol == org_code:
        return str(trade.get('orgFundName') or '')
    if symbol == str(detail.get('fundCode') or ''):
        return str(detail.get('fundName') or '')
    return ''


def _derive_triplet(detail: Dict[str, Any]) -> Tuple[Decimal, Decimal, Decimal]:
    """从详情推导 ``(确认份额, 净值, 确认金额)``，缺一项按恒等式补齐，补不出保留 0。"""
    qty = _num(detail.get('confirmVol'))
    amount = _num(detail.get('confirmAmount'))
    nav = _num(detail.get('nav'))
    if qty <= 0 and amount > 0 and nav > 0:
        qty = (amount / nav).quantize(Decimal('0.01'))
    if amount <= 0 and qty > 0 and nav > 0:
        amount = (qty * nav).quantize(Decimal('0.01'))
    if nav <= 0 and qty > 0 and amount > 0:
        nav = (amount / qty).quantize(Decimal('0.0001'))
    return qty, nav, amount


def _single_leg_problem(op: BusinessType, qty: Decimal, nav: Decimal, amount: Decimal) -> Optional[str]:
    if op in (BusinessType.BUY, BusinessType.SELL, BusinessType.DEPOSIT, BusinessType.WITHDRAW):
        if qty <= 0:
            return '上游详情缺少确认份额，未生成导入行'
    if op is BusinessType.BUY and nav <= 0:
        return '上游详情缺少净值/单价，无法计算持仓成本'
    if op in (BusinessType.BUY, BusinessType.SELL) and amount <= 0:
        return '上游详情缺少确认金额，未生成导入行'
    return None


def _conversion_rows(
    trade: Dict[str, Any],
    detail: Dict[str, Any],
    *,
    account_name: str,
    ledger_id: int,
    provider: str,
    trade_day: Optional[str],
    confirm_day: Optional[str],
) -> List[Dict[str, Any]]:
    """转换单：``convertDetail`` 明确给出转出腿与转入腿 → 各生成一行（SELL + BUY）。

    优先由 ``convertDetail`` 拆腿（赎回腿份额/金额、申购腿份额/金额都在其中）；
    上游没有赎回字段的（如 830 份额调增）走单腿分支，不在此处伪造。
    """
    cd = detail.get('convertDetail') if isinstance(detail.get('convertDetail'), dict) else {}
    redeem_vol = _num(cd.get('redeemApplyVol'))
    redeem_amt = _num(cd.get('redeemConfirmAmount'))
    redeem_fee = _num(cd.get('redeemCharge'))
    subscribe_vol = _num(cd.get('subscribeConfirmVol'))
    subscribe_amt = _num(cd.get('subscribeApplyAmount'))
    subscribe_fee = _num(cd.get('subscribeCharge'))

    redeem_code = str(detail.get('fundCode') or trade.get('orgFundCode') or '')
    list_code = str(trade.get('fundCode') or '')
    subscribe_code = list_code if list_code and list_code != redeem_code else str(detail.get('fundCode') or list_code)

    rows: List[Dict[str, Any]] = []
    if redeem_vol > 0 and redeem_amt > 0:
        rows.append(
            _row(
                trade_date=trade_day,
                confirm_date=confirm_day,
                asset_type='fund',
                symbol=redeem_code,
                name=_fund_names(trade, detail, redeem_code),
                op_type=BusinessType.SELL.code,
                quantity=redeem_vol,
                price=(redeem_amt / redeem_vol).quantize(Decimal('0.0001')),
                amount=redeem_amt,
                fee=redeem_fee,
                account_name=account_name,
                ledger_id=ledger_id,
                import_hash=_fingerprint(provider, trade.get('tradeId'), 'redeem'),
            )
        )
    if subscribe_vol > 0 and subscribe_amt > 0:
        rows.append(
            _row(
                trade_date=trade_day,
                confirm_date=confirm_day,
                asset_type='fund',
                symbol=subscribe_code,
                name=_fund_names(trade, detail, subscribe_code),
                op_type=BusinessType.BUY.code,
                quantity=subscribe_vol,
                price=(subscribe_amt / subscribe_vol).quantize(Decimal('0.0001')),
                amount=subscribe_amt,
                fee=subscribe_fee,
                account_name=account_name,
                ledger_id=ledger_id,
                import_hash=_fingerprint(provider, trade.get('tradeId'), 'subscribe'),
            )
        )
    return rows


def _hqb_dividend_rows(
    trade: Dict[str, Any],
    detail: Dict[str, Any],
    *,
    account_name: str,
    ledger_id: int,
    provider: str,
    trade_day: Optional[str],
    confirm_day: Optional[str],
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """活期宝每日分红（743）：详情按子基金给 ``dividendLines``，每行红利再投一笔。

    子行没有 ``nav`` 字段：货币基金净值恒定 1.0000（份额=金额），按 1 生成再投行。
    """
    lines = detail.get('dividendLines')
    if not isinstance(lines, list) or not lines:
        return [], '活期宝分红详情缺少子基金分红明细'
    rows: List[Dict[str, Any]] = []
    for index, line in enumerate(lines):
        if not isinstance(line, dict):
            continue
        symbol = str(line.get('fundCode') or '').strip()
        qty = _num(line.get('confirmVol')) or _num(detail.get('confirmVol'))
        if not symbol or qty <= 0:
            continue
        nav = Decimal('1')
        amount = (qty * nav).quantize(Decimal('0.01'))
        line_day = _day(line.get('tradeTime')) or trade_day
        line_id = str(line.get('tradeId') or f'{trade.get("tradeId")}:{index}')
        rows.append(
            _row(
                trade_date=line_day,
                confirm_date=confirm_day,
                asset_type='fund',
                symbol=symbol,
                name=str(line.get('fundName') or ''),
                op_type=BusinessType.DIVIDEND_REINVEST.code,
                quantity=qty,
                price=nav,
                amount=amount,
                fee=Decimal('0'),
                account_name=account_name,
                ledger_id=ledger_id,
                import_hash=_fingerprint(provider, line_id, 'dividend'),
            )
        )
    if not rows:
        return [], '活期宝分红明细缺少可导入的子基金份额'
    return rows, None


#: 未确认/失败状态（不生成导入行，计入跳过）
_SKIP_STATUSES = frozenset({'failed', 'cancelled', 'revoked', 'pending'})


def _skip_reason(detail: Dict[str, Any]) -> str:
    if detail.get('confirmed') is False:
        return '未确认或未成交'
    confirm_status = str(detail.get('confirmStatus') or '').strip().lower()
    if confirm_status in _SKIP_STATUSES:
        return '未确认或未成交'
    return ''


def _has_redeem_leg(detail: Dict[str, Any]) -> bool:
    cd = detail.get('convertDetail')
    if not isinstance(cd, dict):
        return False
    return _num(cd.get('redeemConfirmAmount')) > 0 or _num(cd.get('redeemApplyVol')) > 0


def _single_leg_rows(
    trade: Dict[str, Any],
    detail: Dict[str, Any],
    *,
    account_name: str,
    ledger_id: int,
    provider: str,
    trade_day: Optional[str],
    confirm_day: str,
) -> List[Dict[str, Any]]:
    code = str(trade.get('businessCode') or '').strip()
    op = _CODE_OPERATION.get(code)
    if op is None:
        label = str(trade.get('businessType') or detail.get('businessType') or code)
        return [
            _bad_row(
                trade,
                f'上游业务类型「{label}」（{code}）未登记映射，未生成导入行',
                account_name=account_name,
                ledger_id=ledger_id,
            )
        ]
    symbol = str(detail.get('fundCode') or trade.get('fundCode') or '').strip()
    if not symbol:
        return [_bad_row(trade, '上游详情缺少基金代码，未生成导入行', account_name=account_name, ledger_id=ledger_id)]
    qty, nav, amount = _derive_triplet(detail)
    problem = _single_leg_problem(op, qty, nav, amount)
    if problem:
        return [_bad_row(trade, problem, account_name=account_name, ledger_id=ledger_id)]
    return [
        _row(
            trade_date=trade_day,
            confirm_date=confirm_day,
            asset_type='fund',
            symbol=symbol,
            name=_fund_names(trade, detail, symbol),
            op_type=op.code,
            quantity=qty,
            price=nav,
            amount=amount,
            fee=_num(detail.get('charge')),
            account_name=account_name,
            ledger_id=ledger_id,
            import_hash=_fingerprint(provider, trade.get('tradeId'), 'main'),
        )
    ]


def map_ttfund_trade(
    trade: Dict[str, Any],
    detail: Optional[Dict[str, Any]],
    *,
    account_name: str,
    ledger_id: int,
    provider: str = 'ttfund',
    detail_error: str = '',
) -> Tuple[List[Dict[str, Any]], str]:
    """一笔天天基金交易（列表行 + 详情）→ 预览行列表 + 跳过原因。

    返回 ``([] , 原因)`` 表示**已成交前的正常跳过**（未确认/失败/撤单，不生成错误行）；
    返回错误行（带 ``error``）表示上游数据缺失/未登记，已保留在预览里供用户核对。
    """
    if not isinstance(detail, dict):
        return [
            _bad_row(
                trade,
                detail_error or '上游未返回交易详情',
                account_name=account_name,
                ledger_id=ledger_id,
                detail_error=detail_error,
            )
        ], ''
    skip = _skip_reason(detail)
    if skip:
        return [], skip
    trade_day, confirm_day = _trade_dates(trade, detail)
    if confirm_day is None:
        return [
            _bad_row(trade, '上游详情缺少确认日期，未生成导入行', account_name=account_name, ledger_id=ledger_id)
        ], ''
    trade_type = str(trade.get('tradeType') or '')
    code = str(trade.get('businessCode') or '').strip()

    if trade_type == 'hqb' and code == '743':
        rows, problem = _hqb_dividend_rows(
            trade,
            detail,
            account_name=account_name,
            ledger_id=ledger_id,
            provider=provider,
            trade_day=trade_day,
            confirm_day=confirm_day,
        )
        if problem:
            return [_bad_row(trade, problem, account_name=account_name, ledger_id=ledger_id)], ''
        return rows, ''

    if _has_redeem_leg(detail):
        rows = _conversion_rows(
            trade,
            detail,
            account_name=account_name,
            ledger_id=ledger_id,
            provider=provider,
            trade_day=trade_day,
            confirm_day=confirm_day,
        )
        if not rows:
            return [
                _bad_row(
                    trade, '转换明细缺少可导入的份额/金额，未生成导入行', account_name=account_name, ledger_id=ledger_id
                )
            ], ''
        return rows, ''

    return (
        _single_leg_rows(
            trade,
            detail,
            account_name=account_name,
            ledger_id=ledger_id,
            provider=provider,
            trade_day=trade_day,
            confirm_day=confirm_day,
        ),
        '',
    )


# ── 拉取编排（provider → 源数据）──
_UNSUPPORTED_LABELS = {
    'tg': ('投顾交易', '投顾详情接口上游暂不可用（抽样全部失败），一期不生成导入行；资产可在持仓对账中看到'),
    'hqb_other': ('活期宝非每日分红', '活期宝除每日分红外的业务详情上游固定失败；基金侧流水已单独记录'),
}


def _classify_trade(trade: Dict[str, Any]) -> str:
    """列表层分流：eligible（可拉详情）/ tg / hqb_other / failed（列表已明示失败）。"""
    trade_type = str(trade.get('tradeType') or '')
    code = str(trade.get('businessCode') or '').strip()
    status = str(trade.get('statusText') or '')
    if trade_type == 'tg':
        return 'tg'
    if trade_type == 'hqb' and code != '743':
        return 'hqb_other'
    if '失败' in status or '撤单' in status:
        return 'failed'
    return 'eligible'


def _collect_ttfund(
    user_id: int,
    *,
    start: Optional[str],
    end: Optional[str],
    as_of: str,
) -> Dict[str, Any]:
    connector = get_connector('ttfund')
    today = as_of[:10]
    end_day = start_or_end(end, today)
    start_day = start_or_end(start, ttfund_data.EARLIEST_DATE)
    trades = ttfund_data.fetch_trades(connector, user_id, start_date=start_day, end_date=end_day)
    eligible: List[Dict[str, Any]] = []
    unsupported: Dict[str, int] = {}
    failed = 0
    for trade in trades:
        kind = _classify_trade(trade)
        if kind == 'eligible':
            eligible.append(trade)
        elif kind == 'failed':
            failed += 1
        else:
            unsupported[kind] = unsupported.get(kind, 0) + 1
    loaded = ttfund_data.load_details(connector, user_id, eligible)
    return {
        'trades_total': len(trades),
        'eligible': eligible,
        'details': loaded['details'],
        'errors': loaded['errors'],
        'pending': loaded['pending'],
        'unsupported': unsupported,
        'failed': failed,
    }


_FLOW_SOURCES = {'ttfund': _collect_ttfund}


def _resolve_ledger(user_id: int, ledger_id: int) -> str:
    from app.core.database import user_session  # noqa: PLC0415
    from app.domains.ledgers.models import Ledger  # noqa: PLC0415
    from app.domains.users.models import User  # noqa: PLC0415

    with user_session() as db:
        user = db.get(User, user_id)
        if user is None or not user.family_id:
            raise FlowPreviewError('当前账号没有家庭归属，无法确定落点账本')
        ledger = db.query(Ledger).filter(Ledger.id == ledger_id, Ledger.family_id == user.family_id).first()
        if ledger is None:
            raise FlowPreviewError('目标账本不存在或不属于当前账号')
        return str(ledger.name)


def _unsupported_items(counts: Dict[str, int]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for key in ('tg', 'hqb_other'):
        count = int(counts.get(key) or 0)
        if count <= 0:
            continue
        label, reason = _UNSUPPORTED_LABELS[key]
        items.append({'trade_type': key, 'label': label, 'count': count, 'reason': reason})
    return items


def preview_connector_flows(
    provider: str,
    user_id: int,
    *,
    account: Dict[str, Any],
    ledger_id: int,
    mode: str = MODE_HISTORY,
    as_of: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> Dict[str, Any]:
    """连接器流水预览（与 ``mcp_flow.preview_flows`` 返回同构 + 连接器扩展字段）。"""
    source = _FLOW_SOURCES.get(provider)
    if source is None:
        raise FlowPreviewError(f'连接器 {provider} 暂不支持流水同步')
    if mode == MODE_OPENING:
        raise FlowPreviewError('该连接器持仓明细无份额/成本，不支持按期初建仓；请改用历史流水')
    if mode != MODE_HISTORY:
        raise FlowPreviewError(f'未知模式 {mode!r}')
    from app.core.time_utils import today_shanghai  # noqa: PLC0415

    as_of_day = as_of or today_shanghai().isoformat()
    ledger_name = _resolve_ledger(user_id, ledger_id)
    opening_date = guard_history_preview(ledger_id, mode=mode, start=start, end=end, as_of=as_of_day)
    account_name = str(account.get('name') or '').strip() or ledger_name
    try:
        bundle = source(user_id, start=start, end=end, as_of=as_of_day)
    except ConnectorAuthError as exc:
        raise FlowPreviewError(exc.user_message) from exc
    except ConnectorError as exc:
        raise FlowPreviewError(exc.user_message) from exc

    rows: List[Dict[str, Any]] = []
    skipped = int(bundle.get('failed') or 0)
    details = bundle['details']
    errors = bundle['errors']
    for trade in bundle['eligible']:
        trade_id = str(trade.get('tradeId') or '')
        if trade_id in details:
            detail: Optional[Dict[str, Any]] = details[trade_id]
            detail_error = ''
        elif trade_id in errors:
            detail = None
            detail_error = str(errors[trade_id] or '')
        else:
            continue  # 本批批次上限之外（无缓存）→ 下次预览续拉
        trade_rows, skip_reason = map_ttfund_trade(
            trade,
            detail,
            account_name=account_name,
            ledger_id=ledger_id,
            provider=provider,
            detail_error=detail_error,
        )
        if skip_reason:
            skipped += 1
            continue
        rows.extend(trade_rows)

    rows = filter_rows_after_opening(rows, opening_date)
    assign_hashes(rows)
    from app.core.database import user_session  # noqa: PLC0415

    with user_session() as db:
        mark_duplicates(db, ledger_id, rows)

    counts = _counts(rows)
    return {
        'mode': mode,
        'provider': provider,
        'account': account,
        'ledger': {'id': ledger_id, 'name': ledger_name},
        'ledger_empty': False,
        'opening_date': opening_date,
        'as_of': as_of_day,
        'counts': counts,
        'rows': rows,
        'connector': True,
        'unsupported': _unsupported_items(bundle.get('unsupported') or {}),
        'skipped_failed': skipped,
        'pending_details': int(bundle.get('pending') or 0),
    }


def commit_connector_flows(
    provider: str,
    rows: List[Dict[str, Any]],
    family_id: int,
) -> Dict[str, Any]:
    """连接器预览行落库：复用 ``commit_import_rows``，但**不**沿用 MCP 的同花顺来源标记。

    与 ``mcp_flow.commit_flows`` 的差异只有两处，且都是连接器特有约束：
    1. 连接器一期不支持期初建仓行（``flow_mode=opening`` 一律拒绝）；
    2. 行来源强制为 ``tiantian_fund``（不信任客户端回传的 source，也不在落库后
       把它改写成同花顺来源）。
    """
    from app.core.database import user_session  # noqa: PLC0415
    from app.domains.ledgers.models import Ledger  # noqa: PLC0415
    from app.services.importer.flow_dedup import mark_already_recorded  # noqa: PLC0415
    from app.services.importer.import_entry import commit_import_rows  # noqa: PLC0415
    from app.services.importer.mcp_opening_guard import guard_history_commit  # noqa: PLC0415

    if provider not in _FLOW_SOURCES:
        raise FlowPreviewError(f'连接器 {provider} 暂不支持流水同步')
    if not rows:
        raise FlowPreviewError('没有可提交的流水行')
    targets = {int(row.get('ledger_id') or 0) for row in rows}
    if 0 in targets:
        raise FlowPreviewError('有流水行缺少目标账本（ledger_id）')
    if any(row.get('flow_mode') == MODE_OPENING for row in rows):
        raise FlowPreviewError('该连接器仅支持历史流水，不接受期初建仓行')
    keys = [(int(row['ledger_id']), str(row['import_hash'])) for row in rows if row.get('import_hash')]
    if len(keys) != len(set(keys)):
        raise FlowPreviewError('提交中出现重复指纹的流水，已拒绝写入（防止同一笔记两遍）')

    with user_session() as db:
        owned = {
            ledger_id
            for (ledger_id,) in db.query(Ledger.id).filter(Ledger.id.in_(targets), Ledger.family_id == family_id)
        }
    if targets - owned:
        raise FlowPreviewError('目标账本不属于当前账户，已拒绝写入')
    guard_history_commit(rows, targets)
    mark_already_recorded(targets, rows)
    for row in rows:
        row['source'] = PositionSource.BROKER_TIANTIAN.value
    return commit_import_rows(rows, family_id)
