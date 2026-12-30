# -*- coding: utf-8 -*-
"""「按流水重算」的两个入口侧职能（#3127）：份额一致性检查 + 带审计的手动重算。

为什么单独一个模块：``dangling_ref_service.py``（587 行）与 ``position_recompute.py``
（200 行）都被 ``guard_service_size.py`` 按存量基线冻结、**只减不增**——把它们变厚是最容易
犯的错（新增注释就能顶破）。新职能放新文件，原模块只留一行调用。

两件事的共同点：都以 ``compute_anchored_state``（份额派生的**唯一**入口）为准，
不同点是前者只读、后者写库并留审计。
"""

import json

from sqlalchemy.orm import Session

from app.core.money import Money
from app.domains.positions.models import Position
from app.domains.reconciliation.models import AdjustmentLog

# 份额差异判定阈值（份）：与 dangling 检出的 ``net_mismatch`` 同量级，只用于区分浮点噪声。
SHARE_EPSILON = 0.0001

#: 重算只会「改份额」、绝不「清仓」时给出的退路文案（工作台 / 持仓页共用一句）。
#: 这句会直接弹给用户（400 的 message），所以只说「你该做什么」——不写接口、不写内部术语。
CLEAR_REFUSED_MESSAGE = (
    '按流水算出来是 {net:g} 份，账上却是 {current:g} 份。多半是漏记了一笔买入'
    '（或补录多记了一笔卖出），并不等于这只已经清仓——照着流水重算会把一条可能对的持仓'
    '清零，市值 / 净值 / 收益会跟着变。系统不会替你按流水清仓：先到「交易记录」核对这几笔'
    '买卖是否齐全；若账单确认已经没有这只，用「改成账单份额」填 0。'
)


def assert_recompute_keeps_position(db: Session, position: Position) -> None:
    """按流水重算**不得**把仍有份额的持仓清零（2026-11-16 用户定调）。

    ## 为什么这条闸门必须在写库之前

    份额有两个来源：券商账单（快照 / 手填）与流水（买卖记录）。两者不一致时，
    「按流水派生」只是一个**猜测**，而清仓是它最激进的一个结论——真实数据里
    「账上有份额、流水净额却 ≤ 0」多半是**流水缺了一条腿**（#3127 的超卖形态），
    不是持仓错。旧行为会把它直接标成 cleared，等于拿「流水没记全」去改一条正确数据。

    只挡「归零 / 删行」这一个方向：正份额之间的大小调整仍由用户逐条确认（改前 /
    改后两个数都摆在确认框里，审计可回滚）。零份额行（本就清仓）不受影响
    ——它没有可改错的份额，重算只是把空壳行收拾干净。
    """
    net_units, _ = _anchored(db, position)
    if position.quantity > 0 and net_units <= 0:
        raise ValueError(
            CLEAR_REFUSED_MESSAGE.format(
                net=Money.min_unit_to_shares(net_units),
                current=Money.min_unit_to_shares(position.quantity),
            )
        )


def _anchored(db: Session, position: Position) -> tuple[int, int]:
    """取「锚点感知」的份额与成本（函数内导入，避免与 position_service 成环）。"""
    from app.services.position.position_service import compute_anchored_state  # noqa: PLC0415

    return compute_anchored_state(db, position)


def share_check(db: Session, target: Position, quantity_now: float) -> dict:
    """挂回后「持仓份额 vs 按现有流水派生」的差异（**只读**，不改任何值）。

    回补按契约只改归属、不重算份额，于是「挂回后份额是否仍与流水自洽」没有任何人回答
    ——#3127 真库 95 条幽灵持仓就是这么来的：买入腿先建成 270 张，卖腿补码挂回，份额不动。

    判据必须走 ``compute_anchored_state`` 而不是自己求和：有锚点的持仓，锚点前流水本来就
    不计入份额，自己算会造出一堆假差异（把合法挂回报成「份额错了」）。
    """
    net_units, _ = _anchored(db, target)
    expected = Money.min_unit_to_shares(net_units)
    diff = round(expected - quantity_now, 4)
    suggested = abs(diff) > SHARE_EPSILON
    return {
        'quantity_now': quantity_now,
        'quantity_if_recomputed': expected,
        'diff': diff,
        'recompute_suggested': suggested,
        'hint': _share_check_hint(expected, quantity_now, diff) if suggested else None,
    }


def _share_check_hint(expected: float, quantity_now: float, diff: float) -> str:
    """挂回后的提示：分「流水仍指向持有」与「流水算到 0 / 负数」两种，别给死路建议。

    后者（净额 ≤ 0）以前会建议「点按流水重算份额」，但那条路 2026-11-16 起已被闸门挡住
    ——流水算到 0 多半是缺腿，据此清仓会把正确持仓清零。故改成「核对流水 / 按账单填 0」。
    """
    head = f'交易记录里这只算下来 {expected:g} 份，账上写的是 {quantity_now:g} 份（差 {diff:+g} 份）。'
    if expected > 0:
        return head + '要以交易记录为准，可在持仓页点「按流水重算份额」；系统不会自动改。'
    return (
        head + '交易记录算出来是 0 或负数，多半漏记了买入，不能照着它清仓：先到「交易记录」核对；'
        '若账单确认已经没有这只，用「改成账单份额」填 0。系统不会自动改。'
    )


def reattach_payload(
    db: Session,
    log,
    target: Position,
    updated: int,
    quantity_before: float,
    quantity_after: float,
    *,
    recompute: bool = False,
    recompute_log_id: int | None = None,
    skipped: str | None = None,
) -> dict:
    """回补接口的返回体（含 ``share_check``）。

    独立成函数有两个理由：返回体是**契约**，集中一处好核对；``reattach_transactions``
    的函数体已被体量守卫冻结（max_func），返回体留在里面会把指标顶破。

    ``quantity_before`` / ``quantity_after`` 一律是**真实**值：``recompute=False`` 时
    两者相等（份额一字不动）；``recompute=True`` 时 after 是重算后的份额（#3384）。
    ``skipped`` 只在「用户要求重算但该持仓不满足条件」时出现（cleared / 无份额），
    前端据此解释「为什么点了重算份额还是没变」，不要静默。
    """
    return {
        'log_id': log.id,
        'updated': updated,
        'recompute': recompute,
        'recompute_log_id': recompute_log_id,
        'recompute_skipped': skipped,
        'quantity_before': quantity_before,
        'quantity_after': quantity_after,
        'share_check': share_check(db, target, quantity_after),
    }


def recompute_with_audit(
    db: Session,
    family_id: int,
    position_id: int,
    *,
    reason: str | None = None,
    operator=None,
    discrepancy_id: int | None = None,
    run_id: int | None = None,
    allow_clear: bool = False,
) -> dict:
    """按流水重算某条持仓的份额，并把「改前 / 改后」写进审计日志（#3127 的补救入口）。

    WHY 需要单独一个入口：回补关联按契约**只改归属、不重算份额**，而 docstring 一直写着
    「如需对齐份额，到持仓页手动重算」——但持仓域从来没有这个路由，脏数据一旦产生无路可修。
    真库 2026-11-15 实测 104 条「卖完未清仓」（95 条由重建造出，虚增市值 ≈64 万元）。

    语义完全复用 ``recompute_from_transactions``（同一派生入口、同一清仓 / 删行判据），
    本函数只多做两件事：取改前快照、写 ``adjustment_logs``。审计动作名用
    ``position_recompute``，与悬空流水那条链路的 ``dangling_ref_*`` 同族。

    返回里 ``deleted`` 为真表示「无流水且无锚点 ⇒ 空壳行被删」，此时 ``quantity_after`` 记 0
    ——调用方要让用户看到这件事，不能只报成功。

    ``discrepancy_id`` / ``run_id`` 只有对账工作台会传（#3134）：从差异卡点「按流水重算份额」时，
    审计要能回指是哪条差异、哪一轮对账触发的，否则复盘时只能凭时间猜。

    ``allow_clear`` 只给**明确以「清掉幽灵持仓」为目的**的修复脚本用（
    ``scripts/fix_phantom_position_shares.py``）：那里已经逐条复核过「流水齐平 + 份额是
    重建造出的假数据」，属于有证据的清仓。所有 UI 入口一律不传，走
    :func:`assert_recompute_keeps_position` 的闸门。
    """
    from app.services.position.position_recompute import recompute_from_transactions  # noqa: PLC0415

    pos = db.query(Position).filter_by(id=position_id, family_id=family_id).first()
    if pos is None:
        raise ValueError(f'持仓 {position_id} 不存在或不属于当前家庭')
    if not allow_clear:
        assert_recompute_keeps_position(db, pos)

    # 改前快照：份额按「份」、均价按「元」，与接口对外单位一致（内部一律最小单位整数）。
    before = {
        'quantity': Money.min_unit_to_shares(pos.quantity),
        'avg_price': Money.price_units_to_yuan(pos.avg_price),
        'ownership_status': pos.ownership_status,
        'symbol': pos.symbol,
    }

    recompute_from_transactions(db, position_id)

    after_row = db.query(Position).filter_by(id=position_id, family_id=family_id).first()
    deleted = after_row is None
    after = {
        'quantity': 0.0 if deleted else Money.min_unit_to_shares(after_row.quantity),
        'avg_price': 0.0 if deleted else Money.price_units_to_yuan(after_row.avg_price),
        'ownership_status': 'deleted' if deleted else after_row.ownership_status,
    }

    log = AdjustmentLog(
        family_id=family_id,
        discrepancy_id=discrepancy_id,
        run_id=run_id,
        action='position_recompute',
        before_json=json.dumps(before, ensure_ascii=False),
        after_json=json.dumps(after, ensure_ascii=False),
        reason=reason,
        operator=operator,
    )
    db.add(log)
    db.flush()

    return {
        'log_id': log.id,
        'position_id': position_id,
        'symbol': before['symbol'],
        'deleted': deleted,
        'changed': deleted
        or abs(after['quantity'] - before['quantity']) > SHARE_EPSILON
        or after['ownership_status'] != before['ownership_status'],
        'quantity_before': before['quantity'],
        'quantity_after': after['quantity'],
        'avg_price_before': before['avg_price'],
        'avg_price_after': after['avg_price'],
        'ownership_status_before': before['ownership_status'],
        'ownership_status_after': after['ownership_status'],
    }


def recompute_if_safe(db: Session, position_id: int) -> bool:
    """无人值守路径（夜间回填）的重算入口：先过清仓闸门再重算，被拒返回 False。

    手动路径（回补 / 差异卡）的确认框天然挡住「把有份额的持仓算到 0」；夜间没有人
    点确认，必须在这里显式挡住，否则孤儿卖出挂回会把一条可能正确的持仓静默清零。
    闸门语义与 :func:`assert_recompute_keeps_position` 完全同源，不另立判据。
    """
    from app.services.position.position_recompute import recompute_from_transactions  # noqa: PLC0415

    pos = db.query(Position).filter_by(id=position_id).first()
    if pos is None:
        return False
    # 闸门直接抛 ValueError，由调用方的既有 except 记入 errors——夜间无人值守，
    # 「拒绝重算」必须像其它重算失败一样可观测，而不是静默跳过。
    assert_recompute_keeps_position(db, pos)
    recompute_from_transactions(db, position_id)
    return True
