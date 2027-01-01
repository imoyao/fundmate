# -*- coding: utf-8 -*-
"""可转债转股的「账面价值结转」入账（#3607）。

## 问题

转股在券商交割单里不是「卖债 + 买股」，而是**同一笔资产换形式**：债腿 `withdraw`
（整笔转出）+ 股腿 `deposit`（按转股价入账）。导入链路按普通流水落库，于是两条腿
各自记了自己的价：

* 债腿 `amount` = 转出当日**市值**（福蓉 `#4493`：130 张 × 136.554 = ¥17,752.02，价取最后交易日收盘）；
* 股腿 `amount` = **面值**折算（`#5055`：1,591 股 × 8.17 = ¥12,998.47，8.17 即转股价）。

两腿金额差 ¥4,753.55 没有任何现金流动与之对应，却**凭空进了现金余额**；
股腿成本取面值（8.17），而真实付出是债的账面成本（¥18,964.04 / 1,591 = 11.9186），
于是后续卖出把「买债时付的溢价」记成了**盈利**：实测 2026-06-24 两笔卖出账面已实现
+¥5,097.63，真实为 −¥866.39（同一条成本链，符号相反）。

## 口径：`book_value_carryover`（默认且唯一入账口径，用户 2026-12-14 定调）

转股**不是处置**，是资产形式转换，故转换日**不确认损益**：

* 债腿 `amount` = 转出份额的**账面成本**（`multiply_price_quantity(均价, 份额)`）
  ⇒ 已实现 = 成本 − 成本 = 0；
* 股腿 `amount` = 债账面成本 − 收到的**碎股现金**（不足 1 股的零头，券商现金结清）
  ⇒ 成本从债承接到股，`price` 由该金额反算；
* 两腿差额（= 碎股现金）自然成为**净现金流入**，不再凭空造现金；
* 冻结口径：`(a)` 面值法会让股票显示「8.17 买、市价 10.96」的假浮盈；
  `(b)` 市价法把溢价记进股票成本后立刻认一笔浮亏。两者与 (c) 的**总财富完全一致**
  （福蓉三种口径都是 −1,527），差的只是「多少算已实现」，故只保留 (c)，
  另外两种将来若要做，只做**报表口径**、不写入账本（避免一套账混两种口径）。

## 判据（识别是不是转股，不靠猜）

**面值守恒**：`|股腿金额 − 债面值| ≤ max(1 股价格, 面值 × 0.5%)`。

债面值在最小单位下恰好等于 `quantity` 的数值（1 张 = ¥100 = 10,000 分，份额精度 1e-4 张），
故 `face_cents = int(bond.quantity)`，不需要另查面值表。容忍项取「1 股价格」是因为
碎股在数学上**永远不足 1 股**；福蓉差 153 分（0.012%）通过，晶能卖债 ¥6,250 /
买正股 ¥6,350 而面值只有 ¥5,000（差 27%）被排除——后者是用户的双向套利，不是转股。

## 硬边界

* 只处理 `withdraw`（债）+ `deposit`（股）同日、同账本、两个不同标的这一种形态；
  回售 / 兑付（无股腿）与 86 条普通 `withdraw` 一概不碰；
* 两腿**都未成组**（`link_group_id` 为空）：已带组的不重复处理，重复调用直接拒绝（幂等）；
* 债腿所属持仓必须有正均价（无成本链就无从结转，拒绝而不是猜 0）。
"""

import json
import uuid
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.core.money import Money
from app.domains.reconciliation.models import AdjustmentLog
from app.domains.transactions.dates import order_by_effective_day, txn_day
from app.domains.transactions.models import Transaction

#: 入账口径。改这个常量等于换会计政策，必须同步改本模块 docstring 与 #3607。
POLICY = 'book_value_carryover'
ACTION = 'bond_conversion_carryover'
ACTION_UNDO = 'bond_conversion_carryover_undo'

BOND_OUT_TYPE = 'withdraw'
STOCK_IN_TYPE = 'deposit'
_IN_TYPES = frozenset({'buy', 'deposit', 'split'})
_OUT_TYPES = frozenset({'sell', 'withdraw'})

#: 面值守恒的相对容忍（0.5%）：覆盖转股价 4 位取整与小面值场景。
FACE_TOL_PCT = Decimal('0.005')


def _face_cents(bond_txn: Transaction) -> int:
    """债面值（分）= 张数 × 100 元；份额精度 1e-4 张 ⇒ 数值上等于 quantity。"""
    return int(bond_txn.quantity or 0)


def _tolerance_cents(face_cents: int, stock_price_units: int) -> int:
    """容忍额 = max(1 股的价格, 面值 × 0.5%)。1 股项的理由见模块 docstring。"""
    one_share = int(Decimal(int(stock_price_units or 0)) / Decimal(100))  # 价格 1e-4 元 → 分
    return max(one_share, int(Decimal(face_cents) * FACE_TOL_PCT))


def _load(db: Session, family_id: int, txn_id: int) -> Transaction | None:
    return db.query(Transaction).filter_by(id=txn_id, family_id=family_id).first()


def _day_iso(txn: Transaction) -> str | None:
    day = txn_day(txn)
    return day.isoformat() if day else None


def _block(plan: dict, reason: str) -> dict:
    plan['applicable'] = False
    plan['block_reason'] = reason
    return plan


def _restate_plan(db: Session, stock_txn: Transaction, delta_cents: int, pool_units: int) -> list[dict]:
    """把 Δ成本按份额摊到「股腿之后卖出」的行上（移动加权平均的线性后果）。

    为什么按份额摊而不是重放整条成本链：均价只会因**入库**变化，Δ 又全部来自股腿，
    故卖出日均价上升恒为 `Δ / 池份额`，每笔卖出的已实现减少 `Δ × 卖出份额 / 池份额`。
    重放整条链会顺带改动与本次无关的历史取整（实测该持仓两笔卖出的隐含均价相差
    0.0007 元/股），不属于本卡范围，也会让「只改该改的」这条验收失去意义。

    边界：池**没有**被卖光时，未吸收的 Δ 留在剩余份额的成本里（由调用方重算持仓均价
    承接），不在这里硬塞给尚未发生的卖出——那等于提前确认亏损。
    """
    if delta_cents <= 0 or pool_units <= 0:
        return []
    txns = order_by_effective_day(
        db.query(Transaction).filter(Transaction.position_id == stock_txn.position_id), descending=False
    ).all()
    remaining = pool_units
    assigned = 0
    rows: list[dict] = []
    started = False
    for txn in txns:
        if txn.id == stock_txn.id:
            started = True
            continue
        # 股腿之前 / 池已耗尽（后续入库是新池）都不吸收：新池的成本与本次 Δ 无关。
        if not started or remaining <= 0:
            continue
        if txn.txn_type in _IN_TYPES or txn.txn_type not in _OUT_TYPES:
            continue
        take = min(int(txn.quantity or 0), remaining)
        if take <= 0:
            continue
        remaining -= take
        # 池被这一笔卖光时把余数（整数除法的零头）一并吃掉，保证 Σ吸收 == Δ。
        absorbed = delta_cents - assigned if remaining <= 0 else delta_cents * take // pool_units
        assigned += absorbed
        before = int(txn.realized_pnl or 0)
        rows.append(
            {
                'transaction_id': txn.id,
                'type': txn.txn_type,
                'quantity': Money.min_unit_to_shares(take),
                'realized_before_cents': before,
                'realized_after_cents': before - absorbed,
                'absorbed_cents': absorbed,
            }
        )
    return rows


def _check_pair(db: Session, bond: Transaction, stock: Transaction) -> tuple[str | None, object]:
    """两腿的硬边界校验，返回 `(拒绝原因, 债腿持仓)` —— 只有全部通过时原因为 None。

    顺序按「越便宜的先判」：类型 / 标的 / 日期 / 账本都是内存判断，查库放在最后。
    """
    if bond.txn_type != BOND_OUT_TYPE:
        return f'债腿必须是 withdraw（实际 {bond.txn_type}）', None
    if stock.txn_type != STOCK_IN_TYPE:
        return f'股腿必须是 deposit（实际 {stock.txn_type}）', None
    if bond.symbol == stock.symbol:
        return '两腿标的一致，不是转股', None
    b_day, s_day = txn_day(bond), txn_day(stock)
    if b_day is None or s_day is None or b_day != s_day:
        return '两腿归属日不一致，请人工核对', None
    if bond.ledger_id != stock.ledger_id:
        return '两腿不在同一账本', None
    if bond.link_group_id or stock.link_group_id:
        return '两腿中已有成组标记，不重复处理', None
    if not bond.position_id or not stock.position_id:
        return '两腿未挂持仓，请先挂回再结转', None

    from app.domains.positions.models import Position  # noqa: PLC0415

    bond_pos = db.query(Position).filter_by(id=bond.position_id).first()
    if bond_pos is None or int(bond_pos.avg_price or 0) <= 0:
        return '债腿持仓没有成本均价，无法结转（先补成本再处理）', None
    return None, bond_pos


def _plan_numbers(bond: Transaction, stock: Transaction, bond_pos) -> dict:
    """结转后的两腿数值（纯算术，无 DB）。

    碎股现金取**交割单口径**（面值 − 股腿原金额，福蓉 1,300,000 − 1,299,847 = 153 分），
    不是「4 位价格取整后的残差」——前者是真实发生的现金，后者会随份额放大成几十元。
    """
    face_cents = _face_cents(bond)
    stock_amount = int(stock.amount or 0)
    book_cost = Money.multiply_price_quantity(int(bond_pos.avg_price or 0), int(bond.quantity or 0))
    fractional = face_cents - stock_amount
    stock_qty = int(stock.quantity or 0)
    stock_amount_after = book_cost - fractional
    stock_price_units = (
        int(
            (Decimal(stock_amount_after) * Decimal(1_000_000) / Decimal(stock_qty)).quantize(
                Decimal('1'), rounding=ROUND_HALF_UP
            )
        )
        if stock_qty
        else 0
    )
    return {
        'bond_symbol': bond.symbol,
        'stock_symbol': stock.symbol,
        'day': txn_day(bond).isoformat(),
        'bond_quantity': Money.min_unit_to_shares(bond.quantity),
        'bond_face_cents': face_cents,
        'bond_amount_before_cents': int(bond.amount or 0),
        'bond_book_cost_cents': book_cost,
        'bond_amount_after_cents': book_cost,
        'bond_price_after_units': int(bond_pos.avg_price or 0),
        'stock_quantity': Money.min_unit_to_shares(stock.quantity),
        'stock_amount_before_cents': stock_amount,
        'stock_amount_after_cents': stock_amount_after,
        'stock_price_after_units': stock_price_units,
        # 金额是权威字段、价格只是 4 位展示位：两者取整差记进 extra 供审计，不改金额。
        'price_drift_cents': stock_amount_after - Money.multiply_price_quantity(stock_price_units, stock_qty),
        'fractional_cash_cents': fractional,
        'face_diff_cents': abs(stock_amount - face_cents),
        'face_tolerance_cents': _tolerance_cents(face_cents, int(stock.price or 0)),
    }


def plan_carryover(
    db: Session,
    family_id: int,
    *,
    bond_txn_id: int,
    stock_txn_id: int,
) -> dict:
    """只读试算：校验是不是一笔转股，算出结转后的两腿金额与下游已实现变化。

    返回值 `applicable=False` 时带 `block_reason`（视图转 400 / 提示禁用按钮）。
    """
    bond = _load(db, family_id, bond_txn_id)
    stock = _load(db, family_id, stock_txn_id)
    plan: dict = {
        'policy': POLICY,
        'bond_transaction_id': bond_txn_id,
        'stock_transaction_id': stock_txn_id,
        'applicable': True,
        'block_reason': None,
    }
    if bond is None or stock is None:
        return _block(plan, '流水不存在或不属于当前家庭')
    # 身份字段先落：被挡住的候选也要能说清「是哪一对」，否则扫描报告只剩一句原因。
    plan.update({'bond_symbol': bond.symbol, 'stock_symbol': stock.symbol, 'day': _day_iso(bond)})
    reason, bond_pos = _check_pair(db, bond, stock)
    if reason:
        return _block(plan, reason)

    nums = _plan_numbers(bond, stock, bond_pos)
    plan.update(nums)
    plan['face_match'] = nums['face_diff_cents'] <= nums['face_tolerance_cents']
    if not plan['face_match']:
        return _block(
            plan,
            f'面值守恒不过：股腿金额 {Money.cents_to_yuan(nums["stock_amount_before_cents"])} 与债面值 '
            f'{Money.cents_to_yuan(nums["bond_face_cents"])} 相差 {Money.cents_to_yuan(nums["face_diff_cents"])}，'
            f'超出容忍 {Money.cents_to_yuan(nums["face_tolerance_cents"])}（这不是转股）',
        )
    if nums['fractional_cash_cents'] < 0:
        return _block(
            plan,
            f'股腿金额大于债面值（{Money.cents_to_yuan(nums["stock_amount_before_cents"])} > '
            f'{Money.cents_to_yuan(nums["bond_face_cents"])}），不是转股',
        )

    delta = nums['stock_amount_after_cents'] - nums['stock_amount_before_cents']
    plan['bond_realized_after_cents'] = 0
    plan['delta_cents'] = delta
    plan['downstream'] = _restate_plan(db, stock, delta, int(stock.quantity or 0))
    return plan


def _group_extra(plan: dict, role: str, source: str) -> str:
    return json.dumps(
        {
            'conversion': {
                'v': 1,
                'group_no': plan['group_no'],
                'role': role,
                'status': 'applied',
                'accounting': POLICY,
                'kind': 'bond_convert',
                'nav_date': plan['day'],
                'counter_symbol': plan['stock_symbol'] if role == 'out' else plan['bond_symbol'],
                'bond_book_cost_cents': plan['bond_book_cost_cents'],
                'fractional_cash_cents': plan['fractional_cash_cents'],
                'price_drift_cents': plan['price_drift_cents'],
                'source': source,
            }
        },
        ensure_ascii=False,
    )


def _restate_position_state(db: Session, position_id: int | None) -> None:
    """股腿金额变了 ⇒ 有未卖份额时均价必须跟着重算（走唯一派生入口，不手写均价）。

    已清仓持仓故意不重算：`recompute_from_transactions` 对净份额 ≤ 0 会
    `mark_position_cleared` 并改写 `cleared_at`（福蓉会被改成最后一笔流水的确认日），
    而清仓行的均价不参与估值 —— 那是白改一个业务日期。
    """
    if not position_id:
        return
    from app.domains.positions.models import Position  # noqa: PLC0415
    from app.services.position.position_recompute import recompute_from_transactions  # noqa: PLC0415

    pos = db.query(Position).filter_by(id=position_id).first()
    if pos is None or int(pos.quantity or 0) <= 0:
        return
    recompute_from_transactions(db, position_id)


def apply_carryover(
    db: Session,
    family_id: int,
    *,
    bond_txn_id: int,
    stock_txn_id: int,
    reason: str | None = None,
    operator: int | None = None,
    source: str = 'manual',
    operation_rule: str | None = None,
    operation_evidence: dict | None = None,
) -> dict:
    """按 `book_value_carryover` 落库：成组 + 两腿改金额 + 下游已实现重述 + 审计。

    调用方负责事务（`get_db` teardown 统一提交）；失败即整体回滚，不留半组。
    `operation_rule/evidence` 供自动识别路径写入可追溯标注；UI/手动确认默认标
    origin=auto_detect/reconciliation_ui→confirmed 或 manual→confirmed。
    """
    plan = plan_carryover(db, family_id, bond_txn_id=bond_txn_id, stock_txn_id=stock_txn_id)
    if not plan['applicable']:
        raise ValueError(plan['block_reason'] or '不满足转股结转条件')

    bond = _load(db, family_id, bond_txn_id)
    stock = _load(db, family_id, stock_txn_id)
    plan['group_no'] = f'B{plan["day"].replace("-", "")}{uuid.uuid4().hex[:6].upper()}'
    group_id = uuid.uuid4().hex

    before = {
        'bond': {'amount_cents': int(bond.amount or 0), 'price_units': int(bond.price or 0)},
        'stock': {'amount_cents': int(stock.amount or 0), 'price_units': int(stock.price or 0)},
        'downstream': [
            {'transaction_id': r['transaction_id'], 'realized_pnl_cents': r['realized_before_cents']}
            for r in plan['downstream']
        ],
    }

    bond.link_group_id = group_id
    bond.extra = _group_extra(plan, 'out', source)
    bond.amount = plan['bond_amount_after_cents']
    bond.price = plan['bond_price_after_units']
    bond.realized_pnl = 0

    stock.link_group_id = group_id
    stock.extra = _group_extra(plan, 'in', source)
    stock.amount = plan['stock_amount_after_cents']
    stock.price = plan['stock_price_after_units']

    rows_by_id = {r['transaction_id']: r for r in plan['downstream']}
    for txn_id, row in rows_by_id.items():
        txn = db.query(Transaction).filter_by(id=txn_id).one()
        txn.realized_pnl = row['realized_after_cents']

    _restate_position_state(db, stock.position_id)

    from app.services.bond.bond_operation_annotation import stamp_conversion_annotation  # noqa: PLC0415

    is_auto = source == 'auto_detect'
    stamp_conversion_annotation(
        db,
        bond_txn_id,
        stock_txn_id,
        status='auto_applied' if is_auto else 'confirmed',
        origin='auto_detect' if source in ('auto_detect', 'reconciliation_ui') else 'manual',
        rule=operation_rule,
        evidence=operation_evidence,
    )

    after = {
        'group_id': group_id,
        'group_no': plan['group_no'],
        'policy': POLICY,
        'bond_transaction_id': bond_txn_id,
        'stock_transaction_id': stock_txn_id,
        'bond': {'amount_cents': plan['bond_amount_after_cents'], 'price_units': plan['bond_price_after_units']},
        'stock': {'amount_cents': plan['stock_amount_after_cents'], 'price_units': plan['stock_price_after_units']},
        'fractional_cash_cents': plan['fractional_cash_cents'],
        'downstream': [
            {'transaction_id': r['transaction_id'], 'realized_pnl_cents': r['realized_after_cents']}
            for r in plan['downstream']
        ],
    }
    log = AdjustmentLog(
        family_id=family_id,
        action=ACTION,
        before_json=json.dumps(before, ensure_ascii=False),
        after_json=json.dumps(after, ensure_ascii=False),
        reason=reason,
        operator=operator,
    )
    db.add(log)
    db.flush()

    return {
        'log_id': log.id,
        'group_id': group_id,
        'group_no': plan['group_no'],
        'bond_transaction_id': bond_txn_id,
        'stock_transaction_id': stock_txn_id,
        'bond_book_cost_cents': plan['bond_book_cost_cents'],
        'fractional_cash_cents': plan['fractional_cash_cents'],
        'stock_amount_before_cents': before['stock']['amount_cents'],
        'stock_amount_after_cents': plan['stock_amount_after_cents'],
        'realized_delta_cents': -plan['delta_cents'],
        'downstream': plan['downstream'],
    }


def undo_carryover(
    db: Session,
    family_id: int,
    log_id: int,
    *,
    reason: str | None = None,
    operator: int | None = None,
) -> dict:
    """按审计日志整组撤销（金额、成组标记、下游已实现一起回退）。"""
    log = db.query(AdjustmentLog).filter_by(id=log_id, family_id=family_id, action=ACTION).first()
    if log is None:
        raise ValueError(f'日志 {log_id} 不是可撤销的转股结转记录')
    before = json.loads(log.before_json or '{}')
    after = json.loads(log.after_json or '{}')

    bond = _load(db, family_id, after.get('bond_transaction_id') or 0)
    stock = _load(db, family_id, after.get('stock_transaction_id') or 0)
    if bond is None or stock is None:
        raise ValueError('两条腿的流水已不存在，无法撤销（请手工核对）')

    bond.amount = before['bond']['amount_cents']
    bond.price = before['bond']['price_units']
    bond.link_group_id = None
    bond.extra = None
    stock.amount = before['stock']['amount_cents']
    stock.price = before['stock']['price_units']
    stock.link_group_id = None
    stock.extra = None
    for row in before.get('downstream', []):
        txn = db.query(Transaction).filter_by(id=row['transaction_id']).first()
        if txn is not None:
            txn.realized_pnl = row['realized_pnl_cents']

    db.add(
        AdjustmentLog(
            family_id=family_id,
            action=ACTION_UNDO,
            before_json=json.dumps({'ref_log_id': log_id}, ensure_ascii=False),
            after_json=json.dumps({'restored': True, 'group_no': after.get('group_no')}, ensure_ascii=False),
            reason=reason or f'撤销转股结转日志 {log_id}',
            operator=operator,
        )
    )
    db.flush()
    return {'log_id': log_id, 'restored': True, 'bond_transaction_id': bond.id, 'stock_transaction_id': stock.id}


__all__ = ['ACTION', 'ACTION_UNDO', 'POLICY', 'apply_carryover', 'plan_carryover', 'undo_carryover']
