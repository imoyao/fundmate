# -*- coding: utf-8 -*-
# app/services/manager/manager_tenure_overlay.py
"""经理任期分段的数据出口（#3719 · 基金详情页净值图色带叠加）。

回答「这只基金在净值图时间轴上，每段是谁在管、是否共管」：
1. **本地优先**：``manager_tenures`` join ``managers`` 按 ``fund_code`` 取段；
   本地已回填 296 行 / 220 只基金，绝大多数常用基金走这里，零外部请求。
2. **按需兜底**：本地 0 段时，按代码 on-demand 拉 fundfof ``manager-history``
   （带 ``.OF`` 后缀），归一化后按 TTL 缓存；本地只覆盖 220 只，缺口靠它补。
3. **诚实降级**：fundfof 禁用 / 不可用 / 空返回 → 空段空带，不报错、不 mock。

## 为什么 fundfof 是「待摘」源，必须缓存 + 可一键禁用

与 ``fundfof_crowding`` 同源：未授权公开接口，随时可能加签名 / 限流 / 改结构。
本模块只做「低频 + TTL 缓存 + 负缓存 + 失败静默」，绝不重试轰炸。开关
``FUNDFOF_TENURE_ENABLED`` 默认开启（本功能没有自有兜底源，关了就是没色带），
置 ``0/false/no/off`` 即停——停后仅用本地 220 只的数据，其余诚实留白。

## 缓存与并发

- 成功结果进 ``CacheService``（L1 LRU + L2 文件，跨进程 / 重启生效），TTL 7 天
  （任期变更是低频事件）；
- 失败 / 空结果进 30 分钟负缓存，避免「每次冷开都白等一次超时」；
- 进程内串行锁 + 全局节流，防双击 / 多端同时拉同一只基金；
- 外部 HTTP 放守护线程，主线程墙钟上限 ``_FETCH_TIMEOUT_SECONDS``，超时即降级。

日期裁剪 / 共管合并 / 在任处理全在 :mod:`app.services.manager.manager_tenure_segments`
纯函数里，本模块只做「取数 + 编排 + 缓存」，不含判定规则。
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger
from sqlalchemy.orm import Session

from app.core.cache import CacheService
from app.services.fund.fund_utils import normalize_fund_code
from app.services.manager.manager_tenure_segments import (
    build_overlay_bands,
    normalize_segments,
    sort_segments,
)

# 与 fundfof_crowding 同款白名单：空值 / 乱值不改变默认，避免误设空串意外关停
_TRUTHY_OFF = {'0', 'false', 'no', 'off'}
_CACHE_TTL = 7 * 24 * 3600  # 任期低频变更，成功缓存 7 天
_MISS_TTL = 30 * 60  # 失败 / 空结果负缓存 30 分钟
_FETCH_TIMEOUT_SECONDS = 8
_MIN_FETCH_INTERVAL = 1.0
_FUNDFOF_BASE = 'https://www.fundfof.com'
_FUNDFOF_PATH = '/api/funds/{code}.OF/manager-history'

_lock = threading.Lock()
_last_fetch: Optional[float] = None
_cache = CacheService(namespace='manager_tenure_overlay')


def enabled() -> bool:
    """fundfof 兜底是否启用（可被 ``FUNDFOF_TENURE_ENABLED`` 一键关停）。"""
    return os.getenv('FUNDFOF_TENURE_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def reset_state() -> None:
    """测试用：清空进程内节流状态（缓存文件不动，用例各自注入 tmp 目录）。"""
    global _last_fetch
    with _lock:
        _last_fetch = None


def _local_rows(db: Session, code: str) -> List[Dict[str, Any]]:
    """本地 manager_tenures join managers（按 fund_code），零外部请求。"""
    from app.domains.funds.models import Fund, Manager, ManagerTenure

    rows = (
        db.query(
            Manager.name,
            Manager.mgr_code,
            ManagerTenure.start_date,
            ManagerTenure.end_date,
            ManagerTenure.current,
        )
        .join(Manager, Manager.id == ManagerTenure.mgr_id)
        .join(Fund, Fund.id == ManagerTenure.fund_id)
        .filter(Fund.fund_code == code)
        .all()
    )
    return [
        {
            'manager_name': r[0],
            'manager_code': r[1],
            'begin_date': r[2],
            'end_date': r[3],
            'is_current': bool(r[4]) if r[4] is not None else r[3] is None,
        }
        for r in rows
    ]


def _fetch_fundfof(code: str) -> List[Dict[str, Any]]:
    """真正打网络的叶子（可 monkeypatch）：GET manager-history，失败返回空。"""
    import requests

    url = _FUNDFOF_BASE + _FUNDFOF_PATH.format(code=code)
    resp = requests.get(url, timeout=_FETCH_TIMEOUT_SECONDS)
    if resp.status_code != 200:
        raise RuntimeError(f'HTTP {resp.status_code}')
    payload = resp.json()
    if not isinstance(payload, dict) or not payload.get('success'):
        return []
    data = payload.get('data')
    return data if isinstance(data, list) else []


def _fetch_with_timeout(code: str) -> List[Dict[str, Any]]:
    """守护线程限时抓取，超时 / 异常一律降级为空（不外抛）。"""
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f'fund-tenure-{code}')
    try:
        future = pool.submit(_fetch_fundfof, code)
        return future.result(timeout=_FETCH_TIMEOUT_SECONDS)
    except FutureTimeout:
        logger.warning(f'任期兜底：基金 {code} fundfof 超时（>{_FETCH_TIMEOUT_SECONDS}s），静默降级')
        return []
    except Exception as e:  # noqa: BLE001 - 第三方源任何异常都不外抛
        logger.warning(f'任期兜底：基金 {code} fundfof 抓取失败，静默降级: {e}')
        return []
    finally:
        pool.shutdown(wait=False)


def _throttle() -> None:
    """全局节流：任意两次外部抓取至少间隔 ``_MIN_FETCH_INTERVAL`` 秒。"""
    global _last_fetch
    now = time.monotonic()
    if _last_fetch is not None:
        remaining = _MIN_FETCH_INTERVAL - (now - _last_fetch)
        if remaining > 0:
            time.sleep(remaining)
    _last_fetch = time.monotonic()


def _remote_segments(code: str) -> Tuple[List[Dict[str, Any]], str]:
    """fundfof 兜底路径（调用方已持锁）：查缓存 → 抓取 → 归一化 → 写缓存。"""
    ok_key = f'segments:{code}'
    miss_key = f'miss:{code}'
    hit = _cache.get(ok_key)
    if hit is not None:
        return normalize_segments(hit), 'fundfof'
    if _cache.get(miss_key) is not None:
        return [], ''

    _throttle()
    raw = _fetch_with_timeout(code)
    segments = normalize_segments(raw)
    if not segments:
        _cache.set(miss_key, '1', ttl=_MISS_TTL)
        return [], ''
    # 缓存归一化前的原始 dict（date 不可 JSON 序列化，缓存原始形态再归一化）
    _cache.set(ok_key, [dict(r) for r in raw if isinstance(r, dict)], ttl=_CACHE_TTL)
    return segments, 'fundfof'


def build_manager_tenure_overlay(
    db: Session,
    fund_code: str,
    view_start: Optional[date] = None,
    view_end: Optional[date] = None,
) -> Dict[str, Any]:
    """一次拼出某基金的任期色带（供净值图叠加）。

    Args:
        db: market 域会话（本地表读取）。
        fund_code: 6 位基金代码（带 .OF / 前缀均可，内部归一）。
        view_start/view_end: 净值图时间轴边界；缺省时按全部任期 + 今天。

    Returns:
        ``{'fund_code', 'segments', 'bands', 'source'}``：
        - ``segments``：归一化的原始段（ISO 日期），供 tooltip 列出每段经理；
        - ``bands``：按时间轴合并的连续色带（含 ``is_co_managed`` / ``is_current``）；
        - ``source``：``local`` / ``fundfof`` / 空串（无数据诚实降级）。

    没有任期数据时 ``segments`` / ``bands`` 皆空，调用方不叠加色带、不报错。
    ``db=None`` 时跳过本地直读（供端点在无 DB 场景的纯兜底单测）。
    """
    code = normalize_fund_code(fund_code)
    if not code:
        return {'fund_code': '', 'segments': [], 'bands': [], 'source': ''}

    raw_rows = _local_rows(db, code) if db is not None else []
    segments = normalize_segments(raw_rows)
    source = 'local' if segments else ''

    if not segments and enabled():
        with _lock:
            # 抢锁期间别的请求可能已回填本地或拉到缓存，复查一次本地
            if db is not None:
                raw_rows = _local_rows(db, code)
                segments = normalize_segments(raw_rows)
            if not segments:
                segments, source = _remote_segments(code)
            elif not source:
                source = 'local'

    segments = sort_segments(segments)
    bands = build_overlay_bands(segments, view_start, view_end)
    return {
        'fund_code': code,
        'segments': [_segment_dto(s) for s in segments],
        'bands': bands,
        'source': source,
    }


def _segment_dto(seg: Dict[str, Any]) -> Dict[str, Any]:
    """段 → JSON 安全出参（date 转 ISO 字符串）。"""
    begin = seg['begin_date']
    end = seg['end_date']
    return {
        'manager_name': seg['manager_name'],
        'manager_code': seg.get('manager_code'),
        'begin_date': begin.isoformat() if isinstance(begin, date) else str(begin),
        'end_date': end.isoformat() if isinstance(end, date) else (None if end is None else str(end)),
        'is_current': bool(seg.get('is_current')),
        'days_in_office': seg.get('days_in_office'),
    }
