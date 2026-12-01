# -*- coding: utf-8 -*-
"""策略引擎接口（#2224 框架 / #2225 诊断 + 行为反推）。

除 `POST /reminders/refresh/` 外**只读**，不写库——该端点写的是 #2236 的站内通知表，
不在此处另建存储。

视图层职责边界（AGENTS.md 视图层厚度守卫）
    视图只做：入参解析 → 归属校验 → 调服务 → 组响应。
    业务编排全在 `services/strategy_engine/`，本文件不写 ORM 查询、不做事务。

合规
    接口只返回「规则触发」的客观陈述（趋势成立 / 走弱 / 结束），
    不含任何买入卖出建议。前端与文档站措辞须与此保持一致。
"""

from apiflask import APIBlueprint
from flask import jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.services.strategy_engine import allocation as allocation_service
from app.services.strategy_engine import allocation_reminders as reminder_service
from app.services.strategy_engine import signal_alerts
from app.services.strategy_engine import signal_state
from app.services.strategy_engine.data_provider import DataProvider
from app.services.strategy_engine.diagnosis import (
    behavior_profiles,
    diagnose_holdings,
    diagnose_symbol,
    list_strategies,
)

strategy_engine_bp = APIBlueprint('strategy_engine', __name__, url_prefix='/api/strategy/engine')


@strategy_engine_bp.get('/strategies/')
def list_engine_strategies():
    """当前数据条件下可运行的策略及其元信息（供策略卡片使用）。"""
    return jsonify({'data': list_strategies(), 'message': 'ok'})


@strategy_engine_bp.get('/diagnosis/')
def get_holdings_diagnosis():
    """持仓诊断（只读，实时计算，不落库）。

    query: strategy=xxx 指定策略（可重复）；symbol=xxx 只看单个标的。

    响应里每个 signal 带 `state_since`（该状态自哪天起，来自状态快照）；没有快照
    记录时为 `null`——前端约定 null 不渲染该句，不猜一个起始日出来。
    """
    family_id = get_family_id()
    codes = request.args.getlist('strategy') or None
    symbol = request.args.get('symbol')
    with get_db() as db:
        provider = DataProvider(db)
        if symbol:
            data = diagnose_symbol(provider, symbol=symbol, strategy_codes=codes)
        else:
            data = diagnose_holdings(provider, family_id, strategy_codes=codes)
        # P1-2：把快照的 changed_on 注入响应（只读一次批量查，不写库）
        data = signal_state.attach_state_since(db, family_id, data)
    return jsonify({'data': data, 'message': 'ok'})


@strategy_engine_bp.get('/behavior/')
def get_behavior_profile():
    """行为反推：用真实流水 + 净值算用户**实际**的交易风格与其代价（#2225）。

    只陈述用户自己的历史事实，不对未来给出倾向性意见。
    """
    family_id = get_family_id()
    symbols = request.args.getlist('symbol') or None
    with get_db() as db:
        data = behavior_profiles(DataProvider(db), family_id, symbols=symbols)
    return jsonify({'data': data, 'message': 'ok'})


@strategy_engine_bp.post('/reminders/refresh/')
def refresh_reminders():
    """跑一次提醒扫描，把越线的配比与策略状态跃迁写成站内通知（#2237 / #2225 P1）。

    query:
        threshold: 偏离阈值（百分点，默认 5）。**只作用于配比段**，信号段不吃阈值。

    响应三键：
        `created` = `allocation_created + signal_created`（向后兼容：老调用方读 `created`
        仍得总数），两个分项各自独立，互不串味。

    为什么是 POST 而不是「查列表时顺带生成」：写操作不该藏在 GET 里——
    GET 会被预取/缓存/重试，把副作用放在 GET 上迟早会写出意料之外的消息。
    幂等由 `dedup_key`（含日期）保证，重复调用不会刷屏。

    代价须知：这个按钮以前只扫配比（几次聚合查询），现在多跑一遍全持仓诊断。
    它是**用户显式点击**的低频操作，不要把它挪进任何 GET 或页面挂载逻辑。
    """
    raw = request.args.get('threshold', type=float)
    threshold = allocation_service.DEFAULT_THRESHOLD_PCT if raw is None else min(max(raw, 0.0), 100.0)
    family_id = get_family_id()
    with get_db() as db:
        allocation_created = reminder_service.refresh_reminders(db, family_id, threshold_pct=threshold)
        # 信号段与配比段同一事务：任一失败整体回滚，由请求收尾统一 commit
        signal_created = signal_alerts.refresh_signal_alerts(db, family_id)['created']
        return jsonify(
            {
                'data': {
                    'created': allocation_created + signal_created,
                    'allocation_created': allocation_created,
                    'signal_created': signal_created,
                },
                'message': 'ok',
            }
        )
