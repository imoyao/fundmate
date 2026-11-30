# -*- coding: utf-8 -*-
"""上游声明读取与账本同步概况（D140）回归网。

判据不是「页面能拿到 JSON」，而是下面四件事任一失效都能被抓到：

- **证据不复制**：声明由审计行投影而来，另建表必然出现「审计有、快照空」的双写不一致；
- **归属精确**：一本账接了证券 + 基金两个上游账户时，两边的声明不能混算出假差额；
- **缺数据是 None**：上游没给 ≠ 资产为零（补 0 会让「差多少」失真，前端还会画成清零）；
- **越权不是空态**：不属于当前家庭的账本返回 None（视图 404），不能伪装成「未绑定」。
"""

import json
from datetime import datetime, timedelta

import pytest

from app.domains.ledgers.models import Ledger
from app.models.mcp_account_link import McpAccountLink
from app.models.mcp_sync_audit import McpSyncAudit
from app.services.mcp.upstream_statement import (
    ledger_sync_overview,
    statement_digest,
    statement_history,
)

BASE = datetime(2026, 11, 30, 19, 0, 0)


@pytest.fixture
def ledger_id(db):
    ledger = Ledger(name='声明测试账本', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()
    db.flush()
    return ledger.id


def _digest(**overrides):
    """默认是一份「四字段齐全」的摘要，overrides 用来单独挖空某一项。"""
    upstream = {
        'available_funds_cents': 812762,
        'total_market_value_cents': 2148100,
        'total_asset_cents': 2148100,
        'total_liability_cents': 0,
    }
    local = {'market_value_cents': 1518100, 'position_count': 2, 'dormant_count': 0}
    diff = {'market_value_cents': 630000}
    upstream.update(overrides.pop('upstream', {}))
    local.update(overrides.pop('local', {}))
    diff.update(overrides.pop('diff', {}))
    return {'upstream': upstream, 'local': local, 'diff': diff}


def _audit(db, ledger_id, *, account='80381665', minutes=0, confidence='high', digest=None, provider='tzzb'):
    row = McpSyncAudit(
        user_id=1,
        provider=provider,
        tool='queryStockPosition',
        accounts_json=json.dumps([{'group': 'fund_key', 'id': account}]),
        confidence=confidence,
        reasons_json='[]',
        forced=False,
        imported=False,
        ledger_id=ledger_id,
        payload='{"totalAsset": "21481.00"}',
        upstream_account_id=account,
        summary_json=None if digest is None else json.dumps(digest),
        created_at=BASE + timedelta(minutes=minutes),
    )
    db.add(row)
    db.commit()
    return row


def _link(db, ledger_id, *, account='80381665', group='fund_key', provider='tzzb', minutes=0):
    row = McpAccountLink(
        user_id=1,
        provider=provider,
        account_group=group,
        upstream_account_id=account,
        ledger_id=ledger_id,
        authority='upstream',
        updated_at=BASE + timedelta(minutes=minutes),
    )
    db.add(row)
    db.commit()
    return row


# ── 摘要生成（写侧）──
def test_digest_keeps_missing_fields_as_none():
    """上游缺项一律 None：补 0 会让「上游总资产 0 元」这种假结论进页面。"""
    digest = statement_digest({'totalAsset': '1000'}, {'marketValue': 500.0}, 'stock')

    assert digest['upstream']['total_asset_cents'] == 100000
    assert digest['upstream']['available_funds_cents'] is None
    assert digest['upstream']['total_liability_cents'] is None
    assert digest['upstream']['total_market_value_cents'] is None
    # 缺市值 ⇒ 差额也算不出来，不能拿「0 − 500」充数
    assert digest['diff']['market_value_cents'] is None


def test_digest_fund_account_uses_total_asset_as_market_value():
    """场外基金没有独立现金账户：缺 totalMarketValue 时用 totalAsset 顶替。

    不兜底的话基金账户的「差额」永远显示占位符——而这栏正是这张卡片的信息核心。
    """
    digest = statement_digest({'totalAsset': '8888.88'}, {'marketValue': 8888.88}, 'fund')

    assert digest['upstream']['total_market_value_cents'] == 888888
    assert digest['diff']['market_value_cents'] == 0


def test_digest_treats_explicit_zero_as_zero_not_missing():
    """上游明说 0（无负债）要存 0；只有「没给」才是 None。"""
    digest = statement_digest({'totalLiability': '0', 'totalAsset': ''}, {}, 'stock')

    assert digest['upstream']['total_liability_cents'] == 0
    assert digest['upstream']['total_asset_cents'] is None


# ── 读侧：历史 ──
def test_history_is_newest_first_and_limited(db, ledger_id):
    _audit(db, ledger_id, minutes=0)
    _audit(db, ledger_id, minutes=10, digest=_digest(upstream={'total_asset_cents': 3000000}))
    _audit(db, ledger_id, minutes=20, digest=_digest(upstream={'total_asset_cents': 4000000}))

    rows = statement_history(1, 'tzzb', ledger_id, '80381665')

    assert [row['total_asset'] for row in rows] == [40000.0, 30000.0]
    assert rows[0]['as_of'] == (BASE + timedelta(minutes=20)).isoformat()


def test_history_is_scoped_to_one_account_and_one_ledger(db, ledger_id):
    """另一账户 / 另一账本的同日声明不能混进来——混了就会算出假的「较上次变化」。"""
    other_ledger = Ledger(name='别的账本', ledger_type='stock', family_id=1)
    db.add(other_ledger)
    db.commit()

    _audit(db, ledger_id, minutes=0, digest=_digest(upstream={'total_asset_cents': 100000}))
    _audit(db, ledger_id, account='99999999', minutes=30, digest=_digest(upstream={'total_asset_cents': 200000}))
    _audit(db, other_ledger.id, minutes=40, digest=_digest(upstream={'total_asset_cents': 300000}))

    rows = statement_history(1, 'tzzb', ledger_id, '80381665')

    assert len(rows) == 1
    assert rows[0]['total_asset'] == 1000.0


def test_history_skips_rows_without_digest(db, ledger_id):
    """调用失败（error）与历史行没有摘要：跳过，不从 payload 反解（反解=读路径依赖报文结构）。"""
    _audit(db, ledger_id, minutes=0, digest=_digest())
    _audit(db, ledger_id, minutes=10, confidence='error', digest=None)

    rows = statement_history(1, 'tzzb', ledger_id, '80381665')

    assert len(rows) == 1
    assert rows[0]['confidence'] == 'high'


def test_history_does_not_let_failed_rows_consume_a_slot(db, ledger_id):
    """失败行不占「最近两条」的名额：否则 LIMIT 会先砍掉真声明，「较上次」凭空消失。"""
    _audit(db, ledger_id, minutes=0, digest=_digest(upstream={'total_asset_cents': 100000}))
    _audit(db, ledger_id, minutes=10, digest=_digest(upstream={'total_asset_cents': 200000}))
    _audit(db, ledger_id, minutes=20, confidence='error', digest=None)

    rows = statement_history(1, 'tzzb', ledger_id, '80381665')

    assert [row['total_asset'] for row in rows] == [2000.0, 1000.0]


def test_history_skips_corrupted_digest_instead_of_raising(db, ledger_id):
    """摘要损坏（手工改库 / 版本错位）不能让账本页 500：跳过这一行，其余照读。"""
    row = _audit(db, ledger_id, minutes=0, digest=_digest())
    row.summary_json = '{not json'
    db.commit()

    assert statement_history(1, 'tzzb', ledger_id, '80381665') == []


# ── 读侧：概况 ──
def test_overview_is_empty_state_when_not_bound(db, ledger_id):
    data = ledger_sync_overview(1, ledger_id)

    assert data is not None
    assert data['bound'] is False
    assert data['link'] is None
    assert data['statement'] is None
    assert data['change'] is None
    assert data['capabilities'] == []


def test_overview_projects_statement_and_change_from_audits(db, ledger_id):
    _link(db, ledger_id)
    _audit(db, ledger_id, minutes=0, digest=_digest(upstream={'total_asset_cents': 2000000}))
    _audit(db, ledger_id, minutes=30, digest=_digest())

    data = ledger_sync_overview(1, ledger_id)

    assert data['bound'] is True
    assert data['link']['upstream_account_id'] == '80381665'
    assert data['group_label'] == '证券账户'
    assert data['provider_name'] == '同花顺投资账本'
    assert data['statement']['total_asset'] == 21481.0
    assert data['statement']['available_funds'] == 8127.62
    assert data['statement']['local_market_value'] == 15181.0
    assert data['statement']['diff_market_value'] == 6300.0
    # 「较上次同步」= 两次声明之差（1481 元），不是「较昨日」
    assert data['change'] == {'previous_as_of': BASE.isoformat(), 'total_asset': 1481.0}
    assert [item['key'] for item in data['capabilities']] == [
        'position',
        'flows',
        'statement',
        'pnl',
        'cleared',
    ]


def test_overview_picks_the_account_with_the_newest_statement(db, ledger_id):
    """一本账接了证券 + 基金两个上游账户：展示**最近声明**的那个，不是最近改绑的那个。"""
    _link(db, ledger_id, account='80381665', minutes=60)
    _link(db, ledger_id, account='F0001', group='fund_id', minutes=0)
    _audit(db, ledger_id, account='80381665', minutes=10, digest=_digest())
    _audit(db, ledger_id, account='F0001', minutes=50, digest=_digest(local={'position_count': 9}), provider='tzzb')

    data = ledger_sync_overview(1, ledger_id)

    assert data['link']['upstream_account_id'] == 'F0001'
    assert data['group_label'] == '手工基金'
    assert data['statement']['local_position_count'] == 9


def test_overview_returns_none_for_foreign_or_missing_ledger(db):
    """越权与不存在一律 None（视图 404）：不能返回「未绑定」空态骗用户换个账本就能看。"""
    foreign = Ledger(name='别家账本', ledger_type='stock', family_id=99)
    db.add(foreign)
    db.commit()

    assert ledger_sync_overview(1, foreign.id) is None
    assert ledger_sync_overview(1, 999999) is None


def test_capabilities_are_empty_for_unknown_provider(db, ledger_id):
    """provider 下架 / 改名后的历史绑定：能力清单按空处理，账本页不能 500。"""
    _link(db, ledger_id, provider='retired_provider')
    _audit(db, ledger_id, provider='retired_provider', digest=_digest())

    data = ledger_sync_overview(1, ledger_id)

    assert data['bound'] is True
    assert data['statement'] is not None
    assert data['capabilities'] == []
