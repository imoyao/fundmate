# -*- coding: utf-8 -*-
"""经理画像的**按需懒加载**（详情页首访 · 见基行事 MCP）。

## 为什么按需而非定时全量

个人 sfg token 用量有限（用户 2026-12-17 明确）。库内 4000+ 经理若定时逐个拉
会打穿额度，且长尾经理根本没人访问。故：只有**详情页首访某经理、且快照缺失/过期**
时才拉**这一位**，落 :class:`~app.domains.funds.models.ManagerProfileCache` 快照；
二次访问与从未被访问的长尾经理零外部请求。

## 与 fund_profile_on_demand 同构的健壮性（逐条都有代价，不是口号）

1. **零开销快路径**：本表已有未过期快照 → 直接返回，不触网、不上锁；
2. **进程内串行锁**：同一 mgr_code 双击 / 多端同开不重复拉；低频（生命周期一次）串行可接受；
3. **负缓存**：拉取失败 / 无数据的 mgr_code 进 ``CacheService`` 30 分钟负缓存，
   避免「每次冷开都白等一次超时」；成功的已落库，走快路径；
4. **硬超时**：MCP 调用在线程里跑，主线程墙钟等待至多 ``_FETCH_TIMEOUT_SECONDS`` 秒；
5. **失败静默**：任何异常都不让详情页 500，返回 ``None`` 由出参层降级为诚实空态；
6. **一键关停**：``MANAGER_PROFILE_ONDEMAND_ENABLED=0`` 一次外部请求都不发。

## 通道与凭据

见基行事 MCP（``seefundgo`` provider）：``sfg_manager`` 一次调用返回画像标量 +
分年度 ``annual_yield`` + 换手序列。Token 走系统级 ``FUNDOF_MCP_TOKEN``（``PLATFORM_PUBLIC``），
**不占用户个人额度、不进 USER_PRIVATE 面**。无 token（未配置）时整体降级、不发请求。
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from loguru import logger

from app.core.time_utils import now_shanghai
from app.services.mcp.credentials import DataScope
from app.services.mcp.registry import get_provider

_PROVIDER = 'seefundgo'
_CAPABILITY = 'manager_profile'

_TRUTHY_OFF = {'0', 'false', 'no', 'off'}

# 分块 TTL（天）：profile 月 / annual 月 / turnover 季；变更检测未变则只更 fetched_at。
_TTL_DAYS = {'profile': 30, 'annual': 30, 'turnover': 90}
# 负缓存时长：拉不到的经理 30 分钟内不再重试。
_NEG_CACHE_TTL_SECONDS = 30 * 60
# 两次外部拉取之间的全局最小间隔（秒），防遍历式连打 token。
_MIN_FETCH_INTERVAL_SECONDS = 1.0
# MCP 调用墙钟硬上限（秒）。
_FETCH_TIMEOUT_SECONDS = 8

# 进程内串行锁 + 上次请求时间（全局节流，所有 mgr_code 共享）。
_LOCK = threading.Lock()
_last_fetch_at: Optional[float] = None


def enabled() -> bool:
    """按需拉取开关：默认开，显式 0/false/no/off 关停。"""
    return os.getenv('MANAGER_PROFILE_ONDEMAND_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def reset_state() -> None:
    """清进程内状态（测试与需强制重试场景用）。"""
    global _last_fetch_at
    with _LOCK:
        _last_fetch_at = None


def _cache() -> Any:
    """取缓存实例（延迟 import，避免无 env 的单测在 import 期初始化缓存后端）。"""
    from app.core.cache import CacheService

    return CacheService()


def _miss_key(mgr_code: str) -> str:
    return f'manager_profile_miss:{mgr_code.lower()}'


def _remember_miss(mgr_code: str) -> None:
    try:
        _cache().set(_miss_key(mgr_code), '1', ttl=_NEG_CACHE_TTL_SECONDS)
    except Exception as e:  # noqa: BLE001 - 缓存故障不影响主流程
        logger.warning(f'经理画像负缓存写入失败 {mgr_code}: {e}')


def _is_negative(mgr_code: str) -> bool:
    try:
        return _cache().get(_miss_key(mgr_code)) is not None
    except Exception:  # noqa: BLE001 - 读缓存失败按「非负缓存」处理，宁可多拉一次
        return False


def _stale_blocks(payload: Dict[str, Any], fetched_at: Optional[datetime]) -> list[str]:
    """按块判 stale：某块 ``as_of`` 缺失或距今天数超 TTL → 该块需刷新。

    返回需要刷新的块名列表；全部新鲜返回 []。变更检测（HUPDATETIME）在拉取阶段处理。
    """
    now = now_shanghai()
    as_of = payload.get('as_of') if isinstance(payload, dict) else None
    as_of = as_of if isinstance(as_of, dict) else {}
    stale: list[str] = []
    for block, ttl in _TTL_DAYS.items():
        day = as_of.get(block)
        if not day:
            # 该块压根没有数据（payload 里没这个 key）⇒ 上游本就没给（如无换手的新
            # 经理），不判 stale。但如果块有数据却缺 as_of，则是脏快照，应刷新。
            # 这样既不影响缺席维度，也不让坏快照永久缓存。
            if block not in payload:
                continue
            stale.append(block)
            continue
        try:
            parsed = datetime.fromisoformat(str(day)[:10])
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            if (now - parsed).days >= ttl:
                stale.append(block)
        except (ValueError, TypeError):
            stale.append(block)
    return stale


def _load_cache(db: Any, mgr_code: str) -> Optional[Any]:
    from app.domains.funds.models import ManagerProfileCache

    return (
        db.query(ManagerProfileCache)
        .filter(ManagerProfileCache.mgr_code == mgr_code, ManagerProfileCache.status == 'ok')
        .first()
    )


def _build_transport(timeout: int) -> Any:
    """构造一次 MCP 传输（provider + post 回调闭包），每次调用新建、不复用单例。"""
    import requests

    provider = get_provider(_PROVIDER)
    token = _resolve_system_token()

    def post(payload: dict, sid: Optional[str]) -> Any:
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json, text/event-stream',
            'User-Agent': 'Mozilla/5.0',
        }
        if sid:
            headers['Mcp-Session-Id'] = sid
        if token:
            headers['Authorization'] = f'Bearer {token}'
        return requests.post(provider.base_url(), json=payload, headers=headers, timeout=timeout)

    return provider, provider.build_transport(post)


def _do_call(name: str, company: str) -> str:
    """一次完整的 sfg_manager 调用（握手 + tools/call），返回原始文本。"""
    provider, transport = _build_transport(_FETCH_TIMEOUT_SECONDS)
    token = _resolve_system_token()
    # 不传 sections：实测一次调用即返回「经理画像 + 分年度业绩 + 换手率」三块；
    # 传 sections=['performance'] 反而会把画像块过滤掉（2026-12-17 实机验证）。
    return transport.call_tool(
        provider.tool_for(_CAPABILITY),
        {'name': name, 'inst_name': company, 'question': '经理画像与分年度业绩'},
        token=token,
        capability=_CAPABILITY,
    )


def _fetch_from_mcp(name: str, company: str) -> Optional[Dict[str, Any]]:
    """调一次 sfg_manager 拿全 section，返回规范化 payload；失败返回 None。

    ``_do_call`` 是取数 seam（模块级函数），单测可 monkeypatch 它，不打真实网络。
    """
    from concurrent.futures import ThreadPoolExecutor
    from concurrent.futures import TimeoutError as FutureTimeout

    try:
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mgr-profile-ondemand')
        try:
            text = pool.submit(_do_call, name, company).result(timeout=_FETCH_TIMEOUT_SECONDS)
        except FutureTimeout:
            logger.warning(f'经理画像按需拉取超时（>{_FETCH_TIMEOUT_SECONDS}s），降级')
            return None
        finally:
            pool.shutdown(wait=False)
        return _parse_sections(text)
    except Exception as e:  # noqa: BLE001 - 外部源任何异常都静默降级
        logger.warning(f'经理画像按需拉取失败（{name}/{company}）: {e}')
        return None


def _resolve_system_token() -> str:
    from app.services.mcp.credentials import resolve_token

    return resolve_token(_PROVIDER, DataScope.PLATFORM_PUBLIC)


def _parse_sections(text: str) -> Optional[Dict[str, Any]]:
    """解析 sfg_manager 的 ``{"items":[...], "_source":...}`` 文本为规范化 payload。

    sfg_manager 返回 ``items`` 列表，每项 ``label`` + ``data``。按 label 归到
    profile / annual / turnover 三块；解析不出任何有效块返回 None。
    """
    try:
        outer = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(outer, dict):
        return None
    items = outer.get('items')
    if not isinstance(items, list):
        return None

    payload: Dict[str, Any] = {'source': outer.get('_source') or '见基行事MCP（fundfof.com）', 'as_of': {}}
    found = False
    for item in items:
        if not isinstance(item, dict):
            continue
        label = str(item.get('label') or '')
        data = item.get('data')
        if '分年度' in label and isinstance(data, list):
            payload['annual'] = data
            payload['as_of']['annual'] = _latest_year_end(data)
            found = True
        elif '换手' in label and isinstance(data, list):
            payload['turnover'] = data
            payload['as_of']['turnover'] = _latest_report_date(data)
            found = True
        elif isinstance(data, dict):
            # 画像标量块（sfg_manager 的画像 section 是 dict）。
            payload['profile'] = data
            payload['as_of']['profile'] = now_shanghai().date().isoformat()
            payload['upstream_updated_at'] = data.get('HUPDATETIME') or data.get('hupdatetime')
            found = True
    return payload if found else None


def _latest_year_end(rows: list) -> Optional[str]:
    years = []
    for r in rows:
        if isinstance(r, dict) and isinstance(r.get('year'), int):
            years.append(r['year'])
    return f'{max(years)}-12-31' if years else None


def _latest_report_date(rows: list) -> Optional[str]:
    dates = [str(r.get('report_date'))[:10] for r in rows if isinstance(r, dict) and r.get('report_date')]
    return max(dates) if dates else None


def _fresh_payload(cached: Any, force: bool) -> Optional[Dict[str, Any]]:
    """缓存新鲜则返回 payload；缺失/过期/强制刷新返回 None。"""
    if cached is None or force:
        return None
    payload = cached.payload_json
    if isinstance(payload, dict) and not _stale_blocks(payload, cached.fetched_at):
        return payload
    return None


def _old_payload(cached: Any) -> Optional[Dict[str, Any]]:
    """失败兜底：有旧快照返回它，否则 None（不造数）。"""
    if cached is not None and isinstance(cached.payload_json, dict):
        return cached.payload_json
    return None


def _throttle() -> None:
    """全局节流：距上次拉取不足最小间隔则等待（同步首访，跳过等于空着）。"""
    global _last_fetch_at
    now = time.monotonic()
    if _last_fetch_at is not None:
        remaining = _MIN_FETCH_INTERVAL_SECONDS - (now - _last_fetch_at)
        if remaining > 0:
            time.sleep(remaining)
    _last_fetch_at = time.monotonic()


def ensure_profile(
    db: Any,
    mgr_code: str,
    name: str,
    company: str,
    *,
    force: bool = False,
) -> Optional[Dict[str, Any]]:
    """确保该经理有可用画像快照，返回 payload（可能是旧快照）。

    路径从便宜到贵：
    1. 关停 / 空 code → None；
    2. 有未过期且非 force 的快照 → 直接返回 payload（零外部请求）；
    3. 命中负缓存 → None（防反复冷开白等超时）；
    4. 单只拉取 MCP → 落库/更新 → 返回；失败 → 负缓存 + 若有旧快照则返回旧快照。

    ``None`` 只表示「本函数没拿到新数据」，**不是错误**：调用方照常走本地字段降级。
    """
    code = (mgr_code or '').strip()
    if not code or not enabled() or not name:  # 空 code / 关停 / 无姓名都直接降级
        return None

    cached = _load_cache(db, code)
    fresh = _fresh_payload(cached, force)
    if fresh is not None:
        return fresh
    if _is_negative(code):
        return _old_payload(cached)

    with _LOCK:
        cached = _load_cache(db, code)  # 抢锁期间可能已被别的请求拉好，复查
        fresh = _fresh_payload(cached, force)
        if fresh is not None:
            return fresh

        _throttle()
        payload = _fetch_from_mcp(name, company)
        if payload is None:
            _remember_miss(code)
            return _old_payload(cached)

        _upsert(db, code, payload)
        return payload


def _upsert(db: Any, mgr_code: str, payload: Dict[str, Any]) -> None:
    """按 mgr_code upsert 快照；变更检测：HUPDATETIME 未变只更 fetched_at。"""
    from app.domains.funds.models import ManagerProfileCache

    fetched_at = now_shanghai()
    upstream = payload.get('upstream_updated_at')
    try:
        row = db.query(ManagerProfileCache).filter(ManagerProfileCache.mgr_code == mgr_code).first()
        if row is not None and upstream and row.upstream_updated_at == upstream:
            # 上游内容未变：只更新抓取时刻，payload 原样保留（省 jsons 重写与下游抖动）。
            row.fetched_at = fetched_at
        elif row is not None:
            row.payload_json = payload
            row.fetched_at = fetched_at
            row.upstream_updated_at = upstream
            row.status = 'ok'
        else:
            db.add(
                ManagerProfileCache(
                    mgr_code=mgr_code,
                    payload_json=payload,
                    fetched_at=fetched_at,
                    upstream_updated_at=upstream,
                    source='seefundgo',
                    status='ok',
                )
            )
        db.commit()
    except Exception as e:  # noqa: BLE001 - 写库失败回滚，不让详情页 500
        db.rollback()
        logger.warning(f'经理画像快照写库失败 {mgr_code}: {e}')


__all__ = ['ensure_profile', 'enabled', 'reset_state']
