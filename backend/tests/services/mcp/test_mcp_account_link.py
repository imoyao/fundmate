# -*- coding: utf-8 -*-
"""账户绑定（#3315 阶段②）回归网。

口径（用户拍板 2026-11-28）：绑定粒度 = ledger；权威方向按组默认——
自动账户（证券/两融/爱基金）upstream，手动账户（手工券商/手工基金）local。
绑定是用户意图的当前态：唯一键 upsert，改绑覆盖不报错。
"""

import pytest
from cryptography.fernet import Fernet

from app.core.database import user_session
from app.models.mcp_account_link import McpAccountLink
from app.services.mcp.account_link import (
    AUTHORITY_BY_GROUP,
    bind,
    links_for,
    unbind,
)


@pytest.fixture(autouse=True)
def credential_key(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')


@pytest.fixture
def ledger_id(db):
    from app.domains.ledgers.models import Ledger

    ledger = Ledger(name='绑定测试账本', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()
    return ledger.id


def _get_link(group='fund_key', upstream='80381665'):
    with user_session() as db:
        return (
            db.query(McpAccountLink)
            .filter_by(user_id=1, provider='tzzb', account_group=group, upstream_account_id=upstream)
            .one_or_none()
        )


def test_bind_creates_link_with_default_authority(ledger_id):
    bind(1, 'tzzb', 'fund_key', '80381665', ledger_id)
    link = _get_link()
    assert link is not None
    assert link.ledger_id == ledger_id
    assert link.authority == 'upstream'


def test_authority_defaults_by_group(ledger_id):
    """权威方向按组默认：自动账户 upstream / 手动账户 local（用户拍板口径）。"""
    assert set(AUTHORITY_BY_GROUP) == {
        'fund_key',
        'rzrq_fund_key',
        'cust_id',
        'manual_id',
        'fund_id',
        'connector',
    }
    assert AUTHORITY_BY_GROUP['fund_key'] == 'upstream'
    assert AUTHORITY_BY_GROUP['rzrq_fund_key'] == 'upstream'
    assert AUTHORITY_BY_GROUP['cust_id'] == 'upstream'
    assert AUTHORITY_BY_GROUP['manual_id'] == 'local'
    assert AUTHORITY_BY_GROUP['fund_id'] == 'local'
    assert AUTHORITY_BY_GROUP['connector'] == 'upstream'


def test_bind_upserts_link(ledger_id, db):
    """改绑 = 覆盖落点，不报错不重复（唯一键 upsert）。"""
    bind(1, 'tzzb', 'fund_key', '80381665', ledger_id)
    other = db.query(McpAccountLink).filter_by(user_id=1).count()
    assert other == 1

    from app.domains.ledgers.models import Ledger

    ledger2 = Ledger(name='第二个账本', ledger_type='bank', family_id=1)
    db.add(ledger2)
    db.commit()
    bind(1, 'tzzb', 'fund_key', '80381665', ledger2.id)

    with user_session() as session:
        assert session.query(McpAccountLink).filter_by(user_id=1).count() == 1
        link = _get_link()
        assert link.ledger_id == ledger2.id


def test_bind_rejects_foreign_ledger(db, ledger_id):
    """落点不属于当前家庭 = 拒绝（防跨家庭指认）。"""
    from app.domains.families.models import Family
    from app.domains.ledgers.models import Ledger

    family = Family(id=99, name='别家')
    db.add(family)
    foreign = Ledger(name='别家账本', ledger_type='stock', family_id=99)
    db.add(foreign)
    db.commit()

    with pytest.raises(ValueError, match='不属于当前家庭'):
        bind(1, 'tzzb', 'fund_key', '80381665', foreign.id)
    assert _get_link() is None


def test_bind_rejects_unknown_group(ledger_id):
    with pytest.raises(ValueError, match='未知'):
        bind(1, 'tzzb', 'nope', '1', ledger_id)


def test_unbind_restores_accounts_response(db, ledger_id):
    """解绑幂等；links_for 恢复为空。"""
    bind(1, 'tzzb', 'fund_key', '80381665', ledger_id)
    assert links_for(1, 'tzzb').keys() == {'fund_key:80381665'}
    assert unbind(1, 'tzzb', 'fund_key', '80381665') is True
    assert links_for(1, 'tzzb') == {}
    assert unbind(1, 'tzzb', 'fund_key', '80381665') is False  # 幂等


def test_links_for_carries_ledger_name(db, ledger_id):
    """links_for 带出账本名（向导展示「已绑定到 XX」用）。"""
    bind(1, 'tzzb', 'manual_id', '406776', ledger_id)
    link = links_for(1, 'tzzb')['manual_id:406776']
    assert link['ledger_id'] == ledger_id
    assert link['ledger_name'] == '绑定测试账本'
    assert link['authority'] == 'local'  # 手工券商默认本地为准
