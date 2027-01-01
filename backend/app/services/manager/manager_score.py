# -*- coding: utf-8 -*-
"""经理评分 / 画像的编排层：用户通道门控 → 缓存优先 → 按需拉取 → 持久化。

## 门控（2026-12-27 修订：批量预取落库后，读快照不再要求用户连接）

- 读快照：``manager_score`` 有该 ``(mgr_code, provider)`` 行就直接展示（批量预取用系统 Key
  落的公开市场数据），**不要求用户连接自己的 provider**、零上游调用、不过期；
- 无快照：才看用户通道——未连接/未登录 → ``status='not_connected'``（零上游调用）；
  已连接 → 首访回 ``pending`` 并后台拉一次落库（懒加载）；
- 显式 ``refresh=1``：已连接 → 用用户自己的凭据同步重拉；未连接但有快照 → 展示上次结果
  并提示「连接后可刷新」。绝不回退平台额度、不串用他人凭据。

## 持久化语义

- ``manager_score``：``(mgr_code, provider)`` 当前快照，**不设 TTL、不删旧行**；
- ``manager_score_history``：成功拉取且 ``as_of`` 或归一化 payload **有变化**时记录一行
  （同一 ``(mgr_code, provider, as_of)`` 只留一条：同 as_of 改值=更新该行，不新增时间点），
  未变只更新当前行 ``fetched_at``；
- 拉取失败**不覆盖**旧快照：有旧行就返回旧行并附一句「展示上次结果」，没有就诚实空态。

## 首访不阻塞页面（2026-12-23）

实测（本机真实上游）：`resolve_manager` 3.3s + `htbr_manager_image` 5.4s（含 3s 节流）
+ `ttfund` 0.6s ⇒ 冷启动约 **12s**，而前端 axios 全局超时只有 10s。于是首访必然超时、
用户点一次「重试」才拿到刚写好的快照——数据一直是有的，只是浏览器等不到。

现在**无快照的首访不在请求里等**：返回 ``status='pending'`` + 起后台线程取数落库，
前端每 2.5s 轮询，直到拿到 ``ok`` / 真实错误态。两处配套状态（都不是缓存，
进程重启即清空，真相仍在表里）：

- ``_INFLIGHT``：同一 ``(mgr_code, provider)`` 同一时刻只拉一次——前端轮询、多人同时
  打开同一个经理页都不会把用户额度打光；
- ``_FAILED``：刚失败过的来源在 ``FAILURE_TTL`` 内直接复用同一条结论，否则轮询会每
  2.5 秒重打一次上游。
"""

from __future__ import annotations

import threading
import time
from contextlib import closing
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from loguru import logger
from sqlalchemy import func

from app.core.time_utils import now_shanghai
from app.services.manager import manager_score_sources as sources
from app.services.manager.manager_code import bare_manager_code

#: provider → 展示名（顺序即前端 Tab 顺序：主源华泰在前）
PROVIDERS: Tuple[Tuple[str, str], ...] = (
    ('htbr', '华泰经理评分'),
    ('ttfund', '天天基金画像'),
)

# ── 「谁正在拉」/「刚失败过」的内存状态（键 = (mgr_code, provider)）──────────
#
# 两个表**都不是缓存**：真相始终在 manager_score 表里，进程重启即清空。它们只回答：
# 1. 同一来源同一时刻只允许一次上游拉取（前端轮询 / 多人同时打开不会把额度打光）；
# 2. 刚失败过的来源在 FAILURE_TTL 内直接回同一条结论（否则轮询每 2.5 秒重打一次上游）。
_INFLIGHT: Dict[Tuple[str, str], float] = {}
_FAILED: Dict[Tuple[str, str], Tuple[str, str, float]] = {}
_STATE_LOCK = threading.Lock()
#: 单次后台拉取超过该秒数视为卡死（上游单次超时 30s，一条链路最多 3 次调用）
INFLIGHT_TTL = 180.0
#: 失败后这段时间内复用同一条结论，避免前端轮询反复打上游
FAILURE_TTL = 60.0


def _text(value: Any) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if isinstance(value, datetime) else None


def _connected_set(user_id: Any) -> frozenset:
    """用户已连接的 provider 集合（只读状态列，不解密）。读失败按「未连接」处理。"""
    if user_id is None:
        return frozenset()
    try:
        from app.services.mcp.user_credentials import connected_providers

        return connected_providers(user_id)
    except Exception as exc:  # noqa: BLE001 - 连接状态读失败不阻断页面
        logger.warning(f'读取用户连接状态失败: {type(exc).__name__} {exc}')
        return frozenset()


def _company_name(db: Any, company_id: Optional[int]) -> Optional[str]:
    """经理所属基金公司简称（如「易方达基金」），用于华泰/天天基金重名消歧。"""
    if not company_id:
        return None
    from app.domains.funds.models import FundCompany

    row = db.query(FundCompany.name).filter(FundCompany.id == company_id).first()
    return _text(row[0]) if row else None


def _load_row(db: Any, mgr_code: str, provider: str) -> Any:
    from app.domains.funds.models import ManagerScore

    return db.query(ManagerScore).filter(ManagerScore.mgr_code == mgr_code, ManagerScore.provider == provider).first()


def _public_payload(payload: Any) -> Any:
    """出参去掉内部编号（``personal_code`` 仅供刷新复用，不向用户展示）。"""
    if not isinstance(payload, dict):
        return payload
    return {k: v for k, v in payload.items() if k != 'personal_code'}


def _ok_view(base: Dict[str, Any], payload: Any, as_of: Optional[str], fetched_at: Any) -> Dict[str, Any]:
    return {
        **base,
        'status': 'ok',
        'message': None,
        'payload': _public_payload(payload),
        'as_of': as_of,
        'fetched_at': _iso(fetched_at),
    }


def _is_auth_error(exc: BaseException) -> bool:
    from app.services.connectors.errors import ConnectorAuthError
    from app.services.etf_connectors.base import EtfConnectorAuthError
    from app.services.mcp.errors import McpAuthError, McpTokenMissing

    return isinstance(exc, (McpAuthError, McpTokenMissing, EtfConnectorAuthError, ConnectorAuthError))


def _error_view(base: Dict[str, Any], cached: Any, kind: str, message: str) -> Dict[str, Any]:
    if cached is not None and isinstance(cached.payload_json, dict):
        view = _ok_view(base, cached.payload_json, cached.as_of, cached.fetched_at)
        view['message'] = f'{message}（展示上次结果）'
        return view
    status = kind if kind in ('empty', 'auth_required') else 'error'
    return {**base, 'status': status, 'message': message, 'payload': None, 'as_of': None, 'fetched_at': None}


def _record_history(
    db: Any, mgr_code: str, provider: str, payload: Dict[str, Any], as_of: Optional[str], stamp: datetime
) -> bool:
    """记录一次历史快照：同一 ``(mgr_code, provider, as_of)`` 只留一条（同 as_of 改值=更新该行）。"""
    from app.domains.funds.models import ManagerScoreHistory

    row = (
        db.query(ManagerScoreHistory)
        .filter(
            ManagerScoreHistory.mgr_code == mgr_code,
            ManagerScoreHistory.provider == provider,
            ManagerScoreHistory.as_of == as_of,
        )
        .order_by(ManagerScoreHistory.fetched_at.desc())
        .first()
    )
    if row is None:
        db.add(
            ManagerScoreHistory(
                mgr_code=mgr_code, provider=provider, payload_json=payload, as_of=as_of, fetched_at=stamp
            )
        )
        return True
    if row.payload_json != payload:
        row.payload_json = payload
        row.fetched_at = stamp
        return True
    return False


def _persist(db: Any, mgr_code: str, provider: str, payload: Dict[str, Any]) -> Tuple[datetime, Optional[str]]:
    """写当前快照；``as_of`` 或 payload 变化才记历史（同 as_of 只留一条）。写库失败回滚但不影响本次返回。"""
    from app.domains.funds.models import ManagerScore

    stamp = now_shanghai()
    as_of = _text(payload.get('as_of'))
    try:
        row = _load_row(db, mgr_code, provider)
        if row is None:
            db.add(
                ManagerScore(mgr_code=mgr_code, provider=provider, payload_json=payload, as_of=as_of, fetched_at=stamp)
            )
            _record_history(db, mgr_code, provider, payload, as_of, stamp)
        else:
            if row.payload_json != payload or _text(row.as_of) != as_of:
                _record_history(db, mgr_code, provider, payload, as_of, stamp)
                row.payload_json = payload
                row.as_of = as_of
            row.fetched_at = stamp
        db.commit()
    except Exception as exc:  # noqa: BLE001 - 写库失败不让详情页 500
        db.rollback()
        logger.warning(f'经理评分写库失败 {mgr_code}/{provider}: {type(exc).__name__} {exc}')
    return stamp, as_of


def _resolve_htbr_code(db: Any, manager: Any, user_id: Any) -> str:
    """姓名(+公司) → 华泰 personalCode（走 external_id 缓存，唯一命中才返回）。

    ``user_id=None``（批量预取 / 系统 Key）必须原样传 ``None``，否则 ``str(None)`` 会走
    用户凭据路由。
    """
    from app.services.etf_connectors import external_id

    company = _company_name(db, manager.company_id)
    uid = None if user_id is None else str(user_id)
    result = external_id.resolve_manager(db, manager.name, company, user_id=uid)
    code = _text(result.get('personalCode'))
    if not code:
        raise sources.ManagerScoreSourceError('华泰未匹配到该经理（重名或未收录）', kind='empty')
    return code


def _fetch_payload(db: Any, manager: Any, provider: str, user_id: Any, cached: Any) -> Dict[str, Any]:
    """按 provider 调上游并返回归一化 payload（失败抛 ManagerScoreSourceError / 上游异常）。"""
    cached_payload = cached.payload_json if cached is not None and isinstance(cached.payload_json, dict) else {}
    if provider == 'htbr':
        personal_code = _text(cached_payload.get('personal_code')) or _resolve_htbr_code(db, manager, user_id)
        return sources.fetch_htbr(user_id, personal_code=personal_code)
    if provider == 'ttfund':
        return sources.fetch_ttfund(
            user_id,
            name=manager.name,
            company=_company_name(db, manager.company_id),
            manager_id=_text(cached_payload.get('manager_id')),
        )
    raise sources.ManagerScoreSourceError(f'未知数据源：{provider}', kind='error')


def _pending_view(base: Dict[str, Any]) -> Dict[str, Any]:
    """首访无快照：后台已在取数，本次先回 pending，由前端按固定节奏轮询。"""
    return {
        **base,
        'status': 'pending',
        'message': '正在向上游取数…',
        'payload': None,
        'as_of': None,
        'fetched_at': None,
    }


def _claim(key: Tuple[str, str]) -> bool:
    """占用该来源的「正在拉取」标记；已有人占用（且未超时）返回 False。"""
    now = time.monotonic()
    with _STATE_LOCK:
        began = _INFLIGHT.get(key)
        if began is not None and now - began < INFLIGHT_TTL:
            return False
        _INFLIGHT[key] = now
        return True


def _release(key: Tuple[str, str], failure: Optional[Tuple[str, str]] = None) -> None:
    """释放标记；失败时把结论记进 ``_FAILED`` 供后续轮询直接复用。"""
    with _STATE_LOCK:
        _INFLIGHT.pop(key, None)
        if failure is None:
            _FAILED.pop(key, None)
        else:
            _FAILED[key] = (failure[0], failure[1], time.monotonic())


def _recent_failure(key: Tuple[str, str]) -> Optional[Tuple[str, str]]:
    """``FAILURE_TTL`` 内的失败结论（kind, message）；过期或无记录返回 None。"""
    with _STATE_LOCK:
        item = _FAILED.get(key)
        if item is None or time.monotonic() - item[2] >= FAILURE_TTL:
            return None
        return item[0], item[1]


def _fetch_once(
    db: Any,
    manager: Any,
    provider: str,
    user_id: Any,
) -> Tuple[Optional[Tuple[str, str]], Optional[Dict[str, Any]]]:
    """拉一次并落库。成功返回 ``(None, payload)``，失败返回 ``((kind, message), None)``。

    前台（``refresh=true``）与后台线程共用这一份异常分类，避免两条路给出不同结论。
    """
    try:
        payload = _fetch_payload(db, manager, provider, user_id, _load_row(db, manager.mgr_code, provider))
    except sources.ManagerScoreSourceError as exc:
        return (exc.kind, str(exc)), None
    except Exception as exc:  # noqa: BLE001 - 任何异常都不让详情页 500
        if _is_auth_error(exc):
            return ('auth_required', '授权已过期或凭据无效，请重新连接'), None
        logger.warning(f'经理评分拉取失败 {manager.mgr_code}/{provider}: {type(exc).__name__} {exc}')
        return ('error', '上游暂不可用'), None
    _persist(db, manager.mgr_code, provider, payload)
    return None, payload


def _background_fetch(bind: Any, mgr_code: str, provider: str, user_id: Any) -> None:
    """后台线程体：用调用方那条引擎**现开一个会话**（不能借用请求线程的 session）。

    ``bind`` 取自请求会话的 ``get_bind()``：生产就是 market 引擎，测试就是夹具那条临时库，
    因此不需要在 service 里导入 ``market_session_factory``（那会把 service 绑到具体工厂上）。
    """
    key = (mgr_code, provider)
    failure: Tuple[str, str] = ('error', '上游暂不可用')
    try:
        from sqlalchemy.orm import Session

        from app.domains.funds.models import Manager

        with closing(Session(bind=bind)) as db:
            manager = db.query(Manager).filter(Manager.mgr_code == mgr_code).first()
            if manager is None:
                failure = ('empty', '基金经理不存在')
            else:
                failure, _ = _fetch_once(db, manager, provider, user_id)  # type: ignore[assignment]
    except Exception as exc:  # noqa: BLE001 - 后台线程不能把异常抛给任何人
        logger.warning(f'经理评分后台拉取异常 {mgr_code}/{provider}: {type(exc).__name__} {exc}')
    finally:
        _release(key, failure)


def _start_background(bind: Any, mgr_code: str, provider: str, user_id: Any) -> None:
    """起一个 daemon 线程取数（测试 monkeypatch 本函数改成同步执行）。"""
    threading.Thread(
        target=_background_fetch,
        args=(bind, mgr_code, provider, user_id),
        name=f'manager-score-{provider}',
        daemon=True,
    ).start()


def _refresh_view(
    db: Any,
    manager: Any,
    provider: str,
    base: Dict[str, Any],
    *,
    user_id: Any,
    cached: Any,
) -> Dict[str, Any]:
    """显式刷新：同步拉一次（用户点了「刷新」，界面上看得到「刷新中…」）。"""
    key = (manager.mgr_code, provider)
    if not _claim(key):
        # 已经有一次拉取在飞：不要重复打上游，先让前端轮询
        return _pending_view(base)
    failure, payload = _fetch_once(db, manager, provider, user_id)
    _release(key, failure)
    if failure is not None:
        return _error_view(base, cached, failure[0], failure[1])
    row = _load_row(db, manager.mgr_code, provider)
    if row is not None:
        return _ok_view(base, row.payload_json, row.as_of, row.fetched_at)
    return _ok_view(base, payload, None, None)


def _source_view(
    db: Any,
    manager: Any,
    provider: str,
    label: str,
    *,
    user_id: Any,
    connected: bool,
    refresh: bool,
) -> Dict[str, Any]:
    base = {'provider': provider, 'label': label, 'connected': connected, 'connect_card': provider}
    cached = _load_row(db, manager.mgr_code, provider)
    # 库里有快照（含批量预取系统 Key 落的公开数据）直接展示，不要求用户先连接自己的 Key
    if cached is not None and not refresh:
        return _ok_view(base, cached.payload_json, cached.as_of, cached.fetched_at)
    if not connected:
        if cached is not None:
            view = _ok_view(base, cached.payload_json, cached.as_of, cached.fetched_at)
            view['message'] = '连接后可刷新（展示上次结果）'
            return view
        return {
            **base,
            'status': 'not_connected',
            'message': '连接后可查看',
            'payload': None,
            'as_of': None,
            'fetched_at': None,
        }
    if refresh:
        return _refresh_view(db, manager, provider, base, user_id=user_id, cached=cached)
    # 首访（无快照）：不在请求里干等 10 秒以上——后台去拉，本次先回 pending。
    key = (manager.mgr_code, provider)
    failure = _recent_failure(key)
    if failure is not None:
        return _error_view(base, cached, failure[0], failure[1])
    if _claim(key):
        _start_background(db.get_bind(), manager.mgr_code, provider, user_id)
    return _pending_view(base)


def ensure_background_fetch(bind: Any, mgr_code: str, provider: str) -> bool:
    """给按需消费方（如经理对比 #4304）复用的懒加载闸门。

    Returns:
        True = 已在取数（本请求派发，或已有人在飞）；False = 近期失败过，
        ``FAILURE_TTL`` 内不重试（避免每个请求都重打上游）。
    """
    key = (mgr_code, provider)
    if _recent_failure(key) is not None:
        return False
    if _claim(key):
        _start_background(bind, mgr_code, provider, None)
    return True


def build_manager_score(
    db: Any,
    mgr_code: str,
    *,
    user_id: Any = None,
    refresh: bool = False,
) -> Optional[Dict[str, Any]]:
    """组装经理评分 / 画像出参（经理不存在返回 None）。

    Args:
        db: market 域会话。
        mgr_code: 经理编码（``MGR_xxx`` / 大写裸码都归一）。
        user_id: 当前登录用户 id；``None`` 视为未登录（所有源 ``not_connected``）。
        refresh: 显式刷新（忽略本地快照重拉一次）。
    """
    code = bare_manager_code(mgr_code)
    if not code:
        raise ValueError('缺少 mgr_code')

    from app.domains.funds.models import Manager

    manager = db.query(Manager).filter(func.lower(Manager.mgr_code) == code).first()
    if manager is None:
        return None

    connected = _connected_set(user_id)
    items = [
        _source_view(
            db,
            manager,
            provider,
            label,
            user_id=user_id,
            connected=provider in connected,
            refresh=refresh,
        )
        for provider, label in PROVIDERS
    ]
    return {'mgr_code': manager.mgr_code, 'name': manager.name, 'sources': items}


__all__ = ['PROVIDERS', 'build_manager_score', 'ensure_background_fetch']
