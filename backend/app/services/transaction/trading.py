# -*- coding: utf-8 -*-
"""交易域服务：品种交易规则校验 + 流水构造。

合并说明（2026-09-09）：原 ``trade_rules.py`` 与 ``transaction_service.py`` 同属
「交易写入链路」的两端（先校验合法，再构造流水），合并后对外符号
``TradeService`` / ``validate_buy`` / ``validate_sell`` / ``TransactionService`` 全部保留。

当前版本使用函数式设计，后续可封装为 TradeLotRuleEngine 类。
"""

from sqlalchemy.orm import Session

from app.core.asset_operations import stamp_operation_defaults
from app.core.symbol_utils import strip_exchange_prefix
from app.domains.transactions.dates import prepare_write_kwargs
from app.domains.transactions.ledger_guard import validate_ledger_ref
from app.domains.transactions.models import Transaction

# ---------- 规则配置 ----------


def _get_rule(symbol: str, market: str, asset_type: str) -> dict:
    """
    根据标的信息返回交易规则字典。
    包含字段：min_unit (最小交易单位), step (步长), lot (一手数量)。
    """
    # 库内 symbol 是「交易所 + 6 位代码」的紧凑形态（SH688223 / SZ128119 / BJ830799），
    # 不剥前缀的话下面每一个 startswith 都是假命题：科创板掉进主板 100/100、沪市
    # 转债掉进深市 10/1 —— 规则静默降级且从不报错（2026-11-30 实测：590 股科创
    # 被按「100 的整数倍」拒收，D139）。前缀剥离只去前缀、不推断市场，市场仍由调用方给。
    code = strip_exchange_prefix(symbol)

    # 可转债：区分沪市/深市
    if asset_type == 'bond':
        if code.startswith('11'):
            return {'min_unit': 10, 'step': 10, 'lot': 10}  # 沪市：卖出也10张整数倍
        if code.startswith('12'):
            return {'min_unit': 10, 'step': 1, 'lot': 10}  # 深市：卖出无整手限制
        return {'min_unit': 10, 'step': 10, 'lot': 10}

    # 股票/ETF
    if asset_type in ('stock', 'etf'):
        # A股市场
        if market in ('SH', 'SZ', 'CN_A'):
            if code.startswith('688') and market in ('SH', 'CN_A'):
                return {'min_unit': 200, 'step': 1, 'lot': 200}  # 科创板
            if market == 'BJ' or code.startswith('8'):
                return {'min_unit': 100, 'step': 1, 'lot': 100}  # 北交所
            # 沪深主板/创业板
            return {'min_unit': 100, 'step': 100, 'lot': 100}
        # 境外市场
        return {'min_unit': 1, 'step': 1, 'lot': 1}

    # 其他品种不设限制
    return {'min_unit': 1, 'step': 1, 'lot': 1}


# ---------- 校验函数 ----------


def validate_buy(symbol: str, market: str, asset_type: str, order_qty: float) -> tuple[bool, str]:
    """买入数量校验（A股规则）。

    A股买入必须按「一手」的整数倍申报，碎股只能卖、不能买：
      - 主板/创业板/北交所：100股一手；科创板：200股一手；
      - 买入数量必须 ≥ 一手 且为整手步长的整数倍。
    买入校验**与当前持仓量无关**：无论是否已持有该标的，只要本次
    买入数量本身合法即可。严禁把持仓量卷入买入校验——「不能超过持仓」
    是卖出(validate_sell)的职责，误卷会导致已持有时再次买入被错误拦截。
    基金/货币基金步长为1，不受整手限制。
    """
    if order_qty <= 0:
        return False, '买入数量必须大于0'
    rule = _get_rule(symbol, market, asset_type)
    min_unit = rule['min_unit']
    step = rule['step']
    if order_qty < min_unit:
        return False, f'买入数量不能低于{min_unit}股/张（一手起买）'
    # 基金/货币基金步长恒为1，直接跳过取模，避免浮点精度陷阱
    if asset_type not in ('fund', 'money_fund') and (order_qty - min_unit) % step != 0:
        return False, f'买入数量须为{min_unit}股/张的整数倍（步长{step}）'
    return True, ''


def validate_sell(symbol: str, market: str, asset_type: str, total_hold: float, order_qty: float) -> tuple[bool, str]:
    """卖出数量校验：持仓上限只在这里管（买入校验不得卷入持仓量，见 validate_buy）；
    整手 / 最小单位规则由 `_get_rule` 提供，碎股只能一次性清仓。"""
    if order_qty <= 0:
        return False, '卖出数量必须大于0'
    if order_qty > total_hold:
        return False, '卖出数量不能超过持仓数量'
    rule = _get_rule(symbol, market, asset_type)
    min_unit = rule['min_unit']
    step = rule['step']
    if order_qty == total_hold:
        return True, ''
    if total_hold < min_unit:
        return False, f'当前持仓不足{min_unit}股/张，只能一次性全部卖出'
    if order_qty < min_unit:
        return False, f'卖出数量不能低于{min_unit}股/张'
    if (order_qty - min_unit) % step != 0:
        return False, f'卖出数量必须符合{min_unit}股/张起，步长{step}'
    if order_qty != total_hold and (total_hold - order_qty) < min_unit and (total_hold - order_qty) != 0:
        return False, '禁止单独卖出不足一手的零散持仓'
    return True, ''


class TradeService:
    """交易规则校验服务（零耦合，直接对接后端）"""

    @staticmethod
    def validate_transaction(
        symbol: str, market: str, asset_type: str, current_hold: float, order_qty: float, op_type: str
    ) -> dict:
        if op_type == 'buy':
            valid, msg = validate_buy(symbol, market, asset_type, order_qty)
        elif op_type == 'sell':
            valid, msg = validate_sell(symbol, market, asset_type, current_hold, order_qty)
        else:
            return {'valid': False, 'message': '不支持的操作类型'}

        return {'valid': valid, 'message': msg}


class TransactionService:
    """流水创建服务，仅负责构造对象，不管理事务边界。"""

    @staticmethod
    def create(db: Session, **kwargs) -> Transaction:
        """构造并添加流水到会话，由调用方统一提交。

        写入收敛点（唯一构造汇点，全仓 16 处调用）在
        `domains/transactions/dates.prepare_write_kwargs`：只兜底 trade_date（#2914）。
        #2875 撤销的是「ledger_id 为空即报错」的硬拦（手工建仓 / API 的 NULL 合法）；
        本次只校验**非空**的 id 必须存在且属于本家庭，两者不冲突。
        source（#1232 决策 11）：可选，透传到 Transaction.source（复用 PositionSource）。
        """
        validate_ledger_ref(db, kwargs.get('ledger_id'), kwargs.get('family_id'))
        prepare_write_kwargs(kwargs)
        # M29/P1：普通流水也带最小操作标注（origin=manual/import，status=confirmed）
        stamp_operation_defaults(kwargs)
        txn = Transaction(**kwargs)
        db.add(txn)
        return txn


__all__ = ['TradeService', 'TransactionService', 'validate_buy', 'validate_sell']
