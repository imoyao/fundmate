# -*- coding: utf-8 -*-
"""账户快照与账本同步概况（D140）回归网。

覆盖三件容易静默失效的事：

1. **口径**：金额一律整数分；缺字段存 NULL 而不是 0（补 0 会让「差多少」失真）；
   基金账户没有 ``totalMarketValue`` 时用 ``totalAsset`` 兜底（与对账口径一致）。
2. **幂等**：同一天同步多次只留一行（同一天连点 / 两个标签页），跨天各留一行。
3. **越权与空态分开**：账本不属于当前家庭 → ``None``（视图 404）；属于但没绑定 →
   ``bound=False`` 的正常空态。把越权伪装成空态会让用户以为换个账本就能看。

另外钉住能力矩阵的**诚实性**：``ready`` 只给真有工具 + 真有落点的能力，
``planned`` 不许被前端当成可用（本测试直接断言状态值，防止「登记即完成」）。
"""

from datetime import datetime, timedelta

import pytest

from app.core.database import user_session
from app.core.time_utils import now_shanghai
from app.models.mcp_account_snapshot import McpAccountSnapshot
from app.services.mcp.account_link import bind
from app.services.mcp.account_snapshot import (
    ledger_sync_overview,
    parse_upstream_summary,
    record_snapshot,
    snapshot_history,
)
from app.services.mcp.sync_capabilities import capabilities_for, family_of


@pytest.fixture
def ledger_id(db):
    from app.domains.ledgers.models import Ledger

    ledger = Ledger(id=11, name='快照测试账本', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()
    return 11


def _record(**overrides):
    payload = {
        'user_id': 1,
        'provider': 'tzzb',
        'group': 'fund_key',
        'upstream_account_id': '80381665',
        'ledger_id': 11,
        'summary': {
            'available_funds': 8127.62,
            'total_market_value': 21481.0,
            'total_asset': 29608.62,
            'total_liability': 0.0,
        },
        'local_market_value': 15181.0,
        'local_position_count': 2,
        'confidence': 'high',
    }
    payload.update(overrides)
    return record_snapshot(**payload)


def _rows():
    with user_session() as db:
        return db.query(McpAccountSnapshot).order_by(McpAccountSnapshot.id).all()


# ── 上游汇总解析 ──
def test_parse_stock_summary_keeps_all_four_fields():
    summary = parse_upstream_summary(
        {
            'totalAsset': '21481.00',
            'totalMarketValue': '21481.00',
            'availableFunds': '8127.62',
            'totalLiability': '0',
        },
        'stock',
    )
    assert summary == {
        'available_funds': 8127.62,
        'total_market_value': 21481.0,
        'total_asset': 21481.0,
        'total_liability': 0.0,
    }


def test_parse_fund_summary_falls_back_to_total_asset():
    """场外基金没有 totalMarketValue：资产就是持仓，不补一个 0 冒充「市值 0」。"""
    summary = parse_upstream_summary({'totalAsset': '88000.5'}, 'fund')
    assert summary['total_market_value'] == 88000.5
    assert summary['available_funds'] is None
    assert summary['total_liability'] is None


def test_parse_missing_fields_are_none_not_zero():
    """上游缺字段 ≠ 资产为零：None 才让前端显示「—」，0 会显示成真的零。"""
    summary = parse_upstream_summary({'holdings': []}, 'stock')
    assert all(value is None for value in summary.values())


# ── 落库：分 / 幂等 / 空值 ──
def test_record_snapshot_stores_cents_and_diff(ledger_id):
    view = _record()

    assert view['as_of'] is not None
    row = _rows()[0]
    assert row.total_asset_cents == 2960862
    assert row.total_market_value_cents == 2148100
    assert row.local_market_value_cents == 1518100
    assert row.local_position_count == 2
    # 展示值回到元；差值一律「上游 − 本地」
    assert view['total_asset'] == 29608.62
    assert view['diff_market_value'] == 6300.0


def test_record_snapshot_upserts_within_the_same_day(ledger_id):
    """同一天再同步 → 覆盖当天那一行（保留最后一次），不是又插一行。"""
    _record()
    _record(
        summary={
            'available_funds': None,
            'total_market_value': 30000.0,
            'total_asset': 30000.0,
            'total_liability': None,
        }
    )

    rows = _rows()
    assert len(rows) == 1
    assert rows[0].total_asset_cents == 3000000
    assert rows[0].available_funds_cents is None


def test_snapshot_history_is_desc_and_ignores_window_when_asked(ledger_id):
    """跨天各留一行；30 天窗口内的查询按日期倒序，第一行即最新。"""
    _record()
    # 直接插一条「昨天」的行：record_snapshot 只会写今天，历史行由这里构造
    yesterday = now_shanghai().replace(tzinfo=None) - timedelta(days=1)
    with user_session() as db:
        db.add(
            McpAccountSnapshot(
                user_id=1,
                provider='tzzb',
                account_group='fund_key',
                upstream_account_id='80381665',
                ledger_id=11,
                snapshot_date=yesterday.date(),
                as_of=yesterday,
                total_asset_cents=2000000,
                local_market_value_cents=1900000,
                local_position_count=1,
                confidence='high',
                source='reconcile',
            )
        )
        db.commit()

    history = snapshot_history(1, 'tzzb', 'fund_key', '80381665')
    assert [item['total_asset'] for item in history] == [29608.62, 20000.0]


# ── 账本同步概况 ──
def test_overview_is_empty_state_when_not_bound(ledger_id):
    data = ledger_sync_overview(1, 11)

    assert data['bound'] is False
    assert data['link'] is None
    assert data['snapshot'] is None
    assert data['capabilities'] == []
    assert data['ledger']['name'] == '快照测试账本'


def test_overview_returns_none_for_foreign_ledger(db):
    """越权必须是 None（视图 404），不能退化成「未绑定」空态。"""
    from app.domains.families.models import Family
    from app.domains.ledgers.models import Ledger

    db.add(Family(id=99, name='别家'))
    db.add(Ledger(id=77, name='别家账本', ledger_type='stock', family_id=99))
    db.commit()

    assert ledger_sync_overview(1, 77) is None
    assert ledger_sync_overview(1, 99999) is None


def test_overview_assembles_binding_snapshot_change_and_capabilities(ledger_id):
    bind(1, 'tzzb', 'fund_key', '80381665', 11)
    _record()
    yesterday = now_shanghai().replace(tzinfo=None) - timedelta(days=1)
    with user_session() as db:
        db.add(
            McpAccountSnapshot(
                user_id=1,
                provider='tzzb',
                account_group='fund_key',
                upstream_account_id='80381665',
                ledger_id=11,
                snapshot_date=yesterday.date(),
                as_of=yesterday,
                total_asset_cents=2000000,
                local_market_value_cents=1900000,
                local_position_count=1,
                confidence='high',
                source='reconcile',
            )
        )
        db.commit()

    data = ledger_sync_overview(1, 11)

    assert data['bound'] is True
    assert data['link']['provider'] == 'tzzb'
    assert data['provider_name'] == '同花顺投资账本'
    assert data['group_label'] == '证券账户'
    assert data['snapshot']['total_asset'] == 29608.62
    # 较上次同步：今天 − 昨天（元）
    assert data['change'] == {'previous_as_of': yesterday.isoformat(), 'total_asset': 9608.62}
    keys = [item['key'] for item in data['capabilities']]
    assert keys == ['position', 'flows', 'snapshot', 'pnl', 'cleared']
    assert all(item['status'] in ('ready', 'planned') for item in data['capabilities'])


# ── 能力矩阵 ──
def test_capabilities_follow_account_family():
    stock = capabilities_for('tzzb', 'fund_key')
    fund = capabilities_for('tzzb', 'fund_id')

    assert {item['key']: item['tool'] for item in stock}['position'] == 'queryStockPosition'
    assert {item['key']: item['tool'] for item in fund}['position'] == 'queryFundAccount'
    # 基金账户没有「已清仓记录」这个工具，整条不列（而不是列成不可用）
    assert 'cleared' not in {item['key'] for item in fund}
    assert family_of('rzrq_fund_key') == 'stock'
    assert family_of('cust_id') == 'fund'
    assert family_of('nope') == ''


def test_capabilities_mark_ready_vs_planned():
    """ready 必须有落点；planned 是上游有、本地还没定义口径——两者不许混淆。"""
    status = {item['key']: item['status'] for item in capabilities_for('tzzb', 'fund_key')}
    assert status['position'] == 'ready'
    assert status['flows'] == 'ready'
    assert status['snapshot'] == 'ready'
    assert status['pnl'] == 'planned'
    assert status['cleared'] == 'planned'


def test_capabilities_unknown_provider_or_group_is_empty():
    """已下架 / 改名后的历史绑定不能让账本页 500，也不能猜一个能力出来。"""
    assert capabilities_for('not-a-provider', 'fund_key') == []
    assert capabilities_for('tzzb', 'nope') == []


def test_snapshot_as_of_is_shanghai_wall_clock():
    """as_of 存朴素东八区墙钟（与 mcp_sync_tasks 同口径），不带时区后缀。"""
    _record()
    row = _rows()[0]
    assert isinstance(row.as_of, datetime)
    assert row.as_of.tzinfo is None
