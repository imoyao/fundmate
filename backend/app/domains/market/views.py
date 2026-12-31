# -*- coding: utf-8 -*-
"""探市（大类资产观察）API 路由（#1436 / #1444 收口实现）。

薄视图：仅做参数解析与信封封装。读库优先 + 兜底回写的编排在
`app.services.market.market_snapshot_store.resolve_overview` 完成（#1460 / #1606）。
"""

from apiflask import APIBlueprint
from flask import jsonify, request

from app.core.database import get_db
from app.core.exceptions import ErrorCode, SBException
from app.services.blackhorse.candidate_service import resolve_blackhorse_candidates
from app.services.fund.fund_leaderboard_service import resolve_fund_pool
from app.services.industry.industry_emotion_service import get_latest_industry_emotion
from app.services.industry.industry_pbroe_service import get_latest_industry_pbroe
from app.services.manager.manager_score_board import DEFAULT_LIMIT, resolve_manager_score_board
from app.services.market.market_history_service import DEFAULT_DAYS, resolve_asset_history
from app.services.market.market_snapshot_store import resolve_overview
from app.services.qiangungun.qiangungun_guide_service import get_latest_industry_score, get_latest_signal
from app.services.qiangungun.qiangungun_stockbond_service import get_latest_stockbond

market_bp = APIBlueprint('market', __name__, url_prefix='/api/market')


@market_bp.get('/overview/', strict_slashes=False)
def get_market_overview():
    """
    获取探市大类资产观察（20 个大类资产当日涨跌 + 相对位置）

    GET /api/market/overview

    Query Parameters:
        force: 是否强制刷新（默认 false）。设 true 会绕过库内快照重新取数。

    Response:
      {"data": {"updated_at": "...", "as_of_note": "...", "groups": [...],
                "unavailable_count": 6, "bond_yield": {...},
                "from_snapshot": true, "snapshot_date": "2026-09-12"},
       "message": "success"}

    不可得资产以 available=false + reason 软占位返回，不抛 500；
    from_snapshot=true 表示响应来自库内日频快照（排障用）。
    """
    force = request.args.get('force', 'false').lower() in ('1', 'true', 'yes')
    data = resolve_overview(force)
    return jsonify({'data': data, 'message': 'success'})


@market_bp.get('/asset/<asset_key>/history/', strict_slashes=False)
def get_market_asset_history(asset_key: str):
    """
    获取单个大类资产的日线历史（探市·资产详情曲线，#1460 P2）

    GET /api/market/asset/<asset_key>/history

    Path Parameters:
        asset_key: 资产键（ASSET_CONFIG.key，如 sh000300 / HSI / .INX）

    Query Parameters:
        days: 回看交易日数（默认 500，范围 10~5000）
        force: 是否强制刷新（默认 false）。true 时绕过 30 分钟序列缓存重新取数

    Response:
      {"data": {"key": "sh000300", "name": "沪深300", "category": "A股",
                "points": [{"date": "2026-10-27", "close": 4123.45}, ...],
                "count": 500, "last_date": "2026-10-27",
                "total_rows": 4102, "expected_latest_date": "2026-10-28",
                "fetched": true, "added": 12, "stale": false, "reason": null},
       "message": "success"}

    首次请求会**按需回填**该资产全历史并落库，之后只补缺失日期（#1460 P2）。
    取数失败但库里有历史时正常返回，stale=true + reason 如实标注；
    既无历史又取数失败返回 503，未知 / 无源资产返回 404。
    单次只回填一个品种：不做「一次请求把 20 个资产全拉一遍」。
    """
    raw_days = request.args.get('days', str(DEFAULT_DAYS))
    try:
        days = int(raw_days)
    except (TypeError, ValueError):
        raise SBException(ErrorCode.INVALID_PARAMS.code, 'days 必须是整数', 400)
    force = request.args.get('force', 'false').lower() in ('1', 'true', 'yes')
    data = resolve_asset_history(asset_key, days=days, force=force)
    return jsonify({'data': data, 'message': 'success'})


@market_bp.get('/industry-pbroe/', strict_slashes=False)
def get_industry_pbroe():
    """行业 PB-ROE 散点矩阵（探市行业比较，#2481）。

    GET /api/market/industry-pbroe

    Response:
      {"data": {"title": "A股行业PB-ROE", "x_label": "ROE(%)", "y_label": "PB",
                "update_time": "2026-10-21",
                "series": [{"industry": "农林牧渔", "roe": 2.71, "pb": 2.4}, ...],
                "collected_at": "2026-10-21", "source": "jiucaishuo_pbroe"},
       "message": "success"}

    读库即回（日频快照由 sync/jobs/industry_pbroe_job.py 写入）；无快照时
    data=null，前端显示「暂无数据」。负 ROE 行业有效，不剔除；
    update_time 为上游数据日期，前端原样标注。
    """
    with get_db() as db:
        data = get_latest_industry_pbroe(db)
    return jsonify({'data': data, 'message': 'success'})


@market_bp.get('/industry-emotion/', strict_slashes=False)
def get_industry_emotion():
    """行业恐贪快照（探市「行业情绪」档，#2479）。

    GET /api/market/industry-emotion

    Response:
      {"data": {"updated_at": "2026-10-21",
                "items": [{"name": "军工PH值", "industry": "军工", "metric": "PH",
                           "value": 34.0, "history_days": 12}, ...],
                "source": "jiucaishuo_industry"},
       "message": "success"}

    快照 = 最新 collected_at 当日全部行；上游免登录端点每次只返回**轮换的少数
    行业**（2026-10-21 实测 4 条），行业清单逐日可能不同——前端如实呈现，
    不假设全集。metric（PH/TF）为上游原文后缀、语义未实证，仅透出不解读；
    history_days 为该指标自建历史的累积天数。无数据 data=null。
    """
    with get_db() as db:
        data = get_latest_industry_emotion(db)
    return jsonify({'data': data, 'message': 'success'})


@market_bp.get('/fund-pool/', strict_slashes=False)
def get_fund_pool():
    """基金池优选：第三方 13 榜每日快照（探市页）。

    GET /api/market/fund-pool

    Response:
      {"data": {"as_of": "2026-12-16", "stale": false,
                "boards": [{"key": "recovery", "title": "回撤修复榜",
                            "description": "...", "funds": [原始行 payload...]}]},
       "message": "success"}

    只读最新 as_of 的整批快照；无快照 boards=[]（前端空态，不造数），stale=true 表示
    数据超过 3 天。yield_value 各榜口径不同，原样透出，由前端按 key 解释与染色。
    """
    with get_db() as db:
        data = resolve_fund_pool(db)
    return jsonify({'data': data, 'message': 'success'})


@market_bp.get('/manager-score-board/', strict_slashes=False)
def get_manager_score_board():
    """经理评分前 20% 榜（探市「优选基金池」档）：只读本地华泰经理评分快照。

    GET /api/market/manager-score-board

    Query Parameters:
        limit: 每张榜返回的最大行数（默认 200，夹在 1~500）；非整数返回 400

    Response:
      {"data": {"as_of": "2026-12-25", "stale": false, "threshold": 80.0,
                "total_scored": 638, "empty_message": "",
                "boards": [{"key": "overall", "title": "综合评分",
                            "description": "同类百分位前 20%（≥ 80）", "total": 175,
                            "managers": [{"mgr_code": "5cce9e0ed351", "manager_name": "梁辰",
                                          "company_name": "招商基金", "as_of": "2026-12-18",
                                          "scores": {"overall": 99.0, ...},
                                          "overall_rank": 35,
                                          "overall_peer_count": 3513}]}]},
       "message": "success"}

    7 张榜固定按 HTBR_ASPECTS 顺序；percent 是同类百分位（≥ 80 即前 20%），各维度同类池
    不同、不可跨维度比较，overall 是上游独立记录而非自算总分。total 是该维度达标真实人数
    （不因 limit 截断）；managers 按当前维度降序（tie-break overall 降序 → mgr_code 升序），
    无任何评分行时 as_of=null、stale=true、boards=[]。
    """
    raw_limit = request.args.get('limit')
    if raw_limit is None:
        limit = DEFAULT_LIMIT
    else:
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            raise SBException(ErrorCode.INVALID_PARAMS.code, 'limit 必须是整数', 400)
    with get_db() as db:
        data = resolve_manager_score_board(db, limit=limit)
    return jsonify({'data': data, 'message': 'success'})


@market_bp.get('/blackhorse-candidates/', strict_slashes=False)
def get_blackhorse_candidates():
    """黑马基金经理候选池（#3718）：只读预计算缓存，不直连 fundfof。

    GET /api/market/blackhorse-candidates

    Response:
      {"data": {"as_of": "2026-12-17", "stale": false, "empty_message": "",
                "candidates": [{"manager_name": "...", "company_name": "...",
                                "sum_scale": 12.3, "median_annualized_return": 0.113,
                                "tenure_count": 12,
                                "representative": {"fund_code": "005682", ...}}]},
       "message": "success"}

    主信号是**任期年化回报**（任期累计回报按 365/天数折年化后取中位数），
    不是累计收益，也不是 `best_return`。无快照时 candidates=[] 且
    empty_message='暂无候选'，不返回假 0；stale=true 表示超过季度刷新窗口。
    """
    with get_db() as db:
        data = resolve_blackhorse_candidates(db)
    return jsonify({'data': data, 'message': 'success'})


@market_bp.get('/qiangungun-industry/', strict_slashes=False)
def get_qiangungun_industry():
    """行业投资分快照（score=投资价值分非温度；契约见 qiangungun_guide_service）。"""
    with get_db() as db:
        data = get_latest_industry_score(db)
    return jsonify({'data': data, 'message': 'success'})


@market_bp.get('/qiangungun-signal/', strict_slashes=False)
def get_qiangungun_signal():
    """本周市场信号 + 投资分档规则（观点仅供参考；契约见 qiangungun_guide_service）。"""
    with get_db() as db:
        data = get_latest_signal(db)
    return jsonify({'data': data, 'message': 'success'})


@market_bp.get('/qiangungun-stockbond/', strict_slashes=False)
def get_qiangungun_stockbond():
    """股债性价比打分（score=投资价值分非温度；契约见 qiangungun_stockbond_service）。

    ``stale=true`` 表示上游业务日期距今超阈值（周度数据 14 天容差），前端须提示数据陈旧。
    """
    with get_db() as db:
        data = get_latest_stockbond(db)
    return jsonify({'data': data, 'message': 'success'})
