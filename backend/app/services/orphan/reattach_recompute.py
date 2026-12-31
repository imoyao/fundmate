# -*- coding: utf-8 -*-
"""挂回流水之后的「份额对齐」与自动挂回留痕（#3384）。

## 为什么单独成模块

挂回（把孤儿 / 悬空流水的 ``position_id`` 指向某条持仓）长期只改指针：
``dangling_ref_service.reattach_transactions``（599 行）与
``position_orphan_flows._reattach_orphan_flows``（436 行）都被 ``guard_service_size.py``
按存量基线冻结（只减不增），而这段编排要在两条路径上复用，且还要给 undo 提供成对回退。
真库 2026-12-02 实测：210 条 ``entry_status='orphan' AND position_id IS NOT NULL``，
其中 35 条卖出从未扣过份额 —— 9 个 active 持仓的份额精确等于 Σ买入。

## 三条硬规矩

1. **重算只走** ``recompute_with_audit``：它自带 ``assert_recompute_keeps_position``
   闸门（账上有份额、流水却算出 ≤ 0 ⇒ 拒绝），并写 ``position_recompute`` 审计。
   绝不直接调 ``recompute_from_transactions``：那是全量派生，含清仓 / 复活 / 删行。
2. **只动 active 且有份额的持仓**。``cleared``（quantity=0）行重算只会被「复活」或
   算出负数，而它到底该不该清仓要看账单，不是看流水（2026-11-16 用户定调）。
3. **``entry_status`` 必须离开 ``orphan``**。这个标记是「导入时没匹配到持仓」的遗痕，
   指针一旦归位就该清掉；否则工作台的孤儿筛选与 ``net_mismatch`` 每轮都把同一批流水
   重新捞出来（``dangling_ref_service`` / reconciliation 域对它零引用，所以从没人清过）。
"""

import json

from loguru import logger
from sqlalchemy.orm import Session

from app.core.money import Money
from app.domains.positions.models import Position
from app.domains.reconciliation.models import AdjustmentLog
from app.domains.transactions.models import Transaction
from app.services.position.position_recompute_entry import reattach_payload, recompute_with_audit

#: 自动挂回（建仓时）写进审计的动作名，与手动挂回的 ``dangling_ref_reattach`` 区分开：
#: 前者没有用户点过按钮，复盘时要能一眼看出是「系统顺手挂的」。
AUTO_ACTION = 'dangling_ref_auto_reattach'


def attach_and_finalize(
    db: Session, family_id: int, txns: list[Transaction], target: Position, *, recompute: bool, reason, operator
) -> dict:
    """写 ``position_id``、按需重算、写挂回审计，返回接口体（``reattach_transactions`` 的收口）。

    整体搬到这里的原因：``dangling_ref_service.py`` 已被体量守卫冻结在 599 行（只减不增），
    在原函数里展开这段会把 ``max_cc`` / 行数一起顶破。安全校验仍留在原函数、排在调用前，
    保证「校验不过 ⇒ 一个字节都不写」的顺序不变。

    ``entry_status`` 在这里统一清空：它表示「导入时没匹配到持仓」，指针一旦归位就不该留着，
    否则工作台的孤儿筛选每轮都把同一批流水重新捞出来（#3384 实测 210 条）。
    """
    q_before = Money.min_unit_to_shares(target.quantity)
    before = [{'id': t.id, 'position_id': t.position_id} for t in txns]
    for t in txns:
        t.position_id = target.id
        t.entry_status = None
    db.flush()

    outcome = {'applied': False, 'log_id': None, 'quantity_after': None, 'skipped': None}
    if recompute:
        outcome = apply_recompute(db, family_id, target.id, reason=reason, operator=operator)
    q_after = q_before if outcome['quantity_after'] is None else outcome['quantity_after']

    log = AdjustmentLog(
        family_id=family_id,
        action='dangling_ref_reattach',
        before_json=json.dumps(before, ensure_ascii=False),
        after_json=json.dumps(
            {
                'recompute': outcome['applied'],
                'recompute_log_id': outcome['log_id'],
                'target_position_id': target.id,
                'transactions': [{'id': t.id, 'position_id': target.id} for t in txns],
            },
            ensure_ascii=False,
        ),
        reason=reason,
        operator=operator,
    )
    db.add(log)
    db.flush()
    return reattach_payload(
        db,
        log,
        target,
        len(txns),
        q_before,
        q_after,
        recompute=outcome['applied'],
        recompute_log_id=outcome['log_id'],
        skipped=outcome['skipped'],
    )


def log_auto_reattach(
    db: Session,
    family_id: int,
    position_id: int,
    matched: list[Transaction],
    *,
    ledger_id=None,
    symbol: str | None = None,
) -> None:
    """建仓时把历史孤儿流水挂回持仓：清 ``entry_status`` + 写一条审计。

    **刻意不重算份额**：本函数只被货基建仓路径调用（``find_orphan_cash_flows`` 只认
    现金等价物），这类流水的 ``quantity`` 恒为 0、本金记在 ``amount`` 里，份额由持仓
    市值承接而不是由流水累加。拿它们去派生份额必然算出 0，只会撞上闸门白报一次错。

    审计记 ``[{id, position_id, entry_status}]`` 改前值与挂回后的持仓，不记份额
    （份额本来就不该变，记了反而误导）。
    """
    if not matched:
        return
    before = [{'id': t.id, 'position_id': t.position_id, 'entry_status': t.entry_status} for t in matched]
    for txn in matched:
        txn.position_id = position_id
        txn.entry_status = None
    db.add(
        AdjustmentLog(
            family_id=family_id,
            action=AUTO_ACTION,
            before_json=json.dumps(before, ensure_ascii=False),
            after_json=json.dumps(
                {
                    'position_id': position_id,
                    'ledger_id': ledger_id,
                    'symbol': symbol,
                    'transactions': [{'id': t.id, 'position_id': position_id} for t in matched],
                },
                ensure_ascii=False,
            ),
            reason=f'建仓时自动挂回孤儿流水 {len(matched)} 条（ledger={ledger_id}, symbol={symbol}）',
        )
    )
    db.flush()
    logger.info(f'货基建仓挂回孤儿流水 {len(matched)} 条（ledger={ledger_id}, symbol={symbol}）')


def apply_recompute(
    db: Session,
    family_id: int,
    position_id: int,
    *,
    reason: str | None = None,
    operator=None,
    strict: bool = True,
) -> dict:
    """挂回后按流水重算份额，返回真实改前 / 改后。

    ``strict=True``（手动挂回）：闸门拒绝时把 ``ValueError`` 抛给调用方，由视图层
    回滚**整个挂回**并 400 —— 用户明确要求「挂回并重算」，算不出来就不该悄悄只挂指针。
    ``strict=False``（导入等自动路径）：降级为「跳过重算」，绝不能因为一条持仓的流水
    缺腿而毁掉整批导入。

    返回 ``{applied, log_id, quantity_before, quantity_after, skipped}``：
    ``applied=False`` 时 ``skipped`` 说明原因（``cleared`` / ``no_quantity`` / ``missing``
    / ``refused``），调用方原样带进响应，让前端能解释「为什么份额没变」。
    """
    pos = db.query(Position).filter(Position.id == position_id, Position.family_id == family_id).first()
    if pos is None:
        return _skipped('missing')
    if pos.ownership_status != 'active':
        return _skipped('cleared')
    if (pos.quantity or 0) <= 0:
        return _skipped('no_quantity')

    try:
        result = recompute_with_audit(
            db,
            family_id,
            position_id,
            reason=reason or '挂回流水后自动重算份额',
            operator=operator,
        )
    except ValueError as e:
        if strict:
            raise
        logger.warning(f'挂回后重算被拒，跳过份额对齐（position={position_id}）：{e}')
        return _skipped('refused')

    if result.get('deleted'):
        # 闸门只挡「有份额→清零」，不会走到这里；真走到说明持仓在重算中被删，
        # 属于不该发生的情况，如实上报而不是假装成功。
        logger.warning(f'挂回后重算删除了持仓（position={position_id}），请人工核对')
        return _skipped('deleted')
    return {
        'applied': True,
        'log_id': result.get('log_id'),
        'quantity_before': result.get('quantity_before'),
        'quantity_after': result.get('quantity_after'),
        'skipped': None,
    }


def revert_attached_recompute(db: Session, family_id: int, after: dict) -> None:
    """撤销挂回时，把随行的那次重算也退回去（``undo_reattach`` 的数据源）。

    为什么必须成对回退：undo 只恢复 ``position_id``、份额却停在重算后的值，
    等于「撤了挂回、留下它的副作用」—— 下一次对账立刻报新的不一致。

    为什么不是无条件改回：挂回之后用户可能又买卖过。只有当前份额**仍等于**那次重算的
    ``after.quantity`` 才允许回退，否则拒绝并让人工处理 —— 直接覆盖会把新交易一起抹掉。

    旧日志没有 ``recompute_log_id``（历史 ``recompute: true`` 批次）：按原契约拒绝，
    提示人工核对。这条分支保留是为了让旧数据仍能如实报错，不是新逻辑。
    """
    if after.get('recompute') is True and not after.get('recompute_log_id'):
        raise ValueError('该批次执行过 recompute=true 的份额全量重算，份额变更不可逆，拒绝自动撤销；请人工核对后处理')
    log_id = after.get('recompute_log_id')
    if not log_id:
        return

    log = db.query(AdjustmentLog).filter(AdjustmentLog.id == log_id, AdjustmentLog.family_id == family_id).first()
    if log is None or log.action != 'position_recompute':
        raise ValueError(f'关联的重算日志 {log_id} 不存在或不是 position_recompute，无法成对撤销')
    try:
        before = json.loads(log.before_json or '{}')
        rec_after = json.loads(log.after_json or '{}')
    except (TypeError, ValueError) as e:
        raise ValueError(f'重算日志 {log_id} 的 JSON 损坏：{e}') from e

    position_id = after.get('target_position_id')
    pos = db.query(Position).filter(Position.id == position_id, Position.family_id == family_id).first()
    if pos is None:
        raise ValueError(f'重算目标持仓 {position_id} 已不存在，无法撤销')
    current = Money.min_unit_to_shares(pos.quantity)
    if abs(current - float(rec_after.get('quantity') or 0)) > 0.0001:
        raise ValueError(
            f'挂回后份额已被其他操作改动（当前 {current:g} 份 / 挂回时 {rec_after.get("quantity")} 份），'
            '不能自动撤销；请在持仓页按流水重算核对'
        )
    pos.quantity = Money.shares_to_min_unit(float(before.get('quantity') or 0))
    pos.avg_price = Money.yuan_to_price_units(float(before.get('avg_price') or 0))
    db.flush()
    db.add(
        AdjustmentLog(
            family_id=family_id,
            action='position_recompute_undo',
            before_json=json.dumps(rec_after, ensure_ascii=False),
            after_json=json.dumps(before, ensure_ascii=False),
            reason=f'撤销挂回日志时成对回退重算日志 {log_id}',
        )
    )
    db.flush()


def _skipped(reason: str) -> dict:
    return {'applied': False, 'log_id': None, 'quantity_before': None, 'quantity_after': None, 'skipped': reason}
