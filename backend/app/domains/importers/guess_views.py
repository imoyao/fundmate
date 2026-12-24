# -*- coding: utf-8 -*-
"""按名称猜测基金代码的候选端点（补码抽屉用，**不写回** symbol）。

WHY 独立端点而不是塞进解析
--------------------------
解析期（`/api/importers/parse/`）是首屏路径，成本必须冻结在固定 3 条 SQL
（见 `services/importer/fund_name_match` 模块头）。名称猜测要全表取回 27k 行 +
建索引（本机冷启 ~1.4s / 热 ~120ms），塞进解析会把预览页顶穿 axios 10s 超时
（#3611 同族）。

更关键的是**产品语义**（owner 2026-12-18 裁定）：猜测值必须由用户二次确认。
放进「代码未匹配」分区的按需动作里，用户有心理预期、也会认真核对；若解析期
就默认填好，用户大致一扫就通过，错配会被直接记进账本。

本端点只**返回候选**，不写任何表、不改任何行——写码仍走前端既有的
`setRowsCode`（补码唯一实现），记忆仍走 `POST /api/importers/aliases/`。

独立成文件（而非塞进 views.py）是因为 views.py 被 check_view_thickness 冻结
只减不增（与 alias_views.py 同一理由）。
"""

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.services.importer.fund_name_match import guess_funds_by_names

bp = APIBlueprint('importers_guess', __name__, url_prefix='/api/importers')

#: 单次最多猜多少个名称。补码抽屉一批通常几十只；上限挡住异常放大，
#: 也避免一次请求把索引缓存算满后又被超大入参拖长。
MAX_GUESS_NAMES = 200
MAX_NAME_LEN = 120


@bp.post('/guess-codes/', strict_slashes=False)
def guess_codes():
    """``POST {names: ["平安短债债券E", ...]}`` → ``{data: {guesses: {名称: [候选]}}}``。

    候选字段：``code`` / ``name`` / ``score`` / ``gap`` / ``confident`` / ``source``。
    ``confident=True`` 只表示「建议可信度够高、值得排在第一位」，
    **不表示可以直接落库**——所有候选都要用户确认（见模块 docstring）。
    ``source`` 是 ``local``（本地索引）或 ``eastmoney``（东财联想兜底）。
    无候选的名称不出现在 ``guesses`` 里，前端按「无建议」渲染。
    """
    body = request.get_json(silent=True) or {}
    raw_names = body.get('names') if isinstance(body, dict) else None
    if not isinstance(raw_names, list) or not raw_names:
        abort(400, '请提供要猜测的产品名称')

    names = []
    for item in raw_names[:MAX_GUESS_NAMES]:
        text = str(item or '').strip()[:MAX_NAME_LEN]
        if text:
            names.append(text)
    if not names:
        abort(400, '请提供要猜测的产品名称')

    get_family_id()  # 鉴权上下文校验（与 alias_views 同口径）
    with get_db() as db:
        guesses = guess_funds_by_names(db, names)

    payload = {
        name: [
            {
                'code': g.code,
                'name': g.name,
                'score': g.score,
                'gap': g.gap,
                'confident': g.confident,
                'source': g.source,
            }
            for g in items
        ]
        for name, items in guesses.items()
    }
    return jsonify({'data': {'guesses': payload}, 'message': 'ok'})
