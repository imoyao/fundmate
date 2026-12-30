# -*- coding: utf-8 -*-
"""资产元数据 API（#3855）。

端点（一律尾斜杠，见 `docs/spec/conventions.md` §2.2）：

- ``GET /api/asset-metadata/``         本家庭已有元数据（可选 `?symbols=a,b` 指定标的，
                                       缺失的返回**空结构**，便于列表装配一次拿齐）
- ``PUT /api/asset-metadata/``         按业务键写元数据（局部更新；分组/标签整组替换）

视图只做入参校验与归属校验：键归一在 `services/asset/asset_identity`，读写与序列化在
`services/asset/asset_metadata`。分组 / 标签的**定义**仍复用 `watchlist_groups` /
`watchlist_tag_defs`（不另立一套），归属校验复用 `resolve_create_group_ids` 的口径。
"""

from apiflask import APIBlueprint
from flask import abort, jsonify, request
from sqlalchemy.orm import Session

from app.core.auth import get_family_id
from app.core.database import get_db
from app.core.validation import parse_body
from app.domains.asset_metadata.models import AssetMetadata
from app.domains.asset_metadata.schemas import AssetMetadataUpsert
from app.domains.watchlist.models import WatchlistTagDef
from app.services.asset import asset_metadata as meta_service
from app.services.watchlist.watchlist_service import resolve_create_group_ids

bp = APIBlueprint('asset_metadata', __name__, url_prefix='/api/asset-metadata')


def _resolve_tag_ids(db: Session, family_id: int, raw_ids) -> list[int]:
    """标签归属校验：只接受本家庭的标签（不存在 / 他人家庭一律拒绝）。"""
    wanted = {int(tag_id) for tag_id in raw_ids}
    if not wanted:
        return []
    valid = {
        tag_id
        for (tag_id,) in db.query(WatchlistTagDef.id)
        .filter(WatchlistTagDef.id.in_(wanted), WatchlistTagDef.family_id == family_id)
        .all()
    }
    invalid = wanted - valid
    if invalid:
        raise ValueError(f'标签不存在或无权限：{", ".join(str(i) for i in sorted(invalid))}')
    return sorted(valid)


@bp.get('/')
def list_asset_metadata():
    """本家庭元数据：不传 `symbols` 返回全部已有行；传了则按业务键回（缺失给空结构）。"""
    symbols = [item.strip() for item in (request.args.get('symbols') or '').split(',') if item.strip()]
    with get_db() as db:
        family_id = get_family_id()
        if symbols:
            found = meta_service.load_by_symbols(db, family_id, symbols)
            items = []
            for symbol in symbols:
                row = found.get(symbol)
                identity = meta_service.metadata_identity(symbol)
                if row is not None:
                    identity = (row.symbol, row.market, row.venue, row.asset_type)
                items.append(meta_service.metadata_payload(row, identity))
        else:
            rows = db.query(AssetMetadata).filter(AssetMetadata.family_id == family_id).all()
            items = [
                meta_service.metadata_payload(row, (row.symbol, row.market, row.venue, row.asset_type)) for row in rows
            ]
    return jsonify({'data': {'items': items}, 'message': 'ok'})


@bp.put('/')
def upsert_asset_metadata():
    """按业务键写元数据（只改传入的字段；分组 / 标签整组替换）。"""
    body = parse_body(AssetMetadataUpsert)
    with get_db() as db:
        family_id = get_family_id()
        identity = meta_service.metadata_identity(body.symbol, body.market, body.venue, body.asset_type)
        try:
            group_ids = None if body.group_ids is None else resolve_create_group_ids(db, body.group_ids, family_id)
            tag_ids = None if body.tag_ids is None else _resolve_tag_ids(db, family_id, body.tag_ids)
        except ValueError as exc:
            abort(422, str(exc))
        row = meta_service.upsert_metadata(
            db,
            family_id,
            identity,
            favorite=body.favorite,
            is_pinned=body.is_pinned,
            notes=body.notes,
            add_reason=body.add_reason,
            next_review_date=body.next_review_date,
            group_ids=group_ids,
            tag_ids=tag_ids,
        )
        payload = meta_service.metadata_payload(row, identity)
        db.flush()
    return jsonify({'data': payload, 'message': 'ok'})
