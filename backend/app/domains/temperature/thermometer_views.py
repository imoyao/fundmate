# -*- coding: utf-8 -*-
"""温度计矩阵 API（独立于 ``/api/temperature`` 的公开概览）。

为什么单开一个蓝图而不是塞进 ``/api/temperature/overview``：

1. ``/api/temperature`` 在 ``auth.PUBLIC_PREFIXES`` 里——该白名单**一律匿名**，
   连登录用户的 ``g.family_id`` 都拿不到。而「哪个温度计和我的产品有关」
   必须知道家庭，所以本蓝图挂在 ``OPTIONAL_AUTH_PREFIXES``：匿名可用
   （只回公共温度 + 不绑定），登录后追加家庭绑定与跨档提醒。
2. 概览接口的响应已被前端单例 composable 全量消费，往里加字段会牵动欢迎页、
   探市页两处解析；矩阵是独立能力，单独端点更好演进。

端点（尾斜杠，conventions §2.2）：

- ``GET /api/thermometers/``          全部温度计 + 当前值/五档/历史分位 + 产品绑定
- ``GET /api/thermometers/<key>/``    单个温度计的近 N 日序列（详情抽屉/曲线用）
"""

from apiflask import APIBlueprint
from flask import abort, g, jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.services.thermometer import alerting, binding, portfolio_crowding, registry
from app.services.thermometer.service import TemperatureService

thermometers_bp = APIBlueprint('thermometers', __name__, url_prefix='/api/thermometers')

#: 单次响应最多带多少个产品绑定（家庭自选+持仓正常量级远低于此，防异常膨胀）
MAX_PRODUCTS = 200


def _current_family_id() -> int | None:
    """可选登录：只有拿到真实用户时才回家庭数据 / 写提醒。

    ``get_family_id()`` 在匿名请求里返回默认家庭 1——那是**开发单用户**的兜底，
    不能拿来当「匿名也有家庭」的证据（生产匿名访客会被判成家庭 1 的数据）。
    """
    return get_family_id() if getattr(g, 'current_user', None) is not None else None


@thermometers_bp.get('/')
def list_thermometers():
    """温度计矩阵：每个温度计一张卡 + 与本家庭产品的绑定关系。"""
    overview = TemperatureService.get_overview()
    family_id = _current_family_id()

    with get_db() as db:
        series_map = registry.load_all_series(db)
        products = binding.collect_products(db, family_id) if family_id else []
        summary = binding.summarise(products) if products else {}
        portfolio = _portfolio_summary(db, family_id)
        cards = registry.resolve_cards(overview, series_map, summary, portfolio)

        alert_created = 0
        alert_error = None
        if family_id and products:
            try:
                alert_created = alerting.emit_alerts(db, family_id, cards, products)
            except Exception as exc:  # noqa: BLE001
                # 提醒写入失败不能让「看温度」这个只读诉求整体 500；错误随响应
                # 显式回传（alert_error），前端提示，后台日志有栈——不静默。
                from loguru import logger

                logger.exception('温度计提醒写入失败')
                alert_error = str(exc)

    return jsonify(
        {
            'data': {
                'as_of': overview.get('updated_at'),
                'items': cards,
                'products': products[:MAX_PRODUCTS],
                'bindings': summary,
                'alert_created': alert_created,
                'alert_error': alert_error,
            },
            'message': 'ok',
        }
    )


def _portfolio_summary(db, family_id) -> dict | None:
    """登录后现算「我的持仓拥挤度」摘要（匿名恒 None，不因异常拖垮整个矩阵）。"""
    if not family_id:
        return None
    try:
        return portfolio_crowding.summarise(portfolio_crowding.build_portfolio_crowding(db, family_id))
    except Exception:  # noqa: BLE001 — 持仓现算失败只让该卡空态，不影响公共温度
        from loguru import logger

        logger.exception('持仓拥挤度现算失败（该温度计降级为暂无数据）')
        return None


@thermometers_bp.get('/portfolio-crowding/')
def get_portfolio_crowding():
    """「我的持仓拥挤度」明细：行业权重 × 行业拥挤度 + 集中度（需登录）。

    Query: ``ledger_id`` / ``portfolio_id``（可选，互斥；口径同持仓穿透 / 归因）。
    匿名请求回 ``data: null``（而不是 401）：本蓝图挂在 ``OPTIONAL_AUTH_PREFIXES``，
    前端按空态渲染；无持仓 / 无映射同样回正常结构 + 覆盖率，不假装 100%。
    """
    family_id = _current_family_id()
    if family_id is None:
        return jsonify({'data': None, 'message': 'ok'})
    ledger_id = request.args.get('ledger_id', type=int)
    portfolio_id = request.args.get('portfolio_id', type=int)
    try:
        with get_db() as db:
            data = portfolio_crowding.build_portfolio_crowding(
                db, family_id, ledger_id=ledger_id, portfolio_id=portfolio_id
            )
        return jsonify({'data': data, 'message': 'ok'})
    except ValueError as e:
        return jsonify({'data': {}, 'message': str(e), 'error_code': 1001}), 400
    except Exception as e:  # noqa: BLE001
        from app.core.exceptions import internal_error_payload

        return jsonify(internal_error_payload(e, 'thermometers.portfolio_crowding', {})), 500


@thermometers_bp.get('/<key>/')
def get_thermometer(key: str):
    """单个温度计的完整序列（前端画走势 / 五档分布用）。"""
    spec = registry.SPECS_BY_KEY.get(key)
    if spec is None:
        abort(404, description='温度计不存在')
    limit = request.args.get('days', type=int) or 180
    limit = max(20, min(limit, 2000))

    with get_db() as db:
        series = registry.load_series(db, spec)
    tail = series[-limit:]
    return jsonify(
        {
            'data': {
                'key': spec.key,
                'name': spec.name,
                'unit': spec.unit,
                'description': spec.description,
                'zones': [{'label': z, 'range': registry.zone_range(z)} for z in registry.ZONE_RANGES],
                'dates': [d.isoformat() for d, _ in tail],
                'values': [round(v, 2) for _, v in tail],
                'zone_distribution': registry.zone_distribution(series),
            },
            'message': 'ok',
        }
    )
