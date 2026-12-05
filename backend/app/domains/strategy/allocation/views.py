# -*- coding: utf-8 -*-
"""目标配比 API（#2237）。

端点（一律尾斜杠，见 `docs/spec/conventions.md` §2.2）：

- ``GET    /api/strategy/allocation/``  当前占比 vs 目标占比（含偏离与越线判定）
- ``PUT    /api/strategy/allocation/``  整体覆盖式保存目标配比
- ``DELETE /api/strategy/allocation/``  清空目标配比

三个端点都接受 ``?portfolio_id=``：缺省 / ``0`` = 家庭默认档，正整数 = 该组合自己的
一套目标。**两档互不可见**（组合档不继承家庭档），读写都只碰所请求的那一档。

视图只做参数校验与编排，市值与占比口径全在 `services/strategy_engine/allocation.py`。

**本文件不产生提醒**：生成提醒是 `POST /api/strategy/engine/reminders/refresh/`
（策略引擎视图）。查询与写入分离，避免「看一眼配比」就顺手往消息表里写东西。
"""

from typing import Optional

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.core.validation import parse_body
from app.domains.strategy.allocation.schemas import AllocationUpdate
from app.services.strategy_engine import allocation as allocation_service

allocation_bp = APIBlueprint('allocation', __name__, url_prefix='/api/strategy/allocation')


def _threshold_arg() -> float:
    """偏离阈值（百分点，0~100）。用户可临时调宽/收窄来看不同容忍带下的结果。"""
    raw = request.args.get('threshold', type=float)
    if raw is None:
        return allocation_service.DEFAULT_THRESHOLD_PCT
    return min(max(raw, 0.0), 100.0)


def _portfolio_arg() -> Optional[int]:
    """组合作用域：缺省 / 0 = 家庭默认档；负数与非整数一律按家庭档处理。

    「组合是否存在 / 是否本家庭」不在这里查——那需要 ORM 查询，属服务层职责。
    服务层经 `filter_positions_by_scope` 抛 ``ValueError``，本文件统一转 404。
    """
    raw = request.args.get('portfolio_id', type=int)
    if raw is None or raw <= 0:
        return None
    return raw


def _not_found(exc: ValueError):
    """组合不存在 / 非本家庭 → 404（与组合详情页同一响应口径）。"""
    abort(404, description=str(exc))


@allocation_bp.get('/')
def get_allocation():
    """当前占比 vs 目标占比。

    query:
        threshold: 偏离阈值（百分点，默认 5）。
        portfolio_id: 组合 id；缺省 = 家庭默认档。

    未设目标的标的 `target_pct` / `deviation_pct` 为 null 且不参与越线判定——
    「没定规矩」不该被判成「违反规矩」。
    """
    portfolio_id = _portfolio_arg()
    with get_db() as db:
        try:
            data = allocation_service.compute_deviation(
                db,
                get_family_id(),
                threshold_pct=_threshold_arg(),
                portfolio_id=portfolio_id,
            )
        except ValueError as exc:
            _not_found(exc)
            raise  # pragma: no cover - abort 已抛，此行只为类型收窄
        return jsonify({'data': data, 'message': 'ok'})


@allocation_bp.put('/')
def put_allocation():
    """整体覆盖式保存目标配比（**只覆盖所请求的作用域**）。

    提交列表即该作用域的最终状态，未提交的历史目标会被移除；空列表等价清空该档。
    保存后回读偏离，让用户立刻看到「按这个目标现在是什么情况」。
    """
    portfolio_id = _portfolio_arg()
    payload: AllocationUpdate = parse_body(AllocationUpdate)
    with get_db() as db:
        family_id = get_family_id()
        try:
            saved = allocation_service.save_targets(
                db,
                family_id,
                [item.model_dump() for item in payload.items],
                portfolio_id=portfolio_id,
            )
            data = allocation_service.compute_deviation(
                db,
                family_id,
                threshold_pct=_threshold_arg(),
                portfolio_id=portfolio_id,
            )
        except ValueError as exc:
            _not_found(exc)
            raise  # pragma: no cover
        data['saved_count'] = saved
        return jsonify({'data': data, 'message': 'ok'})


@allocation_bp.delete('/')
def delete_allocation():
    """清空某一作用域的目标配比。幂等：本来就没设目标也返回 200。"""
    portfolio_id = _portfolio_arg()
    with get_db() as db:
        try:
            cleared = allocation_service.clear_targets(db, get_family_id(), portfolio_id=portfolio_id)
        except ValueError as exc:
            _not_found(exc)
            raise  # pragma: no cover
        return jsonify({'data': {'cleared_count': cleared}, 'message': 'ok'})
