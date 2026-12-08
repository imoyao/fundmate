# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/8/12
# File : views.py
"""AI 识别 API：图片识别 / 文本批量识别 / 用量查询（场景参数驱动注册表）。

鉴权：非白名单接口，需登录；当前用户从 g.current_user 取（core/auth.py 注入）。

场景（scenario 参数，缺省 watchlist_import 兼容旧前端）：
    watchlist_import  自选：返回基金/股票候选列表（code/name/type/venue/symbol）
    txn_import        交易：返回 importer 预览行（含买卖/日期/金额/份额，前端逐行核对后
                      复用 /api/importers/confirm 入库）
    holding_import    持仓：返回 importer 持仓预览行（含份额/成本/市值/快照日，前端逐行核对后
                      复用 /api/importers/holdings/confirm 入库，绝不建交易流水）——见 #1018
"""

from apiflask import APIBlueprint
from flask import g, jsonify, request
from loguru import logger

from app.core.auth import get_family_id
from app.core.constants import PositionSource
from app.core.database import get_db
from app.core.exceptions import SBException
from app.core.validation import parse_body
from app.domains.ledgers.models import Ledger
from app.domains.ocr.schemas import OCRParseTextRequest, OCRRecognizeRequest
from app.services.ai_recognizer import guards, image_dedup
from app.services.ai_recognizer.registry import get_recognizer
from app.services.importer import holding_candidates
from app.services.importer.candidates import apply_row_display_fields, txn_candidates_to_records
from app.services.importer.orchestrator import ImportOrchestrator

ocr_bp = APIBlueprint('ocr', __name__, url_prefix='/api/ocr')


def _result_data(rows: list, recognizer, usage: dict, *, duplicate_hint: dict | None = None) -> dict:
    """统一组装识别响应：按识别器 max_items 切片，并如实回传截断元信息。

    历史缺陷：本层曾写死 ``OCR_MAX_ITEMS = 30``，60 条截图只回 30 条且前端
    无从感知——用户以为识别完整，实际少了 30 条。现在：
    - 上限唯一真相源 = ``recognizer.max_items``（BaseRecognizer，默认 200）；
    - ``total`` 是识别出的总条数，``returned`` 是本次实际返回条数，
      ``truncated`` 为是否发生截断——前端据此明示，绝不静默丢弃。
    """
    limit = recognizer.max_items
    total = len(rows)
    returned = rows[:limit]
    data = {
        'scenario': recognizer.key,
        'rows': returned,
        'usage': usage,
        'total': total,
        'returned': len(returned),
        'limit': limit,
        'truncated': total > len(returned),
    }
    if duplicate_hint is not None:
        data['duplicate_hint'] = duplicate_hint
    return data


def _current_user_id() -> int:
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=1005, message='未授权，请先登录', status_code=401)
    return user.id


def _ledger_name(ledger_id) -> str:
    """按 ledger_id 取账户名（解析阶段用于回填 account_name，与 importers/parse 口径一致）。"""
    if not ledger_id:
        return ''
    with get_db() as db:
        ledger = db.query(Ledger).filter(Ledger.id == ledger_id, Ledger.family_id == get_family_id()).first()
        return ledger.name if ledger else ''


def _txn_candidates_to_rows(items: list, ledger_id) -> list:
    """交易候选行 → importer 预览行（enrich/哈希/去重走 ImportOrchestrator.preview_records）。

    与下沉前逐字段一致：候选行 business_type 仅保留 SUPPORTED_OP_TYPES；确认日优先、
    缺失回退申请日、再回退今日；金额缺失但份额+净值齐 → 推算（净值*份额）；映射为
    StandardTransactionRecord 后复用既有管线；提交阶段由前端 POST /api/importers/confirm
    处理。返回行回填 op_type_label / warnings / trade_date 展示字段。

    分层：纯转换（候选 dict → 标准记录 / 展示字段回填）在
    ``services/importer/candidates.py``；「开会话 + 调 orchestrator」属**视图层编排**
    （D26：视图只做入参解析 / 调服务 / 组响应），故留在此处——与 ``_holding_candidates_to_rows`` 对称。
    """
    if not items:
        return []

    records = txn_candidates_to_records(items)

    from app.core.database import get_session

    with get_session() as db:
        orch = ImportOrchestrator(db, get_family_id())
        result = orch.preview_records(records, _ledger_name(ledger_id), ledger_id, source=PositionSource.AI_TXN.value)

    return apply_row_display_fields(result['rows'], items)


def _holding_candidates_to_rows(items: list, ledger_id) -> list:
    """持仓候选行 → importer 持仓预览行（走 ImportOrchestrator.preview_holding_records）。

    与 _txn_candidates_to_rows 完全独立：本函数产出的是「持仓」，提交阶段由前端
    POST /api/importers/holdings/confirm（commit_holdings）落库，绝不经过
    process_buy_or_deposit 交易管线——修复 #1018（AI 持仓识别误建流水）。

    候选行 → 记录的字段映射在 `services/importer/holding_candidates.py`（视图只留编排）。
    """
    if not items:
        return []

    records = holding_candidates.records_from_candidates(items, ledger_id)

    from app.core.database import get_session

    with get_session() as db:
        orch = ImportOrchestrator(db, get_family_id())
        result = orch.preview_holding_records(
            records, _ledger_name(ledger_id), ledger_id, source=PositionSource.AI_HOLDING.value
        )

    return holding_candidates.apply_candidate_display_fields(result['rows'], items)


@ocr_bp.post('/recognize/', strict_slashes=False)
def ocr_recognize():
    """上传图片（base64）→ 方案方舟识别 → 候选列表/预览行；消耗 1 次当日配额。"""
    user_id = _current_user_id()
    payload = parse_body(OCRRecognizeRequest)
    import base64

    try:
        image_bytes = base64.b64decode(payload.image_base64)
    except Exception as e:
        logger.warning('AI 识别 base64 解码失败: {}', e)
        raise SBException(code=1001, message='图片 base64 无效', status_code=400)

    recognizer = get_recognizer(payload.scenario)
    # 防护闸：限流 / 连续失败熔断 / 全站 token 预算——全部在真实调用之前，
    # 恶意刷接口在此被拦截，不产生 token 费用与服务器开销（见 ai_recognizer.guards）
    guards.assert_available(user_id)
    # 先消费配额再识别：识别失败会返还（refund_usage），防恶意刷取免费额度
    usage = guards.consume_usage(user_id, feature=recognizer.feature)
    try:
        items = recognizer.recognize_image(image_bytes)
    except SBException:
        # 识别失败（服务不可用/超时等）返还本次配额，避免测试期一次失败即白耗额度
        guards.refund_usage(user_id, feature=recognizer.feature)
        guards.record_failure(user_id)
        raise
    guards.record_success(user_id)
    # 成功后登记图片指纹：失败调用已返还配额，不算「识别过」（见 image_dedup 模块注释）
    duplicate_hint = image_dedup.check_and_record(user_id, image_bytes)
    logger.info('AI 图片识别完成 user={} scenario={} items={}', user_id, recognizer.key, len(items))
    if recognizer.key == 'txn_import':
        rows = _txn_candidates_to_rows(items, request.args.get('ledger_id', type=int))
        return jsonify({'data': _result_data(rows, recognizer, usage, duplicate_hint=duplicate_hint), 'message': 'ok'})
    if recognizer.key == 'holding_import':
        rows = _holding_candidates_to_rows(items, request.args.get('ledger_id', type=int))
        return jsonify({'data': _result_data(rows, recognizer, usage, duplicate_hint=duplicate_hint), 'message': 'ok'})
    # watchlist 场景历史返回键为 items（前端兼容），元信息同口径
    data = _result_data(items, recognizer, usage, duplicate_hint=duplicate_hint)
    data['items'] = data.pop('rows')
    return jsonify({'data': data, 'message': 'ok'})


@ocr_bp.post('/parse/', strict_slashes=False)
def ocr_parse_text():
    """纯文本 → LLM 批量提取（AI 批量导入）；消耗 1 次当日配额。"""
    user_id = _current_user_id()
    payload = parse_body(OCRParseTextRequest)
    recognizer = get_recognizer(payload.scenario)
    # 防护闸同上（限流 / 熔断 / token 预算），在真实调用之前拦截
    guards.assert_available(user_id)
    usage = guards.consume_usage(user_id, feature=recognizer.feature)
    try:
        items = recognizer.recognize_text(payload.text)
    except SBException:
        guards.refund_usage(user_id, feature=recognizer.feature)
        guards.record_failure(user_id)
        raise
    guards.record_success(user_id)
    logger.info('AI 文本识别完成 user={} scenario={} items={}', user_id, recognizer.key, len(items))
    if recognizer.key == 'txn_import':
        rows = _txn_candidates_to_rows(items, request.args.get('ledger_id', type=int))
        return jsonify({'data': _result_data(rows, recognizer, usage), 'message': 'ok'})
    if recognizer.key == 'holding_import':
        rows = _holding_candidates_to_rows(items, request.args.get('ledger_id', type=int))
        return jsonify({'data': _result_data(rows, recognizer, usage), 'message': 'ok'})
    # watchlist 场景历史返回键为 items（前端兼容），元信息同口径
    data = _result_data(items, recognizer, usage)
    data['items'] = data.pop('rows')
    return jsonify({'data': data, 'message': 'ok'})
