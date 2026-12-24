# -*- coding: utf-8 -*-
"""跨源外部 ID 解析缓存（external_id_mapping）读写与华泰 resolve 编排（2026-12-19）。

背景见 ``docs/spec/agent-tool-visibility.md``「跨源 ID 映射与缓存」与
``docs/spec/agent-tool-visibility.md`` 事故复盘：华泰 ``personalCodes`` 是恒生聚源
内码、天天基金经理 ID 是另一套体系，模型猜 ID 直填会 400。

约定：
- ``external_id_mapping`` 是**解析结果的投影缓存**，写入只来自各平台真实 resolve
  接口返回（``fund-manager-resolve`` / ``fund-resolve``）；仅 ``INNER_CODE_BY_FUND``
  迁移过来的策展种子允许 ``source='seed'``，不手工猜任何 ID；
- 唯一键 ``(platform, entity_type, name, company)``，经理名用 ``companyAbbrName``
  消歧；重名且无法消歧时不落库、不自动挑人；
- 30 天 stale；``status='error'`` 的行不覆盖既有好数据；
- 不同平台以 ``platform`` 分区，禁止跨源直填。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from loguru import logger

from app.core.time_utils import as_shanghai, now_shanghai

CACHE_TTL_DAYS = 30
PLATFORM_HTBR = 'htbr'
ENTITY_MANAGER = 'manager'
ENTITY_FUND = 'fund'

_MANAGER_FIELDS = ('personalCode', 'chineseName', 'companyAbbrName', 'gender', 'education', 'experienceTime')

#: 给模型的三态话术（官方 workflow manager-name-resolution.md）——不要自动挑人、不展示内码。
_HINT_ZERO = '未找到该姓名的基金经理；请引导用户核对姓名（错别字/已离职/非基金经理岗），不得用相近姓名猜测。'
_HINT_DUPLICATE = (
    '存在多位同名基金经理：请按候选列表（现任公司/从业年限等）让用户选择，不要自动挑一个；'
    'personalCode 仅供续调下游工具，不要展示给用户。'
)
_HINT_USAGE = 'personalCode 仅用于续调 htbr_manager_image / htbr_manager_viewpoint，不要向用户展示该内部编号。'


def norm_text(value: Any) -> str:
    """归一查询键：None → ''，其余 strip 为字符串。"""
    if value is None:
        return ''
    return str(value).strip()


def _is_fresh(row: Any, now: Optional[datetime], ttl_days: int) -> bool:
    if row is None or row.status != 'ok' or row.fetched_at is None:
        return False
    ref = as_shanghai(now) if now is not None else now_shanghai()
    fetched = as_shanghai(row.fetched_at)
    return (ref - fetched) < timedelta(days=ttl_days)


def _rows_for(db: Any, platform: str, entity_type: str, name: str) -> List[Any]:
    from app.domains.funds.models import ExternalIdMapping

    return (
        db.query(ExternalIdMapping)
        .filter(
            ExternalIdMapping.platform == platform,
            ExternalIdMapping.entity_type == entity_type,
            ExternalIdMapping.name == name,
            ExternalIdMapping.status == 'ok',
        )
        .all()
    )


def _blank_candidate(code: str, name: str = '', company: str = '') -> Dict[str, Any]:
    item: Dict[str, Any] = {field: None for field in _MANAGER_FIELDS}
    item['personalCode'] = code
    if name:
        item['chineseName'] = name
    if company:
        item['companyAbbrName'] = company
    return item


def _normalize_candidate(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    code = norm_text(raw.get('personalCode'))
    if not code:
        return None
    item = {field: raw.get(field) for field in _MANAGER_FIELDS}
    item['personalCode'] = code
    return item


def _stored_candidate(row: Any) -> Dict[str, Any]:
    payload = row.payload_json if isinstance(row.payload_json, dict) else {}
    for raw in payload.get('candidates') or []:
        item = _normalize_candidate(raw)
        if item is not None and item['personalCode'] == row.external_id:
            return item
    return _blank_candidate(row.external_id, row.name, norm_text(row.company))


def _manager_result(
    name: str,
    candidates: List[Dict[str, Any]],
    *,
    match_count: int,
    company: str,
    resolved: List[str],
    from_cache: bool,
    fetched_at: Optional[datetime],
    note: str = '',
) -> Dict[str, Any]:
    return {
        'platform': PLATFORM_HTBR,
        'entityType': ENTITY_MANAGER,
        'managerName': name,
        'company': company,
        'matchCount': match_count,
        'resolved': resolved[0] if len(resolved) == 1 else None,
        # plan 两步链路的引用别名（#3829）：唯一命中才非空，供 $from_step path=personalCode
        # 续调 htbr_manager_image / viewpoint；重名或零命中为 None，不自动挑人、不展示给用户。
        'personalCode': resolved[0] if len(resolved) == 1 else None,
        'resolvedPersonalCodes': list(resolved),
        'candidates': candidates,
        'fromCache': bool(from_cache),
        'fetchedAt': fetched_at.isoformat() if isinstance(fetched_at, datetime) else None,
        'note': note or _HINT_USAGE,
    }


def lookup_manager_cache(
    db: Any,
    name: str,
    company: Optional[str] = None,
    *,
    now: Optional[datetime] = None,
    ttl_days: int = CACHE_TTL_DAYS,
) -> Optional[Dict[str, Any]]:
    """读经理解析缓存；未命中/过期返回 None（由调用方走上游 resolve）。

    - 传了 ``company``：只认同一公司的缓存行，找不到就重新解析（不拿别人的缓存）；
    - 未传 ``company``：所有新鲜行指向同一内码即唯一命中；指向多个内码则返回候选
      让用户选（不自动挑）。
    """
    clean_name = norm_text(name)
    clean_company = norm_text(company)
    if not clean_name:
        return None
    fresh = [r for r in _rows_for(db, PLATFORM_HTBR, ENTITY_MANAGER, clean_name) if _is_fresh(r, now, ttl_days)]
    if not fresh:
        return None
    if clean_company:
        exact = [r for r in fresh if norm_text(r.company) == clean_company]
        if not exact:
            return None
        row = exact[0]
        return _manager_result(
            clean_name,
            [_stored_candidate(row)],
            match_count=1,
            company=clean_company,
            resolved=[row.external_id],
            from_cache=True,
            fetched_at=row.fetched_at,
        )
    codes = {r.external_id for r in fresh}
    if len(codes) == 1:
        row = fresh[0]
        return _manager_result(
            clean_name,
            [_stored_candidate(row)],
            match_count=1,
            company=norm_text(row.company),
            resolved=[row.external_id],
            from_cache=True,
            fetched_at=row.fetched_at,
        )
    candidates = [_stored_candidate(r) for r in fresh]
    return _manager_result(
        clean_name,
        candidates,
        match_count=len(codes),
        company='',
        resolved=[],
        from_cache=True,
        fetched_at=max(r.fetched_at for r in fresh),
        note=_HINT_DUPLICATE,
    )


def interpret_manager_resolve(data: Any, name: str, company: Optional[str] = None) -> Dict[str, Any]:
    """把华泰 ``fund-manager-resolve`` 的 ``$.data`` 解释为三态结果（唯一/重名/零命中）。"""
    clean_name = norm_text(name)
    clean_company = norm_text(company)
    raw_candidates = data.get('candidates') if isinstance(data, dict) else None
    raw_list = raw_candidates if isinstance(raw_candidates, list) else []
    candidates = [c for c in (_normalize_candidate(x) for x in raw_list) if c is not None]
    shown = candidates
    resolved: List[str] = []
    note = ''
    if clean_company:
        matched = [c for c in candidates if norm_text(c.get('companyAbbrName')) == clean_company]
        if len(matched) == 1:
            shown = matched
            resolved = [matched[0]['personalCode']]
            match_count = 1
        elif len(matched) > 1:
            shown = matched
            match_count = len(matched)
            note = _HINT_DUPLICATE
        else:
            match_count = 0
            if candidates:
                note = f'候选里没有现任公司为「{clean_company}」的经理；请核对公司简称或让用户从候选里确认。'
            else:
                note = _HINT_ZERO
        return _manager_result(
            clean_name,
            shown,
            match_count=match_count,
            company=clean_company,
            resolved=resolved,
            from_cache=False,
            fetched_at=None,
            note=note,
        )
    if len(candidates) == 1:
        resolved = [candidates[0]['personalCode']]
        match_count = 1
    elif len(candidates) > 1:
        match_count = len(candidates)
        note = _HINT_DUPLICATE
    else:
        match_count = 0
        note = _HINT_ZERO
    return _manager_result(
        clean_name,
        shown,
        match_count=match_count,
        company='',
        resolved=resolved,
        from_cache=False,
        fetched_at=None,
        note=note,
    )


def upsert_external_id(
    db: Any,
    *,
    platform: str,
    entity_type: str,
    name: str,
    company: str,
    external_id: str,
    payload_json: Optional[dict] = None,
    source: str = 'resolve',
    status: str = 'ok',
    fetched_at: Optional[datetime] = None,
) -> None:
    """按唯一键 upsert 一条映射；``status='error'`` 不覆盖既有 ``ok`` 行。

    缓存写失败只 warn 并回滚——缓存是加速层，不得让调用方（Agent 工具 / job）失败。
    """
    from app.domains.funds.models import ExternalIdMapping

    stamp = fetched_at or now_shanghai()
    clean_name = norm_text(name)
    clean_company = norm_text(company)
    try:
        row = (
            db.query(ExternalIdMapping)
            .filter(
                ExternalIdMapping.platform == platform,
                ExternalIdMapping.entity_type == entity_type,
                ExternalIdMapping.name == clean_name,
                ExternalIdMapping.company == clean_company,
            )
            .first()
        )
        if row is not None:
            if row.status == 'ok' and status == 'error':
                return
            row.external_id = external_id
            if payload_json is not None:
                row.payload_json = payload_json
            row.fetched_at = stamp
            row.source = source
            row.status = status
        else:
            db.add(
                ExternalIdMapping(
                    platform=platform,
                    entity_type=entity_type,
                    name=clean_name,
                    company=clean_company,
                    external_id=external_id,
                    payload_json=payload_json,
                    fetched_at=stamp,
                    source=source,
                    status=status,
                )
            )
        db.commit()
    except Exception as exc:  # noqa: BLE001 - 缓存写失败静默降级
        db.rollback()
        logger.warning(f'外部 ID 映射缓存写库失败 {platform}/{entity_type}/{clean_name}: {exc}')


def store_manager_result(db: Any, result: Dict[str, Any], *, now: Optional[datetime] = None) -> bool:
    """把唯一命中的经理解析结果落缓存；重名/零命中不落库（防覆盖错行）。"""
    resolved = result.get('resolvedPersonalCodes') or []
    if len(resolved) != 1:
        return False
    code = norm_text(resolved[0])
    name = norm_text(result.get('managerName'))
    if not code or not name:
        return False
    candidates = result.get('candidates') or []
    selected = next(
        (c for c in candidates if isinstance(c, dict) and norm_text(c.get('personalCode')) == code),
        {},
    )
    company = norm_text(result.get('company') or selected.get('companyAbbrName'))
    upsert_external_id(
        db,
        platform=PLATFORM_HTBR,
        entity_type=ENTITY_MANAGER,
        name=name,
        company=company,
        external_id=code,
        payload_json={'matchCount': result.get('matchCount', 1), 'candidates': candidates},
        source='resolve',
        fetched_at=now,
    )
    return True


def _call_resolve(
    capability: str,
    params: Dict[str, Any],
    *,
    user_id: Optional[Any] = None,
    invoke: Optional[Callable[..., Any]] = None,
) -> Any:
    uid = None if user_id is None else str(user_id)
    if invoke is not None:
        if uid is not None:
            return invoke(capability, params, user_id=uid)
        return invoke(capability, params)
    # 晚绑定：测试与调用方 monkeypatch service.invoke_etf 时生效（#1608）
    from app.services.etf_connectors.service import invoke_etf

    return invoke_etf(capability, params, user_id=uid)


def resolve_manager(
    db: Any,
    name: str,
    company: Optional[str] = None,
    *,
    user_id: Optional[Any] = None,
    force: bool = False,
    invoke: Optional[Callable[..., Any]] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """解析华泰经理 ``personalCode``：缓存优先，未命中调 ``fund-manager-resolve``。"""
    clean_name = norm_text(name)
    if not clean_name:
        raise ValueError('缺少必填参数: managerName')
    if not force:
        cached = lookup_manager_cache(db, clean_name, company, now=now)
        if cached is not None:
            return cached
    data = _call_resolve('htbr_manager_resolve', {'managerName': clean_name}, user_id=user_id, invoke=invoke)
    result = interpret_manager_resolve(data, clean_name, company)
    if result.get('resolved'):
        store_manager_result(db, result, now=now)
    return result


def lookup_fund_inner_code(
    db: Any,
    fund_code: str,
    *,
    now: Optional[datetime] = None,
    ttl_days: int = CACHE_TTL_DAYS,
) -> Optional[str]:
    """读基金代码 → 华泰 innerCode 缓存（未命中/过期返回 None）。"""
    code = norm_text(fund_code)
    if not code:
        return None
    fresh = [r for r in _rows_for(db, PLATFORM_HTBR, ENTITY_FUND, code) if _is_fresh(r, now, ttl_days)]
    if not fresh:
        return None
    exact = [r for r in fresh if norm_text(r.company) == ''] or fresh
    return exact[0].external_id


def resolve_fund_inner_code(
    db: Any,
    fund_code: str,
    *,
    user_id: Optional[Any] = None,
    force: bool = False,
    fallback: Optional[str] = None,
    invoke: Optional[Callable[..., Any]] = None,
    now: Optional[datetime] = None,
) -> Optional[str]:
    """基金代码 → 华泰 innerCode：缓存命中直接返回，否则走 ``fund-resolve``。

    多候选对应多个不同 innerCode 时不猜（返回 None）；``fallback`` 是迁移过来的
    策展种子（``INNER_CODE_BY_FUND``），仅在真实解析无结果时使用并落 ``source='seed'``。
    """
    code = norm_text(fund_code)
    if not code:
        return None
    if not force:
        cached = lookup_fund_inner_code(db, code, now=now)
        if cached:
            return cached
    data: Any = None
    try:
        data = _call_resolve('htbr_fund_resolve', {'secuCode': code}, user_id=user_id, invoke=invoke)
    except Exception as exc:  # noqa: BLE001 - 解析失败交给种子兜底
        logger.warning(f'华泰 fund-resolve 失败（{code}）: {type(exc).__name__} {exc}')
    inner = _pick_fund_inner_code(data)
    if inner:
        candidates = data.get('candidates') if isinstance(data, dict) else []
        upsert_external_id(
            db,
            platform=PLATFORM_HTBR,
            entity_type=ENTITY_FUND,
            name=code,
            company='',
            external_id=inner,
            payload_json={
                'matchCount': data.get('matchCount', len(candidates or [])) if isinstance(data, dict) else 0,
                'candidates': candidates if isinstance(candidates, list) else [],
            },
            source='resolve',
            fetched_at=now,
        )
        return inner
    seed = norm_text(fallback)
    if seed:
        upsert_external_id(
            db,
            platform=PLATFORM_HTBR,
            entity_type=ENTITY_FUND,
            name=code,
            company='',
            external_id=seed,
            payload_json={'matchCount': 0, 'candidates': []},
            source='seed',
            fetched_at=now,
        )
        return seed
    return None


def _pick_fund_inner_code(data: Any) -> Optional[str]:
    """从 ``fund-resolve`` 响应取唯一 innerCode；零候选或多内码一律不猜。"""
    if not isinstance(data, dict):
        return None
    candidates = data.get('candidates')
    if not isinstance(candidates, list):
        return None
    codes = {
        norm_text(item.get('innerCode'))
        for item in candidates
        if isinstance(item, dict) and norm_text(item.get('innerCode'))
    }
    if len(codes) != 1:
        if len(codes) > 1:
            logger.warning(f'华泰 fund-resolve 返回多个内码，不猜测：{sorted(codes)}')
        return None
    return codes.pop()


__all__ = [
    'CACHE_TTL_DAYS',
    'ENTITY_FUND',
    'ENTITY_MANAGER',
    'PLATFORM_HTBR',
    'interpret_manager_resolve',
    'lookup_fund_inner_code',
    'lookup_manager_cache',
    'norm_text',
    'resolve_fund_inner_code',
    'resolve_manager',
    'store_manager_result',
    'upsert_external_id',
]
