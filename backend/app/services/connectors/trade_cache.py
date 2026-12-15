# -*- coding: utf-8 -*-
"""``connector_trade_cache`` 的唯一读写方（批量读 + 批量写，独立短事务）。

缓存失败不阻断取数主链路：读失败按无缓存、写失败只 warning（与 ``mcp/call_log``
同口径）——缓存是加速器，不是事实来源。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, Iterable, List

from loguru import logger
from sqlalchemy.exc import IntegrityError

from app.core.db_factory import user_session_factory
from app.core.time_utils import now_shanghai
from app.models.connector_trade_cache import ConnectorTradeCache


def _naive_now() -> datetime:
    return now_shanghai().replace(tzinfo=None)


def load_many(user_id: int, provider: str, trade_ids: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """批量读缓存：返回 ``{trade_id: {'detail': dict|None, 'error': str, 'fetched_at': datetime}}``。"""
    ids = [str(tid) for tid in trade_ids if tid]
    if not ids:
        return {}
    db = user_session_factory()()
    try:
        rows = (
            db.query(ConnectorTradeCache.trade_id, ConnectorTradeCache.payload_json, ConnectorTradeCache.fetched_at)
            .filter(
                ConnectorTradeCache.user_id == user_id,
                ConnectorTradeCache.provider == provider,
                ConnectorTradeCache.trade_id.in_(ids),
            )
            .all()
        )
    except Exception as exc:  # noqa: BLE001 — 缓存读失败不阻断取数
        logger.warning(f'连接器详情缓存读取失败（按无缓存处理）：{type(exc).__name__}')
        return {}
    finally:
        db.close()
    out: Dict[str, Dict[str, Any]] = {}
    for trade_id, payload_json, fetched_at in rows:
        try:
            payload = json.loads(payload_json)
        except (TypeError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        out[str(trade_id)] = {
            'detail': payload.get('detail'),
            'error': str(payload.get('error') or ''),
            'fetched_at': fetched_at,
        }
    return out


def save_many(user_id: int, provider: str, entries: List[Dict[str, Any]]) -> int:
    """批量写缓存（同键覆盖）；返回写入条数。永不抛异常。"""
    items = [e for e in entries if e.get('trade_id')]
    if not items:
        return 0
    now = _naive_now()
    db = user_session_factory()()
    try:
        for item in items:
            trade_id = str(item['trade_id'])
            payload_json = json.dumps(
                {'detail': item.get('detail'), 'error': str(item.get('error') or '')},
                ensure_ascii=False,
                separators=(',', ':'),
            )
            row = (
                db.query(ConnectorTradeCache)
                .filter(
                    ConnectorTradeCache.user_id == user_id,
                    ConnectorTradeCache.provider == provider,
                    ConnectorTradeCache.trade_id == trade_id,
                )
                .first()
            )
            if row is None:
                db.add(
                    ConnectorTradeCache(
                        user_id=user_id,
                        provider=provider,
                        trade_id=trade_id,
                        trade_type=str(item.get('trade_type') or ''),
                        payload_json=payload_json,
                        fetched_at=now,
                    )
                )
            else:
                row.payload_json = payload_json
                row.trade_type = str(item.get('trade_type') or row.trade_type or '')
                row.fetched_at = now
        db.commit()
        return len(items)
    except IntegrityError:
        # 并发写同键（两个预览请求同时拉同一笔）：回滚后逐条重试即可，下一次读取已能命中
        db.rollback()
        logger.info('连接器详情缓存并发写入冲突，本次跳过落盘')
        return 0
    except Exception as exc:  # noqa: BLE001 — 缓存写失败不阻断取数
        db.rollback()
        logger.warning(f'连接器详情缓存写入失败（已忽略）：{type(exc).__name__}')
        return 0
    finally:
        db.close()
