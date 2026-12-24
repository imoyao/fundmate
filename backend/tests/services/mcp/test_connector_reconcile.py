# -*- coding: utf-8 -*-
"""连接器对账闭环回归（能力执行层 → 快照归一化 → sync_flow 比对 → 审计/绑定/API）。

判据：
- 上游只有市值/收益（无份额/成本）时按 ``market_value`` 口径比对，不伪造数量/成本差异；
- 非数字代码（XCOVSEX / hqb）不因 ``_digits`` 归一被丢掉；
- 仍只读（``wrote=False``，不写持仓/流水），审计行带原始快照 + 声明摘要；
- ``/links/`` 绑定连接器账户不再 422（此前 ACCOUNT_GROUPS 缺 connector 组导致）。
"""

import json

import pytest
from cryptography.fernet import Fernet

from app.core.database import user_session
from app.domains.ledgers.models import Ledger
from app.models.mcp_account_link import McpAccountLink
from app.models.mcp_sync_audit import McpSyncAudit
from app.services.connectors import ConnectorError, ttfund_data, ttskill
from app.services.connectors.actions import HOLDING_CAPABILITY, capability_available, run_action, supports_account_sync
from app.services.connectors.errors import ConnectorAuthError
from app.services.connectors.ttfund_holdings import build_holding_snapshot
from app.services.mcp import sync_task
from app.services.mcp.connector_reconcile import validate_connector_sync
from app.services.mcp.sync_flow import SyncSelectionError, run_reconcile
from app.services.mcp.user_credentials import save_cli_login_credential

_LEDGER_ID = 11
_ACCOUNT = {'group': 'connector', 'id': 'ttfund'}

HOLDING_TOTAL = {
    'total': '5647.15',
    'fund': '4500.00',
    'hqb': '0.00',
    'tg': '1147.15',
    'gdlc': '0.00',
    'pension': '0.00',
    'gold': '0.00',
}
HOLDING_LIST = [
    {
        'fundCode': '017787',
        'fundName': '万家宏观择时多策略C',
        'assetValue': '2500.00',
        'holdProfit': '-22.74',
        'holdProfitRate': '-0.90%',
        'ptype': 'fund',
    },
    {
        'fundCode': '019053',
        'fundName': '华商元亨混合C',
        'assetValue': '2000.00',
        'holdProfit': '-15.04',
        'holdProfitRate': '-0.75%',
        'ptype': 'fund',
    },
    {
        'fundCode': 'XCOVSEX',
        'fundName': '越海',
        'assetValue': '1147.15',
        'holdProfit': '--',
        'holdProfitRate': '--',
        'ptype': 'tg',
    },
]


@pytest.fixture(autouse=True)
def credential_key(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')


@pytest.fixture
def sync_ledger(db):
    db.add(Ledger(id=_LEDGER_ID, name='连接器对账落点', ledger_type='fund', family_id=1))
    db.commit()


@pytest.fixture
def ttfund_cred(db):
    save_cli_login_credential(
        1,
        'ttfund',
        access_token='tok-' + 'test',
        refresh_token='ref-' + 'test',
        device_private_key_pem='dummy-pem',
        device_public_key='dummy-pub',
        session_id='ses_test',
        expires_in=3600,
    )


@pytest.fixture
def fake_gateway(monkeypatch):
    calls = []

    def fake_invoke(access_token, session_id, private_key_pem, *, skill_id, skill_version, action, fields=None):
        calls.append((skill_id, action, fields))
        if skill_id == 'ACCOUNT_HOLDING' and action == 'holding_total':
            return {
                'raw_result': {'status_code': 200, 'body': {'success': True, 'holding_total_result': HOLDING_TOTAL}}
            }
        if skill_id == 'ACCOUNT_HOLDING' and action == 'holding_list':
            return {
                'raw_result': {
                    'status_code': 200,
                    'body': {'success': True, 'holding_list_result': HOLDING_LIST},
                }
            }
        raise AssertionError(f'意外的上游调用 {skill_id}/{action}')

    monkeypatch.setattr(ttskill, 'invoke_skill', fake_invoke)
    return calls


def _last_audit() -> McpSyncAudit | None:
    with user_session() as session:
        return session.query(McpSyncAudit).order_by(McpSyncAudit.id.desc()).first()


# ── 能力执行层 ──
def test_action_registry_exposes_holding_snapshot_and_blocks_writes(ttfund_cred, fake_gateway):
    assert supports_account_sync('ttfund') is True
    assert capability_available('ttfund', HOLDING_CAPABILITY) is True
    assert capability_available('ttfund', 'FUND_TRADE_ENTRY') is False
    assert supports_account_sync('qieman') is False

    snapshot = run_action('ttfund', HOLDING_CAPABILITY, 1)
    assert snapshot.provider == 'ttfund'
    assert snapshot.capability == HOLDING_CAPABILITY
    assert snapshot.summary['totalMarketValue'] == pytest.approx(5647.15)
    assert [item['code'] for item in snapshot.items] == ['017787', '019053', 'XCOVSEX']
    # 无份额/成本字段：保持 None，不补 0；'--' 收益同样保持 None
    assert snapshot.items[0]['quantity'] is None
    assert snapshot.items[0]['marketValue'] == pytest.approx(2500.0)
    assert snapshot.items[2]['profit'] is None
    assert [call[:2] for call in fake_gateway] == [
        ('ACCOUNT_HOLDING', 'holding_total'),
        ('ACCOUNT_HOLDING', 'holding_list'),
    ]

    with pytest.raises(ConnectorError) as exc:
        run_action('ttfund', 'FUND_TRADE_ENTRY', 1)
    assert exc.value.code == 'forbidden'


def test_build_holding_snapshot_keeps_reasons_for_missing_and_bad_rows():
    built = build_holding_snapshot(
        {'total': None},
        [{'fundName': '缺代码'}, '不是字典', {'fundCode': 'A', 'assetValue': '--'}],
    )
    assert built['items'] == [
        {
            'code': 'A',
            'name': '',
            'quantity': None,
            'costPrice': None,
            'currentPrice': None,
            'marketValue': None,
            'profit': None,
            'holdDays': None,
            'assetType': '',
        }
    ]
    assert any('缺少总资产' in reason for reason in built['reasons'])
    assert any('2 条无法解析' in reason for reason in built['reasons'])

    empty = build_holding_snapshot({'total': '0'}, [])
    assert any('持仓明细为空' in reason for reason in empty['reasons'])


# ── 对账引擎 ──
def test_connector_reconcile_compares_market_value(ttfund_cred, fake_gateway, sync_ledger, make_position):
    make_position(symbol='OF017787', quantity=1000, avg_price=2.0, current_price=2.5, ledger_id=_LEDGER_ID)
    # 本地市值 1800 vs 上游 2000：差 10%，按市值口径报 market_value_diff（不报数量/成本差）
    make_position(symbol='OF019053', quantity=1000, avg_price=1.8, current_price=1.8, ledger_id=_LEDGER_ID)
    make_position(symbol='OF000001', quantity=500, avg_price=1.5, current_price=2.0, ledger_id=_LEDGER_ID)
    make_position(symbol='SZ000002', quantity=0, avg_price=10.0, current_price=10.0, ledger_id=_LEDGER_ID)

    result = run_reconcile('ttfund', 1, [_ACCOUNT], _LEDGER_ID)

    assert result['mode'] == 'reconcile' and result['wrote'] is False
    assert result['compare_dimension'] == 'market_value'
    assert result['tool'] == 'ACCOUNT_HOLDING'
    assert result['ledger']['id'] == _LEDGER_ID
    statuses = {row['code']: row['status'] for row in result['rows']}
    assert statuses == {
        '017787': 'match',
        '019053': 'market_value_diff',
        'XCOVSEX': 'only_upstream',
        '000001': 'only_local',
    }
    diff_row = next(row for row in result['rows'] if row['code'] == '019053')
    assert diff_row['diff']['marketValue'] == pytest.approx(200.0)
    assert diff_row['diff']['quantity'] is None
    assert diff_row['diff']['costPrice'] is None
    assert diff_row['upstream']['quantity'] is None
    counts = result['counts']
    assert counts['upstream'] == 3
    assert counts['match'] == 1
    assert counts['market_value_diff'] == 1
    assert counts['only_upstream'] == 1
    assert counts['only_local'] == 1
    assert counts['dormant_local'] == 1

    summary = result['account_summary']
    assert summary['upstream'] == {
        'availableFunds': None,
        'totalMarketValue': 5647.15,
        'totalAsset': 5647.15,
        'totalLiability': None,
    }
    assert summary['local']['positionCount'] == 3
    assert summary['local']['marketValue'] == pytest.approx(5300.0)
    assert summary['diff']['marketValue'] == pytest.approx(347.15)

    # 只读 + 绑定 + 审计（原始快照与摘要同行）
    with user_session() as session:
        assert session.query(McpAccountLink).filter_by(user_id=1, provider='ttfund', account_group='connector').one()
    row = _last_audit()
    assert row is not None
    assert row.provider == 'ttfund'
    assert row.tool == 'ACCOUNT_HOLDING'
    assert row.confidence in ('high', 'low')
    assert row.imported is False and row.forced is False
    assert row.upstream_account_id == 'ttfund'
    payload = json.loads(row.payload)
    assert payload['holding_total_result']['total'] == '5647.15'
    assert len(payload['holding_list_result']) == 3
    digest = json.loads(row.summary_json)
    assert digest['upstream']['total_market_value_cents'] == 564715
    assert digest['local']['market_value_cents'] == 530000
    assert digest['diff']['market_value_cents'] == 34715


def test_connector_reconcile_accepts_non_numeric_code_match(ttfund_cred, monkeypatch, sync_ledger, make_position):
    """XCOVSEX 这类纯字母代码：本地 symbol 也保字母键，不能因 _digits 变空串被漏掉。"""
    monkeypatch.setattr(ttfund_data, 'fetch_holding_total', lambda connector, user_id: {'total': '1147.15'})
    monkeypatch.setattr(
        ttfund_data,
        'fetch_holding_list',
        lambda connector, user_id: [
            {'fundCode': 'XCOVSEX', 'fundName': '越海', 'assetValue': '1147.15', 'holdProfit': '--', 'ptype': 'tg'}
        ],
    )
    make_position(symbol='XCOVSEX', quantity=10, avg_price=100.0, current_price=114.715, ledger_id=_LEDGER_ID)

    result = run_reconcile('ttfund', 1, [_ACCOUNT], _LEDGER_ID)

    row = next(row for row in result['rows'] if row['code'] == 'XCOVSEX')
    assert row['status'] == 'match'
    assert row['local']['quantity'] == pytest.approx(10.0)


def test_connector_validation_rejects_bad_group_and_empty(ttfund_cred, sync_ledger):
    with pytest.raises(SyncSelectionError, match='账户'):
        validate_connector_sync('ttfund', 1, [], _LEDGER_ID)
    with pytest.raises(SyncSelectionError, match='未知的账户类型'):
        validate_connector_sync('ttfund', 1, [{'group': 'fund_key', 'id': '1'}], _LEDGER_ID)


def test_connector_auth_failure_audits_error_and_surfaces_message(ttfund_cred, sync_ledger, monkeypatch):
    def boom(*args, **kwargs):
        raise ConnectorAuthError('授权已过期，请重新扫码登录', provider='ttfund')

    monkeypatch.setattr(ttskill, 'invoke_skill', boom)
    monkeypatch.setattr(sync_task, '_spawn', lambda task_id: sync_task._run(task_id))

    snapshot = sync_task.dispatch('ttfund', 1, [_ACCOUNT], _LEDGER_ID)
    done = sync_task.get_task(1, 'ttfund', snapshot['task_id'])

    assert done['status'] == 'error'
    assert done['error'] == '授权已过期，请重新扫码登录'
    assert done['result'] is None
    row = _last_audit()
    assert row is not None and row.confidence == 'error' and row.summary_json is None


def test_connector_link_api_binds_connector_group(client, ttfund_cred, sync_ledger):
    """用户点「关联账本」的入口：connector 组此前不在 ACCOUNT_GROUPS 里会 422。"""
    resp = client.post(
        '/api/mcp/connections/ttfund/links/',
        json={'group': 'connector', 'upstream_account_id': 'ttfund', 'ledger_id': _LEDGER_ID},
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    data = resp.get_json()['data']
    assert data['group'] == 'connector'
    assert data['ledger_id'] == _LEDGER_ID
    assert data['authority'] == 'upstream'

    accounts = client.post('/api/mcp/connections/ttfund/accounts/')
    assert accounts.status_code == 200
    account = accounts.get_json()['data']['groups'][0]['accounts'][0]
    assert account['link']['ledger_id'] == _LEDGER_ID
