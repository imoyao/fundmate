# -*- coding: utf-8 -*-
"""基金经理变更事件的**检测与投递**（#3982）。

## 事件怎么来（不落事件表）

`manager_tenures` 一行 = 「某人 × 某基金 × 某个时间段的在任」，字段只有日期
（`start_date` 非空、`end_date` 可空 = 仍在任）。于是两类变更可以**确定性派生**：

======================  ==========================================================
变化                    判定
======================  ==========================================================
离任                    ``end_date`` 落在回看窗口内
新任 / 增聘              ``start_date`` 落在回看窗口内（新插入的行或新分段的起始日）
======================  ==========================================================

没有第三类判据：**不用** `fund_manager_em` 的人员名单反推「某人不在列表里 = 离任」。
那个接口没有任期维度（一周内反复抓到同一批人，无法区分「离任」与「今天没抓到」），
按它反推会把抓取抖动当成人事变动。宁可漏报（本地没有任期行的经理不产生事件）。

## 为什么不起一张事件表

事件是 `manager_tenures` 的**纯函数**：同一批任期行派生出同一批事件，落表就多了一份
需要跟任期表对齐的真相，且要处理「任期行被上游改写」「多实例并发写」等一致性问题。
去重靠**通知自身的 `(family_id, dedup_key)`**：锚点取**事件日期**而不是「今天」，
所以同一事件跨天重跑只落一条，也不需要记住「上次扫到哪」。

## 覆盖范围（按需刷新，不做全市场巡检）

候选基金 = 「事件提醒生效的已关注标的」：

- 自选 / 持仓里的**基金**（`asset_type='fund'`）；
- 自选里的**经理**（`asset_type='manager'`，符号 `MGR_<mgr_code>`）→ 他为在任
  （`end_date IS NULL`）或窗口内离任的基金。这一条不可省：用户跟的是人，
  他从某只基金离任正是要提醒的事，而那批基金未必在用户自选里。

「生效」= 逐标的订阅优先，否则回落家庭默认（`events.effective_enabled`）。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from loguru import logger
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from app.core.notification_categories import NotificationSourceType
from app.domains.funds.models import Fund, Manager, ManagerTenure
from app.services.alerts import events as event_cfg
from app.services.alerts.targets import collect_targets
from app.services.manager.manager_code import bare_manager_code
from app.services.notification import notification_service

#: 回看窗口（天）。用途不是「让事件晚 30 天报」，而是**首次开启时不灌历史**：
#: 任期表里存量 500+ 行横跨数年，没有窗口的话，用户刚打开开关就会收到半年前的换帅消息。
#: 窗口内重复扫到的事件由 dedup_key（锚点 = 事件日期）吸收，不会重复提醒。
LOOKBACK_DAYS = 30


def _scope(db: Session, family_id: int) -> tuple[dict[str, str], set[str]]:
    """事件提醒生效的范围：`(fund_code -> 名字, mgr_code 集合)`。

    名字取自选 / 持仓上的快照（比 `funds.name` 更贴近用户看到的叫法），缺失时回落到
    `funds.name`（在检测阶段补）。
    """
    settings = event_cfg.get_event_settings(db, family_id)
    subscriptions = event_cfg.load_subscriptions(db, family_id)
    event_type = event_cfg.EVENT_MANAGER_CHANGE

    def _enabled(identity: tuple, symbol: str) -> bool:
        sub = subscriptions.get(identity + (event_type,))
        if sub is None:
            # 订阅行按 symbol 兜底：经理的 `market` / `venue` 在不同写入路径下可能不同
            # （自选 `MGR_x` 没有真实市场实体），但代码本身在家庭内唯一。
            for key, row in subscriptions.items():
                if key[0] == symbol and key[4] == event_type:
                    sub = row
                    break
        return event_cfg.effective_enabled(settings, sub, event_type)

    funds: dict[str, str] = {}
    managers: set[str] = set()
    for target in collect_targets(db, family_id):
        if not _enabled(target.identity, target.symbol):
            continue
        if target.asset_type == 'manager':
            code = bare_manager_code(target.symbol)
            if code:
                managers.add(code.lower())
        elif target.asset_type == 'fund':
            funds[target.symbol] = target.name or ''

    # 订阅表里可能有「既不在自选也不在持仓」的标的（规则先行写入），与
    # `targets._rule_only_targets` 同一取舍：写进去了就该被评估。
    for key, row in subscriptions.items():
        if key[4] != event_type or not row.is_active or key[0] in funds:
            continue
        if key[3] == 'fund':
            funds.setdefault(key[0], '')
        elif key[3] == 'manager':
            code = bare_manager_code(key[0])
            if code:
                managers.add(code.lower())
    return funds, managers


def _fund_rows(db: Session, codes: list[str]) -> dict[str, tuple[int, str]]:
    """`fund_code -> (funds.id, funds.name)`；本地没有该基金的直接缺席（不猜）。"""
    if not codes:
        return {}
    rows = db.query(Fund.id, Fund.fund_code, Fund.name).filter(Fund.fund_code.in_(codes)).all()
    return {code: (fund_id, name or '') for fund_id, code, name in rows}


def _fund_rows_by_id(db: Session, fund_ids: list[int]) -> dict[int, tuple[str, str]]:
    """`funds.id -> (fund_code, funds.name)`（经理维度的基金未必在自选里，名字只能取这里）。"""
    if not fund_ids:
        return {}
    rows = db.query(Fund.id, Fund.fund_code, Fund.name).filter(Fund.id.in_(fund_ids)).all()
    return {fund_id: (code or '', name or '') for fund_id, code, name in rows}


def _fund_ids_of_managers(db: Session, manager_codes: set[str], since: date) -> set[int]:
    """自选经理名下「在任或窗口内离任」的基金 id。

    窗口条件不能省：经理从某只基金离任后 `current` 翻成 False、`end_date` 落在那天，
    只按「在任」取会**恰好在那一天把这只基金漏掉**——而那正是要提醒的那一天。
    """
    if not manager_codes:
        return set()
    rows = (
        db.query(ManagerTenure.fund_id)
        .join(Manager, Manager.id == ManagerTenure.mgr_id)
        .filter(func.lower(Manager.mgr_code).in_(sorted(manager_codes)))
        .filter(or_(ManagerTenure.end_date.is_(None), ManagerTenure.end_date >= since))
        .distinct()
        .all()
    )
    return {row[0] for row in rows}


def _changes_in_window(db: Session, fund_ids: set[int], since: date, until: date) -> dict[int, list[dict]]:
    """`funds.id -> [{date, kind, manager, fund_code}]`（窗口内的离任 / 新任）。"""
    if not fund_ids:
        return {}
    rows = (
        db.query(
            ManagerTenure.fund_id,
            Manager.name,
            ManagerTenure.start_date,
            ManagerTenure.end_date,
            Fund.fund_code,
        )
        .join(Manager, Manager.id == ManagerTenure.mgr_id)
        .join(Fund, Fund.id == ManagerTenure.fund_id)
        .filter(ManagerTenure.fund_id.in_(sorted(fund_ids)))
        .filter(
            or_(
                and_(
                    ManagerTenure.end_date.isnot(None),
                    ManagerTenure.end_date >= since,
                    ManagerTenure.end_date <= until,
                ),
                and_(ManagerTenure.start_date >= since, ManagerTenure.start_date <= until),
            )
        )
        .order_by(ManagerTenure.fund_id.asc(), ManagerTenure.start_date.asc())
        .all()
    )
    out: dict[int, list[dict[str, Any]]] = {}
    for fund_id, mgr_name, start_date, end_date, fund_code in rows:
        bucket = out.setdefault(fund_id, [])
        if start_date and since <= start_date <= until:
            bucket.append({'date': start_date, 'kind': '新任', 'manager': mgr_name or '', 'fund_code': fund_code})
        if end_date and since <= end_date <= until:
            bucket.append({'date': end_date, 'kind': '离任', 'manager': mgr_name or '', 'fund_code': fund_code})
    return out


def _candidates(
    fund_names: dict[str, str],
    changes: dict[str, list[dict]],
) -> list[dict[str, Any]]:
    """按**基金**合并成通知候选，锚点取该基金本轮最新的事件日期。

    为什么不是「按事件日期分条」：换帅在源数据里天然是**两天**（老的一行 `end_date=D`、
    新的一行 `start_date=D+1`），按日期分会把一次换帅拆成两条消息，用户还得自己对起来。
    按基金合并后，同一天的多位经理变更是一条，跨天的换帅在第二天变成
    「A 离任；B 新任」再补一条——**第二次带的是新增信息**，不是重复。

    锚点 = 该组最新事件日期（不是「今天」）：所以「没有新任期行」的那些天重跑
    仍然算出同一个 dedup_key，幂等成立。
    """
    candidates: list[dict[str, Any]] = []
    for fund_code, items in changes.items():
        if not items:
            continue
        event_date = max(item['date'] for item in items)
        title, body = event_cfg.manager_change_message(
            fund_names.get(fund_code) or fund_code,
            [{'kind': i['kind'], 'manager': i['manager']} for i in items],
            event_date,
        )
        candidates.append(
            {
                'level': event_cfg.EVENT_LEVEL,
                'category': event_cfg.NOTIFICATION_CATEGORY,
                'title': title,
                'body': body,
                'dedup_key': notification_service.build_dedup_key(
                    NotificationSourceType.WATCHLIST_ALERT.value,
                    f'{fund_code}:mgr',
                    event_date,
                ),
                'source_type': NotificationSourceType.WATCHLIST_ALERT.value,
                'source_key': fund_code,
            }
        )
    return candidates


def refresh_manager_change_alerts(db: Session, family_id: int, *, today: Optional[date] = None) -> int:
    """跑一次本家庭的基金经理变更提醒，返回新建通知数（幂等，不写事件表）。

    零副作用前提：本函数**只读库内任期行 + 写通知**，不外呼任何数据源。任期行由
    `manager_tenure` 同步 job 按目标池刷新（见 `daily_scheduler` 的该 job 注释）。
    """
    day = today or date.today()
    since = day - timedelta(days=LOOKBACK_DAYS)
    fund_names, manager_codes = _scope(db, family_id)
    if not fund_names and not manager_codes:
        return 0

    fund_rows = _fund_rows(db, sorted(fund_names))
    if len(fund_rows) < len(fund_names):
        # 已关注但 `funds` 表里没有的代码 join 不上任期行，自然缺席（不猜、不报错）。
        logger.debug(f'事件提醒：{len(fund_names) - len(fund_rows)} 只已关注基金在 funds 表中不存在，跳过')

    fund_ids = {fund_id for fund_id, _name in fund_rows.values()}
    fund_ids |= _fund_ids_of_managers(db, manager_codes, since)
    if not fund_ids:
        return 0

    changes = _changes_in_window(db, fund_ids, since, day)
    if not changes:
        return 0

    # 名字口径：自选 / 持仓快照优先（用户看到的叫法），缺失回落到 `funds.name`。
    id_rows = _fund_rows_by_id(db, sorted(changes))
    grouped: dict[str, list[dict]] = {}
    name_by_code: dict[str, str] = {}
    for fund_id, items in changes.items():
        code, official_name = id_rows.get(fund_id, ('', ''))
        if not code:
            continue
        name_by_code[code] = fund_names.get(code) or official_name or code
        grouped.setdefault(code, []).extend(items)

    created = notification_service.emit_many(db, family_id, _candidates(name_by_code, grouped))
    if created:
        logger.info(f'基金经理变更提醒：家庭 {family_id} 本轮新增 {created} 条（窗口 {LOOKBACK_DAYS} 天）')
    return created
