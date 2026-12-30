# -*- coding: utf-8 -*-
"""场外基金费率写入口：申购 / 赎回阶梯 + 运作费用（管理 / 托管 / 销售服务）。

单一写入口：``FundDetailEnrichJob`` 与 ``FundService.sync_fund_fees`` 都经这里
写入 ``fee_ratios``。结构校验、upsert、清残档三件事只实现一份。

单位约定：入参费率一律为**百分数**（0.5 = 0.5%），写库除以 100 存小数；
运作费用缺项不写、不补 0（如源页未给出销售服务费则保持缺失）。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List, Optional

from loguru import logger
from sqlalchemy.orm import Session

from app.core.money import Money
from app.domains.funds.models import FeeRatio, PurchaseRule, RedeemRule
from app.services.adapters.fund_fee_parser import parse_percent, validate_redemption_schedule

#: ``fee_info`` 键名 → ``fee_ratios.fee_type``。
_OPERATING_FEE_TYPES = (
    ('management_fee', 'management'),
    ('custody_fee', 'custody'),
    ('sales_service_fee', 'sales_service'),
)


def get_or_create_purchase_rule(db: Session, start_quota=0, end_quota=None) -> PurchaseRule:
    # filter_by(end_quota=None) 生成 `end_quota IS NULL`，正是「无上限」语义
    rule = db.query(PurchaseRule).filter_by(start_quota=start_quota, end_quota=end_quota).first()
    if not rule:
        rule = PurchaseRule(start_quota=start_quota, end_quota=end_quota)
        db.add(rule)
        db.flush()
    return rule


def get_or_create_redeem_rule(db: Session, start_day: int, end_day: Optional[int] = None) -> RedeemRule:
    rule = db.query(RedeemRule).filter(RedeemRule.start_day == start_day, RedeemRule.end_day == end_day).first()
    if not rule:
        rule = RedeemRule(start_day=start_day, end_day=end_day)
        db.add(rule)
        db.flush()
    return rule


def upsert_fee_ratio(
    db: Session,
    fund_code: str,
    fee_type: str,
    rate_percent,
    currency: str = 'CNY',
    purchase_rule_id: Optional[int] = None,
    redeem_rule_id: Optional[int] = None,
    fee_amount_yuan: Optional[int] = None,
) -> str:
    """写入或更新一条费率，返回 ``inserted`` / ``updated`` / ``unchanged``。

    ## 为什么必须是 upsert

    旧写法是「查不到才插」，于是**上游改了费率、库里错了的费率就永不自愈**——
    这正是 2026-10-18 查出的那批数据能烂过半年的原因：解析缺陷写进去的值，
    没有任何路径会把它改回来（重复同步多少次都一样）。

    去重键必须包含两个 rule id：同一 (fund, fee_type) 下申购与赎回各挂自己的规则，
    只按 (fund_code, fee_type) 查会把两个不同档位互相覆盖；运作费用两个 rule id
    均为 NULL，由 ``uq_fee_ratios_scope`` 的 COALESCE 表达式索引兜底唯一。
    """
    new_rate = Decimal(str(rate_percent)) / Decimal('100') if rate_percent is not None else None
    # 必须显式 flush 再查：本仓测试会话是 autoflush=False（backend/tests/conftest.py），
    # 同一轮里刚 add 的行对后续查询不可见——不 flush 就会把「已存在」判成「不存在」，
    # 同一档位于是被插入第二次（upsert 退化成 insert）。
    db.flush()
    row = (
        db.query(FeeRatio)
        .filter(
            FeeRatio.fund_code == fund_code,
            FeeRatio.fee_type == fee_type,
            FeeRatio.purchase_rule_id == purchase_rule_id,
            FeeRatio.redeem_rule_id == redeem_rule_id,
        )
        .first()
    )
    if row is None:
        db.add(
            FeeRatio(
                fund_code=fund_code,
                fee_type=fee_type,
                rate=new_rate,
                fee_amount=fee_amount_yuan,
                currency=currency,
                purchase_rule_id=purchase_rule_id,
                redeem_rule_id=redeem_rule_id,
            )
        )
        return 'inserted'
    if (
        float(row.rate or 0) != float(new_rate or 0)
        or row.currency != currency
        or (row.fee_amount or 0) != (fee_amount_yuan or 0)
    ):
        row.rate = new_rate
        row.fee_amount = fee_amount_yuan
        row.currency = currency
        return 'updated'
    return 'unchanged'


def apply_purchase_fee(db: Session, fund_code: str, rate_percent, currency: str = 'CNY') -> str:
    """申购费率是单值（无阶梯），落一条 (0, 无上限) 的规则即可。"""
    if rate_percent is None:
        return 'skipped'
    rule = get_or_create_purchase_rule(db, 0, None)
    return upsert_fee_ratio(db, fund_code, 'purchase', rate_percent, currency, purchase_rule_id=rule.id)


def apply_purchase_schedule(
    db: Session, fund_code: str, schedule: List[Dict[str, Any]], currency: str = 'CNY'
) -> Dict[str, Any]:
    """把一份申购费率**阶梯**镜像进 ``fee_ratios``（比例档与固定金额档并存）。

    与 ``apply_redeem_schedule`` 同一套纪律：档位键是 ``purchase_rules`` 的金额区间，
    上游已不存在的档位要删（否则改档后新旧并存，界面会多出一档）。

    为什么不能只写「最低金额档」：实际费率页是「＜100万 1.50% / 100–200万 1.20% /
    ≥500万 每笔1000元」，只写一档会在界面上变成「1.50%（不限金额）」——**金额越大越贵**
    的错误结论，比留空更糟。
    """
    result: Dict[str, Any] = {'inserted': 0, 'updated': 0, 'unchanged': 0, 'removed': 0, 'skipped': None}
    if not schedule:
        return result

    kept_rule_ids: List[int] = []
    for item in schedule:
        rate = item.get('rate')
        fee_amount = item.get('fee_amount')
        if rate is None and fee_amount is None:
            continue
        # 解析器给的是**元**（费率页口径），库内 `purchase_rules` 存**分**——
        # 读侧 `fund_service` 用 `Money.cents_to_yuan` 还原，写侧不换算会小 100 倍
        # （2026-12-25 实测：100 万元档被显示成「1 万以下」）。金额换算只走 Money。
        start = Money.yuan_to_cents(int(item.get('start_quota') or 0))
        raw_end = item.get('end_quota')
        end = None if raw_end is None else Money.yuan_to_cents(int(raw_end))
        rule = get_or_create_purchase_rule(db, start, end)
        kept_rule_ids.append(rule.id)
        outcome = upsert_fee_ratio(
            db,
            fund_code,
            'purchase',
            rate,
            currency,
            purchase_rule_id=rule.id,
            fee_amount_yuan=None if fee_amount is None else Money.yuan_to_cents(int(fee_amount)),
        )
        result[outcome] += 1

    stale = (
        db.query(FeeRatio)
        .filter(FeeRatio.fund_code == fund_code, FeeRatio.fee_type == 'purchase')
        .filter(~FeeRatio.purchase_rule_id.in_(kept_rule_ids))
        .all()
        if kept_rule_ids
        else []
    )
    for row in stale:
        db.delete(row)
    result['removed'] = len(stale)
    return result


def apply_redeem_schedule(
    db: Session, fund_code: str, schedule: List[Dict[str, Any]], currency: str = 'CNY'
) -> Dict[str, Any]:
    """把一份赎回阶梯**镜像**进 fee_ratios。

    ## 两条硬规则

    1. **结构非法 → 拒写**（返回 ``skipped`` 里带问题清单，库内既有数据保持不动）。
       费率缺失最多让用户手填；而一份内部矛盾、会把赎回费算成 0 的阶梯一旦落库
       就成了「权威数据」——界面看不出异常，错的只有金额。
    2. **上游已不存在的档位要删**。阶梯是上游的镜像，只增不减会让修正后的阶梯与
       旧档并存（正是同区间多行的另一条来路）。
    """
    result: Dict[str, Any] = {'inserted': 0, 'updated': 0, 'unchanged': 0, 'removed': 0, 'skipped': None}
    if not schedule:
        return result

    problems = validate_redemption_schedule(schedule)
    if problems:
        result['skipped'] = problems
        return result

    kept_rule_ids = []
    for item in schedule:
        raw_end = item.get('end_day')
        rule = get_or_create_redeem_rule(db, int(item['start_day']), None if raw_end is None else int(raw_end))
        kept_rule_ids.append(rule.id)
        outcome = upsert_fee_ratio(db, fund_code, 'redeem', item['rate'], currency, redeem_rule_id=rule.id)
        result[outcome] += 1

    stale = (
        db.query(FeeRatio)
        .filter(FeeRatio.fund_code == fund_code, FeeRatio.fee_type == 'redeem')
        .filter(~FeeRatio.redeem_rule_id.in_(kept_rule_ids))
        .all()
    )
    for row in stale:
        db.delete(row)
    result['removed'] = len(stale)
    return result


def apply_operating_fees(
    db: Session, fund_code: str, fee_info: Dict[str, Any], currency: str = 'CNY'
) -> Dict[str, str]:
    """写入管理费 / 托管费 / 销售服务费（年化百分数 → ``fee_ratios`` 小数）。

    只更新上游本次给出的字段：缺项 / 解析失败保持原值，不补 0、不删除既有行。
    """
    outcomes: Dict[str, str] = {}
    for key, fee_type in _OPERATING_FEE_TYPES:
        rate_percent = parse_percent(fee_info.get(key))
        if rate_percent is None:
            continue
        outcomes[fee_type] = upsert_fee_ratio(db, fund_code, fee_type, rate_percent, currency)
    return outcomes


def update_fund_fees(db: Session, fund_code: str, fee_info: Dict[str, Any], currency: str = 'CNY') -> str:
    """按上游费率信息镜像更新 ``fee_ratios``（申购 + 赎回 + 运作费用）。

    返回 ``'fee_refused'`` 表示赎回阶梯结构非法、**被拒写**（既有数据保持不动）。
    调用方必须单独记账：拒写是刻意保数据，不是「这只处理成功了」。
    """
    if not fee_info:
        return 'ok'

    purchase_schedule = fee_info.get('purchase_schedule') or []
    if isinstance(purchase_schedule, list) and purchase_schedule:
        apply_purchase_schedule(
            db,
            fund_code,
            [item for item in purchase_schedule if isinstance(item, dict)],
            currency,
        )
    else:
        # 退化路径：上游没给阶梯（结构漂移 / 老数据）时按单值写入
        apply_purchase_fee(db, fund_code, fee_info.get('purchase_rate'), currency)

    redemption_schedule = fee_info.get('redemption_schedule', [])
    if isinstance(redemption_schedule, list):
        outcome = apply_redeem_schedule(
            db,
            fund_code,
            [item for item in redemption_schedule if isinstance(item, dict)],
            currency,
        )
        if outcome.get('skipped'):
            logger.warning(
                f'基金 {fund_code} 赎回费率阶梯结构非法，已拒写（既有数据不动）: ' + '; '.join(outcome['skipped'])
            )
            return 'fee_refused'

    apply_operating_fees(db, fund_code, fee_info, currency)
    return 'ok'


__all__ = [
    'apply_operating_fees',
    'apply_purchase_fee',
    'apply_purchase_schedule',
    'apply_redeem_schedule',
    'get_or_create_purchase_rule',
    'get_or_create_redeem_rule',
    'update_fund_fees',
    'upsert_fee_ratio',
]
