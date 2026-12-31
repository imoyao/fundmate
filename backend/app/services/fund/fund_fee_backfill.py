# -*- coding: utf-8 -*-
"""基金费率后台按需回补（从 async_backfill.py 拆出，守冻结体量基线）。

与 `_backfill_scale_history` 同一纪律：抓取在锁外、写库串行化 + locked 重试、
失败只记 warning（读路径按需触发，不该让用户看到 500）。
写入口径复用 `fund_fee_sync.update_fund_fees`（唯一写入口，upsert + 清残档）。
"""

from __future__ import annotations

from loguru import logger
from sqlalchemy import exc as sa_exc

from app.core import database  # 晚绑定：属性在调用时解析，勿改成 from-import（#1608）


def backfill_fund_fee(fund_code: str) -> None:
    """后台回补一只基金的费率（申购阶梯 / 赎回阶梯 / 运作费用 → ``fee_ratios``）。"""
    from app.services.adapters.xalpha_adapter import XalphaAdapter
    from app.services.common.async_backfill import (
        _LOCKED_MARK,
        _WRITE_ATTEMPTS,
        _write_with_retry,
    )
    from app.services.fund.fund_fee_sync import update_fund_fees

    db = database.get_session()
    try:
        fee_info = XalphaAdapter().fetch_fund_fee(fund_code)
        if not fee_info:
            logger.info(f'异步回补基金 {fund_code} 费率：上游未返回费率信息，保持现状')
            return
        outcome = _write_with_retry(db, lambda: update_fund_fees(db, fund_code, fee_info))
        db.commit()
        logger.info(f'异步回补基金 {fund_code} 费率：{outcome}')
    except sa_exc.OperationalError as e:
        db.rollback()
        if _LOCKED_MARK in str(e):
            logger.warning(f'异步回补基金 {fund_code} 费率失败：写库锁冲突，重试 {_WRITE_ATTEMPTS} 次仍 locked')
        else:
            logger.warning(f'异步回补基金 {fund_code} 费率失败: {e}')
    except Exception as e:
        db.rollback()
        logger.warning(f'异步回补基金 {fund_code} 费率失败: {e}')
    finally:
        db.close()


__all__ = ['backfill_fund_fee']
