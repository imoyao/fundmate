# -*- coding: utf-8 -*-
"""天天基金连接器流水映射与落库闭环回归（2026-12-15 真机样本口径）。"""

import pytest
from cryptography.fernet import Fernet

from app.domains.ledgers.models import Ledger
from app.domains.transactions.models import Transaction
from app.services.connectors import ttfund_data, ttskill
from app.services.importer.connector_flow import _derive_triplet, commit_connector_flows, preview_connector_flows
from app.services.importer.mcp_flow import FlowPreviewError
from app.services.mcp import user_credentials

TRADES = [
    {
        'tradeId': 't_buy',
        'tradeType': 'fund',
        'fundCode': '001414',
        'fundName': '国联鑫起点混合C',
        'businessType': '活期宝转入基金',
        'businessCode': '22',
        'statusText': '成功',
        'tradeTime': '2026-06-15 16:58:07',
    },
    {
        'tradeId': 't_div',
        'tradeType': 'fund',
        'fundCode': '001982',
        'fundName': '富国收益宝交易型货币B',
        'businessType': '红利再投资',
        'businessCode': '143',
        'statusText': '成功',
        'tradeTime': '2026-12-15 10:00:47',
    },
    {
        'tradeId': 't_conv',
        'tradeType': 'fund',
        'fundCode': '017787',
        'fundName': '万家宏观择时多策略C',
        'orgFundCode': '001414',
        'orgFundName': '国联鑫起点混合C',
        'businessType': '超级转换(有充值)',
        'businessCode': '815',
        'statusText': '成功',
        'tradeTime': '2026-10-14 12:59:29',
    },
    {
        'tradeId': 't_hqb_div',
        'tradeType': 'hqb',
        'fundCode': None,
        'fundName': None,
        'businessType': '活期宝每日分红',
        'businessCode': '743',
        'statusText': '成功',
        'tradeTime': '2026-06-17',
    },
    {
        'tradeId': 't_activity',
        'tradeType': 'fund',
        'fundCode': '121011',
        'fundName': '国投瑞银货币A',
        'businessType': '活动发放',
        'businessCode': '861',
        'statusText': '成功',
        'tradeTime': '2026-01-26 15:11:49',
    },
    {
        'tradeId': 't_sell',
        'tradeType': 'fund',
        'fundCode': '519771',
        'fundName': '交银优择回报灵活配置混合C',
        'businessType': '卖出回活期宝(有调增)',
        'businessCode': '8151',
        'statusText': '成功',
        'tradeTime': '2026-05-08 11:36:24',
    },
    {
        'tradeId': 't_failed_list',
        'tradeType': 'fund',
        'fundCode': '519714',
        'fundName': '交银消费新驱动股票A',
        'businessType': '活期宝转入定投',
        'businessCode': '39',
        'statusText': '受理失败(余额不足)',
        'tradeTime': '2023-03-20 09:34:51',
    },
    {
        'tradeId': 't_unknown',
        'tradeType': 'fund',
        'fundCode': '123456',
        'fundName': '未知业务基金',
        'businessType': '未知业务',
        'businessCode': '999',
        'statusText': '成功',
        'tradeTime': '2026-01-05 10:00:00',
    },
    {
        'tradeId': 't_detail_fail',
        'tradeType': 'fund',
        'fundCode': '001982',
        'fundName': '富国收益宝交易型货币B',
        'businessType': '卖出回银行卡',
        'businessCode': '24',
        'statusText': '成功',
        'tradeTime': '2024-12-02 20:47:45',
    },
    {
        'tradeId': 't_unconfirmed',
        'tradeType': 'fund',
        'fundCode': '001982',
        'fundName': '富国收益宝交易型货币B',
        'businessType': '卖出回银行卡',
        'businessCode': '24',
        'statusText': '成功',
        'tradeTime': '2024-12-03 20:47:45',
    },
    {
        'tradeId': 't_tg',
        'tradeType': 'tg',
        'fundCode': 'XCOVSEX',
        'fundName': '越海',
        'businessType': '投顾分红',
        'businessCode': '7T3',
        'statusText': '成功',
        'tradeTime': '2026-11-16 06:08:07',
    },
    {
        'tradeId': 't_hqb_other',
        'tradeType': 'hqb',
        'fundCode': None,
        'fundName': None,
        'businessType': '活期宝转出',
        'businessCode': '704',
        'statusText': '成功',
        'tradeTime': '2026-06-15 16:58:07',
    },
]

DETAILS = {
    't_buy': {
        'tradeId': 't_buy',
        'tradeType': 'fund',
        'fundCode': '001414',
        'fundName': '国联鑫起点混合C',
        'businessCode': '22',
        'businessType': '买入',
        'tradeTime': '2026-06-15 16:58:07',
        'confirmDate': '2026-06-17',
        'confirmed': True,
        'confirmStatus': 'confirmed',
        'confirmAmount': '3,919.95',
        'confirmVol': '3,440.97',
        'nav': '1.1392',
        'charge': '0.00',
        'convertDetail': None,
    },
    't_div': {
        'tradeId': 't_div',
        'tradeType': 'fund',
        'fundCode': '001982',
        'fundName': '富国收益宝交易型货币B',
        'businessCode': '143',
        'businessType': '红利再投',
        'tradeTime': '2026-12-15',
        'confirmDate': '2026-12-15',
        'confirmed': True,
        'confirmStatus': 'confirmed',
        'confirmAmount': None,
        'confirmVol': '0.01',
        'nav': '1.0000',
        'charge': '0.00',
        'convertDetail': None,
    },
    't_conv': {
        'tradeId': 't_conv',
        'tradeType': 'fund',
        'fundCode': '001414',
        'fundName': '国联鑫起点混合C',
        'businessCode': '815',
        'businessType': '超级转换',
        'tradeTime': '2026-10-14 12:59:29',
        'confirmDate': '2026-10-15',
        'confirmed': True,
        'confirmStatus': 'confirmed',
        'confirmAmount': '2,772.73',
        'confirmVol': '2,293.98',
        'nav': '1.2087',
        'charge': '0.00',
        'convertDetail': {
            'redeemApplyVol': '2,293.98份',
            'redeemConfirmAmount': '2,772.73',
            'redeemCharge': '0.00',
            'subscribeApplyAmount': '2,708.47元',
            'subscribeConfirmVol': '815.26',
            'subscribeCharge': '0.00',
        },
    },
    't_hqb_div': {
        'tradeId': 't_hqb_div',
        'tradeType': 'hqb',
        'businessCode': '743',
        'businessType': '活期宝每日分红',
        'tradeTime': '2026-06-17',
        'confirmDate': '2026-06-17',
        'confirmed': True,
        'confirmStatus': 'confirmed',
        'confirmVol': '0.19',
        'applyAmount': '0.19份',
        'nav': None,
        'charge': None,
        'dividendLines': [
            {
                'tradeId': 'line1',
                'fundCode': '001821',
                'fundName': '兴全天添益货币B',
                'businessType': '红利再投资',
                'businessCode': '143',
                'applyAmount': '0.19份',
                'confirmVol': '0.19',
                'tradeTime': '2026-06-17 04:32:16',
                'statusText': '成功',
            }
        ],
    },
    't_activity': {
        'tradeId': 't_activity',
        'tradeType': 'fund',
        'fundCode': '121011',
        'fundName': '国投瑞银货币A',
        'businessCode': '861',
        'businessType': '活动发放',
        'tradeTime': '2026-01-26 15:11:49',
        'confirmDate': '2026-01-27',
        'confirmed': True,
        'confirmStatus': 'confirmed',
        'confirmAmount': '1.80',
        'confirmVol': '1.80',
        'nav': '1.0000',
        'charge': '0.00',
    },
    't_sell': {
        'tradeId': 't_sell',
        'tradeType': 'fund',
        'fundCode': '519771',
        'fundName': '交银优择回报灵活配置混合C',
        'businessCode': '8151',
        'businessType': '卖出(极速)',
        'tradeTime': '2026-05-08 11:36:24',
        'confirmDate': '2026-05-11',
        'confirmed': True,
        'confirmStatus': 'confirmed',
        'confirmAmount': '1,625.99',
        'confirmVol': '324.53',
        'nav': '5.0103',
        'charge': '0.00',
    },
    't_unknown': {
        'tradeId': 't_unknown',
        'tradeType': 'fund',
        'fundCode': '123456',
        'fundName': '未知业务基金',
        'businessCode': '999',
        'businessType': '未知业务',
        'tradeTime': '2026-01-05 10:00:00',
        'confirmDate': '2026-01-06',
        'confirmed': True,
        'confirmStatus': 'confirmed',
        'confirmAmount': '1.00',
        'confirmVol': '1.00',
        'nav': '1.0000',
        'charge': '0.00',
    },
    't_unconfirmed': {
        'tradeId': 't_unconfirmed',
        'tradeType': 'fund',
        'fundCode': '001982',
        'businessCode': '24',
        'businessType': '卖出',
        'tradeTime': '2024-12-03 20:47:45',
        'confirmed': False,
        'confirmStatus': 'failed',
        'failReason': '可用份额不足',
    },
}


@pytest.fixture(autouse=True)
def credential_key(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')


@pytest.fixture(autouse=True)
def ledger(db):
    row = Ledger(id=11, name='天天基金同步', ledger_type='stock', family_id=1)
    db.add(row)
    db.commit()
    return 11


@pytest.fixture
def ttfund_cred(db):
    user_credentials.save_cli_login_credential(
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
def no_backfill(monkeypatch):
    monkeypatch.setattr('app.services.importer.import_entry.trigger_catalog_backfill_async', lambda *a, **k: False)
    monkeypatch.setattr('app.services.importer.import_entry.trigger_industry_map_backfill_async', lambda *a, **k: False)


@pytest.fixture
def fake_gateway(monkeypatch):
    state = {'calls': [], 'fail_detail': {'t_detail_fail'}}

    def fake_invoke(access_token, session_id, private_key_pem, *, skill_id, skill_version, action, fields=None):
        state['calls'].append((skill_id, action, fields))
        if skill_id == 'TRADE_QUERY' and action == 'trade_list':
            return {
                'raw_result': {
                    'status_code': 200,
                    'body': {
                        'success': True,
                        'trade_list_result': {'totalCount': len(TRADES), 'trades': TRADES},
                    },
                }
            }
        if skill_id == 'TRADE_QUERY' and action == 'trade_detail':
            body = (fields or {}).get('body') or {}
            tid = body.get('tradeId')
            if tid in state['fail_detail']:
                return {
                    'raw_result': {
                        'status_code': 200,
                        'body': {
                            'success': True,
                            'action': 'trade_detail',
                            'firstError': '网络不给力，请稍后重试',
                            'trade_detail_result': None,
                        },
                    }
                }
            return {
                'raw_result': {
                    'status_code': 200,
                    'body': {
                        'success': True,
                        'action': 'trade_detail',
                        'firstError': None,
                        'trade_detail_result': DETAILS[tid],
                    },
                }
            }
        raise AssertionError(f'unexpected call {skill_id}/{action}')

    monkeypatch.setattr(ttskill, 'invoke_skill', fake_invoke)
    monkeypatch.setattr(ttfund_data, 'DETAIL_FETCH_WORKERS', 1)
    return state


def _preview(**overrides):
    params = dict(
        account={'group': 'connector', 'id': 'ttfund', 'name': '天天基金'},
        ledger_id=11,
        mode='history',
        as_of='2026-12-15',
        start='2022-01-01',
        end='2026-12-15',
    )
    params.update(overrides)
    return preview_connector_flows('ttfund', 1, **params)


def _row(rows, symbol, op_type, *, confirm_date=None):
    matches = [
        r
        for r in rows
        if r['symbol'] == symbol
        and r['op_type'] == op_type
        and (confirm_date is None or r['confirm_date'] == confirm_date)
    ]
    assert len(matches) == 1, f'expected single row {symbol}/{op_type}: {matches}'
    return matches[0]


def test_preview_maps_all_supported_codes_and_reports_unsupported(ttfund_cred, fake_gateway, db):
    result = _preview()
    rows = result['rows']

    assert result['connector'] is True
    assert result['account']['name'] == '天天基金'
    assert result['counts'] == {'total': 9, 'new': 7, 'duplicate': 0, 'error': 2}
    assert result['pending_details'] == 0
    assert result['skipped_failed'] == 2
    assert {u['trade_type']: u['count'] for u in result['unsupported']} == {'tg': 1, 'hqb_other': 1}
    assert db.query(Transaction).count() == 0  # 预览只读

    buy = _row(rows, '001414', 'buy')
    assert buy['trade_date'] == '2026-06-15' and buy['confirm_date'] == '2026-06-17'
    assert buy['quantity'] == 3440.97 and buy['price'] == 1.1392 and buy['amount'] == 3919.95
    assert buy['name'] == '国联鑫起点混合C' and buy['source'] == 'tiantian_fund'

    div = _row(rows, '001982', 'dividend_reinvest')
    assert div['quantity'] == 0.01 and div['price'] == 1.0 and div['amount'] == 0.01

    sell = _row(rows, '519771', 'sell')
    assert sell['quantity'] == 324.53 and sell['price'] == 5.0103 and sell['amount'] == 1625.99

    activity = _row(rows, '121011', 'deposit')
    assert activity['quantity'] == 1.8 and activity['amount'] == 1.8

    hqb_div = _row(rows, '001821', 'dividend_reinvest')
    assert hqb_div['quantity'] == 0.19 and hqb_div['trade_date'] == '2026-06-17'

    # 超级转换拆两腿：先赎回转出基金（detail.fundCode），再申购转入基金（list.fundCode）
    redeems = [r for r in rows if r['symbol'] == '001414' and r['op_type'] == 'sell']
    assert len(redeems) == 1
    redeem = redeems[0]
    assert redeem['quantity'] == 2293.98 and redeem['amount'] == 2772.73
    assert redeem['price'] == 1.2087 and redeem['confirm_date'] == '2026-10-15'
    subs = [r for r in rows if r['symbol'] == '017787' and r['op_type'] == 'buy']
    assert len(subs) == 1
    sub = subs[0]
    assert sub['quantity'] == 815.26 and sub['amount'] == 2708.47
    assert abs(sub['price'] - 3.3220) < 0.001
    assert redeem['import_hash'] != sub['import_hash']

    errors = {r['symbol']: r for r in rows if r['error']}
    assert set(errors) == {'123456', '001982'}
    assert '未登记映射' in errors['123456']['error']
    assert errors['123456']['raw']['businessCode'] == '999'
    assert '网络不给力' in errors['001982']['error']
    assert errors['001982']['raw']['tradeId'] == 't_detail_fail'

    # 未对 tg / hqb 非 743 / 列表已失败的行发起详情请求
    requested = [
        fields['body']['tradeId']
        for skill, action, fields in fake_gateway['calls']
        if skill == 'TRADE_QUERY' and action == 'trade_detail'
    ]
    assert 't_tg' not in requested and 't_hqb_other' not in requested and 't_failed_list' not in requested
    assert len(requested) == 9
    # hqb 详情必须带 workDay（上游硬要求）
    hqb_bodies = [
        fields['body']
        for skill, action, fields in fake_gateway['calls']
        if action == 'trade_detail' and fields['body']['tradeType'] == 'hqb'
    ]
    assert all('workDay' in body for body in hqb_bodies)


def test_preview_second_run_hits_detail_cache(ttfund_cred, fake_gateway, db):
    _preview()
    first_detail_calls = sum(1 for c in fake_gateway['calls'] if c[1] == 'trade_detail')
    assert first_detail_calls == 9

    result = _preview()
    second_detail_calls = sum(1 for c in fake_gateway['calls'] if c[1] == 'trade_detail')
    assert second_detail_calls == first_detail_calls  # 已缓存（含短 TTL 失败）零新增详情调用
    assert result['counts']['total'] == 9


def test_preview_batch_limit_then_continue(ttfund_cred, fake_gateway, db, monkeypatch):
    monkeypatch.setattr(ttfund_data, 'DETAIL_BATCH_LIMIT', 4)
    first = _preview()
    assert first['pending_details'] == 5  # 9 条可拉详情，本批只拉 4 条
    assert sum(1 for c in fake_gateway['calls'] if c[1] == 'trade_detail') == 4

    second = _preview()
    assert second['pending_details'] == 1  # 缓存命中 4 条，再拉 4 条
    assert sum(1 for c in fake_gateway['calls'] if c[1] == 'trade_detail') == 8

    third = _preview()
    assert third['pending_details'] == 0
    assert third['counts']['total'] == 9
    assert sum(1 for c in fake_gateway['calls'] if c[1] == 'trade_detail') == 9


def test_preview_commit_is_idempotent(ttfund_cred, fake_gateway, no_backfill, db):
    preview = _preview()
    rows = [r for r in preview['rows'] if not r.get('error')]
    result = commit_connector_flows('ttfund', rows, 1)
    assert result['imported'] == 7

    txns = db.query(Transaction).filter(Transaction.ledger_id == 11).all()
    assert len(txns) == 7
    assert {t.source for t in txns} == {'tiantian_fund'}

    again = _preview()
    assert again['counts']['duplicate'] == 7
    assert again['counts']['new'] == 0
    second_rows = [r for r in again['rows'] if not r.get('error')]
    result2 = commit_connector_flows('ttfund', second_rows, 1)
    assert result2['imported'] == 0
    assert db.query(Transaction).filter(Transaction.ledger_id == 11).count() == 7


def test_preview_rejects_opening_and_foreign_ledger(ttfund_cred, fake_gateway, db):
    with pytest.raises(FlowPreviewError) as exc:
        _preview(mode='opening')
    assert '期初建仓' in str(exc.value)

    with pytest.raises(FlowPreviewError) as exc2:
        _preview(ledger_id=9999)
    assert '目标账本不存在' in str(exc2.value)


def test_api_preview_and_accounts_dispatch(client, ttfund_cred, fake_gateway, monkeypatch):
    monkeypatch.setattr(ttfund_data, 'DETAIL_FETCH_WORKERS', 1)
    resp = client.post(
        '/api/mcp/connections/ttfund/flows/preview/',
        json={
            'account': {'group': 'connector', 'id': 'ttfund'},
            'account_name': '天天基金',
            'ledger_id': 11,
            'mode': 'history',
            'as_of': '2026-12-15',
            'start': '2022-01-01',
            'end': '2026-12-15',
        },
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    data = resp.get_json()['data']
    assert data['connector'] is True and data['counts']['total'] == 9

    accounts = client.post('/api/mcp/connections/ttfund/accounts/')
    assert accounts.status_code == 200, accounts.get_data(as_text=True)
    groups = accounts.get_json()['data']['groups']
    assert groups and groups[0]['group'] == 'connector'
    assert groups[0]['accounts'][0]['id'] == 'ttfund'


# ─────────────── _derive_triplet：份额 4 位 + ROUND_HALF_UP（#1967） ───────────────


def test_derive_triplet_missing_qty_uses_4_decimals_and_half_up():
    """缺确认份额反推：4 位小数（不再截成平台 2 位）+ ROUND_HALF_UP（非银行家舍入）。"""
    from decimal import Decimal

    # 1.0001 / 2 = 0.50005：HALF_UP → 0.5001（HALF_EVEN 会舍成 0.5000；旧 2 位会截成 0.50）
    qty, nav, amount = _derive_triplet({'confirmVol': None, 'confirmAmount': '1.0001', 'nav': '2'})
    assert qty == Decimal('0.5001')
    assert amount == Decimal('1.0001') and nav == Decimal('2')

    # 10.00 / 3 = 3.3333… → 3.3333（旧 2 位只有 3.33）
    qty, _, _ = _derive_triplet({'confirmVol': None, 'confirmAmount': '10.00', 'nav': '3'})
    assert qty == Decimal('3.3333')


def test_derive_triplet_missing_amount_uses_half_up():
    from decimal import Decimal

    # 0.005 × 1 = 0.005 → HALF_UP 0.01（HALF_EVEN 会舍成 0.00）
    _, _, amount = _derive_triplet({'confirmVol': '0.005', 'confirmAmount': None, 'nav': '1'})
    assert amount == Decimal('0.01')
