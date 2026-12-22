# -*- coding: utf-8 -*-
"""免费模型每日配额的原子存取（#3949）。

消费用条件更新 ``count = count + 1 WHERE count < quota``（影响行数 0 即 429），
返还同样用条件更新 ``count = count - 1 WHERE count > 0``——读改写在并发下会超发/少退。
单实例另加进程内锁兜首行创建竞态；多实例计数正确性依赖 DB 条件更新。
"""

import os
import threading
from datetime import date
from typing import Optional

from app.core import database
from app.core.exceptions import ErrorCode, SBException
from app.core.time_utils import today_shanghai
from app.domains.usage.models import UserUsage

FREE_USAGE_FEATURE = 'agent_free_model'
DEFAULT_FREE_DAILY_LIMIT = 20
_QUOTA_LOCK = threading.Lock()


def daily_limit() -> int:
    try:
        return max(1, int(os.getenv('AGENT_FREE_DAILY_LIMIT', str(DEFAULT_FREE_DAILY_LIMIT))))
    except ValueError:
        return DEFAULT_FREE_DAILY_LIMIT


def _find_row(db, user_id: int, period: date) -> Optional[UserUsage]:
    return (
        db.query(UserUsage)
        .filter(
            UserUsage.user_id == user_id,
            UserUsage.feature == FREE_USAGE_FEATURE,
            UserUsage.period_date == period,
        )
        .first()
    )


def _get_row(db, user_id: int, period: date) -> UserUsage:
    row = _find_row(db, user_id, period)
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
    with _QUOTA_LOCK:
        with database.user_session() as db:
            row = _get_row(db, user_id, period)
            out = _status(row)
            db.commit()
            return out


def consume_free_quota(user_id: int, period: Optional[date] = None) -> dict:
    """原子消费一次免费模型配额；超限抛 429（USAGE_LIMIT_EXCEEDED）。"""
    period = period or today_shanghai()
    with _QUOTA_LOCK:
        with database.user_session() as db:
            row = _get_row(db, user_id, period)
            changed = (
                db.query(UserUsage)
                .filter(
                    UserUsage.user_id == user_id,
                    UserUsage.feature == FREE_USAGE_FEATURE,
                    UserUsage.period_date == period,
                    UserUsage.count < UserUsage.quota,
                )
                .update({UserUsage.count: UserUsage.count + 1}, synchronize_session=False)
            )
            if not changed:
                quota = row.quota
                db.rollback()
                raise SBException(
                    code=ErrorCode.USAGE_LIMIT_EXCEEDED.code,
                    message=f'今日免费模型对话次数已用完（{quota} 次/天），请明日再试或切换其他模型',
                    status_code=ErrorCode.USAGE_LIMIT_EXCEEDED.http_status,
                )
            db.commit()
            db.refresh(row)
            return _status(row)


def refund_free_quota(user_id: int, period: Optional[date] = None) -> None:
    """原子返还一次配额（下限 0）；同一轮由调用方用一次性标志保证只调一次。"""
    period = period or today_shanghai()
    with _QUOTA_LOCK:
        with database.user_session() as db:
            changed = (
                db.query(UserUsage)
                .filter(
                    UserUsage.user_id == user_id,
                    UserUsage.feature == FREE_USAGE_FEATURE,
                    UserUsage.period_date == period,
                    UserUsage.count > 0,
                )
                .update({UserUsage.count: UserUsage.count - 1}, synchronize_session=False)
            )
            if changed:
                db.commit()
            else:
                db.rollback()
