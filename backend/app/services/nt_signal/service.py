# -*- coding: utf-8 -*-
"""国家队信号订阅的**编排层**：家庭配置存取 + 扫描投递。

分层（各司其职，改动一层不必动另两层）：
| 层 | 文件 | 只负责 |
|---|---|---|
| 数据源 | `nt_signal.source` | 代理并缓存 dashboard，失败静默降级 |
| 判据 | `nt_signal.derive` | 配置归一化 + 新异动派生（纯函数，无 DB） |
| 编排 | 本文件 | 家庭隔离、配置 upsert、调 `notification_service.emit_many` |

多租户口径（逐条满足）：
1. 配置表自带 family_id，越权即「不存在」；
2. dashboard 是共享市场数据，不夹带任何用户态过滤（无跨家庭泄漏面）；
3. 通知按家庭投递，dedup_key 带交易日，同家庭同键一天只留一条；
4. 扫描成本 = 1 次 dashboard 拉取（job 层共享）+ 每家庭 1 次配置读 + 1 批通知写。

投递时机：真正的**每日 job**（用户拍板「接后端 + 定时扫描」），不用懒生成——
因为信号源是 T+1 外部数据，用户不打开页面时也要能产出提醒。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.domains.national_team.models import NtSignalSubscription
from app.services.notification import notification_service
from app.services.nt_signal import derive


def _to_csv(values: List[str]) -> str:
    return ','.join(v for v in values if v)


def get_settings(db: Session, family_id: int) -> Dict[str, Any]:
    """读家庭订阅配置；无行返回代码默认值（`is_customized=False`）。"""
    row = db.query(NtSignalSubscription).filter(NtSignalSubscription.family_id == family_id).first()
    defaults = derive.normalize_config(is_enabled=False, levels_raw=None, directions_raw=None, category_ids_raw=None)
    if row is None:
        result = dict(defaults)
        result['is_customized'] = False
        return result
    config = derive.normalize_config(
        is_enabled=bool(row.is_enabled),
        levels_raw=row.levels,
        directions_raw=row.directions,
        category_ids_raw=row.category_ids,
    )
    config['is_customized'] = True
    return config


def update_settings(db: Session, family_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    """全量覆盖家庭订阅配置（upsert）。取值域在 derive.parse_csv 收敛，非法值静默剔除。"""
    levels = _to_csv([lv for lv in payload.get('levels', []) if lv in derive.LEVELS])
    directions = _to_csv([d for d in payload.get('directions', []) if d in derive.DIRECTIONS])
    category_ids = _to_csv([str(c).strip() for c in payload.get('category_ids', []) if str(c).strip()])
    row = db.query(NtSignalSubscription).filter(NtSignalSubscription.family_id == family_id).first()
    if row is None:
        row = NtSignalSubscription(family_id=family_id)
        db.add(row)
    row.is_enabled = bool(payload.get('is_enabled', False))
    row.levels = levels or 'P1,P2'
    row.directions = directions or 'buy,sell'
    row.category_ids = category_ids
    db.flush()
    return get_settings(db, family_id)


def scan_family(
    db: Session,
    family_id: int,
    dashboard: Dict[str, Any],
    run_day: date,
) -> Dict[str, Any]:
    """扫描单个家庭：派生新信号 → 幂等投递 → 推进水印。

    `run_day` 仅用于日志与「不未来」兜底；判重键的日期取 dashboard 的信号日
    （T+1 交易日），故一天同键至多一条。全程只 flush，不 commit——
    由 job 层逐家庭独立提交/回滚，避免一家失败拖垮整批。
    """
    row = db.query(NtSignalSubscription).filter(NtSignalSubscription.family_id == family_id).first()
    if row is None or not row.is_enabled:
        return {'skipped': True, 'created': 0, 'reason': 'not_subscribed'}
    config = derive.normalize_config(
        is_enabled=True,
        levels_raw=row.levels,
        directions_raw=row.directions,
        category_ids_raw=row.category_ids,
    )
    candidates, signal_day = derive.derive_signals(dashboard, config, row.last_scan_day)
    if signal_day is None:
        return {'skipped': True, 'created': 0, 'reason': 'no_new_day'}
    created = notification_service.emit_many(db, family_id, candidates)
    row.last_scan_day = _safe_day(signal_day, fallback=run_day)
    db.flush()
    return {'skipped': False, 'created': created, 'signal_day': signal_day, 'candidates': len(candidates)}


def _safe_day(text: str, fallback: date) -> date:
    try:
        return date.fromisoformat(text[:10])
    except (ValueError, TypeError):
        return fallback
