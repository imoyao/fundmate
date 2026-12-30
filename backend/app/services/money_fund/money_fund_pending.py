# -*- coding: utf-8 -*-
"""货基「确认中」申购预估的两态口径（#863 2-A 迁出 + #3453 第 4 处修复）。

原实现在 `ledger_service` 里只认 `confirm_date > 今日`：渠道导入的申购流水
普遍只有 trade_date（confirm_date=NULL），SQL 恒假被整笔剔除——「昨天刚买」
的钱在预估里凭空消失（与 #3451/#3452/#3454 同族：拿 confirm_date 单独过滤）。

按用户口径（2026-12-06 定）拆两态：

- **未确认（pending，计入预估）**：
  1. confirm_date 在未来（原口径不变）；
  2. confirm_date 缺失但今天仍在**预期确认窗口**内——窗口 = 自 trade_date
     起第 `PENDING_GRACE_TRADING_DAYS` 个开盘日（A 股交易日历顺延，节假日
     自动除外；覆盖货基 T+1 确认 + 渠道回填滞后缓冲）。预期确认日按
     T+1 开盘日（`get_confirm_date`）报出。
- **未知（unknown，不计入预估）**：超过窗口仍无 confirm_date，大概率是
  渠道漏回填的数据质量问题——以 `unknown_amount_cents` 报出提醒核对，
  而不是静默丢弃或混进「确认中」。双日期皆缺同理归「未知」。

日历拿不到输入（年份未覆盖等异常）按 fail-closed 归「未知」，绝不装正常
（CalendarCoverageError 的教训：静默降级 = 看起来合理的错误答案）。
"""

from __future__ import annotations

import datetime as dt

from loguru import logger
from sqlalchemy.orm import Session

from app.core.time_utils import today_shanghai
from app.core.trading_calendar import CalendarCoverageError
from app.core.utils import get_confirm_date, next_trading_day
from app.domains.transactions.models import Transaction

# 预期确认窗口（开盘日数）：T+1 确认 + 渠道回填滞后缓冲。
# 周五买入 → 下周一确认 → 最晚周三仍算「确认中」，周四起判「未知」。
PENDING_GRACE_TRADING_DAYS = 3


def _as_day(value) -> dt.date | None:
    """Date/DateTime 归一为 date；缺失返回 None。"""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    return value


def get_pending_money_fund_estimate(db: Session, ledger_id: int, family_id: int) -> dict:
    """账户「确认中」货基申购预估（展示用，非账本口径，不参与聚合）。

    数据源：该账户 money_fund/reverse_repo 的 buy/deposit 成功流水。
    二期 B1 在途状态机上线后数据源切 pending 表，返回字段与路径保持不变。
    """
    from app.services.fund.fund_utils import CASH_EQUIVALENT_ASSET_TYPES

    today = today_shanghai()
    try:
        rows = (
            db.query(Transaction.amount, Transaction.confirm_date, Transaction.trade_date)
            .filter(
                Transaction.ledger_id == ledger_id,
                Transaction.family_id == family_id,
                Transaction.asset_type.in_(CASH_EQUIVALENT_ASSET_TYPES),
                Transaction.txn_type.in_(('buy', 'deposit')),
                Transaction.status == 'success',
            )
            .all()
        )
    except Exception:  # noqa: BLE001
        # 查询失败（如连接异常）不中断请求，降级返回空预估（与原实现一致）
        logger.exception('货基「确认中」申购预估查询失败（ledger_id=%s）', ledger_id)
        return {
            'pending_amount_cents': 0,
            'estimated_confirm_date': None,
            'unknown_amount_cents': 0,
            'note': '预估金额获取失败，请稍后重试',
        }

    pending_cents = 0
    pending_dates: list[dt.date] = []
    unknown_cents = 0
    for amount, confirm_date, trade_date in rows:
        cd, td = _as_day(confirm_date), _as_day(trade_date)
        if cd is not None:
            if cd > today:  # 原口径：确认日在未来
                pending_cents += amount or 0
                pending_dates.append(cd)
            continue  # 已确认（cd <= today）不计入
        if td is None:  # 双日期皆缺：无处安放，归「未知」
            unknown_cents += amount or 0
            continue
        try:
            window_end = next_trading_day(td, delta_days=PENDING_GRACE_TRADING_DAYS)
        except (CalendarCoverageError, ValueError) as exc:
            logger.warning('货基预估：交易日历无法判定窗口（trade_date={}）：{}', td, exc)
            unknown_cents += amount or 0
            continue
        if today <= window_end:
            pending_cents += amount or 0
            pending_dates.append(get_confirm_date(td))
        else:
            unknown_cents += amount or 0

    note = '预估金额，待基金公司确认后计入总资产'
    if unknown_cents:
        note += f'；另有 {unknown_cents / 100:.2f} 元流水超过预期确认日仍无确认日期，请核对渠道流水'
    return {
        'pending_amount_cents': pending_cents,
        'estimated_confirm_date': min(pending_dates).isoformat() if pending_dates else None,
        'unknown_amount_cents': unknown_cents,
        'note': note,
    }
