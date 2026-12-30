# -*- coding: utf-8 -*-
"""银行理财全市场目录搜索 —— 聚合搜索 Provider 适配层（#3407 / #3410）。

## 职责边界

本模块只做一件事：把「聚合搜索契约 ``(db, q) -> list``」接到
:mod:`app.services.bank.bank_wealth_store` 的本地目录上。上游调用、落库、字段映射全在 store，
这里不碰 SQL 也不解析上游报文 —— 两份实现必然漂移。

## 搜索顺序（成本决定）

1. **本地目录**（``search_local``）：11.4 万只产品已在库里，这是 99% 的命中路径，零成本；
2. **定向补拉**（``sync_keyword``）：本地零命中且该关键词**24 小时内没拉过**时，打一次上游
   并落库；之后同一关键词永久走本地；
3. **放弃**：关键词拉过仍无结果（上游确实没有这个产品），或上游刚失败过（60s 负缓存）。

## 为什么不再做「本地基金已命中就跳过」

一期（#3416）用 ``_local_fund_hit`` 拦「用户其实在搜基金」的场景，因为那时每次搜索都直接
打上游、每次 0.1 分。现在本地目录是零成本的 SQL 查询，多查一次不花钱，反而可能命中
「同名理财」。判据随成本结构一起删掉，不留无意义的短路。

## 事务纪律（关键）

``db`` 是**请求会话**。本地零命中时我们会在请求内打上游（秒级），若此时读快照还在，
随后的 upsert 要把过期快照升级为写锁，SQLite 直接 ``database is locked``
（``core/retry.py`` 模块头记录了同一条坑）。故写库前显式 ``db.rollback()`` 放弃读快照。
"""

import threading
import time
from typing import Any, Dict, List

from loguru import logger
from sqlalchemy.orm import Session

from app.services.bank import bank_wealth_store as store

#: 已拉取关键词的记忆窗口：同一关键词一天内只打一次上游（0.1 分/次，别为「搜不到的词」反复付费）
_FETCHED_TTL = 24 * 3600
#: 上游失败后的静默窗口：避免上游故障时每次搜索都等一次超时
_FAIL_TTL = 60
#: 关键词记忆上限（进程级，重启即失效 —— 但那时目录已落库，走本地路径）
_FETCHED_MAX = 2000

_lock = threading.Lock()
_fetched: Dict[str, float] = {}
_fail_ts = 0.0


def reset_state() -> None:
    """清空进程级记忆（测试用；生产不调用）。"""
    global _fail_ts
    with _lock:
        _fetched.clear()
        _fail_ts = 0.0


def is_available() -> bool:
    """金牛凭据是否已配置（未配置时本搜索源静默缺席，不是故障）。"""
    return store.is_available()


def search_catalog_provider(db: Session, q: str) -> List[Dict[str, Any]]:
    """聚合搜索 Provider 入口（``asset_search.SEARCH_PROVIDERS`` 契约）。"""
    if not is_available():
        return []
    kw = (q or '').strip()
    if len(kw) < 2:
        # 单字符命中面过宽（「利」「鑫」能匹配上万只），既没意义也浪费一次调用
        return []

    local = store.search_local(db, kw)
    if local:
        return local
    if _already_fetched(kw) or _in_fail_window():
        return []

    # 放弃请求读快照：WAL 下读快照不能升级为写锁，带着它 upsert 必 locked（见模块 docstring）
    db.rollback()
    try:
        store.sync_keyword(db, kw)
    except Exception as e:  # noqa: BLE001 - 目录是可选增强，失败只降级不阻断搜索
        _mark_failure()
        logger.warning(f'银行理财目录定向补拉失败（负缓存 {_FAIL_TTL}s）: {e}')
        return []

    _mark_fetched(kw)
    return store.search_local(db, kw)


def _already_fetched(keyword: str) -> bool:
    with _lock:
        ts = _fetched.get(keyword)
        if ts is None:
            return False
        if time.time() - ts > _FETCHED_TTL:
            _fetched.pop(keyword, None)
            return False
        return True


def _mark_fetched(keyword: str) -> None:
    with _lock:
        if len(_fetched) >= _FETCHED_MAX:
            # 简单淘汰：丢最早写入的一批（关键词没有访问频次统计，LRU 不值当）
            for key in list(_fetched)[: _FETCHED_MAX // 5]:
                _fetched.pop(key, None)
        _fetched[keyword] = time.time()


def _in_fail_window() -> bool:
    with _lock:
        return bool(_fail_ts) and time.time() - _fail_ts < _FAIL_TTL


def _mark_failure() -> None:
    global _fail_ts
    with _lock:
        _fail_ts = time.time()
