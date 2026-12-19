# -*- coding: utf-8 -*-
"""免费模型（OpenRouter）每用户每日对话配额。

复用 ``user_usage``（feature=``agent_free_model``），与 OCR 配额独立；
上限由 ``AGENT_FREE_DAILY_LIMIT`` 控制（默认 20 次/天）。先消费再调用，
上游失败时返还——与 OCR 的「失败不惩罚用户」口径一致。
"""

import os
from datetime import date
from typing import Optional

from app.core import database
from app.core.exceptions import ErrorCode, SBException
from app.core.time_utils import today_shanghai
from app.domains.usage.models import UserUsage

FREE_USAGE_FEATURE = 'agent_free_model'
DEFAULT_FREE_DAILY_LIMIT = 20


def daily_limit() -> int:
    try:
        return max(1, int(os.getenv('AGENT_FREE_DAILY_LIMIT', str(DEFAULT_FREE_DAILY_LIMIT))))
    except ValueError:
        return DEFAULT_FREE_DAILY_LIMIT


def _get_row(db, user_id: int, period: date) -> UserUsage:
    row = (
        db.query(UserUsage)
        .filter(
            UserUsage.user_id == user_id,
            UserUsage.feature == FREE_USAGE_FEATURE,
            UserUsage.period_date == period,
        )
        .first()
    )
    if row is None:
        row = UserUsage(
            user_id=user_id,
            feature=FREE_USAGE_FEATURE,
            period_date=period,
            count=0,
            quota=daily_limit(),
        )
        db.add(row)
        db.flush()
    return row


def _status(row: UserUsage) -> dict:
    return {
        'used': row.count,
        'quota': row.quota,
        'remaining': max(0, row.quota - row.count),
        'period_date': row.period_date.isoformat() if row.period_date else None,
    }


def free_quota_status(user_id: int, period: Optional[date] = None) -> dict:
    period = period or today_shanghai()
    with database.user_session() as db:
        row = _get_row(db, user_id, period)
        out = _status(row)
        db.commit()
        return out


def consume_free_quota(user_id: int, period: Optional[date] = None) -> dict:
    """消费一次免费模型配额；超限抛 429（USAGE_LIMIT_EXCEEDED）。"""
    period = period or today_shanghai()
    with database.user_session() as db:
        row = _get_row(db, user_id, period)
        if row.count >= row.quota:
            db.rollback()
            raise SBException(
                code=ErrorCode.USAGE_LIMIT_EXCEEDED.code,
                message=f'今日免费模型对话次数已用完（{row.quota} 次/天），请明日再试或切换其他模型',
                status_code=ErrorCode.USAGE_LIMIT_EXCEEDED.http_status,
            )
        row.count += 1
        out = _status(row)
        db.commit()
        return out


def refund_free_quota(user_id: int, period: Optional[date] = None) -> None:
    """调用失败时返还本次配额（下限 0，幂等安全）。"""
    period = period or today_shanghai()
    with database.user_session() as db:
        row = _get_row(db, user_id, period)
        if row.count > 0:
            row.count -= 1
            db.commit()
        else:
            db.rollback()
