# -*- coding: utf-8 -*-
"""数据对账流（#3304 起，2026-11-29 改为只读对账）回归网。

判定口径：对账 = 账户选择契约 + **按账本**逐条比对 + 审计留痕，三件事都不能静默失效。
覆盖：

- 账户发现：五组归一化（组缺失按空组）、scope 必传、畸形条目丢弃；
- 参数装配：选中的传 id、**未选组传空串**（上游契约，不是省略）、类型错位响亮拒绝；
- 差异分类：match / cost_diff / quantity_diff / only_upstream / only_local 五类；
- **账本隔离**：别的账本有同一只标的，不能算进本次对账（旧实现按 family 取，
  会把「绑错账本」掩盖成正常——本文件最要紧的一条）；
- 结论：本地空账本与「差异率过高」必须分开说，否则新账本会被误报成绑错；
- 不写账本：对账前后 positions / transactions 一行不增（``wrote=false``）；
- 上游异常（isError / 非 JSON）：类型化上抛 + 审计记 error，不吞错。

桩模式与 ``test_mcp_connection_check.py`` 同族：把 ``_post_factory`` 打成桩，
只认 MCP 协议形状（initialize → notifications/initialized → tools/call），不出网。
"""

import json
from datetime import date
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet

from app.core.database import user_session
from app.models.mcp_sync_audit import McpSyncAudit
from app.services.mcp import sync_flow
from app.services.mcp.errors import McpBadResponse
from app.services.mcp.sync_flow import build_tool_args, fetch_accounts, run_reconcile
from app.services.mcp.user_credentials import save_static_token


@pytest.fixture(autouse=True)
def credential_key(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')


def _fake_response(payload, status=200):
    return SimpleNamespace(
        status_code=status,
        headers={'content-type': 'application/json'},
        text=json.dumps(payload),
        json=lambda: payload,
    )


def _call_result(text: str, is_error: bool = False):
    return {'result': {'isError': is_error, 'content': [{'type': 'text', 'text': text}]}}


@pytest.fixture
def tzzb_key(db):
    save_static_token(1, 'tzzb', 'user-key-1')


@pytest.fixture(autouse=True)
def sync_ledger_11(db):
    """对账落点 ledger（#3315）：run_reconcile 要校验 ledger 归属，测试统一用 id=11。

    清库后显式指定主键，调用点写死的 ``ledger_id=11`` 才有真实所指。
    """
    from app.domains.ledgers.models import Ledger

    ledger = Ledger(id=11, name='同步落点账本', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()


@pytest.fixture
def other_ledger(db):
    """另一个账本：专门用来证明对账**不会**把它的持仓算进来。"""
    from app.domains.ledgers.models import Ledger

    ledger = Ledger(id=12, name='另一个账本', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()
    return 12


@pytest.fixture
def fake_upstream(monkeypatch):
    """协议桩：记录 tools/call 的参数，按 box['responses'] 返回配置的载荷。"""
    calls: list = []
    box: dict = {'responses': {}}

    def factory(provider, token, route=None):
        def post(payload, sid):
            calls.append({'payload': payload, 'sid': sid})
            method = payload.get('method')
            if method == 'initialize':
                return SimpleNamespace(status_code=200, headers={}, text='{}', json=lambda: {'result': {}})
            if method == 'notifications/initialized':
                return SimpleNamespace(status_code=200, headers={}, text='', json=lambda: {})
            if method == 'tools/call':
                name = payload['params']['name']
                resp = box['responses'].get(name)
                if resp is None:
                    raise AssertionError(f'桩未配置工具 {name} 的返回')
                return _fake_response(resp)
            raise AssertionError(f'意外的 MCP 方法：{method}')

        return post

    monkeypatch.setattr(sync_flow, '_post_factory', factory)
    return {'calls': calls, 'box': box}


def _last_audit() -> McpSyncAudit | None:
    with user_session() as session:
        return session.query(McpSyncAudit).order_by(McpSyncAudit.id.desc()).first()


_ACCOUNTS = {
    'fund_key': [{'id': '80381665', 'name': '股票账户', 'param': 'fundKey', 'lastSyncTime': '2026-11-27 19:39:12'}],
    'rzrq_fund_key': [],
    'manual_id': [{'id': '406776', 'name': '招商证券', 'param': 'manualId'}],
    'fund_id': [{'id': '27789642', 'name': '手工基金 - 稳稳的幸福', 'param': 'fundId'}],
    'cust_id': [],
}

#: 真机 payload 的字段形状（2026-11-29 采样），只把数值改小便于断言
_UPSTREAM_STOCK = {
    'totalAsset': '21481.00',
    'totalMarketValue': '21481.00',
    'availableFunds': '8127.62',
    'totalLiability': '0',
    'holdings': [
        {
            'stockCode': '159316',
            'stockName': '创新药E',
            'marketValue': '13581.000',
            'holdQuantity': '13500',
            'costPrice': '1.0100',
            'currentPrice': '1.006',
            'holdProfit': '-55.63',
            'holdDays': '33',
        },
        {
            'stockCode': '600519',
            'stockName': '贵州茅台',
            'marketValue': '1600.00',
            'holdQuantity': '100',
            'costPrice': '16.00',
            'currentPrice': '16.00',
        },
    ],
}


def _call_stock(fake_upstream, payload=None):
    fake_upstream['box']['responses'] = {'queryStockPosition': _call_result(json.dumps(payload or _UPSTREAM_STOCK))}


def _stock_account():
    return [{'group': 'fund_key', 'id': '80381665'}]


# ── 账户发现 ──
def test_fetch_accounts_normalizes_five_groups(fake_upstream, tzzb_key):
    fake_upstream['box']['responses'] = {'promptAccountSelection': _call_result(json.dumps(_ACCOUNTS))}
    result = fetch_accounts('tzzb', 1)

    assert result['provider'] == 'tzzb'
    groups = {g['group']: g for g in result['groups']}
    # 五组恒在（上游只回非空组，缺失按空组兜底）
    assert set(groups) == {'fund_key', 'rzrq_fund_key', 'manual_id', 'fund_id', 'cust_id'}
    assert groups['fund_key']['label'] == '证券账户'
    assert groups['fund_key']['param'] == 'fundKey'
    assert groups['fund_key']['accounts'][0]['id'] == '80381665'
    assert groups['fund_key']['accounts'][0]['lastSyncTime'] == '2026-11-27 19:39:12'
    assert groups['rzrq_fund_key']['accounts'] == []
    # scope 是上游 schema 的 required 字段，不能省
    tools_calls = [c for c in fake_upstream['calls'] if c['payload'].get('method') == 'tools/call']
    assert tools_calls[0]['payload']['params']['arguments'] == {'scope': 'all'}


def test_fetch_accounts_drops_malformed_entries(fake_upstream, tzzb_key):
    payload = {**_ACCOUNTS, 'fund_key': [{'name': '缺 id 应被丢弃'}, '不是字典也应被丢弃']}
    fake_upstream['box']['responses'] = {'promptAccountSelection': _call_result(json.dumps(payload))}
    groups = {g['group']: g for g in fetch_accounts('tzzb', 1)['groups']}
    assert groups['fund_key']['accounts'] == []


def test_fetch_accounts_bad_json_is_typed(fake_upstream, tzzb_key):
    fake_upstream['box']['responses'] = {'promptAccountSelection': _call_result('不是 JSON')}
    with pytest.raises(McpBadResponse):
        fetch_accounts('tzzb', 1)


def test_fetch_accounts_requires_account_tool(fake_upstream, tzzb_key):
    # qieman 没有登记 promptAccountSelection ⇒ 不能发起同步（不支持就明说，不猜）
    with pytest.raises(ValueError, match='不支持账户选择'):
        fetch_accounts('qieman', 1)


# ── 参数装配 ──
def test_build_args_selected_pass_id_unselected_pass_empty_string():
    accounts = [
        {'group': 'fund_key', 'id': '80381665'},
        {'group': 'manual_id', 'id': '406776'},
    ]
    args = build_tool_args('queryStockPosition', accounts)
    # 上游契约：账户参数**必传**，未选的类型传空串（不是省略键）
    assert args == {'fundKey': '80381665', 'rzrqFundKey': '', 'manualId': '406776'}


def test_build_args_group_mismatch_is_rejected():
    # 证券同步选了基金账户 = 类型错位，装配层响亮拒绝
    with pytest.raises(ValueError, match='不匹配'):
        build_tool_args('queryStockPosition', [{'group': 'fund_id', 'id': '27789642'}])


# ── 差异分类 ──
def test_reconcile_classifies_every_status(fake_upstream, tzzb_key, make_position):
    """五类一次覆盖：只上游 / 只本地 / 数量差 / 成本差 / 一致。"""
    _call_stock(fake_upstream)
    make_position(symbol='159316', quantity=13500, avg_price=1.01, current_price=1.006, ledger_id=11)
    # 上游成本 16.00、本地记 20.00：差 25%，超容差 ⇒ cost_diff
    make_position(symbol='600519', quantity=100, avg_price=20.00, current_price=16.00, ledger_id=11)
    make_position(symbol='000001', quantity=200, avg_price=10.0, current_price=11.0, ledger_id=11)
    make_position(symbol='600036', quantity=100, avg_price=21.0, current_price=21.0, ledger_id=11)

    result = run_reconcile('tzzb', 1, _stock_account(), 11)

    statuses = {row['code']: row['status'] for row in result['rows']}
    assert statuses['159316'] == 'match'
    assert statuses['600519'] == 'cost_diff'
    assert statuses['000001'] == 'only_local'
    assert statuses['600036'] == 'only_local'
    assert result['counts']['only_upstream'] == 0
    assert result['counts']['match'] == 1
    assert result['counts']['cost_diff'] == 1
    assert result['counts']['only_local'] == 2


def test_reconcile_quantity_diff_when_counts_disagree(fake_upstream, tzzb_key, make_position):
    _call_stock(fake_upstream)
    make_position(symbol='159316', quantity=9000, avg_price=1.01, current_price=1.006, ledger_id=11)
    make_position(symbol='600519', quantity=100, avg_price=16.00, current_price=16.00, ledger_id=11)

    result = run_reconcile('tzzb', 1, _stock_account(), 11)

    row = next(row for row in result['rows'] if row['code'] == '159316')
    assert row['status'] == 'quantity_diff'
    # 差值是「上游 − 本地」，前端直接按正负展示，不用再算一遍
    assert row['diff']['quantity'] == 4500
    assert result['counts']['quantity_diff'] == 1


def test_reconcile_only_upstream_row_has_no_local(fake_upstream, tzzb_key, make_position):
    _call_stock(fake_upstream)
    make_position(symbol='159316', quantity=13500, avg_price=1.01, current_price=1.006, ledger_id=11)

    result = run_reconcile('tzzb', 1, _stock_account(), 11)

    row = next(row for row in result['rows'] if row['code'] == '600519')
    assert row['status'] == 'only_upstream'
    assert row['local'] is None
    assert row['upstream']['quantity'] == 100
    assert row['upstream']['costPrice'] == 16.0


# ── 账本隔离（本文件最要紧的一条）──
def test_reconcile_ignores_positions_of_other_ledger(fake_upstream, tzzb_key, make_position, other_ledger):
    """别的账本持有同一只标的，绝不能算进本次对账。

    旧实现 ``_local_position_codes`` 按 family 取全量持仓，于是 ledger 11 明明空着，
    只要 ledger 12 有 159316 就会被判成「重合」、结论 high——「账本绑错了」这一最该
    被发现的情况，恰好被另一个账本掩盖掉。判据必须是 only_upstream + ledger 空。
    """
    _call_stock(fake_upstream)
    make_position(symbol='159316', quantity=13500, avg_price=1.01, current_price=1.006, ledger_id=other_ledger)
    make_position(symbol='600519', quantity=100, avg_price=16.00, current_price=16.00, ledger_id=other_ledger)

    result = run_reconcile('tzzb', 1, _stock_account(), 11)

    statuses = [row['status'] for row in result['rows']]
    assert statuses == ['only_upstream', 'only_upstream']
    assert result['ledger_state'] == 'empty'
    assert result['counts']['match'] == 0


# ── 结论：空账本 vs 绑错 ──
def test_reconcile_empty_ledger_says_first_time_not_wrong_binding(fake_upstream, tzzb_key):
    """本地还没有持仓 ≠ 绑错。把两者混成一句话，新用户第一次对账就被警告绑错了。"""
    _call_stock(fake_upstream)

    result = run_reconcile('tzzb', 1, _stock_account(), 11)

    assert result['ledger_state'] == 'empty'
    assert result['confidence'] == 'low'
    joined = ' '.join(result['reasons'])
    assert '还没有持仓' in joined
    assert '绑错' not in joined


def test_reconcile_history_only_ledger_is_not_empty(fake_upstream, tzzb_key):
    """全清仓但有历史流水的账本不是空账本：不能当首次对账、更不能期初建仓。

    旧判据按「当前持仓 quantity>0」判空，会把清仓账本误报成「还没有持仓」。
    """
    from app.domains.transactions.models import Transaction

    _call_stock(fake_upstream)
    with user_session() as session:
        session.add(
            Transaction(
                ledger_id=11,
                family_id=1,
                symbol='SZ159316',
                asset_type='etf',
                txn_type='buy',
                trade_date=None,
                confirm_date=date(2026, 11, 20),
                quantity=35000000,
                price=9600,
                amount=336000,
            )
        )
        session.commit()

    result = run_reconcile('tzzb', 1, _stock_account(), 11)

    assert result['ledger_state'] == 'ok'
    joined = ' '.join(result['reasons'])
    assert '还没有持仓' not in joined


def test_reconcile_many_missing_rows_is_suspect(fake_upstream, tzzb_key, make_position):
    """差异率过半 ⇒ 明确说「可能绑错了账本」，而不是含糊地「差异较大」。"""
    holdings = [
        {'stockCode': f'00{i:04d}', 'stockName': f'标的{i}', 'holdQuantity': '100', 'costPrice': '10'}
        for i in range(10)
    ]
    _call_stock(fake_upstream, {'totalAsset': '10000', 'totalMarketValue': '10000', 'holdings': holdings})
    make_position(symbol='000000', quantity=100, avg_price=10.0, current_price=10.0, ledger_id=11)

    result = run_reconcile('tzzb', 1, _stock_account(), 11)

    assert result['confidence'] == 'low'
    assert any('绑错' in reason for reason in result['reasons'])


def test_reconcile_clean_match_is_high(fake_upstream, tzzb_key, make_position):
    _call_stock(fake_upstream)
    make_position(symbol='159316', quantity=13500, avg_price=1.01, current_price=1.006, ledger_id=11)
    make_position(symbol='600519', quantity=100, avg_price=16.00, current_price=16.00, ledger_id=11)

    result = run_reconcile('tzzb', 1, _stock_account(), 11)

    assert result['confidence'] == 'high'
    assert result['reasons'] == []
    assert result['counts']['match'] == 2


# ── 容差 ──
def test_reconcile_tolerates_small_cost_drift(fake_upstream, tzzb_key, make_position):
    """上游成本可能与本地买入均价有系统性小差（含费/摊薄），2% 内不报差异。"""
    _call_stock(fake_upstream)
    make_position(symbol='159316', quantity=13500, avg_price=1.01 * 1.02, current_price=1.006, ledger_id=11)
    make_position(symbol='600519', quantity=100, avg_price=16.00, current_price=16.00, ledger_id=11)

    result = run_reconcile('tzzb', 1, _stock_account(), 11)

    assert next(row for row in result['rows'] if row['code'] == '159316')['status'] == 'match'


def test_reconcile_tolerates_fractional_quantity_drift(fake_upstream, tzzb_key, make_position):
    """场外份额有小数，0.01 份以内是取整噪声，不是差异。"""
    _call_stock(fake_upstream)
    make_position(symbol='159316', quantity=13500.005, avg_price=1.01, current_price=1.006, ledger_id=11)
    make_position(symbol='600519', quantity=100, avg_price=16.00, current_price=16.00, ledger_id=11)

    result = run_reconcile('tzzb', 1, _stock_account(), 11)

    assert next(row for row in result['rows'] if row['code'] == '159316')['status'] == 'match'


# ── 僵尸行 ──
def test_reconcile_counts_dormant_local_without_listing(fake_upstream, tzzb_key, make_position):
    """已清仓但持仓行还在的，只计数不逐条列——否则老账本会刷出上百条淹没真差异。"""
    _call_stock(fake_upstream)
    make_position(symbol='159316', quantity=13500, avg_price=1.01, current_price=1.006, ledger_id=11)
    make_position(symbol='600519', quantity=100, avg_price=16.00, current_price=16.00, ledger_id=11)
    for code in ('110047', '123048', '128021'):
        make_position(symbol=code, quantity=0, avg_price=100.0, current_price=0, ledger_id=11)

    result = run_reconcile('tzzb', 1, _stock_account(), 11)

    assert result['counts']['dormant_local'] == 3
    assert result['counts']['only_local'] == 0
    assert all(row['status'] != 'only_local' for row in result['rows'])


# ── 不写账本 ──
def test_reconcile_never_writes_positions_or_transactions(fake_upstream, tzzb_key, make_position):
    """对账是只读的：契约里 ``wrote=false``，库里也一行不增。

    这条是「假导入」的防复发判据：旧实现的 imported=True 只写审计、不写账本，
    前端却显示「校验通过 · 完成」。现在要么真写（另链路），要么明确说没写。
    """
    from app.domains.positions.models import Position

    _call_stock(fake_upstream)
    make_position(symbol='159316', quantity=13500, avg_price=1.01, current_price=1.006, ledger_id=11)

    with user_session() as session:
        before = session.query(Position).count()

    result = run_reconcile('tzzb', 1, _stock_account(), 11)

    with user_session() as session:
        after = session.query(Position).count()
    assert result['wrote'] is False
    assert result['mode'] == 'reconcile'
    assert after == before


# ── 账户级汇总 ──
def test_reconcile_account_summary_compares_market_value(fake_upstream, tzzb_key, make_position):
    _call_stock(fake_upstream)
    make_position(symbol='159316', quantity=13500, avg_price=1.01, current_price=1.006, ledger_id=11)
    make_position(symbol='600519', quantity=100, avg_price=16.00, current_price=16.00, ledger_id=11)

    summary = run_reconcile('tzzb', 1, _stock_account(), 11)['account_summary']

    assert summary['upstream']['availableFunds'] == 8127.62
    assert summary['upstream']['totalMarketValue'] == 21481.0
    # 本地市值 = 13500×1.006 + 100×16.00，与上游一致 ⇒ 差 0
    assert summary['local']['marketValue'] == pytest.approx(15181.0)
    assert summary['local']['positionCount'] == 2
    assert summary['diff']['marketValue'] == pytest.approx(6300.0)
    # 本地不单独记现金：不编一个数出来
    assert 'cash' not in summary['local']


# ── 上游声明（D140）──
def test_reconcile_audit_carries_statement_digest(fake_upstream, tzzb_key, make_position):
    """上游声明与本地对照值写进**同一行**审计：账本页的「同步」区块由它投影而来。

    刻意不建快照表——本行既有原始报文（payload）又有摘要（summary_json），
    两者物理同行 ⇒ 不会出现「审计说同步过、快照表却是空的」这种双写不一致。
    """
    _call_stock(fake_upstream)
    make_position(symbol='159316', quantity=13500, avg_price=1.01, current_price=1.006, ledger_id=11)
    make_position(symbol='600519', quantity=100, avg_price=16.00, current_price=16.00, ledger_id=11)

    run_reconcile('tzzb', 1, _stock_account(), 11)

    row = _last_audit()
    assert row.upstream_account_id == '80381665'
    digest = json.loads(row.summary_json)
    assert digest['upstream']['total_asset_cents'] == 2148100
    assert digest['upstream']['total_market_value_cents'] == 2148100
    assert digest['upstream']['available_funds_cents'] == 812762
    assert digest['upstream']['total_liability_cents'] == 0
    # 对账当时的本地对照值（价格会变，事后不可精确复算）与差额
    assert digest['local']['market_value_cents'] == 1518100
    assert digest['local']['position_count'] == 2
    assert digest['diff']['market_value_cents'] == 630000


def test_reconcile_keeps_every_statement_instead_of_collapsing_per_day(fake_upstream, tzzb_key):
    """同一天同步两次 = 两行审计、两份声明；不被「按天 upsert」压成一行。

    这是「不建快照表」的直接后果，也是它的好处：连点两次能看到两次上游数字，
    「较上次同步」才真的有上一次可比，而不是拿今天最后一次去比昨天。
    """
    _call_stock(fake_upstream)
    run_reconcile('tzzb', 1, _stock_account(), 11)
    run_reconcile('tzzb', 1, _stock_account(), 11)

    with user_session() as session:
        rows = session.query(McpSyncAudit).filter(McpSyncAudit.summary_json.isnot(None)).all()
    assert len(rows) == 2
    assert all(row.upstream_account_id == '80381665' for row in rows)


# ── 审计 ──
def test_reconcile_audit_never_marks_imported(fake_upstream, tzzb_key):
    _call_stock(fake_upstream)

    run_reconcile('tzzb', 1, _stock_account(), 11)

    row = _last_audit()
    assert row is not None
    assert row.tool == 'queryStockPosition'
    assert row.imported is False
    assert row.forced is False
    assert row.ledger_id == 11
    assert '80381665' in row.accounts_json


def test_reconcile_iserror_raises_but_audits(fake_upstream, tzzb_key):
    fake_upstream['box']['responses'] = {'queryStockPosition': _call_result('账户不存在', is_error=True)}
    with pytest.raises(McpBadResponse):
        run_reconcile('tzzb', 1, _stock_account(), 11)

    row = _last_audit()
    assert row is not None
    assert row.confidence == 'error'
    assert row.imported is False
    assert row.tool == 'queryStockPosition'
    # D140：失败行仍记账户（可定位是谁失败），但没有声明摘要——读侧据此跳过
    assert row.upstream_account_id == '80381665'
    assert row.summary_json is None


def test_reconcile_structure_mismatch_is_low(fake_upstream, tzzb_key):
    # 选了基金账户但上游返回的不是基金形状（缺 funds 列表）⇒ low
    fake_upstream['box']['responses'] = {'queryFundAccount': _call_result(json.dumps({'account': {}}))}

    result = run_reconcile('tzzb', 1, [{'group': 'fund_id', 'id': '27789642'}], 11)

    assert result['confidence'] == 'low'
    assert any('funds' in reason for reason in result['reasons'])


# ── 入参兜底 ──
def test_reconcile_rejects_empty_selection(fake_upstream, tzzb_key):
    # 双层校验的服务层兜底：就算绕过 pydantic 直达这里，空选也进不来
    with pytest.raises(ValueError, match='选择'):
        run_reconcile('tzzb', 1, [], 11)


def test_reconcile_rejects_unknown_group(fake_upstream, tzzb_key):
    # 组清单由账户发现下发，未知组 = 请求伪造或版本错位 ⇒ 拒绝
    with pytest.raises(ValueError, match='未知的账户类型'):
        run_reconcile('tzzb', 1, [{'group': 'nope', 'id': '1'}], 11)


def test_reconcile_rejects_mixed_family_selection(fake_upstream, tzzb_key):
    # 证券账户和基金账户混选 = 不是同一类数据，兜底拒绝（UI 层只允许单选）
    with pytest.raises(ValueError, match='同一类数据'):
        run_reconcile(
            'tzzb',
            1,
            [{'group': 'fund_key', 'id': '80381665'}, {'group': 'fund_id', 'id': '27789642'}],
            11,
        )
