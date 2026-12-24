# -*- coding: utf-8 -*-
"""补码抽屉「确认即记忆」端点（#3643 后续，记忆链③补强）。

独立成文件（而非塞进 views.py）是因为 views.py 被 check_view_thickness 冻结
只减不增。前端在抽屉确认匹配后异步调用、失败不阻塞 UI：别名写不进去只损失
下次解析的自动命中，不影响本次导入。
"""

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.services.importer.alias_confirm import remember_confirmed_aliases

bp = APIBlueprint('importers_alias', __name__, url_prefix='/api/importers')


@bp.post('/aliases/', strict_slashes=False)
def remember_aliases():
    """``POST {items: [{name, symbol, asset_type, source?}]}`` → ``{data: {written}}``。

    系统级共享表（不按家庭过滤），仍走统一登录门禁；写入幂等（同名同码不重复）。
    """
    body = request.get_json(silent=True) or {}
    items = body.get('items') if isinstance(body, dict) else None
    if not isinstance(items, list) or not items:
        abort(400, '请提供要记住的产品匹配项')

    get_family_id()  # 鉴权上下文校验（无登录在强制模式下由中间件先拦；此处兜底）
    with get_db() as db:
        written = remember_confirmed_aliases(db, items)
    return jsonify({'data': {'written': written}, 'message': 'ok'})
