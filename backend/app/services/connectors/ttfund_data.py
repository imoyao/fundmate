# -*- coding: utf-8 -*-
"""天天基金上游只读取数（``TRADE_QUERY`` / ``ACCOUNT_HOLDING`` 数据层）。

与 ``ttfund.py`` 的分工：适配器负责凭据、能力门禁与通用 invoke；本模块只写
「怎么把这些 Skill 拉下来变成结构化记录」，不碰导入预览行（映射在
``services/importer/connector_flow.py``，避免数据层依赖导入编排层）。

实测约束（2026-12-15，见 docs/dev/unified-connectors-and-import.md §2.3e）：
- ``trade_list`` 单次最多 500 条（BFF 自动分页）；全历史 2022-08 至今 446 条，
  超过 500 时按日期二分，直到每段 ≤ 500；
- ``trade_detail``：fund 详情结构化可用；hqb 仅每日分红（743）带 ``workDay``
  可取且按子基金给 ``dividendLines``；hqb 其余业务类型上游固定返回
  「网络不给力，请稍后重试」；tg 投顾详情不可用（调用方在分流阶段显式排除）；
- 配额约 300 次/天（会员 500）：详情必须缓存（``trade_cache``）并按批续拉。
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

from app.core.time_utils import now_shanghai
from app.services.connectors import trade_cache
from app.services.connectors.errors import ConnectorAuthError, ConnectorError

PAGE_SIZE = 500
#: 全历史默认起点（实测账户首笔 2022-08-04；留足余量覆盖更早开户的账户）
EARLIEST_DATE = '2015-01-01'
#: 单次预览最多新拉多少条详情（缓存命中的不算）；批次用完后再次预览继续拉
DETAIL_BATCH_LIMIT = 120
#: 详情并发度（实测 4 并发易撞上游 429 限流，且限流会被全局 retry 重放成假 401；
#: 降到 2 + ttskill 层 429 重新签名退避重试，兼顾速度与稳定性）。SQLite 写入批次末统一落盘。
DETAIL_FETCH_WORKERS = 2
#: 详情失败（如偶发网络不给力）的负缓存 TTL，避免每次预览重复撞同一个失败
DETAIL_ERROR_TTL_HOURS = 6
#: 单次 trade_list 区间二分的递归上限（防劣化数据导致无限拆分）
MAX_CHUNKS = 64


def _naive_now() -> datetime:
    return now_shanghai().replace(tzinfo=None)


# ── 交易列表 ──
def _list_once(
    connector: Any,
    user_id: int,
    *,
    start_date: str,
    end_date: str,
    trade_type: str,
) -> Tuple[List[Dict[str, Any]], int]:
    body = {
        'tradeType': trade_type,
        'dateType': '7',
        'startDate': start_date,
        'endDate': end_date,
        'pageSize': PAGE_SIZE,
    }
    result = connector.invoke(user_id, 'TRADE_QUERY', 'trade_list', fields={'body': body})
    block = result.get('trade_list_result')
    if not isinstance(block, dict):
        error = result.get('firstError') or '上游交易列表返回格式异常'
        raise ConnectorError(f'拉取交易流水失败：{error}', provider=getattr(connector, 'provider', ''))
    trades = [item for item in (block.get('trades') or []) if isinstance(item, dict)]
    try:
        total = int(block.get('totalCount') or len(trades))
    except (TypeError, ValueError):
        total = len(trades)
    return trades, total


def _day_range(start: str, end: str) -> Tuple[str, str]:
    """校验/规整 yyyy-MM-dd；非法输入回退最早起点/今天。"""
    today = now_shanghai().date().isoformat()

    def _norm(value: str, fallback: str) -> str:
        text = str(value or '').strip()
        try:
            return datetime.strptime(text[:10], '%Y-%m-%d').date().isoformat()
        except ValueError:
            return fallback

    start_day = _norm(start, EARLIEST_DATE)
    end_day = _norm(end, today)
    if start_day > end_day:
        start_day, end_day = end_day, start_day
    return start_day, end_day


def _mid_day(start: str, end: str) -> Optional[str]:
    if start >= end:
        return None
    first = datetime.strptime(start, '%Y-%m-%d').date()
    last = datetime.strptime(end, '%Y-%m-%d').date()
    span = (last - first).days
    if span <= 0:
        return None
    mid = first + timedelta(days=span // 2)
    return mid.isoformat()


def fetch_trades(
    connector: Any,
    user_id: int,
    *,
    start_date: str = EARLIEST_DATE,
    end_date: str = '',
    trade_type: str = 'all',
) -> List[Dict[str, Any]]:
    """拉区间内全部交易列表（超过单次 500 条按日期二分合并，按 (tradeType, tradeId) 去重）。"""
    start_day, end_day = _day_range(start_date, end_date)
    state = {'chunks': 0}
    merged: List[Dict[str, Any]] = []
    seen: set[Tuple[str, str]] = set()

    def _collect(lo: str, hi: str) -> None:
        if state['chunks'] >= MAX_CHUNKS:
            logger.warning('天天基金流水区间拆分达到上限 {} 段，后续区间未拉取', MAX_CHUNKS)
            return
        state['chunks'] += 1
        trades, total = _list_once(connector, user_id, start_date=lo, end_date=hi, trade_type=trade_type)
        if total > len(trades) and lo < hi:
            mid = _mid_day(lo, hi)
            if mid is not None:
                _collect(lo, mid)
                _collect(mid, hi)
                return
        if total > len(trades):
            logger.warning('天天基金单日交易 {}, 条超过单次上限 {}, 当前仅取前 {} 条', lo, total, len(trades))
        for item in trades:
            key = (str(item.get('tradeType') or ''), str(item.get('tradeId') or ''))
            if not key[1] or key in seen:
                continue
            seen.add(key)
            merged.append(item)

    _collect(start_day, end_day)
    return merged


# ── 交易详情 ──
def detail_body(trade: Dict[str, Any]) -> Dict[str, Any]:
    """构造 ``trade_detail`` 请求体：hqb 必须带 workDay（= tradeTime 日期）。"""
    trade_type = str(trade.get('tradeType') or '')
    body: Dict[str, Any] = {
        'tradeType': trade_type,
        'tradeId': str(trade.get('tradeId') or ''),
    }
    if trade_type == 'hqb':
        body['workDay'] = str(trade.get('tradeTime') or '')[:10]
    return body


def fetch_detail_once(connector: Any, user_id: int, trade: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    """单笔详情（不走缓存）：成功返回 ``(detail, '')``，业务失败返回 ``(None, 错误文案)``。"""
    trade_type = str(trade.get('tradeType') or '')
    if trade_type == 'tg':
        return None, '投顾交易详情上游暂不支持'
    result = connector.invoke(
        user_id,
        'TRADE_QUERY',
        'trade_detail',
        fields={'body': detail_body(trade)},
    )
    detail = result.get('trade_detail_result')
    if isinstance(detail, dict):
        return detail, ''
    error = str(result.get('firstError') or '上游未返回交易详情').strip()
    return None, error or '上游未返回交易详情'


def refresh_detail(connector: Any, user_id: int, trade: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    """手动重拉单笔详情（绕过缓存）：成功覆盖错误缓存，失败保留原缓存不动。

    与 ``load_details`` 的区别是**显式点名某一笔**：用户在「无法导入」抽屉里
    点「重新拉取这条」时调用。直接走 ``fetch_detail_once`` 不看缓存，成功后用
    ``save_many`` 同键覆盖（旧的错误条目被换成真实详情），下一次预览即能映射；
    失败则一个字节都不写，保留原负缓存的 TTL 语义，不做无意义的重试。

    返回 ``(detail, '')`` 成功 / ``(None, 错误文案)`` 业务失败。认证失效等
    ``ConnectorError`` 原样上抛，由视图层映射成可重新授权的 HTTP 状态。
    """
    detail, error = fetch_detail_once(connector, user_id, trade)
    trade_id = str(trade.get('tradeId') or '')
    if detail is not None and trade_id:
        trade_cache.save_many(
            user_id,
            str(getattr(connector, 'provider', '')),
            [
                {
                    'trade_id': trade_id,
                    'trade_type': str(trade.get('tradeType') or ''),
                    'detail': detail,
                    'error': '',
                }
            ],
        )
    return detail, error


def _cache_usable(entry: Dict[str, Any], *, now: datetime) -> bool:
    if isinstance(entry.get('detail'), dict):
        return True
    fetched_at = entry.get('fetched_at')
    if not entry.get('error') or not isinstance(fetched_at, datetime):
        return False
    return fetched_at > now - timedelta(hours=DETAIL_ERROR_TTL_HOURS)


def load_details(
    connector: Any,
    user_id: int,
    trades: List[Dict[str, Any]],
    *,
    limit: Optional[int] = None,
    max_workers: Optional[int] = None,
    progress_cb: Optional[Any] = None,
) -> Dict[str, Any]:
    """批量取详情：先读缓存，仅对缺失/过期条目按批次新拉（默认最多 ``limit`` 条）。

    返回 ``{'details': {trade_id: dict}, 'errors': {trade_id: msg}, 'pending': int,
    'fetched': int}``；``pending`` 是本批因批次上限暂未拉取、且无可用缓存的条数
    （用户稍后再次预览即可利用缓存续拉）。
    """
    effective_limit = DETAIL_BATCH_LIMIT if limit is None else int(limit)
    effective_workers = DETAIL_FETCH_WORKERS if max_workers is None else int(max_workers)
    provider = str(getattr(connector, 'provider', ''))
    now = _naive_now()
    ids = [str(t.get('tradeId') or '') for t in trades if t.get('tradeId')]
    cached = trade_cache.load_many(user_id, provider, ids)

    details: Dict[str, Dict[str, Any]] = {}
    errors: Dict[str, str] = {}
    to_fetch: List[Dict[str, Any]] = []
    pending = 0
    for trade in trades:
        trade_id = str(trade.get('tradeId') or '')
        if not trade_id:
            continue
        entry = cached.get(trade_id)
        if entry is not None and _cache_usable(entry, now=now):
            if isinstance(entry.get('detail'), dict):
                details[trade_id] = entry['detail']
            else:
                errors[trade_id] = str(entry.get('error') or '上游未返回交易详情')
            continue
        if len(to_fetch) < max(0, effective_limit):
            to_fetch.append(trade)
        else:
            pending += 1

    fetched = 0
    new_entries: List[Dict[str, Any]] = []
    if to_fetch:
        fetched = _fetch_batch(
            connector,
            user_id,
            to_fetch,
            max_workers=effective_workers,
            details=details,
            errors=errors,
            progress_cb=progress_cb,
        )
        for trade in to_fetch:
            trade_id = str(trade.get('tradeId') or '')
            new_entries.append(
                {
                    'trade_id': trade_id,
                    'trade_type': str(trade.get('tradeType') or ''),
                    'detail': details.get(trade_id),
                    'error': errors.get(trade_id, ''),
                }
            )
        trade_cache.save_many(user_id, provider, new_entries)

    return {'details': details, 'errors': errors, 'pending': pending, 'fetched': fetched}


def _fetch_one(connector: Any, user_id: int, trade: Dict[str, Any]) -> Tuple[str, Optional[Dict[str, Any]], str]:
    trade_id = str(trade.get('tradeId') or '')
    try:
        detail, error = fetch_detail_once(connector, user_id, trade)
    except ConnectorAuthError:
        raise
    except ConnectorError as exc:
        return trade_id, None, exc.user_message
    except Exception as exc:  # noqa: BLE001 — 单笔异常不应炸掉整批，但要带原因标错
        logger.warning('拉取天天基金交易详情异常（{}）：{}', trade_id, type(exc).__name__)
        return trade_id, None, '上游交易详情请求失败'
    return trade_id, detail, error


def _fetch_batch(
    connector: Any,
    user_id: int,
    trades: List[Dict[str, Any]],
    *,
    max_workers: int,
    details: Dict[str, Dict[str, Any]],
    errors: Dict[str, str],
    progress_cb: Optional[Any] = None,
) -> int:
    workers = max(1, min(int(max_workers or 1), len(trades)))
    results: List[Tuple[str, Optional[Dict[str, Any]], str]] = []
    if workers <= 1:
        for trade in trades:
            results.append(_fetch_one(connector, user_id, trade))
            if progress_cb:
                progress_cb(len(results), len(trades))
    else:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='ttfund-detail') as pool:
            futures = [pool.submit(_fetch_one, connector, user_id, trade) for trade in trades]
            for future in futures:
                try:
                    results.append(future.result())
                    if progress_cb:
                        progress_cb(len(results), len(trades))
                except ConnectorAuthError:
                    raise
    for trade_id, detail, error in results:
        if detail is not None:
            details[trade_id] = detail
        else:
            errors[trade_id] = error or '上游未返回交易详情'
    return len(trades)


# ── 持仓（对账/展示）──
def fetch_holding_total(connector: Any, user_id: int) -> Dict[str, Any]:
    """账户总资产分项：``{total, fund, tg, hqb, ...}``（字符串金额，元）。"""
    result = connector.invoke(user_id, 'ACCOUNT_HOLDING', 'holding_total')
    block = result.get('holding_total_result')
    if not isinstance(block, dict):
        error = result.get('firstError') or '上游持仓总览返回格式异常'
        raise ConnectorError(f'拉取持仓总览失败：{error}', provider=getattr(connector, 'provider', ''))
    return block


def fetch_holding_list(connector: Any, user_id: int) -> List[Dict[str, Any]]:
    """持仓明细（仅有 市值/收益/代码/名称，无份额与成本 → 只能对账展示）。"""
    result = connector.invoke(user_id, 'ACCOUNT_HOLDING', 'holding_list')
    block = result.get('holding_list_result')
    if not isinstance(block, list):
        error = result.get('firstError') or '上游持仓列表返回格式异常'
        raise ConnectorError(f'拉取持仓明细失败：{error}', provider=getattr(connector, 'provider', ''))
    return [item for item in block if isinstance(item, dict)]


def sleep_between_calls(seconds: float) -> None:
    """测试/调试辅助：调用方可选地节流（生产默认不 sleep，靠缓存控制次数）。"""
    if seconds > 0:
        time.sleep(seconds)
