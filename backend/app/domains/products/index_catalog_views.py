# -*- coding: utf-8 -*-
"""指数名录浏览 / 兜底行情端点（#3854）。

为什么单列一个视图文件，而不是塞进 `products/views.py`：
那个文件贴着「视图层厚度」基线（`scripts/check_view_thickness.py`，只减不增），
而这里只有两个只读端点、与详情页那批 `index-*` 端点诉求不同（配置页要「空 q 出池」）。
新文件按新上限（lines ≤ 400 / query ≤ 10 / commit ≤ 5）受同一道判据约束。

组装全部在 `services/index/index_catalog_api`：视图只做入参解析与信封。
"""

from apiflask import APIBlueprint
from flask import jsonify, request

from app.core.database import get_db
from app.services.index.index_catalog_api import list_index_catalog, list_index_quotes
from app.services.index.index_daily_on_demand import ensure_index_daily

bp = APIBlueprint('products_index_catalog', __name__, url_prefix='/api/products')


@bp.get('/index-catalog/')
def index_catalog_list():
    """指数名录分页浏览：自选页「指数条个性化设置」的可搜索候选池。

    与 ``/api/search/assets/`` 的分工：那条是「全品种聚合搜索、用于录入」，
    本端点只服务指数条配置（需要**空 q 也出结果** + 行情码），故单列。

    Query：``q``（可空，名称/代码/前缀码）、``page``（从 1 起）、``page_size``（≤200）、
    ``core``（true 时只要核心白名单，配置页首屏用）。
    Response data：``{items, total, page, page_size, has_more}``；每条带
    ``quote: {tencent_code, em_secid}``——给不出就空串，前端据此降级「无行情」而不是错码乱查。
    """
    with get_db() as db:
        data = list_index_catalog(
            db,
            q=(request.args.get('q') or '').strip(),
            page=request.args.get('page', type=int) or 1,
            page_size=request.args.get('page_size', type=int) or 50,
            core_only=(request.args.get('core') or '').lower() in ('1', 'true', 'yes'),
        )
    return jsonify({'data': data, 'message': 'ok'})


@bp.get('/index-quotes/')
def index_quotes():
    """指数最新点位：指数条对**无实时码**品种的兜底行情。

    数据来自库内 ``index_daily``（日频，`index_daily_job` 每日落库），只读；
    ``ensure=true`` 时先做一次**有界按需回填**（#3875：用户刚加进来的指数库里还没有，
    回填后这次读就有价；单次最多 6 个、库内新鲜则跳过，见 `index_daily_on_demand`）。
    没有该指数的行就不返回（前端显示 ``—``，不编数）。``symbols`` 逗号分隔，上限 50。
    """
    symbols = [s.strip() for s in (request.args.get('symbols') or '').split(',') if s.strip()][:50]
    if not symbols:
        return jsonify({'data': {}, 'message': 'ok'})

    ensure = (request.args.get('ensure') or '').lower() in ('1', 'true', 'yes')
    with get_db() as db:
        if ensure:
            ensure_index_daily(db, symbols)
        data = list_index_quotes(db, symbols)
    return jsonify({'data': data, 'message': 'ok'})
