# -*- coding: utf-8 -*-
"""预览行判重刷新（2026-12-14 导入 0 条事故）：只读，回答「补码后这些行还重不重」。

判据与实现全在 :mod:`app.services.importer.near_duplicate`；本文件只做 HTTP 编排。
独立成文件（而非塞进 views.py）是因为 views.py 被视图厚度守卫冻结只减不增。

前端在预览页补码 / 改关键字段后调用本端点，把返回的行就地替换回预览数据：
重复行随即被标红、默认取消勾选，用户点「导入」前就能看见，而不是提交后
才在后台被静默拦掉、最后弹出「导入完成 0 笔」。
"""

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.services.importer.preview_dedup_refresh import refresh_preview_duplicates

bp = APIBlueprint('importers_duplicate_check', __name__, url_prefix='/api/importers')


@bp.post('/refresh-duplicates/', strict_slashes=False)
def refresh_duplicates():
    """``POST {rows: [...]}`` → ``{data: {rows: [...], duplicate_count}, message}``。

    只读端点：不写库、不改持仓，只把预览行按当前字段重新判重后回传。
    """
    body = request.get_json(silent=True) or {}
    rows = body.get('rows') if isinstance(body, dict) else None
    if not isinstance(rows, list) or not rows:
        abort(400, '请提供待判重的预览行')

    with get_db() as db:
        marked = refresh_preview_duplicates(db, get_family_id(), rows)
        return jsonify(
            {
                'data': {'rows': rows, 'duplicate_count': len(marked)},
                'message': 'ok',
            }
        )
