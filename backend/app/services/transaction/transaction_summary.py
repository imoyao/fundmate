# -*- coding: utf-8 -*-
"""交易流水汇总条（从 ``transaction_service`` 下沉，避免存量服务继续变厚）。

口径与文档 ``docs/design/transaction-flow-redesign.md`` §四逐字一致；列表与汇总必须
共用同一套筛选（``transaction_service.filtered_transaction_query``），否则会出现
「列表 3 条、汇总按全量算」这种不报错、只对不上账的缺陷。

转换单列（设计 §3.4）：落库仍是 sell + buy（+ 退款），但买入/卖出桶要剔除转换腿，
净投入保留「转入 − 转出」的差额（即退回现金那部分）。理由见 ``build_transaction_summary``
的 docstring。
"""

from sqlalchemy import case, func

from app.core.constants import DIVIDEND_TXN_TYPES
from app.core.money import Money
from app.domains.transactions.models import Transaction
from app.services.conversion.conversion_meta import conversion_leg_condition, transfer_leg_condition
from app.services.transaction.transaction_service import filtered_transaction_query


def build_transaction_summary(db, family_id: int, filters: dict, visible_ids=None) -> dict:
    """汇总条数据（跟随筛选；口径见 docs/design/transaction-flow-redesign.md §四）。

    ## 公式（文档与实现必须逐字一致，前端不做二次求和）

       买入    = Σ amount WHERE type='buy'  且非转换腿  （成交额，**不含**手续费）
       卖出    = Σ amount WHERE type='sell' 且非转换腿
       分红    = Σ amount WHERE type ∈ {dividend, dividend_cash} 且非转换腿
       转换    = 转换腿净额 = Σ 转入腿 amount − Σ 转出腿 amount（正=净投入）
       手续费  = Σ fee（全类型）
       净投入  = 买入 + 转换 + 手续费 − 卖出 − 分红

    **转换单列**：落库仍是 sell + buy（+ 退款），但转换是自己的一等展示类型
    （设计 §3.4）。把两条腿算进「买入 / 卖出」会让没加过仓的用户看到凭空多出的
    成交额；只看净额则恰好等于退回现金的那部分（转入 − 转出），与资金实际进出
    一致，所以单列一个桶、并计入净投入。

    **分红是两个码的合计**：历史导入写 `dividend`，新链路写 `dividend_cash`，真机库里
    并存（实测 69 + 33 笔）。只认一个码不会报错，只会让「分红」少一截、净投入多一截，
    而且列表和汇总少的是同一批——看起来自洽，就是和账对不上。见 `DIVIDEND_TXN_TYPES`。

    ## 为什么手续费不摊进买入

    摊进去后「买入金额」就不再等于成交额，用户拿汇总条去核表格的金额列会差一笔，
    而差在哪儿看不出来。四个数各自可核，比少一个数更重要。

    ## 为什么在这里一次 `GROUP BY`，而不是复用列表逐行累加

    列表是分页的（每页 20 条），拿它求和得到的是「这一页的汇总」——一个看起来很
    像总计、实际只覆盖 20 行的数字，这是最坏的一种错：不会报错，只会骗人。
    所以汇总走独立查询，且**全程用分做整数运算**，只在出口换算成元
    （浮点累加在几百行上就会出现 0.01 的漂移，而这是要印在屏幕上的钱）。

    Returns:
        ``{'buy': {'count', 'amount'}, 'sell': …, 'dividend': …, 'convert': …,
        'fee', 'net_invested'}``
        ——金额单位元、``fee`` / ``net_invested`` 为标量。``net_invested`` 保留符号
        （负数＝净取出），前端必须显示正负号。``convert.count`` 是**组数**不是腿数。
    """
    query = filtered_transaction_query(db, family_id, filters, visible_ids)
    cents_by_key, fee_cents = _sum_by_group(query)

    def bucket(txn_type: str, *, conversion: bool = False, transfer: bool = False) -> dict:
        count, amount_cents = cents_by_key.get((txn_type, conversion, transfer), (0, 0))
        return {'count': count, 'amount': Money.cents_to_yuan(amount_cents)}

    # 分红按**两码合计**（`dividend` + `dividend_cash`）：真机库里两个码并存，只认一个
    # 会少掉一批现金分红——数字看着正常，只是和账对不上。口径见 `DIVIDEND_TXN_TYPES`。
    dividend_count = sum(bucket(t)['count'] for t in DIVIDEND_TXN_TYPES)
    dividend_cents = sum(cents_by_key.get((t, False, False), (0, 0))[1] for t in DIVIDEND_TXN_TYPES)

    buy_cents = cents_by_key.get(('buy', False, False), (0, 0))[1]
    sell_cents = cents_by_key.get(('sell', False, False), (0, 0))[1]
    convert_buy_cents = cents_by_key.get(('buy', True, False), (0, 0))[1]
    convert_sell_cents = cents_by_key.get(('sell', True, False), (0, 0))[1]
    # 转入 − 转出：与「退回现金」一致（转入腿金额 + 退款腿金额 = 转出腿金额），
    # 因此退款腿不重复计，转出/转入内部划转部分自动抵消。
    convert_net_cents = convert_buy_cents - convert_sell_cents

    # 转换「笔数」按组算：一笔转换有 2~3 条腿，按腿数会报成「3 笔」。
    # 必须再叠一层转换腿判据：不带筛选时表里还有红利再投等其它 link_group_id 组，
    # 只数 distinct 会把它们算进「转换」。转托管同理，但两条判据必须互斥，
    # 否则一笔转托管会被同时算成"转换 1 笔"。
    convert_groups = _count_groups(query, conversion_leg_condition())
    transfer_groups = _count_groups(query, transfer_leg_condition())

    return {
        'buy': bucket('buy'),
        'sell': bucket('sell'),
        'dividend': {'count': dividend_count, 'amount': Money.cents_to_yuan(dividend_cents)},
        'convert': {'count': int(convert_groups), 'amount': Money.cents_to_yuan(convert_net_cents)},
        # 转托管零现金流：金额恒 0，只报组数（前端据此显示「转托管 1 笔」）。
        'transfer': {'count': int(transfer_groups), 'amount': 0.0},
        'fee': Money.cents_to_yuan(fee_cents),
        'net_invested': Money.cents_to_yuan(buy_cents + convert_net_cents + fee_cents - sell_cents - dividend_cents),
    }


def _count_groups(query, condition) -> int:
    """按 ``link_group_id`` 数「笔」：一笔成组操作 2~3 条腿，按腿数会报成「3 笔」。"""
    return query.filter(condition).with_entities(func.count(func.distinct(Transaction.link_group_id))).scalar() or 0


def _sum_by_group(query) -> tuple[dict, int]:
    """按「类型 × 成组腿角色」三维分组求和（分）。

    成组腿（转换 / 转托管）须从买卖桶剔除、净投入保留转换转入−转出差额，不能简单 WHERE 掉；
    转托管两腿同额反向净额恒 0，只报组数、不进 ``convert_net``（否则「转换笔数」会混入转托管）。
    """
    is_conversion = case((conversion_leg_condition(), 1), else_=0)
    is_transfer = case((transfer_leg_condition(), 1), else_=0)
    rows = (
        query.with_entities(
            Transaction.txn_type,
            is_conversion.label('is_conversion'),
            is_transfer.label('is_transfer'),
            func.count(Transaction.id),
            func.coalesce(func.sum(Transaction.amount), 0),
            func.coalesce(func.sum(Transaction.fee), 0),
        )
        .group_by(Transaction.txn_type, is_conversion, is_transfer)
        .all()
    )
    cents_by_key: dict = {}
    fee_cents = 0
    for txn_type, conversion_flag, transfer_flag, count, amount_cents, fee_sum_cents in rows:
        cents_by_key[(txn_type, bool(conversion_flag), bool(transfer_flag))] = (
            int(count),
            int(amount_cents or 0),
        )
        fee_cents += int(fee_sum_cents or 0)
    return cents_by_key, fee_cents


__all__ = ['build_transaction_summary']
