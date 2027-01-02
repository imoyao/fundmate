# -*- coding: utf-8 -*-
"""提醒规则的**领域服务层**：逐标的规则 CRUD、生效口径、旧端点兼容。

## 分层（#3854 之后）

| 层 | 文件 | 只负责 |
|---|---|---|
| 键 | `alerts/business_key.py` | 标的身份 / 规则键的归一（自选与持仓必须得到同一个键） |
| 判据 | `alerts/rules.py` | 阈值 / 触发 / 文案（纯函数，无 DB） |
| 标的池 | `alerts/targets.py` | 自选 ∪ 活跃持仓、持仓成本 |
| 行情 | `alerts/quotes.py` | 批量取价（两次 IN 查询） |
| 设置 | `alerts/settings.py` | 家庭默认口径 |
| 扫描 | `alerts/scan.py` | 扫描与投递（编排） |
| 本文件 | `alerts/service.py` | 规则读写 + 生效口径；对旧调用点重导出上面几个名字 |

## 归属与多租户口径

- 规则自带 `family_id`：读写一律按 `family_id` 过滤，越权与不存在都返回 None（视图转 404）；
- 归属键是 `(family_id, symbol, market, venue, asset_type, alert_type)`，
  **不再 join `watchlist`**：删自选条目不会删规则，规则也不要求存在自选行；
- `item_id` 只作兼容列：能对应上自选行时顺手双写（过渡期），查不到就留 NULL。
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from app.domains.watchlist.models import WatchlistAlert, WatchlistItem
from app.services.alerts import business_key, rules
from app.services.alerts import quota as alert_quota
from app.services.alerts import quotes as prices
from app.services.alerts.settings import get_settings, update_settings  # noqa: F401  (旧调用点兼容)
from app.services.alerts.targets import load_holding_costs  # noqa: F401  (旧调用点兼容)
from app.services.common.display_names import NameIndex

__all__ = [
    'alert_to_dict',
    'apply_ops_batch',
    'apply_preset_batch',
    'create_family_override',
    'delete_alert',
    'effective_summary',
    'get_item_alerts',
    'get_settings',
    'list_alerts',
    'load_holding_costs',
    'refresh_alerts',
    'update_alert',
    'update_settings',
    'upsert_alert',
    'upsert_item_alert',
]


# ── 归属校验 ──


def _owned_item(db: Session, family_id: int, item_id: int) -> Optional[WatchlistItem]:
    """自选归属校验：不属于本家庭按「不存在」处理（不区分 403/404）。"""
    return db.query(WatchlistItem).filter(WatchlistItem.id == item_id, WatchlistItem.family_id == family_id).first()


def _owned_alert(db: Session, family_id: int, alert_id: int) -> Optional[WatchlistAlert]:
    """规则归属校验：规则自带 `family_id`，不再经 `watchlist` 关联。"""
    return db.query(WatchlistAlert).filter(WatchlistAlert.id == alert_id, WatchlistAlert.family_id == family_id).first()


def _watchlist_item_id_for(
    db: Session, family_id: int, symbol: str, market: str, venue: str, asset_type: str
) -> Optional[int]:
    """过渡期双写：找同家庭的对应自选行（身份四段归一后对齐才算同一只标的）。

    不能直接比 `WatchlistItem.market == market`：规则侧 `market` 是契约市场（`CN_A`），
    自选行仍存 normalizer 命名空间（`SH`/`SZ`），字面比会永远查不到。
    """
    identity = (symbol, market, venue, asset_type)
    rows = db.query(WatchlistItem).filter(WatchlistItem.family_id == family_id, WatchlistItem.symbol == symbol).all()
    row = next((candidate for candidate in rows if business_key.item_identity(candidate) == identity), None)
    return int(row.id) if row else None


# ── 序列化 ──


def alert_to_dict(alert: WatchlistAlert, *, name: Optional[str] = None) -> dict[str, Any]:
    """规则 → 前端字典。业务键四段**恒在**（`item_id` 可为 None）。"""
    data: dict[str, Any] = {
        'id': alert.id,
        'item_id': alert.item_id,
        'alert_type': alert.alert_type,
        'threshold_value': float(alert.threshold_value) if alert.threshold_value is not None else None,
        'is_active': bool(alert.is_active),
        'last_triggered_at': alert.last_triggered_at.isoformat() if alert.last_triggered_at else None,
        'step_pct': float(alert.step_pct) if alert.step_pct is not None else None,
        'last_triggered_value': (float(alert.last_triggered_value) if alert.last_triggered_value is not None else None),
        'symbol': alert.symbol or '',
        'market': alert.market or '',
        'venue': alert.venue or '',
        'asset_type': alert.asset_type or '',
    }
    if name is not None:
        data['name'] = name
    return data


def _named(db: Session, rows: list[WatchlistAlert]) -> list[dict[str, Any]]:
    """按 symbol 批量解析展示名（快照优先 → 反查链 → symbol），不做 N+1。"""
    index = NameIndex(db, rows)
    return [alert_to_dict(row, name=index.display_name(row)) for row in rows]


# ── 规则读写 ──


def list_alerts(
    db: Session,
    family_id: int,
    *,
    alert_type: Optional[str] = None,
    symbol: Optional[str] = None,
    item_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """本家庭的提醒规则（可按类型 / 代码 / 自选条目过滤），带展示名供前端直接渲染。

    `item_id` 是旧端点（`?item_id=`）用的兼容过滤：折算成该自选行的业务键四元组后
    在内存里筛（点击频率低，不值得再查一次库）。
    """
    query = db.query(WatchlistAlert).filter(WatchlistAlert.family_id == family_id)
    if alert_type is not None:
        query = query.filter(WatchlistAlert.alert_type == rules.normalize_alert_type(alert_type))
    if symbol:
        query = query.filter(WatchlistAlert.symbol == business_key.clean(symbol))
    rows = query.order_by(WatchlistAlert.symbol.asc(), WatchlistAlert.alert_type.asc(), WatchlistAlert.id.asc()).all()
    if item_id is not None:
        item = _owned_item(db, family_id, item_id)
        if item is None:
            return []
        identity = business_key.item_identity(item)
        rows = [row for row in rows if business_key.rule_identity(row) == identity]
    return _named(db, rows)


def upsert_alert(
    db: Session,
    family_id: int,
    *,
    symbol: str,
    alert_type: str,
    threshold_value: float,
    market: Optional[str] = None,
    venue: Optional[str] = None,
    asset_type: Optional[str] = None,
    is_active: bool = True,
    step_pct: Optional[float] = None,
    item_id: Optional[int] = None,
) -> dict[str, Any]:
    """按业务键新建 / 覆盖规则（同家庭同标的同类型只留一行，唯一约束兜底）。

    边界：
    - `symbol` 必填（业务键的身份段，空值直接拒绝，不做「先存着」）；
    - **无行情品类**（`quotes.has_quote` 为假：经理 / 投顾组合 / 指数）直接拒绝——
      这些标的一辈子取不到报价，规则只会「配了永不响」；
    - `item_id` 只是兼容列：调用方给了就用，没给则查同家庭对应自选行，查不到留 NULL。
    """
    key = business_key.key_of(symbol, alert_type, market=market, venue=venue, asset_type=asset_type)
    if not key[0]:
        raise ValueError('缺少标的代码')
    if not prices.has_quote(key[3]):
        raise ValueError(f'该品类没有可比行情，不支持设置提醒（{key[3] or "未知品类"}）')
    normalized = rules.normalize_alert_type(alert_type)
    threshold = rules.validate_threshold(normalized, threshold_value)
    step = rules.validate_step(step_pct) if normalized in rules.HOLDING_RETURN_TYPES else None

    row = (
        db.query(WatchlistAlert)
        .filter(
            WatchlistAlert.family_id == family_id,
            WatchlistAlert.symbol == key[0],
            WatchlistAlert.market == key[1],
            WatchlistAlert.venue == key[2],
            WatchlistAlert.asset_type == key[3],
            WatchlistAlert.alert_type == normalized,
        )
        .first()
    )
    if row is None:
        # 配额（源 CNB #1684）：只有**新增一行**才消耗额度；覆盖既有规则是改阈值，不增条数。
        alert_quota.ensure_can_add(db, family_id)
        row = WatchlistAlert(
            family_id=family_id,
            symbol=key[0],
            market=key[1],
            venue=key[2],
            asset_type=key[3],
            alert_type=normalized,
            threshold_value=threshold,
            is_active=is_active,
            step_pct=step,
            item_id=item_id,
        )
        db.add(row)
    else:
        row.threshold_value = threshold
        row.is_active = is_active
        row.step_pct = step
        # 重新设置即视为「新的线」：清掉上次触发记录，避免历史状态干扰判断
        row.last_triggered_at = None
        row.last_triggered_value = None
    if row.item_id is None:
        row.item_id = item_id or _watchlist_item_id_for(db, family_id, key[0], key[1], key[2], key[3])
    db.flush()
    db.refresh(row)
    return alert_to_dict(row, name=NameIndex(db, [row]).display_name(row))


def apply_preset_batch(
    db: Session,
    family_id: int,
    *,
    targets: list[dict[str, Any]],
    preset_rules: list[dict[str, Any]],
) -> dict[str, Any]:
    """套用预设模板（源 CNB #1877：一次请求 + 一个事务，只补空缺、不覆盖）。

    为什么要有批量端点：前端 `for 标的 × for 规则 await upsertAlert` 串行发请求，
    选 50 只 = 150 次往返，弹窗只能一直转圈（用户原话「为什么这么慢？用户点了之后
    必须在这个页面上一直等着吗」）。

    口径（与逐条 upsert 完全一致，**不是第二套语义**）：
    - 只补空缺：该标的该类型**已有规则**（含停用 / 已触发）⇒ 跳过（`skipped`），
      不动用户自设的阈值、不清 `last_triggered_at`；
    - 无行情品类（`quotes.has_quote` 为假）⇒ 跳过并记进 `skipped_unsupported`，
      不整批失败（一只经理组合不该让 49 只白设）；
    - 配额：先算「要新增几条」再一次性校验（`quota.ensure_can_add(adding=N)`），
      超限**整批回滚**（`db.rollback()`）并抛 429 / 3006 —— 半批写入比拒绝更糟，
      用户会以为模板只套了一部分而且没法重试（已存在的不再新建 ⇒ 补不回来）；
    - 事务：全部 `db.flush()` 到临时态并在函数内 flush，由视图 `commit`。
    """
    created = 0
    skipped = 0
    skipped_unsupported = 0
    applied_items = 0
    if not targets or not preset_rules:
        return {
            'applied_items': 0,
            'created': 0,
            'skipped': 0,
            'skipped_unsupported': 0,
        }
    normalized = [
        {
            'alert_type': rules.normalize_alert_type(str(rule['alert_type'])),
            'threshold': float(rule['threshold_value']),
        }
        for rule in preset_rules
    ]
    # 先算一遍「会新增几条」，配额一次性校验（`ensure_can_add` 是纯读 + 抛异常）
    existing_rows = db.query(WatchlistAlert).filter(WatchlistAlert.family_id == family_id).all()
    existing_keys = {(business_key.rule_identity(row), row.alert_type) for row in existing_rows}
    plan: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    adding = 0
    for target in targets:
        symbol = (target.get('symbol') or '').strip()
        key = business_key.key_of(
            symbol,
            normalized[0]['alert_type'],
            market=target.get('market'),
            venue=target.get('venue'),
            asset_type=target.get('asset_type'),
        )
        if not key[0] or not prices.has_quote(key[3]):
            skipped_unsupported += len(normalized)
            continue
        identity = key[:4]
        todo = []
        for rule in normalized:
            if (identity, rule['alert_type']) in existing_keys:
                skipped += 1
                continue
            todo.append(rule)
        adding += len(todo)
        if todo:
            plan.append((target, todo))
    alert_quota.ensure_can_add(db, family_id, adding=adding)

    for target, todo in plan:
        symbol = (target.get('symbol') or '').strip()
        for rule in todo:
            data = upsert_alert(
                db,
                family_id,
                symbol=symbol,
                alert_type=rule['alert_type'],
                threshold_value=rule['threshold'],
                market=target.get('market'),
                venue=target.get('venue'),
                asset_type=target.get('asset_type'),
                is_active=True,
            )
            if data is not None:
                created += 1
        if todo:
            applied_items += 1
    return {
        'applied_items': applied_items,
        'created': created,
        'skipped': skipped,
        'skipped_unsupported': skipped_unsupported,
    }


def apply_ops_batch(
    db: Session,
    family_id: int,
    operations: list[dict[str, Any]],
) -> dict[str, int]:
    """提醒规则批量操作（`POST /api/alerts/batch/`，一次请求 + 一个事务）。

    为什么要有它：抽屉保存此前是 4 个串行 POST，卡片级「全部停用 / 全部启用 /
    全部删除」若逐条发请求则是 N 次往返（每次都要鉴权）。

    口径（与逐条端点**完全同一套**，不是第二套语义）：
    - 逐条复用 `upsert_alert` / `update_alert` / `delete_alert`，patch 因此天然保住
      `last_triggered_at`（走 update 而不是覆盖写）；
    - `skipped` 而不是 404：patch / delete 的目标行不存在或不属于本家庭 ⇒ 计进
      `skipped` 并继续。陈旧 UI 是正常情形（别人已删 / 另一标签页已改），
      为一条过期 id 让整批 65 条白跑（或整批 404）比跳过更糟；
    - 校验失败抛 `ValueError`、配额超限抛 `SBException` ⇒ **由视图整批回滚**
      （半批写入无法靠重试补回：已存在的行再 upsert 会变成覆盖）；
    - upsert 传了 `step_pct` 但类型不是持有收益率 ⇒ 明确 `ValueError`（单条端点
      为兼容旧客户端是静默丢弃，批量这边不静默吞字段——抽屉保存是一次性提交，
      吞掉只会让用户以为设上了）。
    """
    applied = 0
    skipped = 0
    for op in operations:
        kind = str(op.get('op') or '').strip()
        if kind == 'upsert':
            alert_type = rules.normalize_alert_type(str(op.get('alert_type') or ''))
            step_pct = op.get('step_pct')
            if step_pct is not None and alert_type not in rules.HOLDING_RETURN_TYPES:
                raise ValueError('只有持有收益率提醒支持再次提醒步进')
            is_active = op.get('is_active')
            upsert_alert(
                db,
                family_id,
                symbol=str(op.get('symbol') or ''),
                alert_type=alert_type,
                threshold_value=op.get('threshold_value'),
                market=op.get('market') or '',
                venue=op.get('venue') or '',
                asset_type=op.get('asset_type'),
                is_active=True if is_active is None else bool(is_active),
                step_pct=step_pct,
            )
            applied += 1
        elif kind == 'patch':
            alert_id = op.get('id')
            if alert_id is None:
                raise ValueError('缺少规则 id')
            data = update_alert(
                db,
                family_id,
                int(alert_id),
                threshold_value=op.get('threshold_value'),
                is_active=op.get('is_active'),
                step_pct=op.get('step_pct'),
            )
            if data is None:
                skipped += 1
            else:
                applied += 1
        elif kind == 'delete':
            alert_id = op.get('id')
            if alert_id is None:
                raise ValueError('缺少规则 id')
            if delete_alert(db, family_id, int(alert_id)):
                applied += 1
            else:
                skipped += 1
        else:
            raise ValueError(f'不支持的批量操作：{kind or "空"}')
    return {'applied': applied, 'skipped': skipped}


def upsert_item_alert(
    db: Session,
    family_id: int,
    item_id: int,
    *,
    alert_type: str,
    threshold_value: float,
    is_active: bool = True,
    step_pct: Optional[float] = None,
) -> dict[str, Any]:
    """旧 item 端点兼容：先解析自选行（不存在抛 `LookupError`），再按它的业务键写规则。"""
    item = _owned_item(db, family_id, item_id)
    if item is None:
        raise LookupError('自选记录不存在')
    return upsert_alert(
        db,
        family_id,
        symbol=item.symbol,
        alert_type=alert_type,
        threshold_value=threshold_value,
        market=item.market,
        venue=item.venue,
        asset_type=item.asset_type,
        is_active=is_active,
        step_pct=step_pct,
        item_id=item.id,
    )


def update_alert(
    db: Session,
    family_id: int,
    alert_id: int,
    *,
    threshold_value: Optional[float] = None,
    is_active: Optional[bool] = None,
    step_pct: Optional[float] = None,
) -> Optional[dict[str, Any]]:
    """改阈值 / 启停 / 步进；都不传等于空操作（仍然做归属校验）。"""
    row = _owned_alert(db, family_id, alert_id)
    if row is None:
        return None
    if threshold_value is not None:
        new_threshold = rules.validate_threshold(row.alert_type, threshold_value)
        if new_threshold != float(row.threshold_value):
            row.last_triggered_value = None
        row.threshold_value = new_threshold
    if step_pct is not None:
        if row.alert_type not in rules.HOLDING_RETURN_TYPES:
            raise ValueError('只有持有收益率提醒支持再次提醒步进')
        row.step_pct = rules.validate_step(step_pct)
        row.last_triggered_value = None
    if is_active is not None:
        row.is_active = bool(is_active)
    db.flush()
    return alert_to_dict(row, name=NameIndex(db, [row]).display_name(row))


def delete_alert(db: Session, family_id: int, alert_id: int) -> bool:
    row = _owned_alert(db, family_id, alert_id)
    if row is None:
        return False
    db.delete(row)
    db.flush()
    return True


def create_family_override(
    db: Session,
    family_id: int,
    *,
    symbol: str,
    alert_type: str,
    threshold_value: float,
    market: Optional[str] = None,
    venue: Optional[str] = None,
    asset_type: Optional[str] = None,
    is_active: bool = False,
) -> WatchlistAlert:
    """「停止提醒」写一条停用覆盖行（不动家庭默认，不影响其他标的）。

    这是系统动作，**不经新增配额校验**——否则满额家庭反而关不掉提醒。
    """
    key = business_key.key_of(symbol, alert_type, market=market, venue=venue, asset_type=asset_type)
    row = (
        db.query(WatchlistAlert)
        .filter(
            WatchlistAlert.family_id == family_id,
            WatchlistAlert.symbol == key[0],
            WatchlistAlert.market == key[1],
            WatchlistAlert.venue == key[2],
            WatchlistAlert.asset_type == key[3],
            WatchlistAlert.alert_type == key[4],
        )
        .first()
    )
    if row is None:
        row = WatchlistAlert(
            family_id=family_id,
            symbol=key[0],
            market=key[1],
            venue=key[2],
            asset_type=key[3],
            alert_type=key[4],
            threshold_value=threshold_value,
            is_active=is_active,
            item_id=_watchlist_item_id_for(db, family_id, key[0], key[1], key[2], key[3]),
        )
        db.add(row)
    else:
        row.is_active = is_active
    db.flush()
    return row


# ── 生效口径 ──


def get_item_alerts(db: Session, family_id: int, item_id: int) -> Optional[dict[str, Any]]:
    """抽屉用（旧端点兼容）：某标的的规则 + 生效口径 + 最新报价。"""
    item = _owned_item(db, family_id, item_id)
    if item is None:
        return None
    identity = business_key.item_identity(item)
    settings = get_settings(db, family_id)
    rows = [
        row
        for row in db.query(WatchlistAlert)
        .filter(WatchlistAlert.family_id == family_id, WatchlistAlert.symbol == identity[0])
        .all()
        if business_key.rule_identity(row) == identity
    ]
    by_type = {r.alert_type: r for r in rows}
    window_days = int(settings[rules.ALERT_DRAWDOWN]['window_days'] or 60)
    quote = prices.load_quotes(db, [(item.symbol, item.asset_type)], window_days).get(item.symbol)
    return {
        'item': {
            'id': item.id,
            'symbol': item.symbol,
            # 展示名（#1684 二轮）：快照缺失（历史导入 / 买入自动入自选无 name）时
            # 直接回兜底会显示成编码，故走全仓唯一反查链（快照优先 → 反查 → symbol）。
            'name': NameIndex(db, [item]).display_name(item),
            'market': item.market or '',
            'asset_type': item.asset_type,
            'venue': item.venue,
        },
        'rules': [alert_to_dict(r) for r in rows],
        'effective': effective_summary(by_type, settings),
        'quote': {
            'latest': quote.latest if quote else None,
            'prev': quote.prev if quote else None,
            'window_high': quote.window_high if quote else None,
            'as_of': quote.as_of.isoformat() if quote and quote.as_of else None,
        },
    }


def effective_summary(by_type: dict[str, WatchlistAlert], settings: dict[str, dict]) -> dict[str, dict]:
    """把「逐标的规则 + 家庭默认」合成前端可展示的生效口径（含来源）。"""
    summary: dict[str, dict] = {}
    for alert_type in rules.MAGNITUDE_TYPES:
        rule = by_type.get(alert_type)
        family_cfg = settings[alert_type]
        if rule is not None:
            summary[alert_type] = {
                'is_enabled': bool(rule.is_active),
                'threshold_value': float(rule.threshold_value),
                'window_days': family_cfg['window_days'],
                'source': 'item',
            }
        elif family_cfg['is_enabled']:
            summary[alert_type] = {
                'is_enabled': True,
                'threshold_value': family_cfg['threshold_value'],
                'window_days': family_cfg['window_days'],
                'source': 'family',
            }
        else:
            summary[alert_type] = {
                'is_enabled': False,
                'threshold_value': family_cfg['threshold_value'],
                'window_days': family_cfg['window_days'],
                'source': 'off',
            }
    return summary


# 扫描入口重导出（#3854）：调用点（旧端点 / 日跑 job / 测试）保持 `alert_service.refresh_alerts` 不变。
from app.services.alerts.scan import refresh_alerts  # noqa: E402,F401  (放文件尾部：scan 反向依赖本模块)
