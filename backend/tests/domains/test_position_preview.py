# -*- coding: utf-8 -*-
"""持仓变更预演（``POST /api/positions/preview/``）回归用例。

这组用例守的是三件事，缺一条这个接口就不能上：
1. **只读**：预演跑完 positions / transactions 行数必须与跑前一致；
2. **同口径**：before/after、现金流、已实现盈亏与真正提交后的结果一致（同一实现决定的，
   用例负责把结果钉住，防止将来有人为了「预览快一点」改成另算一套）；
3. **不联网**：价格区间校验在预览里必须走 DB-only（``use_live_fallback=False``）。
"""

import pytest
from sqlalchemy import func

from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction


@pytest.fixture(autouse=True)
def _no_live_price(monkeypatch):
    """本文件默认不碰行情网络。

    预览关心的是口径，不是抓价；真实兜底会让每个用例多花 10~40 秒（sina/腾讯往返），
    在 CI 里既是噪音也是 flaky 源。需要区间的用例在用例内部再 patch 一次覆盖本夹具。
    """
    monkeypatch.setattr(
        'app.services.price.price_range_service.resolve_security_price_range',
        lambda *args, **kwargs: None,
    )


def _preview(client, payload):
    resp = client.post('/api/positions/preview/', json=payload)
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()['data']


def _create(client, payload):
    resp = client.post('/api/positions/', json=payload)
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()


def _row_counts(db):
    return (
        db.query(func.count(Position.id)).scalar(),
        db.query(func.count(Transaction.id)).scalar(),
    )


class TestPreviewIsReadOnly:
    def test_buy_preview_persists_nothing(self, client, db):
        """预览买入：报告新建持仓与现金流出，但库里的行数一动不动。"""
        before = _row_counts(db)
        data = _preview(
            client,
            {
                'op_type': 'buy',
                'symbol': 'SH600519',
                'name': '贵州茅台',
                'type': 'stock',
                'market': 'CN_A',
                'quantity': 100,
                'avg_price': 350,
                'trade_date': '2026-05-01',
            },
        )
        assert data['valid'] is True, data['error']
        assert data['position']['created'] is True
        assert data['position']['quantity_before'] == 0
        assert data['position']['quantity_after'] == 100
        assert data['cash']['direction'] == 'out'
        assert data['cash']['net'] == -35000.0
        assert _row_counts(db) == before == (0, 0)

    def test_sell_preview_leaves_position_untouched(self, client, db):
        created = _create(
            client,
            {
                'op_type': 'buy',
                'symbol': 'SH600519',
                'name': '贵州茅台',
                'type': 'stock',
                'market': 'CN_A',
                'quantity': 300,
                'avg_price': 10,
                'trade_date': '2026-05-01',
            },
        )
        pos_id = created['data']['id']
        before = _row_counts(db)

        data = _preview(
            client,
            {
                'op_type': 'sell',
                'position_id': pos_id,
                'quantity': 100,
                'avg_price': 12,
                'trade_date': '2026-05-02',
            },
        )

        assert data['valid'] is True, data['error']
        assert data['position']['quantity_before'] == 300
        assert data['position']['quantity_after'] == 200
        assert data['position']['cleared'] is False
        assert data['cash']['direction'] == 'in'
        assert data['cash']['net'] == 1200.0
        assert data['realized_pnl'] == 200.0
        assert _row_counts(db) == before

        row = db.query(Position).filter_by(id=pos_id).one()
        assert row.quantity == 300 * 10000  # 未被预览改动


class TestPreviewMatchesSubmit:
    def test_full_sell_reports_cleared(self, client):
        """清仓：after=0 + cleared + 清仓告警（提交时同样的判定，只是这里提前说）。"""
        created = _create(
            client,
            {
                'op_type': 'buy',
                'symbol': 'SH600519',
                'name': '贵州茅台',
                'type': 'stock',
                'market': 'CN_A',
                'quantity': 100,
                'avg_price': 120,
                'trade_date': '2026-05-01',
            },
        )
        data = _preview(
            client,
            {
                'op_type': 'sell',
                'position_id': created['data']['id'],
                'quantity': 100,
                'avg_price': 104,
                'trade_date': '2026-05-02',
            },
        )
        assert data['valid'] is True, data['error']
        assert data['position']['quantity_after'] == 0
        assert data['position']['cleared'] is True
        assert [w['code'] for w in data['warnings']] == ['position_cleared']

    def test_bond_redeem_uses_net_amount(self, client):
        """债券兑付：现金按「到账净额」而不是「价格 × 张数」。"""
        created = _create(
            client,
            {
                'op_type': 'buy',
                'symbol': 'SZ128039',
                'name': '三力转债',
                'type': 'bond',
                'market': 'CN_A',
                'quantity': 30,
                'avg_price': 120,
                'trade_date': '2024-05-01',
            },
        )
        data = _preview(
            client,
            {
                'op_type': 'bond_redeem',
                'position_id': created['data']['id'],
                'quantity': 30,
                'net_amount': 3168,
                'avg_price': 0,
                'trade_date': '2024-06-04',
            },
        )
        assert data['valid'] is True, data['error']
        assert data['cash']['net'] == 3168.0
        assert data['realized_pnl'] == -432.0  # 3168 - 120 × 30
        assert data['position']['cleared'] is True

    def test_preview_shares_money_fund_normalization(self, client, monkeypatch):
        """货基 code 被误标 fund 时，**预览与提交同口径**（归一在两个端点共用的模块里）。

        预览若跳过这一步，返回的 asset_type 与份额口径会与真正落库的那笔不一致
        （货基按 balance 计价），用户看到一套、落库另一套。
        """
        monkeypatch.setattr('app.services.fund.fund_utils.is_money_fund_symbol', lambda _s: True)
        data = _preview(
            client,
            {
                'op_type': 'buy',
                'symbol': '000009',
                'name': '易方达天天理财货币A',
                'type': 'fund',
                'market': 'CN_A',
                'quantity': 1000,
                'avg_price': 1,
                'trade_date': '2026-05-06',
            },
        )
        assert data['valid'] is True, data['error']
        assert data['position']['asset_type'] == 'money_fund', (
            f'预览未做货基归一（与提交不同口径）：{data["position"]["asset_type"]}'
        )

    def test_dividend_keeps_quantity_and_counts_as_realized(self, client):
        """分红：份额不变，全额计入已实现（#1183 口径）。"""
        created = _create(
            client,
            {
                'op_type': 'buy',
                'symbol': 'SH600519',
                'name': '贵州茅台',
                'type': 'stock',
                'market': 'CN_A',
                'quantity': 100,
                'avg_price': 10,
                'trade_date': '2026-05-01',
            },
        )
        data = _preview(
            client,
            {
                'op_type': 'dividend',
                'position_id': created['data']['id'],
                'avg_price': 60,
                'trade_date': '2026-05-02',
            },
        )
        assert data['valid'] is True, data['error']
        assert data['position']['quantity_before'] == 100
        assert data['position']['quantity_after'] == 100
        assert data['cash']['net'] == 60.0
        assert data['realized_pnl'] == 60.0


class TestPreviewSoftErrors:
    def test_oversell_is_valid_false_with_submit_message(self, client, db):
        """超卖不是 HTTP 错误：返回 200 + valid:false，文案与提交时同一句。"""
        created = _create(
            client,
            {
                'op_type': 'buy',
                'symbol': 'SH600519',
                'name': '贵州茅台',
                'type': 'stock',
                'market': 'CN_A',
                'quantity': 100,
                'avg_price': 10,
                'trade_date': '2026-05-01',
            },
        )
        before = _row_counts(db)
        data = _preview(
            client,
            {
                'op_type': 'sell',
                'position_id': created['data']['id'],
                'quantity': 200,
                'avg_price': 12,
                'trade_date': '2026-05-02',
            },
        )
        assert data['valid'] is False
        assert '持仓数量不足' in data['error']
        assert data['position'] is None
        assert _row_counts(db) == before

    def test_price_out_of_range_blocks_preview_without_network(self, client, monkeypatch):
        """区间外的价格在预览阶段就可见，且预览**不联网**兜底。"""
        calls = []

        def fake_range(symbol, target_date=None, use_live_fallback=True):
            calls.append(use_live_fallback)
            return {
                'symbol': symbol,
                'date': '2024-06-04',
                'low': 105.878,
                'high': 105.915,
                'close': 105.902,
            }

        monkeypatch.setattr('app.services.price.price_range_service.resolve_security_price_range', fake_range)
        created = _create(
            client,
            {
                'op_type': 'buy',
                'symbol': 'SZ128039',
                'name': '三力转债',
                'type': 'bond',
                'market': 'CN_A',
                'quantity': 30,
                'avg_price': 105.9,
                'trade_date': '2024-05-01',
            },
        )
        calls.clear()  # 丢弃 create 的那次（提交路径允许联网兜底）
        # 买入走的也是撮合价口径，故上面用区间内的价创建；下面用区间外的价预演卖出
        data = _preview(
            client,
            {
                'op_type': 'sell',
                'position_id': created['data']['id'],
                'quantity': 30,
                'avg_price': 104,
                'trade_date': '2024-06-04',
            },
        )
        assert data['valid'] is False
        assert '105.878' in data['error'] and '105.915' in data['error']
        # create 走提交路径（允许联网兜底），故只看预览这一侧的调用参数
        assert calls == [False], '预览不得触发联网兜底'
