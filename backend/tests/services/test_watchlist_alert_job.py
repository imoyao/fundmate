# -*- coding: utf-8 -*-
"""自选提醒 job 回归（源 CNB #1684）：让「配了会响」真的成立。

覆盖：
1. 逐家庭独立事务：3 家家庭里第 2 个抛异常 ⇒ 家庭 1、3 的通知仍在库；
2. 幂等：同一份行情跑两次 ⇒ 第二次 `alerts_created=0`（dedup_key 兜底）；
3. 空库 / 无自选家庭不抛错、success 空跑；
4. 四处登记齐全（`_JOB_TEMPLATES` / `REST_DAY_JOB_NAMES` / `build_execution_plan` /
   `orchestrator._register_jobs`）——少一处就有「看起来在跑其实没跑」。
"""

from datetime import date

import pytest

from app.domains.families.models import Family
from app.domains.notification.models import Notification
from app.domains.price_history.models import PriceHistory
from app.domains.securities.models import Security
from app.domains.watchlist.models import WatchlistAlert, WatchlistItem
from app.services import scheduler as ds
from app.services.alerts import service as alert_service
from app.services.alerts.business_key import canonical_identity
from app.services.sync.jobs.watchlist_alert_job import WatchlistAlertJob
from app.services.sync.orchestrator import DataSyncOrchestrator, build_execution_plan


def _ensure_family(db, family_id: int) -> None:
    if db.query(Family.id).filter(Family.id == family_id).first() is None:
        db.add(Family(id=family_id, name=f'家庭{family_id}'))
        db.flush()


def _seed_item(db, family_id: int, symbol: str = 'SH600519', name: str = '贵州茅台') -> WatchlistItem:
    _ensure_family(db, family_id)
    item = WatchlistItem(
        symbol=symbol, name=name, family_id=family_id, asset_type='stock', venue='EXCHANGE', market='CN_A'
    )
    db.add(item)
    db.flush()
    symbol, market, venue, asset_type = canonical_identity(item.symbol, item.market, item.venue, item.asset_type)
    db.add(
        WatchlistAlert(
            item_id=item.id,
            family_id=item.family_id,
            symbol=symbol,
            market=market,
            venue=venue,
            asset_type=asset_type,
            alert_type='PRICE_UP',
            threshold_value=1500.0,
        )
    )
    db.flush()
    return item


def _seed_prices(db, symbol: str = 'SH600519', closes=(('2026-11-06', 1600.0), ('2026-11-07', 1520.0))) -> None:
    security = db.query(Security).filter(Security.symbol == symbol).first()
    if security is None:
        security = Security(symbol=symbol, name='测试证券', market='CN_A', type='stock')
        db.add(security)
        db.flush()
    for iso_day, close in closes:
        db.add(
            PriceHistory(
                security_id=security.id,
                symbol=symbol,
                trade_date=date.fromisoformat(iso_day),
                close=close,
            )
        )
    db.flush()


@pytest.fixture(autouse=True)
def _clean_notifications(db):
    yield
    db.query(Notification).delete()
    db.query(WatchlistAlert).delete()
    db.query(WatchlistItem).delete()
    db.commit()


def test_job_emits_notification_and_is_idempotent(db):
    """扫描真写出一条到价提醒；同一份行情再跑一次不重复写。"""
    _seed_item(db, 1)
    _seed_prices(db)
    db.commit()

    first = WatchlistAlertJob(db).run()
    assert first['status'] == 'success'
    assert first['stats']['alerts_created'] == 1
    assert db.query(Notification).filter(Notification.family_id == 1).count() == 1

    # 到价一次性：规则已被停用；再跑一遍既不重复写、也不报错
    second = WatchlistAlertJob(db).run()
    assert second['stats']['alerts_created'] == 0
    assert db.query(Notification).filter(Notification.family_id == 1).count() == 1
    assert db.query(WatchlistAlert).one().is_active is False


def test_watchlist_and_rule_market_dimension_are_one_target(db):
    """自选行 market 存交易所命名空间（SZ），规则行存契约市场（CN_A）：同一只标的必须合并成一个目标。

    回归：两者被当成两个身份时，家庭默认/规则会对同一 symbol 各产出一条相同 dedup_key 的候选，
    `emit_many` flush 撞 `uq_notification_family_dedup`。
    """
    _ensure_family(db, 1)
    db.add(
        WatchlistItem(
            symbol='SZ159316',
            name='创新药ETF',
            family_id=1,
            asset_type='etf',
            venue='EXCHANGE',
            market='SZ',
        )
    )
    db.add(
        WatchlistAlert(
            item_id=None,
            family_id=1,
            symbol='SZ159316',
            market='CN_A',
            venue='EXCHANGE',
            asset_type='etf',
            alert_type='DRAWDOWN',
            threshold_value=10.0,
            is_active=True,
        )
    )
    db.flush()
    _seed_prices(db, symbol='SZ159316', closes=(('2026-12-29', 100.0), ('2026-12-30', 80.0)))
    db.commit()

    result = WatchlistAlertJob(db).run()
    assert result['status'] == 'success'
    assert result['stats']['alerts_created'] == 1
    assert db.query(Notification).count() == 1


def test_one_family_failure_does_not_rollback_others(db, monkeypatch):
    """第 2 家扫描抛异常 ⇒ 家庭 1、3 的通知仍在（逐家庭独立事务）。"""
    for fid in (1, 2, 3):
        _seed_item(db, fid, symbol=f'SH60000{fid}', name=f'标的{fid}')
    for fid in (1, 2, 3):
        _seed_prices(db, symbol=f'SH60000{fid}')
    db.commit()

    real_refresh = alert_service.refresh_alerts

    def flaky(session, family_id, **kwargs):
        if family_id == 2:
            raise RuntimeError('模拟该家庭写入失败')
        return real_refresh(session, family_id, **kwargs)

    monkeypatch.setattr('app.services.alerts.service.refresh_alerts', flaky)
    result = WatchlistAlertJob(db).run()
    assert result['stats']['failed'] == 1
    assert db.query(Notification).filter(Notification.family_id == 1).count() == 1
    assert db.query(Notification).filter(Notification.family_id == 3).count() == 1
    assert db.query(Notification).filter(Notification.family_id == 2).count() == 0


def test_empty_db_is_success_noop(db):
    """空库（没有家庭）⇒ success 空跑，不抛错、不写通知。"""
    result = WatchlistAlertJob(db).run()
    assert result['status'] == 'success'
    assert result['stats']['alerts_created'] == 0
    assert db.query(Notification).count() == 0


def test_family_without_alerts_is_counted_as_scanned(db):
    """有家庭但没有任何规则/家庭默认 ⇒ 不查行情、不写通知，扫描计数仍记 1 家。"""
    _ensure_family(db, 1)
    db.commit()
    result = WatchlistAlertJob(db).run()
    assert result['status'] == 'success'
    assert result['stats']['families_scanned'] == 1
    assert result['stats']['alerts_created'] == 0


def test_max_families_truncates_explicitly(db):
    """家庭数上限生效时显式记 truncated=True（不静默截断）。"""
    for fid in (1, 2, 3):
        _ensure_family(db, fid)
    db.commit()
    job = WatchlistAlertJob(db, max_families=2)
    result = job.run()
    assert result['stats']['families_scanned'] == 2
    assert result['stats']['truncated'] is True


def test_job_is_registered_in_all_four_places(db):
    """四处登记齐全（缺一处就有「看起来在跑其实没跑」）。"""
    template_names = [t[0] for t in ds._JOB_TEMPLATES]
    assert 'watchlist_alert' in template_names, '必须在 _JOB_TEMPLATES 里（APScheduler 入口）'
    spec = next(t for t in ds._JOB_TEMPLATES if t[0] == 'watchlist_alert')
    assert spec[4] is None, 'target_kind 必须是 None：目标池是家庭表，不是 fund/stock 代码池'

    assert 'watchlist_alert' in ds.REST_DAY_JOB_NAMES, '休市日必须照跑（周末补的净值才刚就绪）'

    plan = [name for name, _ in build_execution_plan({})]
    assert 'watchlist_alert' in plan, '一次性进程只认 build_execution_plan'
    assert plan.index('watchlist_alert') < plan.index('asset_snapshot'), '必须排在资产快照之前'

    orchestrator = DataSyncOrchestrator(db)
    assert isinstance(orchestrator.jobs['watchlist_alert'], WatchlistAlertJob)


def test_cron_defaults_after_quote_jobs():
    """默认 cron 必须晚于净值 21:30 / 现价 22:15（判的就是当日价）。"""
    spec = next(s for s in ds.load_config({}).jobs if s.job_name == 'watchlist_alert')
    assert spec.cron == ds.DEFAULT_WATCHLIST_ALERT_CRON == '20 22 * * *'
    assert spec.target_kind is None
