# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/6/12 19:27
# File : calculators.py
# app/services/performance/calculators.py
"""业务层：单持仓与组合年化收益率计算器。"""

import datetime as dt
from typing import Any, Dict, List, Optional, Set, Tuple

from loguru import logger
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

# EXCLUDED_ASSET_TYPES 唯一来源为 app.core.asset_types（#1171 枚举一致性）；
# 原 services/performance/constants.py 只是 12 行 re-export 转发层，已删除。
from app.core.asset_types import EXCLUDED_ASSET_TYPES
from app.core.money import Money
from app.domains.ledgers.visibility import restrict_visible
from app.domains.positions.models import Position
from app.domains.price_history.models import PriceHistory
from app.domains.securities.models import Security
from app.domains.transactions.models import Transaction
from app.services.common.position_scope import exclude_shadow
from app.services.common.symbol_scope import build_transaction_symbol_conditions, query_positions_by_symbol
from app.services.nav_service import NavService
from app.services.performance.xirr_engine import (
    calculate_modified_dietz,
    calculate_xirr,
    generate_cashflows,
    generate_portfolio_cashflows,
)
from app.services.performance.xirr_outcome import xirr_fields


class XirrScopeParameterError(ValueError):
    """scope / method 查询参数缺失 / 非法。

    单独成类而不是裸 `ValueError`：HTTP 层要把它映射成 **400**（客户端参数错），
    而 `ValueError` 在这条链路上已经被用作**归属校验失败 → 404**（如「持仓不存在」），
    混用会让「你传漏了参数」和「这东西不是你的」返回同一个状态码。
    """


def _security_ids_for_symbols(db: Session, symbols: List[str]) -> Dict[str, int]:
    """持仓侧 symbol → securities.id（港股 HK00700 → 契约形态 00700.HK）。

    键回填调用方形态，供下游按持仓 symbol 取估值；单独成函数避免把
    `_batch_get_position_values` 的圈复杂度推过基线。
    """
    from app.services.securities.hk_security_basics import to_security_code

    keys = {s: (to_security_code(s) or s) for s in symbols}
    rows = db.query(Security.symbol, Security.id).filter(Security.symbol.in_(set(keys.values()))).all()
    by_symbol = {sec.symbol: sec.id for sec in rows}
    return {s: by_symbol[key] for s, key in keys.items() if key in by_symbol}


def _get_fund_latest_nav(db: Session, fund_code: str) -> float:
    """获取基金最新单位净值，失败返回 0.0。

    委托 :class:`NavService` 统一入口（#1133）。
    ``allow_remote=False``：XIRR 属同步计算，禁止在请求内触发远程拉取。
    """
    try:
        result = NavService.get_latest_navs(db, [fund_code], allow_remote=False)
        return float(result.get(fund_code, 0.0))
    except Exception:
        logger.warning(f'查询基金最新净值失败，fund_code={fund_code}', exc_info=True)
        return 0.0


def _get_stock_latest_price(db: Session, symbol: str) -> float:
    """获取股票最新收盘价，失败返回 0.0"""
    from app.services.securities.hk_security_basics import to_security_code

    try:
        sec = db.query(Security.id).filter(Security.symbol == (to_security_code(symbol) or symbol)).first()
        if not sec:
            return 0.0
        row = (
            db.query(PriceHistory.close)
            .filter(PriceHistory.security_id == sec.id)
            .order_by(PriceHistory.trade_date.desc())
            .first()
        )
        return float(row[0]) if row and row[0] else 0.0
    except Exception:
        logger.warning(f'查询股票最新价格失败，symbol={symbol}', exc_info=True)
        return 0.0


# 货基面值（元/份）：货币基金每份净值恒为 1.0000 元，收益以「万份收益」形式
# 落在 `money_fund_daily_worth`（`money_fund_income` 链路），**从不进 nav 表**。
# 与 `sync/jobs/position_price_job.py` 的「货基按面值回写 `current_price`」同口径。
#
# ⚠️ 已知局限（不要当成 bug 再报一遍）：按面值计的是**本金面额**，不含累计未结转
# 收益。货基的真实市值严格等于「份额 × 1.0 + 未付收益」，当前未付收益由上述收益
# 链路单独统计、未并入市值，故本函数对大额货基会低估几分到几十元。要精确到分需
# 引入未付收益表（见 #2848 的后续项），届时改为读该表而非常量。
MONEY_FUND_FACE_VALUE = 1.0


def _is_money_fund_for_pricing(pos: Position) -> bool:
    """估值口径的货基判定：`asset_type='money_fund'` **或** `is_money_fund is True`。

    刻意比 `fund_utils.is_money_fund_position` 多兜一条 `asset_type`：那里的语义是
    「`is_money_fund` 显式值优先」，于是历史漏回填的行（`is_money_fund=False` 但
    `asset_type='money_fund'`）会漏判，估值就退回 nav 查询、市值变 0。
    价格层（`position_price_job._classify`）用的正是本函数的「或」口径——两处同判，
    才不会出现「价格按面值写对了、估值又读丢了」的错位。
    """
    if getattr(pos, 'asset_type', None) == 'money_fund':
        return True
    return getattr(pos, 'is_money_fund', None) is True


def _exclude_cash_equivalent_positions() -> list:
    """「剔除现金等价物」口径下，追加到持仓 WHERE 里的条件（#2848）。

    为什么需要这个而不是只写 `asset_type NOT IN EXCLUDED_ASSET_TYPES`：
    货基持仓的 `asset_type` 是 `'fund'`，`'money_fund'` 只出现在**流水**上，
    所以光看 `asset_type` 永远拦不住货基持仓——「剔除现金」口径其实一直把货基
    市值算进了分子（修复估值前只有 33.68 元、看不出来；按面值计价后是 2.3 万，
    必须一并拦住，否则剔除口径反而变得更不准）。

    `is_money_fund.isnot(True)` 生成 `IS NOT 1`，SQL 三值逻辑下 NULL 行判真（保留），
    普通持仓（标记为 NULL 或 False）都不会被误排除。
    """
    return [Position.asset_type.not_in(EXCLUDED_ASSET_TYPES), Position.is_money_fund.isnot(True)]


def _batch_get_position_values(db: Session, positions: List[Position]) -> Dict[int, float]:
    """批量计算持仓市值（元）。货基按面值计价，其余走 nav / 收盘价。"""
    # 货基不进 nav 批量查询：它们不在 nav 表里，送去查只会得到空结果（#2848）
    fund_codes = [
        p.symbol for p in positions if p.asset_type == 'fund' and p.symbol and not _is_money_fund_for_pricing(p)
    ]
    stock_symbols = [p.symbol for p in positions if p.asset_type in ('stock', 'etf') and p.symbol]

    # 委托 NavService 统一入口（#1133）；批量场景禁止触发远程拉取
    fund_nav_map: Dict[str, float] = {}
    if fund_codes:
        fund_nav_map = NavService.get_latest_navs(db, fund_codes, allow_remote=False)

    stock_price_map: Dict[str, float] = {}
    if stock_symbols:
        sec_map = _security_ids_for_symbols(db, stock_symbols)
        security_ids = list(sec_map.values())
        if security_ids:
            latest = (
                db.query(PriceHistory.security_id, func.max(PriceHistory.trade_date).label('max_date'))
                .filter(PriceHistory.security_id.in_(security_ids))
                .group_by(PriceHistory.security_id)
                .subquery()
            )
            results = (
                db.query(PriceHistory.security_id, PriceHistory.close)
                .join(
                    latest,
                    (PriceHistory.security_id == latest.c.security_id) & (PriceHistory.trade_date == latest.c.max_date),
                )
                .all()
            )
            id_to_price = {sid: float(price) for sid, price in results if price}
            for symbol, sid in sec_map.items():
                if sid in id_to_price:
                    stock_price_map[symbol] = id_to_price[sid]

    value_map: Dict[int, float] = {}
    for pos in positions:
        # 将内部单位转为元 / 份
        shares = Money.min_unit_to_shares(pos.quantity)

        # 货基先出队（#2848）：它的 asset_type 也是 'fund'，若落到下面的 fund 分支会去
        # nav 表查净值——货基从不进 nav 表，取到 0.0 后整块市值凭空消失（实测真实库
        # 20 行货基 23,249.40 元只算出 33.68 元）。面值即净值，不必查任何行情表。
        if _is_money_fund_for_pricing(pos):
            value_map[pos.id] = shares * MONEY_FUND_FACE_VALUE
            continue

        if pos.asset_type == 'fund' and pos.symbol:
            unit_price = fund_nav_map.get(pos.symbol, 0.0)  # 净值已是元
        elif pos.asset_type in ('stock', 'etf') and pos.symbol:
            unit_price = stock_price_map.get(pos.symbol, 0.0)
        else:
            unit_price = Money.price_units_to_yuan(pos.current_price) if pos.current_price else 0.0

        value_map[pos.id] = shares * unit_price if unit_price > 1e-8 else 0.0

    return value_map


def _get_position_current_value(db: Session, position: Position) -> float:
    shares = Money.min_unit_to_shares(position.quantity)

    # 货基按面值计价，理由同 _batch_get_position_values（#2848）；单持仓路径不能漏，
    # 否则组合级市值补上了、单持仓卡片仍是 0，同一只货基两个页面两个数。
    if _is_money_fund_for_pricing(position):
        return shares * MONEY_FUND_FACE_VALUE

    if position.asset_type == 'fund' and position.symbol:
        unit_price = _get_fund_latest_nav(db, position.symbol)
    elif position.asset_type in ('stock', 'etf') and position.symbol:
        unit_price = _get_stock_latest_price(db, position.symbol)
    else:
        unit_price = Money.price_units_to_yuan(position.current_price) if position.current_price else 0.0

    if unit_price <= 1e-8:
        return 0.0
    return shares * unit_price


def _empty_xirr_result() -> Dict[str, Any]:
    """空结果的标准结构（无账户 / 无成交 / 无市值）：全 0。

    前端据 `cashflow_count == 0` 降级显示 `—`，不会出现 NaN（#1972 验收③）。

    **刻意不含 `fees`**：空结果里的「0 元费用」会被读成「查过了、确实没花手续费」，
    而事实是「没有可算的流水」。字段缺席 ⇒ 前端显示 `--`，与同页其它卡一致；
    有流水但费用为 0 时该字段才为 0。
    """
    return {
        'xirr': 0.0,
        'total_invested': 0.0,
        'total_withdrawn': 0.0,
        'net_invested': 0.0,
        'current_value': 0.0,
        'total_return': 0.0,
        'cashflow_count': 0,
    }


def _calculate_xirr_for_cashflows(
    cashflows: List[Tuple[dt.date, float]],
    current_market_value: float = 0.0,
    method: str = 'xirr',
) -> Dict[str, Any]:
    """
    根据现金流计算收益率并返回标准结构。

    Args:
        cashflows: 完整现金流列表
        current_market_value: 当前持仓总市值（由调用方传入，不从现金流反推）
        method: 'xirr'（默认，年化资金加权）/ 'dietz'（Modified Dietz 区间，不年化，#871）
    """
    # 手续费合计随现金流一起带出来（`fee_cash.Cashflows.fees_total`）：费用已并入
    # 金额（买入 `−(amount+fee)`、卖出 `+(amount−fee)`），这里只回填展示，不再二次扣减。
    fees_total = getattr(cashflows, 'fees_total', 0.0)
    # 累计买入：所有负现金流的绝对值之和（**毛额**，买卖一次就累加一次，含再投入）
    total_invested = sum(abs(a) for _, a in cashflows if a < 0)
    # 总收回：所有正现金流之和（包含虚拟卖出）
    total_withdrawn = sum(a for _, a in cashflows if a > 0)
    # 历史收回（不含虚拟卖出）：从 total_withdrawn 中减去虚拟卖出的部分
    historical_withdrawn = total_withdrawn - current_market_value
    # 净投入（口径 = 累计买入 − 累计卖出/分红）：当前**还压在里面的本金**。
    # 毛额 `total_invested` 对展示是误导——反复买卖会把同一笔钱算很多遍
    # （一个本金 20 万的账户交易几年可以累加成 168 万），故对外展示与
    # 「总收益」都基于净投入。
    net_invested = total_invested - historical_withdrawn
    # 总收益 = 当前市值 + 历史收回 - 累计买入 = 当前市值 - 净投入
    # （含已实现 + 未实现 + 分红，赚的亏的一起算，不是只算亏损）
    total_return = current_market_value - net_invested

    if method == 'dietz':
        dietz_val = calculate_modified_dietz(cashflows)
        return {
            'method': 'dietz',
            'dietz': round(dietz_val, 4),
            'total_invested': round(total_invested, 2),
            'total_withdrawn': round(historical_withdrawn, 2),
            'net_invested': round(net_invested, 2),
            'current_value': round(current_market_value, 2),
            'total_return': round(total_return, 2),
            'fees': round(fees_total, 2),
            'cashflow_count': len(cashflows),
        }

    logger.info(
        f'XIRR计算详情: cashflows前5笔={cashflows[:5]}, total_invested={total_invested}, current_market_value={current_market_value}'
    )
    return {
        'method': 'xirr',
        # xirr=None 必须带 xirr_reason：前端 null 显「—」、0.0 显「0.00%」，混用即失真。
        **xirr_fields(cashflows, calculate_xirr(cashflows)),
        'total_invested': round(total_invested, 2),
        'total_withdrawn': round(historical_withdrawn, 2),
        'net_invested': round(net_invested, 2),
        'current_value': round(current_market_value, 2),
        'total_return': round(total_return, 2),
        'fees': round(fees_total, 2),
        'cashflow_count': len(cashflows),
    }


def _position_scope_transactions(db: Session, position: Position, include_cash_equivalents: bool) -> List[Transaction]:
    """该持仓**行**名下的流水（#2009）。

    收敛键 = `symbol`（身份键，含写法变体）+ `ledger_id`，依据见 `calculate_position_xirr` 的说明。
    `ledger_id` 走 NULL-safe 相等：未归属持仓（`ledger_id` 为空）退化为「按 symbol」——
    这类持仓本身就没有账户维度可用，退化是唯一合理选择。
    """
    txn_q = db.query(Transaction).filter(
        Transaction.family_id == position.family_id,
        or_(*build_transaction_symbol_conditions(position.symbol)),
    )
    if position.ledger_id is None:
        txn_q = txn_q.filter(Transaction.ledger_id.is_(None))
    else:
        txn_q = txn_q.filter(Transaction.ledger_id == position.ledger_id)
    if not include_cash_equivalents:
        # NULL 的 asset_type 默认视为投资类资产，纳入计算
        txn_q = txn_q.filter(Transaction.asset_type.is_(None) | Transaction.asset_type.not_in(EXCLUDED_ASSET_TYPES))
    return txn_q.all()


def calculate_position_xirr(
    db: Session,
    position_id: int,
    family_id: int = 1,
    include_cash_equivalents: bool = False,
    method: str = 'xirr',
) -> Dict[str, Any]:
    """计算单持仓**行**的年化收益率 (XIRR)。

    ## 现金流必须收敛到这一行（#2009）

    此前这里只按 `family_id` 过滤流水，而市值侧 `_get_position_current_value(db, position)`
    只取**这一行** —— 「现金流是全家、市值是单行」，两者口径不一致。后果：只要家庭里
    多于一个标的，算出来的年化就是错的，且标的越多越趋近于家庭整体收益
    （前端持仓交易抽屉调 `scope=position`，故对多标的用户基本必错）。

    ## 收敛键为什么是 `symbol` + `ledger_id`

    依据本机真实库实测（数据与推演见 #2009 评论）：

    - `positions` 有唯一约束 `uq_positions_ledger_symbol (ledger_id, symbol)`，故这两列的
      组合 ↔ 持仓行**一一对应**，语义上与 `position_id` 等价；而 `transactions.position_id`
      覆盖率只有 **45%**，靠它收敛等于额外依赖 `orphan_backfill` 回填 —— 回填没跑到时
      数字照样错，只是错得更隐蔽，故不取；
    - 库里「`ledger_id` 为空但 `symbol` 非空」的记录是 **0 条**：缺账户归属的流水同时也没有
      symbol。故按此收敛**既不漏**（不存在「有 symbol 却缺账户」的流水被挡在门外），
      也**不会被污染**（同 symbol 多账户确实存在，`ledger_id` 参与收敛才分得开）；
    - `symbol` 的写法变体沿用 `symbol_scope.collect_transaction_symbol_variants`
      （与 #1966「我的持仓」、#1972 产品级年化同一真相源），不另造一套匹配规则。
    """
    position = db.query(Position).filter(Position.id == position_id, Position.family_id == family_id).first()
    if not position:
        raise ValueError('持仓不存在')

    transactions = _position_scope_transactions(db, position, include_cash_equivalents)

    current_value = _get_position_current_value(db, position)
    cashflows = generate_cashflows(transactions, current_value, include_cash_equivalents=include_cash_equivalents)
    return _calculate_xirr_for_cashflows(cashflows, current_value, method=method)


def calculate_symbol_xirr(
    db: Session,
    symbol: str,
    family_id: int = 1,
    include_cash_equivalents: bool = False,
    method: str = 'xirr',
) -> Dict[str, Any]:
    """
    计算**产品级**持有年化：跨账户按 symbol 汇总现金流（#1972）。

    与 `calculate_position_xirr`（单持仓**行**）的区别：同一产品常分散在多个账户
    （场内 ETF + 场外联接、定投账户 + 主账户），逐行看年化没有意义；产品级口径把这些
    账户的买卖 / 分红现金流**合并成一条时间线**，再挂上合计当前市值。

    口径要点：

    - 持仓匹配与详情页「我的持仓」区块**同一口径**（`services/common/symbol_scope.py`，#1966），
      否则会出现「列表有三行、年化只算了两行」的自相矛盾页面；
    - 流水匹配走 `symbol_norm` 身份键（`build_transaction_symbol_conditions`）：
      **不再**先取持仓拿真实写法再 `IN`（两步法的前提「持仓与流水写法一致」不成立，
      持仓 `001937` / 流水 `SZ001937` 时 `IN` 一条也命中不了）；
    - 无成交且无市值时返回全 0 结构（与 `calculate_portfolio_xirr_by_id` 的空账户同构），
      前端据此降级为 `—`，不显示 NaN。

    边界：`transactions` 无 market 字段，本口径**不做市场消歧**——同码跨市场
    （如 `000001` 场内 / 场外各一行）会合并计算；若详情页将来需要 market 消歧另立卡。
    """
    if not symbol:
        raise ValueError('缺少 symbol 参数')

    positions = query_positions_by_symbol(db, symbol, family_id=family_id)

    txn_q = db.query(Transaction).filter(
        Transaction.family_id == family_id, or_(*build_transaction_symbol_conditions(symbol))
    )
    if not include_cash_equivalents:
        # NULL 的 asset_type 默认视为投资类资产，纳入计算（与其余两个 scope 同口径）
        txn_q = txn_q.filter(Transaction.asset_type.is_(None) | Transaction.asset_type.not_in(EXCLUDED_ASSET_TYPES))
    transactions = txn_q.all()

    # 市值只取 quantity > 0 的持仓：清仓行不贡献当前市值（但它的流水已计入现金流）
    open_positions = [p for p in positions if (p.quantity or 0) > 0]
    if not include_cash_equivalents:
        # 内存侧口径与 SQL 侧（_exclude_cash_equivalent_positions）必须同判：
        # 只写 asset_type 会漏掉 asset_type='fund' 的货基（#2848）
        open_positions = [
            p for p in open_positions if p.asset_type not in EXCLUDED_ASSET_TYPES and not _is_money_fund_for_pricing(p)
        ]
    total_value = sum(_batch_get_position_values(db, open_positions).values())

    if not transactions and total_value <= 1e-8:
        logger.debug(f'产品级 XIRR(symbol={symbol})：无成交且无市值，返回空结果')
        return _empty_xirr_result()

    cashflows = generate_cashflows(transactions, total_value, include_cash_equivalents=include_cash_equivalents)

    logger.debug(
        f'产品级 XIRR 计算(symbol={symbol}): 持仓行数={len(positions)}, '
        f'成交笔数={len(transactions)}, 合计市值={total_value:.2f}, '
        f'现金流笔数={len(cashflows)}, 含现金等价物={include_cash_equivalents}'
    )

    return _calculate_xirr_for_cashflows(cashflows, total_value, method=method)


def calculate_portfolio_xirr(
    db: Session,
    family_id: int = 1,
    include_cash_equivalents: bool = False,
    method: str = 'xirr',
    visible_ids: Optional[Set[int]] = None,
) -> Dict[str, Any]:
    """
    计算整个投资组合的年化收益率 (XIRR)。
    通过 asset_type 字段直接过滤，孤儿交易默认纳入计算（asset_type 为 NULL 不会被 NOT IN 排除）。
    include_cash_equivalents=True 时，货币基金/逆回购/现金也并入分母，得到账户总收益。

    `visible_ids`（#3246）：传则只算这些账户构成的子组合。XIRR 是可定义在任意集合上的
    统计——把可见账户当成一个组合，流水与市值同口径收窄，分子分母不会错配。不传
    （None）保持家庭全量，与改造前逐字节一致；空集按 `restrict_visible` 只留无主流水。
    """
    txn_filter = [Transaction.family_id == family_id]
    if not include_cash_equivalents:
        txn_filter.append(Transaction.asset_type.is_(None) | Transaction.asset_type.not_in(EXCLUDED_ASSET_TYPES))
    filtered_transactions = restrict_visible(
        db.query(Transaction).filter(*txn_filter), Transaction.ledger_id, visible_ids
    ).all()

    # 持仓（家庭维度；传 visible_ids 时收到可见账户）。`exclude_shadow`：E账户镜像行
    # （ledger_id NULL、零流水）不是持仓，留在市值侧＝把对账快照当期末资产，真库实测
    # 93 行 / 21.49 万被算成纯收益（累计收益 42.5 → 21.0 万）；收益日历早已按 active 排除。
    pos_filter = [Position.quantity > 0, Position.family_id == family_id]
    if not include_cash_equivalents:
        pos_filter.extend(_exclude_cash_equivalent_positions())
    q = restrict_visible(db.query(Position).filter(*pos_filter), Position.ledger_id, visible_ids)
    positions = exclude_shadow(q).all()

    value_map = _batch_get_position_values(db, positions)
    total_value = sum(value_map.values())

    cashflows = generate_cashflows(
        filtered_transactions, total_value, include_cash_equivalents=include_cash_equivalents
    )

    logger.debug(
        f'组合XIRR计算：交易笔数={len(filtered_transactions)}, '
        f'持仓数={len(positions)}, 总市值={total_value:.2f}, '
        f'现金流笔数={len(cashflows)}, 含现金等价物={include_cash_equivalents}'
    )

    return _calculate_xirr_for_cashflows(cashflows, total_value, method=method)


def calculate_portfolio_xirr_by_id(
    db: Session,
    portfolio_id: int,
    family_id: int = 1,
    include_cash_equivalents: bool = False,
    method: str = 'xirr',
) -> Dict[str, Any]:
    """
    计算指定投资组合的年化收益率 (XIRR)。

    步骤：
    1. 校验组合存在且归属当前家庭
    2. 按持仓归属取本组合持仓（显式 portfolio_id 优先，未指派时继承账户默认组合）
    3. 计算这些持仓的总市值（仅 quantity > 0）
    4. 生成组合现金流（含内部划转过滤）
    5. 送入 XIRR 引擎计算
    """
    from app.domains.portfolios.models import Portfolio

    # 0. 组合归属校验：不存在或跨家庭一律 404，避免泄露存在性
    portfolio = db.query(Portfolio).filter(Portfolio.id == portfolio_id, Portfolio.family_id == family_id).first()
    if not portfolio:
        raise ValueError('投资组合不存在')

    # 组合持仓归属（**与持仓视图同源**，`portfolio_service.portfolio_position_conditions`）：
    # 显式 portfolio_id 优先，未指派时继承账户默认组合。
    # 为什么必须同源：历史实现这里按 ledger_ids 取市值、而持仓列表按 portfolio_id 取，
    # 同一账户下分属两个组合时会算出两套数（市值含整账户、列表只含本组合持仓）。
    from app.services.portfolio.portfolio_service import portfolio_ledger_ids, portfolio_position_conditions

    ledger_ids = portfolio_ledger_ids(db, family_id, portfolio_id)

    # 获取本组合的持仓总市值
    pos_filter = [
        or_(*portfolio_position_conditions(portfolio_id, ledger_ids)),
        Position.quantity > 0,
        Position.family_id == family_id,
    ]
    if not include_cash_equivalents:
        pos_filter.extend(_exclude_cash_equivalent_positions())
    positions = db.query(Position).filter(*pos_filter).all()

    value_map = _batch_get_position_values(db, positions)
    total_value = sum(value_map.values())

    # 口径回填（#2615）：account = 有入金流水、按外部资金流算；position = 只导过交易、
    # 沿用「买入算投入」的降级口径；mixed = 组合内两种账户混着。页面需要据此提示
    # 「未记录入金，按买入成本估算」，不能把两种口径的数字并排展示却不说。
    basis_info: Dict[str, Any] = {}
    cashflows = generate_portfolio_cashflows(
        db,
        portfolio_id,
        total_value,
        family_id=family_id,
        include_cash_equivalents=include_cash_equivalents,
        basis_sink=basis_info,
    )

    logger.debug(
        f'组合 XIRR 计算(portfolio_id={portfolio_id}): '
        f'账户数={len(ledger_ids)}, 持仓数={len(positions)}, '
        f'总市值={total_value:.2f}, 现金流笔数={len(cashflows)}, '
        f'method={method}, basis={basis_info.get("basis")}'
    )

    # `method` 必须透传：此前漏传，`method=dietz` 在组合级被静默当成 xirr 计算
    # （前端切到「区间」仍回 xirr 字段，页面显示 0.00%）。
    result = _calculate_xirr_for_cashflows(cashflows, total_value, method=method)
    result['cashflow_basis'] = basis_info.get('basis', 'position')
    return result


def calculate_xirr_by_scope(
    db: Session,
    scope: str,
    family_id: int = 1,
    position_id: int | None = None,
    portfolio_id: int | None = None,
    symbol: str | None = None,
    ledger_id: int | None = None,
    include_cash_equivalents: bool = False,
    method: str = 'xirr',
) -> Dict[str, Any]:
    """按 scope 分派年化收益率计算（#1929 / #1972：视图只做 HTTP 编排，分派在 service）。

    分派与参数校验放 service 的理由：视图里 `abort(400)` 抛的 `BadRequest` 是 `Exception`
    子类，会落进视图兜底的 `except Exception` 变成 **500**（存量 bug：`scope=position` 缺
    `position_id` 一直回 500 而非代码写明 400）。本函数显式抛 `XirrScopeParameterError`。

    scope：``position``（须 ``position_id``）/ ``portfolio``（须 ``portfolio_id``，不传则
    退化为**家庭整体**）/ ``symbol``（须 ``symbol``，#1972）/ ``ledger``（须 ``ledger_id``，
    实现见 `xirr_ledger.py`）。

    method（#871）：``xirr`` 年化资金加权（默认）/ ``dietz`` Modified Dietz 区间收益
    （不年化）/ ``twr`` 时间加权——不在本函数，由包门面转派 `twr.calculate_twr_by_scope`，
    ``symbol`` / ``position`` 明确 400（无每日净资产序列）。
    """
    if scope == 'ledger':
        from app.services.performance.xirr_ledger import ledger_scope_xirr

        return ledger_scope_xirr(db, ledger_id, family_id, include_cash_equivalents, method)
    if scope == 'position':
        if not position_id:
            raise XirrScopeParameterError('缺少 position_id 参数')
        return calculate_position_xirr(
            db,
            position_id,
            family_id=family_id,
            include_cash_equivalents=include_cash_equivalents,
            method=method,
        )
    if scope == 'portfolio' and portfolio_id:
        return calculate_portfolio_xirr_by_id(
            db,
            portfolio_id,
            family_id=family_id,
            include_cash_equivalents=include_cash_equivalents,
            method=method,
        )
    if scope == 'symbol':
        if not symbol:
            raise XirrScopeParameterError('缺少 symbol 参数')
        return calculate_symbol_xirr(
            db, symbol, family_id=family_id, include_cash_equivalents=include_cash_equivalents, method=method
        )
    return calculate_portfolio_xirr(
        db, family_id=family_id, include_cash_equivalents=include_cash_equivalents, method=method
    )
