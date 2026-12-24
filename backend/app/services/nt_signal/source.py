# -*- coding: utf-8 -*-
"""fundfof 国家队宽基申赎 dashboard 的**后端代理**（订阅扫描用）。

与前端 `utils/fundfofSources.ts` 直调的是同一个接口
`GET https://www.fundfof.com/api/market/national-team/dashboard`，但本模块在后端
为定时任务提供数据——浏览器 CORS 与后端无关，后端直连即可（与 `fundfof_crowding`
同款临时外部源）。

合规与风险（诚实交代，与 fundfof_crowding 同源同纪律）：
  · 该接口为对方自家服务，**未授权**使用；对方随时可能加签名 / 限流 / 改结构 / 封 IP。
  · 故本模块只做「低频（每家庭扫描共用一次拉取）+ 磁盘缓存 + 失败静默降级」，
    绝不重试轰炸、绝不绕过鉴权。
  · 仅供个人自用验证；对外形态必须换成自有或授权数据源。

开关：`NT_SIGNAL_ENABLED`（默认**开启**；显式置 0/false/no/off 才关）。与
    `fundfof_crowding` 默认关不同——本功能是用户主动订阅的信号源，默认要可用；
    但保留一键关停能力以应其对端变更 / 本仓策略调整。

缓存：经 `resolve_cache_subdir('nt_signal')` 调用期解析（#1531/1537/1539 约定），
    TTL 6h（日频数据，T+1 收盘后生成），失败时用任意旧缓存降级，不让扫描空跑。
"""

from __future__ import annotations

import datetime
import json
import os
from typing import Any, Dict, Optional

from loguru import logger

from app.core.cache import resolve_cache_subdir

try:
    import requests

    HAS_REQUESTS = True
except Exception as e:  # noqa: BLE001
    HAS_REQUESTS = False
    logger.warning(f'nt_signal 外部源依赖 requests 缺失，将跳过: {e}')

BASE = 'https://www.fundfof.com'
DASHBOARD_PATH = '/api/market/national-team/dashboard'
TIMEOUT = 20
CACHE_TTL_HOURS = 6
CACHE_FILE = 'dashboard.json'
_TRUTHY_OFF = {'0', 'false', 'no', 'off'}
_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36'


def enabled() -> bool:
    """开关：默认开启，显式置 0/false/no/off 才关（黑名单，空值不改变默认）。"""
    return os.getenv('NT_SIGNAL_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def cache_dir() -> str:
    """调用期解析缓存目录（勿退回模块级常量，见模块 docstring）。"""
    return str(resolve_cache_subdir('nt_signal'))


def _cache_path() -> str:
    return os.path.join(cache_dir(), CACHE_FILE)


def _read_cache(max_age_hours: Optional[float] = CACHE_TTL_HOURS) -> Optional[Dict[str, Any]]:
    path = _cache_path()
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding='utf-8') as fh:
            payload = json.load(fh)
        ts = payload.get('_cached_at')
        if max_age_hours is not None and ts:
            age = (datetime.datetime.now() - datetime.datetime.fromisoformat(ts)).total_seconds() / 3600
            if age > max_age_hours:
                return None
        data = payload.get('data')
        return data if isinstance(data, dict) and data.get('dates') else None
    except Exception as e:  # noqa: BLE001
        logger.debug(f'  [nt_signal] 缓存读取失败: {str(e)[:80]}')
        return None


def _write_cache(data: Dict[str, Any]) -> None:
    try:
        os.makedirs(cache_dir(), exist_ok=True)
        body = {'data': data, '_cached_at': datetime.datetime.now().isoformat()}
        with open(_cache_path(), 'w', encoding='utf-8') as fh:
            json.dump(body, fh, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        logger.debug(f'  [nt_signal] 缓存写入失败（不影响主链路）: {str(e)[:80]}')


def _valid(data: Any) -> bool:
    """契约校验：dates / series / categories / composite 齐备才认。"""
    return bool(
        isinstance(data, dict)
        and isinstance(data.get('dates'), list)
        and data['dates']
        and isinstance(data.get('series'), dict)
        and isinstance(data.get('categories'), list)
        and isinstance(data.get('composite'), list)
    )


def read_cached_dashboard() -> Optional[Dict[str, Any]]:
    """只读磁盘缓存（任何年龄），**绝不回源第三方**。

    与 fetch_dashboard 的区别：不拉网络、不写缓存——探市概览是首屏，
    不为一张锚点卡承担外部慢请求；缓存缺失（job 没跑过）返回 None，
    由端点转 data=null 空态。
    """
    return _read_cache(max_age_hours=None)


def fetch_dashboard(force: bool = False) -> Optional[Dict[str, Any]]:
    """取 dashboard（优先缓存，失败降级为任意旧缓存；不可用返回 None，绝不抛）。

    Returns:
        dashboard 原始 dict（含 dates / categories / series / composite / latest_day）；
        关闭 / 依赖缺失 / 接口与缓存都不可用时返回 None，由 job 记一次 skipped。
    """
    if not enabled() or not HAS_REQUESTS:
        return None
    if not force:
        cached = _read_cache()
        if cached:
            return cached
    try:
        resp = requests.get(
            BASE + DASHBOARD_PATH,
            headers={'User-Agent': _UA, 'Referer': BASE + '/', 'Accept': 'application/json, */*'},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception as e:  # noqa: BLE001
        logger.warning(f'  [nt_signal] dashboard 不可达（降级旧缓存）: {str(e)[:100]}')
        return _read_cache(max_age_hours=None)
    data = payload.get('data') if isinstance(payload, dict) else None
    if not payload.get('success') or not _valid(data):
        logger.warning(f'  [nt_signal] dashboard 结构异常（降级旧缓存）: {str(payload)[:120]}')
        return _read_cache(max_age_hours=None)
    _write_cache(data)
    return data
