# -*- coding: utf-8 -*-
"""报告证据的**按需异步回填**（首访缺数 → 后台补这一只，页面零阻塞）。

## 为什么按需而非预跑全热集

热集 20 位经理关联的 232 只基金里，任职历史轻（≈3 分钟）已预填；但定期报告正文
（CSRC 内存 PDF 通道）约 10–15s/期且受上游限流，232 只预跑需约 2 小时，而绝大多数
长尾基金根本不会被打开。故沿用本仓既有 `*_on_demand` 体例：**首访命中缺数才丢后台任务**，
二次访问与从未被访问的长尾基金零外部请求；失败静默、诚实空态，绝不估算或填 0。

## 复用既有闸门（不另立第二套并发控制）

直接复用 :func:`app.services.async_backfill._dispatch_backfill` 与
:func:`app.services.async_backfill._write_with_retry`：同一套 4 worker 槽位、写锁串行、
`database is locked` 退避重试与 in-flight 去重（含 `finally` 释放）。不修改
`async_backfill.py` 是刻意的——该文件在 `guard_service_size.py` 有冻结体量基线，
新增两类回填没有理由抬高基线。

## 唯一写入口与身份纪律

- 任职历史 → `save_manager_history` + `bootstrap`（仅外部 ID / 唯一姓名自动归并，
  同名歧义仍落 `pending` 候选，绝不自动合并、审计 append-only）；
- 定期报告正文 → `fetch_fund_reports`（内存 `io.BytesIO` 抽取，PDF 零落盘）
  + `save_csrc_periodic_report_metrics`（补空不覆盖正文口径）。

## 一键关停

`MANAGER_EVIDENCE_ONDEMAND_ENABLED=0/false/no/off` 即不发任何外部请求；
`MANAGER_EVIDENCE_NEG_TTL` 可调负缓存秒数（默认 1800）。
"""

from __future__ import annotations

import os
from typing import Any, Callable, Optional, Tuple

import requests
from loguru import logger
from sqlalchemy import func

from app.core import database
from app.services import async_backfill

_TRUTHY_OFF = {'0', 'false', 'no', 'off'}
_NEG_CACHE_TTL_SECONDS = 30 * 60


def enabled() -> bool:
    return os.getenv('MANAGER_EVIDENCE_ONDEMAND_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def _neg_ttl() -> int:
    try:
        return max(60, int(os.getenv('MANAGER_EVIDENCE_NEG_TTL', str(_NEG_CACHE_TTL_SECONDS))))
    except ValueError:
        return _NEG_CACHE_TTL_SECONDS


def _cache() -> Any:
    from app.core.cache import CacheService  # noqa: PLC0415

    return CacheService()


def _miss_key(kind: str, code: str) -> str:
    return f'manager_evidence_miss:{kind}:{code.lower()}'


def _remember_miss(kind: str, code: str) -> None:
    try:
        _cache().set(_miss_key(kind, code), '1', ttl=_neg_ttl())
    except Exception as e:  # noqa: BLE001 - 缓存故障不影响主流程
        logger.warning(f'按需回填负缓存写入失败 {kind} {code}: {e}')


def _is_negative(kind: str, code: str) -> bool:
    try:
        return _cache().get(_miss_key(kind, code)) is not None
    except Exception:  # noqa: BLE001 - 读缓存失败按「非负缓存」处理，宁可多试一次
        return False


def _dispatch(kind: str, code: str, target: Callable[[str], Any]) -> bool:
    """同一标的只在跑一个后台任务；复用 async_backfill 的槽位与去重表。"""
    return async_backfill._dispatch_backfill((kind, code), target, code)


# ── 任职历史（按代表基金代码抓 F10 表 B） ──


def _representative_fund_code(db: Any, mgr: Any) -> Optional[str]:
    from app.domains.funds.models import Fund, FundManager  # noqa: PLC0415

    row = (
        db.query(Fund.fund_code)
        .join(FundManager, FundManager.fund_id == Fund.id)
        .filter(FundManager.mgr_id == mgr.id)
        .order_by(Fund.fund_code)
        .first()
    )
    code = (row[0] if row else '') or ''
    return code if code.isdigit() and len(code) == 6 else None


def ensure_manager_history(db: Any, mgr_code: str) -> bool:
    """经理任职段缺失时触发一次后台回填；已有任职段则零开销返回 False。

    只读判定 + 丢线程，**不在主请求里写库/提交**，故视图层厚度守卫与 SQLite 单写者
    均不受影响。缺数据（未找到经理 / 无在管基金）静默返回 False，由出参层诚实降级。
    """
    from app.domains.funds.models import Manager, ManagerStint  # noqa: PLC0415

    if not enabled() or not (mgr_code or '').strip():
        return False
    mgr = db.query(Manager).filter(Manager.mgr_code == mgr_code.strip()).first()
    if mgr is None:
        return False
    if mgr.person_id is not None:
        has_stint = db.query(ManagerStint.id).filter(ManagerStint.person_id == mgr.person_id).first()
    else:
        has_stint = db.query(ManagerStint.id).filter(ManagerStint.mgr_id == mgr.id).first()
    if has_stint is not None:
        return False
    fund_code = _representative_fund_code(db, mgr)
    if not fund_code or _is_negative('manager_history', fund_code):
        return False
    return _dispatch('manager_history', fund_code, backfill_manager_history)


def backfill_manager_history(fund_code: str) -> bool:
    """worker：单只 F10 表 B → 唯一写入口 → 身份归并；失败静默并进负缓存。"""
    from app.services.adapters.manager_history import ManagerHistoryAdapter  # noqa: PLC0415
    from app.services.manager.manager_identity import bootstrap  # noqa: PLC0415
    from app.services.sync.jobs.manager_history_writer import save_manager_history  # noqa: PLC0415

    code = (fund_code or '').strip()
    if not enabled() or len(code) != 6 or not code.isdigit() or _is_negative('manager_history', code):
        return False
    try:
        page = ManagerHistoryAdapter().fetch_history(code)
    except Exception as e:  # noqa: BLE001 - 网络失败不阻塞页面，负缓存防反复冷开白等
        logger.warning(f'按需回填任职历史抓取失败 {code}: {e}')
        _remember_miss('manager_history', code)
        return False
    if not page or not page.get('table_b'):
        _remember_miss('manager_history', code)
        return False

    db = database.get_session()
    try:

        def _write() -> None:
            save_manager_history(db, [page])
            bootstrap(db, actor='on_demand')
            db.commit()

        async_backfill._write_with_retry(db, _write)
        logger.info(f'按需回填任职历史完成 {code}')
        return True
    except Exception as e:  # noqa: BLE001 - 写库失败回滚，不让后台线程静默死亡
        db.rollback()
        logger.warning(f'按需回填任职历史写库失败 {code}: {e}')
        return False
    finally:
        db.close()


# ── 定期报告正文（CSRC 内存 PDF，零落盘） ──


def _has_body_metrics(db: Any, fund_code: str) -> bool:
    from app.domains.funds.models import FundPeriodicReportMetrics  # noqa: PLC0415

    row = (
        db.query(func.count(FundPeriodicReportMetrics.id))
        .filter(
            FundPeriodicReportMetrics.fund_code == fund_code,
            FundPeriodicReportMetrics.source.in_(('csrc_eid_pdf', 'em_notice_report')),
        )
        .scalar()
    )
    return bool(row)


def ensure_periodic_report(db: Any, fund_code: str) -> bool:
    """定期报告正文缺失时触发一次后台回填；已有正文行则零开销返回 False。"""
    code = (fund_code or '').strip()
    if not enabled() or len(code) != 6 or not code.isdigit():
        return False
    if _has_body_metrics(db, code) or _is_negative('periodic_report', code):
        return False
    return _dispatch('periodic_report', code, backfill_periodic_report)


def backfill_periodic_report(fund_code: str, *, max_reports: int = 2) -> bool:
    """worker：单只最新 N 期 CSRC PDF 内存抽取 → 补空写库；PDF 不落盘。"""
    from app.services.adapters.csrc_eid_periodic_report import fetch_fund_reports  # noqa: PLC0415
    from app.services.fund_periodic_report_store import save_csrc_periodic_report_metrics  # noqa: PLC0415

    code = (fund_code or '').strip()
    if not enabled() or len(code) != 6 or not code.isdigit() or _is_negative('periodic_report', code):
        return False
    try:
        with requests.Session() as session:
            rows, errors = fetch_fund_reports(session, code, max_reports=max_reports)
    except Exception as e:  # noqa: BLE001 - 上游抖动静默降级
        logger.warning(f'按需回填定期报告抓取失败 {code}: {e}')
        _remember_miss('periodic_report', code)
        return False
    if not rows:
        logger.debug(f'按需回填定期报告无可用正文 {code}: {errors}')
        _remember_miss('periodic_report', code)
        return False

    db = database.get_session()
    try:

        def _write() -> Tuple[int, int]:
            result = save_csrc_periodic_report_metrics(db, code, rows, commit=True)
            return result

        async_backfill._write_with_retry(db, _write)
        logger.info(f'按需回填定期报告完成 {code}: {len(rows)} 期')
        return True
    except Exception as e:  # noqa: BLE001 - 写库失败回滚，不让后台线程静默死亡
        db.rollback()
        logger.warning(f'按需回填定期报告写库失败 {code}: {e}')
        return False
    finally:
        db.close()


__all__ = [
    'enabled',
    'ensure_manager_history',
    'ensure_periodic_report',
    'backfill_manager_history',
    'backfill_periodic_report',
]
