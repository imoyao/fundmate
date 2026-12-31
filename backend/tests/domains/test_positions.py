# backend/tests/test_positions.py
"""
持仓相关 API 测试扩展：交易明细查询、删除持仓（含级联删除交易）
"""

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import exists
from sqlalchemy.exc import IntegrityError

from app.core.constants import ValuationMode
from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.common.import_records import compute_position_hash
from app.services.position.position_service import PositionService, _get_asset_type


def test_entry_infer_asset_type_from_code():
    """录入阶段：未显式给类型时按代码前缀推断 ETF/可转债；显式具体类型优先。"""
    # 未给类型 → 按代码前缀推断（沪 51/56/58、深 15/16 为 ETF；11/12 为可转债）
    assert _get_asset_type({'symbol': 'SH510050'}) == 'etf'
    assert _get_asset_type({'symbol': 'SZ159915'}) == 'etf'
    assert _get_asset_type({'symbol': 'SH110067'}) == 'bond'  # 沪市可转债
    assert _get_asset_type({'symbol': 'SZ128063'}) == 'bond'
    assert _get_asset_type({'symbol': 'SH600519'}) == 'stock'  # 普通股票
    # 显式具体类型优先：基金 / 货币基金不被代码误判
    assert _get_asset_type({'symbol': '110011', 'asset_type': 'fund'}) == 'fund'
    assert _get_asset_type({'symbol': 'SH511990', 'asset_type': 'money_fund'}) == 'money_fund'
    # 显式具体 etf/bond 不被代码覆盖（信任显式标注）
    assert _get_asset_type({'symbol': 'SH600519', 'asset_type': 'etf'}) == 'etf'
    # 显式泛化默认 'stock' → 仍按代码前缀推断（修复 ETF/可转债 被误归股票）
    assert _get_asset_type({'symbol': 'SH510050', 'asset_type': 'stock'}) == 'etf'


# 辅助函数
def _post(client, url, data):
    resp = client.post(url if url.endswith('/') else url + '/', json=data)
    # 打印后端返回的完整 JSON，便于调试
    print(f'POST {url} -> {resp.status_code}')
    try:
        print(resp.get_json())
    except Exception:
        print('响应无法解析为 JSON')
    return resp


def _get(client, url, params=None):
    return client.get(url if url.endswith('/') else url + '/', query_string=params)


class TestPositionCreate:
    """创建持仓测试"""

    def test_buy_creates_position(self, client):
        resp = _post(
            client,
            '/api/positions/',
            {
                'symbol': '00700.HK',
                'name': '腾讯',
                'type': 'stock',
                'market': 'CN_HK',
                'account_name': '富途',
                'quantity': 100,
                'avg_price': 350,
                'currency': 'HKD',
                'trade_date': '2026-05-01',
                'allocation': 'longterm',
                'op_type': 'buy',
            },
        )
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['symbol'] == 'HK00700'
        assert data['quantity'] == 100
        assert data['avg_price'] == 350
        # 标签字段
        assert data['type_label'] == '股票'
        assert data['allocation_label'] == '长期增值'

    def test_duplicate_import_hash_returns_409(self, client):
        """幂等键(import_hash)重复 → 409，不写入重复流水（防网络重发导致的重复提交）。"""
        payload = {
            'symbol': '00700.HK',
            'name': '腾讯',
            'type': 'stock',
            'market': 'CN_HK',
            'account_name': '富途',
            'quantity': 100,
            'avg_price': 350,
            'currency': 'HKD',
            'trade_date': '2026-05-01',
            'op_type': 'buy',
            'import_hash': 'idem-test-409',
        }
        resp1 = _post(client, '/api/positions/', payload)
        assert resp1.status_code == 200
        # 同幂等键重发（模拟网络超时后客户端用同一键重发）
        resp2 = _post(client, '/api/positions/', payload)
        assert resp2.status_code == 409
        assert '已记录' in (resp2.get_json() or {}).get('message', '')

    def test_buy_same_symbol_merges(self, client):
        _post(
            client,
            '/api/positions/',
            {
                'symbol': '00700.HK',
                'name': '腾讯',
                'type': 'stock',
                'market': 'CN_HK',
                'account_name': '富途',
                'quantity': 100,
                'avg_price': 350,
                'currency': 'HKD',
                'trade_date': '2026-05-01',
            },
        )
        resp = _post(
            client,
            '/api/positions/',
            {
                'symbol': '00700.HK',
                'name': '腾讯',
                'type': 'stock',
                'market': 'CN_HK',
                'account_name': '富途',
                'quantity': 50,
                'avg_price': 380,
                'currency': 'HKD',
                'trade_date': '2026-05-02',
                'op_type': 'buy',
            },
        )
        data = resp.get_json()['data']
        assert data['quantity'] == 150
        assert abs(data['avg_price'] - 360.0) < 0.01
        # 合并后标签应存在
        assert 'type_label' in data
        assert 'allocation_label' in data

    def test_create_position_without_allocation(self, client):
        """不传配置目标时，应默认 longterm"""
        resp = _post(
            client,
            '/api/positions/',
            {
                'symbol': '000001.SZ',
                'name': '平安银行',
                'type': 'stock',
                'market': 'CN_A',
                'account_name': '券商账户',
                'quantity': 200,
                'avg_price': 15.0,
            },
        )
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['allocation'] == 'longterm'
        assert data['allocation_label'] == '长期增值'


class TestPositionSell:
    """卖出操作测试"""

    def test_sell_partial(self, client):
        _post(
            client,
            '/api/positions/',
            {
                'symbol': '00700.HK',
                'name': '腾讯',
                'type': 'stock',
                'market': 'CN_HK',
                'account_name': '富途',
                'quantity': 200,  # 改为两手
                'avg_price': 350,
                'currency': 'HKD',
                'trade_date': '2026-05-01',
            },
        )
        list_resp = _get(client, '/api/positions/')
        pos_id = list_resp.get_json()['data'][0]['id']

        resp = _post(
            client,
            '/api/positions/',
            {
                'op_type': 'sell',
                'position_id': pos_id,
                'quantity': 100,
                'avg_price': 400,
                'trade_date': '2026-05-03',
            },  # 卖出一手
        )
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['quantity'] == 100  # 剩余100股
        assert data['avg_price'] == 350

    def test_sell_all_clears_position(self, client):
        _post(
            client,
            '/api/positions/',
            {
                'symbol': 'AAPL',
                'name': '苹果',
                'type': 'stock',
                'market': 'US',
                'account_name': '富途',
                'quantity': 50,
                'avg_price': 180,
                'currency': 'USD',
                'trade_date': '2026-05-01',
            },
        )
        list_resp = _get(client, '/api/positions/')
        pos_id = list_resp.get_json()['data'][0]['id']

        resp = _post(
            client,
            '/api/positions/',
            {'op_type': 'sell', 'position_id': pos_id, 'quantity': 50, 'avg_price': 190, 'trade_date': '2026-05-05'},
        )
        assert resp.status_code == 200
        assert resp.get_json()['message'] == '持仓已清空'

    def test_sell_missing_position_id_fails(self, client):
        resp = _post(
            client,
            '/api/positions/',
            {'op_type': 'sell', 'quantity': 10, 'avg_price': 100, 'trade_date': '2026-05-01'},
        )
        assert resp.status_code == 400

    def test_sell_exceeding_quantity_fails(self, client):
        _post(
            client,
            '/api/positions/',
            {
                'symbol': 'AAPL',
                'name': '苹果',
                'type': 'stock',
                'market': 'US',
                'account_name': '富途',
                'quantity': 10,
                'avg_price': 180,
                'currency': 'USD',
                'trade_date': '2026-05-01',
            },
        )
        list_resp = _get(client, '/api/positions/')
        pos_id = list_resp.get_json()['data'][0]['id']

        resp = _post(
            client,
            '/api/positions/',
            {'op_type': 'sell', 'position_id': pos_id, 'quantity': 20, 'avg_price': 200, 'trade_date': '2026-05-02'},
        )
        assert resp.status_code == 400


class TestTransactions:
    """交易流水查询测试"""

    @pytest.fixture(autouse=True)
    def _no_live_price(self, monkeypatch):
        # 本类用 00700.HK + 虚构价造流水测查询/过滤，不测成交价校验。
        # 写路径的实时行情兜底会抓到真实区间，把虚构价拦成 400——与
        # TestClearedCyclesEndpoint 同款隔离：测试不该依赖外网行情，关掉兜底。
        monkeypatch.setenv('FUNDMATE_NO_LIVE_PRICE_FALLBACK', '1')

    def test_transactions_time_range(self, client):
        today = date.today()
        old_date = (today - timedelta(days=400)).isoformat()
        recent_date = (today - timedelta(days=5)).isoformat()

        _post(
            client,
            '/api/positions/',
            {
                'symbol': '00700.HK',
                'name': '腾讯',
                'type': 'stock',
                'market': 'CN_HK',
                'account_name': '富途',
                'quantity': 100,
                'avg_price': 350,
                'currency': 'HKD',
                'trade_date': old_date,
                'op_type': 'buy',
            },
        )
        _post(
            client,
            '/api/positions/',
            {
                'symbol': '00700.HK',
                'name': '腾讯',
                'type': 'stock',
                'market': 'CN_HK',
                'account_name': '富途',
                'quantity': 50,
                'avg_price': 380,
                'currency': 'HKD',
                'trade_date': recent_date,
                'op_type': 'buy',
            },
        )

        resp = _get(client, '/api/transactions/', {'time_range': '1m'})
        data = resp.get_json()['data']
        assert len(data) == 1
        assert data[0]['trade_date'] == recent_date

    def test_transactions_type_filter(self, client):
        _post(
            client,
            '/api/positions/',
            {
                'symbol': '00700.HK',
                'name': '腾讯',
                'type': 'stock',
                'market': 'CN_HK',
                'account_name': '富途',
                'quantity': 100,
                'avg_price': 350,
                'currency': 'HKD',
                'trade_date': '2026-05-01',
                'op_type': 'buy',
            },
        )
        resp_sell = _get(client, '/api/transactions/', {'type': 'sell'})
        assert len(resp_sell.get_json()['data']) == 0
        resp_buy = _get(client, '/api/transactions/', {'type': 'buy'})
        assert len(resp_buy.get_json()['data']) == 1


class TestPositionUpdateDelete:
    """更新和删除操作"""

    def test_update_position_price(self, client):
        _post(
            client,
            '/api/positions/',
            {
                'symbol': '00700.HK',
                'name': '腾讯',
                'type': 'stock',
                'market': 'CN_HK',
                'account_name': '富途',
                'quantity': 100,
                'avg_price': 350,
                'currency': 'HKD',
                'trade_date': '2026-05-01',
            },
        )
        list_resp = _get(client, '/api/positions/')
        pos_id = list_resp.get_json()['data'][0]['id']

        resp = client.patch(f'/api/positions/{pos_id}/', json={'current_price': 400})
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['current_price'] == 400
        # 标签应保留
        assert 'type_label' in data
        assert 'allocation_label' in data

    def test_delete_position(self, client):
        _post(
            client,
            '/api/positions/',
            {
                'symbol': 'TEST.DEL',
                'name': '测试删除',
                'type': 'stock',
                # 用港股市场（无整手限制），避免买入碎股被 A股整手规则拦截
                'market': 'CN_HK',
                'account_name': '测试账户',
                'quantity': 10,
                'avg_price': 10,
                'currency': 'HKD',
                'trade_date': '2026-05-01',
            },
        )
        list_resp = _get(client, '/api/positions/')
        pos_id = list_resp.get_json()['data'][0]['id']

        resp = client.delete(f'/api/positions/{pos_id}/')
        assert resp.status_code == 200

        list_after = _get(client, '/api/positions/')
        assert len(list_after.get_json()['data']) == 0


class TestDividendReinvest:
    """#1198：手动记账入口支持 dividend_reinvest（分红现金流水 + 按净值申购流水，份额增加）"""

    def test_manual_reinvest_creates_dual_flow(self, client, db):
        # 1) 建立基金持仓
        resp = _post(
            client,
            '/api/positions/',
            {
                'symbol': '000001.XSHE',
                'name': '华夏成长',
                'type': 'fund',
                'market': 'CN_A',
                'account_name': '测试账户',
                'quantity': 1000,
                'avg_price': 1.0,
                'trade_date': '2026-05-01',
                'op_type': 'buy',
            },
        )
        assert resp.status_code == 200
        pos_id = resp.get_json()['data']['id']

        # 2) 红利再投资：分红 120 元，净值 1.2 → 再投 100 份
        resp = _post(
            client,
            '/api/positions/',
            {
                'op_type': 'dividend_reinvest',
                'position_id': pos_id,
                'dividend_amount': 120,
                'nav': 1.2,
                'trade_date': '2026-05-10',
                'account_name': '测试账户',
            },
        )
        assert resp.status_code == 200
        # 份额增加 100（1000 -> 1100）
        assert resp.get_json()['data']['quantity'] == 1100

        # 3) 核对双流水 + link_group_id 配对
        txns = db.query(Transaction).filter_by(position_id=pos_id).order_by(Transaction.id).all()
        buy_txns = [t for t in txns if t.txn_type == 'buy']
        dividend_txns = [t for t in txns if t.txn_type == 'dividend']
        # 初始买入 1 笔 + 再投申购 1 笔
        assert len(buy_txns) == 2
        assert len(dividend_txns) == 1
        assert Money.cents_to_yuan(dividend_txns[0].amount) == 120
        reinvest_buy = next(t for t in buy_txns if t.link_group_id)
        assert Money.min_unit_to_shares(reinvest_buy.quantity) == 100
        assert Money.price_units_to_yuan(reinvest_buy.price) == 1.2
        # 双流水 link_group_id 配对且非 None
        assert reinvest_buy.link_group_id is not None
        assert reinvest_buy.link_group_id == dividend_txns[0].link_group_id

    def test_manual_reinvest_requires_position(self, client):
        """未指定关联持仓 → 400"""
        resp = _post(
            client,
            '/api/positions/',
            {
                'op_type': 'dividend_reinvest',
                'dividend_amount': 120,
                'nav': 1.2,
                'trade_date': '2026-05-10',
            },
        )
        assert resp.status_code == 400

    def test_import_reinvest_orphan_when_no_position(self, db):
        """导入路径无关联持仓：记孤儿现金分红流水（notes 标明红利再投资），返回 None，不建仓。"""
        data = {
            'symbol': '511990.XSHG',
            'name': '华宝添益',
            'type': 'fund',
            'asset_type': 'fund',
            'market': 'CN_A',
            'account_name': '导入账户',
            'quantity': 50,
            'avg_price': 1.0,  # 兜底净值
            'nav': 1.0,
            'dividend_amount': 50,
            'trade_date': date(2026, 5, 10),
            'confirm_date': date(2026, 5, 10),
            'family_id': 1,
            'import_hash': 'imp-reinvest-1',
            'link_group_id': 'grp-reinvest-1',
        }
        result = PositionService.process_orphan_dividend_reinvest(db, data)
        assert result is None
        # 孤儿现金分红流水，notes 标明红利再投资
        txn = db.query(Transaction).filter_by(import_hash='imp-reinvest-1').first()
        assert txn is not None
        assert txn.txn_type == 'dividend'
        assert '红利再投资' in (txn.notes or '')
        assert txn.entry_status == 'orphan'

    def test_process_orphan_split_increments_shares(self, db):
        """导入/手动送股：关联既有持仓，份额增加、均价被零成本份额稀释。"""
        db.add(Ledger(id=1, name='测试账户', ledger_type='fund', family_id=1))
        db.commit()
        pos = PositionService.process_buy_or_deposit(
            db,
            {
                'symbol': '161725',
                'name': '招商中证白酒',
                'asset_type': 'fund',
                'quantity': 100,
                'avg_price': 10,
                'ledger_id': 1,
                'account_name': '测试账户',
                'family_id': 1,
                'trade_date': datetime(2026, 5, 1),
                'confirm_date': date(2026, 5, 1),
            },
        )
        # 先按重算口径建立买入基线（recompute 是 split 与回滚的统一份额/均价口径）
        PositionService.recompute_position_from_transactions(db, pos.id)
        base = db.query(Position).filter_by(id=pos.id).first()
        base_qty = base.quantity
        base_avg = base.avg_price
        result = PositionService.process_orphan_split(
            db,
            {
                'symbol': '161725',
                'name': '招商中证白酒',
                'asset_type': 'fund',
                'quantity': 100,
                'account_name': '测试账户',
                'ledger_id': 1,  # #2372：身份键 (ledger_id, symbol)，与持仓同账本才关联
                'family_id': 1,
                'trade_date': datetime(2026, 6, 1),
                'confirm_date': date(2026, 6, 1),
            },
        )
        assert result is not None
        # 份额翻倍、均价减半（零成本份额稀释，与买入/卖出同一重算口径）
        assert result.quantity == base_qty * 2
        assert result.avg_price == base_avg // 2
        txn = db.query(Transaction).filter_by(txn_type='split', position_id=result.id).first()
        assert txn is not None
        assert txn.entry_status == 'success'
        assert txn.quantity == Money.shares_to_min_unit(100)

    def test_process_orphan_split_orphan_when_no_position(self, db):
        """送股无关联持仓：记孤儿流水（notes 标明需手动关联），返回 None。"""
        data = {
            'symbol': '300750',
            'name': '宁德时代',
            'asset_type': 'stock',
            'account_name': '导入账户',
            'quantity': 50,
            'trade_date': date(2026, 5, 10),
            'confirm_date': date(2026, 5, 10),
            'family_id': 1,
            'import_hash': 'imp-split-1',
            'link_group_id': 'grp-split-1',
        }
        result = PositionService.process_orphan_split(db, data)
        assert result is None
        txn = db.query(Transaction).filter_by(import_hash='imp-split-1').first()
        assert txn is not None
        assert txn.txn_type == 'split'
        assert '需手动关联持仓' in (txn.notes or '')
        assert txn.entry_status == 'orphan'

    def test_split_delete_recomputes_shares(self, db):
        """删除送股流水后重算，份额减回（与买入/卖出回滚同一口径）。"""
        db.add(Ledger(id=1, name='测试账户', ledger_type='fund', family_id=1))
        db.commit()
        pos = PositionService.process_buy_or_deposit(
            db,
            {
                'symbol': '161725',
                'name': '招商中证白酒',
                'asset_type': 'fund',
                'quantity': 100,
                'avg_price': 10,
                'ledger_id': 1,
                'account_name': '测试账户',
                'family_id': 1,
                'trade_date': datetime(2026, 5, 1),
                'confirm_date': date(2026, 5, 1),
            },
        )
        buy_qty = pos.quantity
        split_pos = PositionService.process_orphan_split(
            db,
            {
                'symbol': '161725',
                'name': '招商中证白酒',
                'asset_type': 'fund',
                'quantity': 100,
                'account_name': '测试账户',
                'ledger_id': 1,  # #2372：身份键 (ledger_id, symbol)，与持仓同账本才关联
                'family_id': 1,
                'trade_date': datetime(2026, 6, 1),
                'confirm_date': date(2026, 6, 1),
            },
        )
        assert split_pos.quantity == buy_qty * 2
        txn = db.query(Transaction).filter_by(txn_type='split', position_id=split_pos.id).first()
        db.delete(txn)
        db.flush()
        PositionService.recompute_position_from_transactions(db, split_pos.id)
        reverted = db.query(Position).filter_by(id=split_pos.id).first()
        assert reverted.quantity == buy_qty

    def test_enums_exposes_dividend_reinvest_label(self, client):
        """GET /api/utils/enums 下发 OP_TYPE_LABEL，含 dividend_reinvest 中文标签"""
        resp = _get(client, '/api/utils/enums/')
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert 'op_type_labels' in data
        assert data['op_type_labels'].get('dividend_reinvest') == '红利再投资'

    def test_delete_nonexistent_position(self, client):
        resp = client.delete('/api/positions/99999/')
        assert resp.status_code == 404


class TestPositionLabels:
    """标签字段专项测试"""

    def test_position_type_label(self, client):
        """创建持仓后应返回 type_label"""
        resp = _post(
            client,
            '/api/positions/',
            {
                'symbol': '00700.HK',
                'name': '腾讯',
                'type': 'stock',
                'market': 'CN_HK',
                'account_name': '富途',
                'quantity': 100,
                'avg_price': 350,
                'currency': 'HKD',
                'trade_date': '2026-05-01',
            },
        )
        data = resp.get_json()['data']
        assert data['type'] == 'stock'
        assert 'type_label' in data
        assert data['type_label'] == '股票'

    def test_position_allocation_label(self, client):
        """传入配置目标应返回中文标签"""
        resp = _post(
            client,
            '/api/positions/',
            {
                'symbol': 'AAPL',
                'name': '苹果',
                'type': 'stock',
                'market': 'US',
                'account_name': '富途',
                'quantity': 10,
                'avg_price': 180,
                'allocation': 'speculative',
                'trade_date': '2026-05-01',
            },
        )
        data = resp.get_json()['data']
        assert data['allocation'] == 'speculative'
        assert data['allocation_label'] == '高风险博弈'

    def test_position_list_labels(self, client):
        """列表接口中每个持仓都应包含标签"""
        _post(
            client,
            '/api/positions/',
            {
                'symbol': '000001.SZ',
                'name': '平安银行',
                'type': 'stock',
                'market': 'CN_A',
                'account_name': '券商',
                'quantity': 100,
                'avg_price': 10,
            },
        )
        resp = _get(client, '/api/positions/')
        data = resp.get_json()['data']
        for pos in data:
            assert 'type_label' in pos
            assert 'allocation_label' in pos

    def test_sell_below_lot_size(self, client, db):
        """卖出不足一手时，应只能全部卖出

        碎股来源：A股碎股只能由分红/配股/拆细等产生（买入不允许碎股），
        此处用 db 直接构造一条 50 股碎股持仓来模拟该真实状态。
        """
        ledger = Ledger(name='碎股测试账本', ledger_type='stock', family_id=1)
        db.add(ledger)
        db.flush()
        db.add(
            Position(
                symbol='SH600519',
                name='贵州茅台',
                asset_type='stock',
                market='CN_A',
                ledger_id=ledger.id,
                family_id=1,
                quantity=Money.shares_to_min_unit(50),
                avg_price=35000,  # 分
                source='manual',
            )
        )
        db.commit()
        list_resp = _get(client, '/api/positions/')
        pos_id = list_resp.get_json()['data'][0]['id']

        # 尝试卖出 30 股（应被拒绝，因为不足一手且未全卖）
        resp = _post(
            client,
            '/api/positions/',
            {'op_type': 'sell', 'position_id': pos_id, 'quantity': 30, 'avg_price': 400, 'trade_date': '2026-05-03'},
        )
        assert resp.status_code == 400

        # 全部卖出 50 股（应成功）
        resp = _post(
            client,
            '/api/positions/',
            {'op_type': 'sell', 'position_id': pos_id, 'quantity': 50, 'avg_price': 400, 'trade_date': '2026-05-03'},
        )
        assert resp.status_code == 200

    def test_lot_rule_a_stock_main(self, client, db):
        """A股主板：不足一手只能全卖，一手以上必须整数倍

        碎股持仓由分红产生（买入不允许碎股），用 db 直接构造 80 股碎股。
        """
        ledger = Ledger(name='主板碎股账本', ledger_type='stock', family_id=1)
        db.add(ledger)
        db.flush()
        db.add(
            Position(
                symbol='SZ000001',
                name='平安银行',
                asset_type='stock',
                market='CN_A',
                ledger_id=ledger.id,
                family_id=1,
                quantity=Money.shares_to_min_unit(80),
                avg_price=1200,  # 分
                source='manual',
            )
        )
        db.commit()
        list_resp = _get(client, '/api/positions/')
        pos_id = list_resp.get_json()['data'][0]['id']

        # 不足一手，只能全卖，尝试卖 50 股应被拒
        resp = _post(
            client,
            '/api/positions/',
            {'op_type': 'sell', 'position_id': pos_id, 'quantity': 50, 'avg_price': 12.5, 'trade_date': '2026-05-03'},
        )
        assert resp.status_code == 400

        # 全卖 80 股应成功
        resp = _post(
            client,
            '/api/positions/',
            {'op_type': 'sell', 'position_id': pos_id, 'quantity': 80, 'avg_price': 12.5, 'trade_date': '2026-05-03'},
        )
        assert resp.status_code == 200

    def test_lot_rule_star_market(self, client, db):
        """科创板：一手200股，不足一手只能全卖，足一手需整数倍

        碎股来源：科创板碎股由分红/配股产生（买入不允许碎股），用 db 直接
        构造 688001 的 150 股碎股持仓模拟该真实状态。
        """
        ledger = Ledger(name='科创板碎股账本', ledger_type='stock', family_id=1)
        db.add(ledger)
        db.flush()
        db.add(
            Position(
                symbol='SH688001',
                name='华兴源创',
                asset_type='stock',
                market='CN_A',
                ledger_id=ledger.id,
                family_id=1,
                quantity=Money.shares_to_min_unit(150),
                avg_price=3000,  # 分
                source='manual',
            )
        )
        db.commit()
        list_resp = _get(client, '/api/positions/')
        pos_id = list_resp.get_json()['data'][0]['id']

        # 不足一手（200股），只能全卖，尝试卖 100 股应被拒
        resp = _post(
            client,
            '/api/positions/',
            {'op_type': 'sell', 'position_id': pos_id, 'quantity': 100, 'avg_price': 32.0, 'trade_date': '2026-05-03'},
        )
        assert resp.status_code == 400

        # 全卖 150 股应成功
        resp = _post(
            client,
            '/api/positions/',
            {'op_type': 'sell', 'position_id': pos_id, 'quantity': 150, 'avg_price': 32.0, 'trade_date': '2026-05-03'},
        )
        assert resp.status_code == 200

        # 再买一手（200股），然后尝试卖 201 股（不是整数倍），应被拒
        _post(
            client,
            '/api/positions/',
            {
                'symbol': '688002',
                'name': '测试科创',
                'type': 'stock',
                'market': 'CN_A',
                'account_name': '券商',
                'quantity': 200,
                'avg_price': 50.0,
                'currency': 'CNY',
                'trade_date': '2026-05-01',
            },
        )
        list_resp2 = _get(client, '/api/positions/')
        pos_id2 = [p for p in list_resp2.get_json()['data'] if p['symbol'] == 'SH688002'][0]['id']
        resp = _post(
            client,
            '/api/positions/',
            {'op_type': 'sell', 'position_id': pos_id2, 'quantity': 201, 'avg_price': 55.0, 'trade_date': '2026-05-03'},
        )
        assert resp.status_code == 400

    def test_no_lot_rule_hk(self, client):
        """港股：无一手规则限制，可任意数量卖出"""
        _post(
            client,
            '/api/positions/',
            {
                'symbol': '00700.HK',
                'name': '腾讯',
                'type': 'stock',
                'market': 'CN_HK',
                'account_name': '富途',
                'quantity': 50,
                'avg_price': 350.0,
                'currency': 'HKD',
                'trade_date': '2026-05-01',
            },
        )
        list_resp = _get(client, '/api/positions/')
        pos_id = list_resp.get_json()['data'][0]['id']

        # 卖出 30 股，应成功（不受A股一手规则限制）
        resp = _post(
            client,
            '/api/positions/',
            {'op_type': 'sell', 'position_id': pos_id, 'quantity': 30, 'avg_price': 400.0, 'trade_date': '2026-05-03'},
        )
        assert resp.status_code == 200

    def test_no_lot_rule_us(self, client):
        """美股：无一手规则限制，可任意数量卖出"""
        _post(
            client,
            '/api/positions/',
            {
                'symbol': 'AAPL',
                'name': '苹果',
                'type': 'stock',
                'market': 'US',
                'account_name': '富途',
                'quantity': 5,
                'avg_price': 180.0,
                'currency': 'USD',
                'trade_date': '2026-05-01',
            },
        )
        list_resp = _get(client, '/api/positions/')
        pos_id = list_resp.get_json()['data'][0]['id']

        # 卖出 3 股，应成功（美股无一手规则）
        resp = _post(
            client,
            '/api/positions/',
            {'op_type': 'sell', 'position_id': pos_id, 'quantity': 3, 'avg_price': 200.0, 'trade_date': '2026-05-03'},
        )
        assert resp.status_code == 200


class TestPositionMarketValuePnl:
    """分页列表应产出 market_value/pnl（修复 Inventory「市值/盈亏」恒 ¥0.00）"""

    def test_list_contains_market_value_and_pnl(self, client):
        """创建持仓并更新现价后，分页列表应返回正确的市值与浮动盈亏"""
        _post(
            client,
            '/api/positions/',
            {
                'symbol': '600519',
                'name': '贵州茅台',
                'type': 'stock',
                'market': 'CN_A',
                'account_name': '华泰证券',
                'quantity': 100,
                'avg_price': 10.5,
                'currency': 'CNY',
                'trade_date': '2026-05-01',
            },
        )
        list_resp = _get(client, '/api/positions/')
        pos_id = list_resp.get_json()['data'][0]['id']

        # 更新现价为 12.5 元（默认 0 分 → 1250 分）
        resp = client.patch(f'/api/positions/{pos_id}/', json={'current_price': 12.5})
        assert resp.status_code == 200

        data = _get(client, '/api/positions/').get_json()['data']
        assert len(data) == 1
        item = data[0]
        assert 'market_value' in item
        assert 'pnl' in item
        # 市值 = 100 份 × 12.5 元 = 1250.0；盈亏 = (12.5 - 10.5) × 100 = 200.0
        assert item['market_value'] == 1250.0
        assert item['pnl'] == 200.0

    def test_pnl_zero_when_no_cost_price(self, client):
        """未设置成本价（avg_price=0）时 pnl 应为 0.0 而非报错"""
        _post(
            client,
            '/api/positions/',
            {
                'symbol': '000001.SZ',
                'name': '平安银行',
                'type': 'stock',
                'market': 'CN_A',
                'account_name': '券商',
                'quantity': 100,
                'avg_price': 10.0,
                'currency': 'CNY',
                'trade_date': '2026-05-01',
            },
        )
        list_resp = _get(client, '/api/positions/')
        pos_id = list_resp.get_json()['data'][0]['id']

        # avg_price 置 0（模拟无成本价的持仓）
        resp = client.patch(f'/api/positions/{pos_id}/', json={'avg_price': 0})
        assert resp.status_code == 200

        data = _get(client, '/api/positions/').get_json()['data']
        item = data[0]
        assert item['pnl'] == 0.0
        # 市值仍应按现价计算
        assert item['market_value'] == 100 * 10.0

    def test_market_value_in_create_response(self, client):
        """创建持仓的响应也应含 market_value/pnl（复用 enrich_position_dict）"""
        resp = _post(
            client,
            '/api/positions/',
            {
                'symbol': 'AAPL',
                'name': '苹果',
                'type': 'stock',
                'market': 'US',
                'account_name': '富途',
                'quantity': 10,
                'avg_price': 180,
                'currency': 'USD',
                'trade_date': '2026-05-01',
            },
        )
        data = resp.get_json()['data']
        assert 'market_value' in data
        assert 'pnl' in data
        # 新建时 current_price 初始化为成本价（position_service:232）
        # → 市值 10 股 × 180 元 = 1800.0，盈亏 0.0
        assert data['market_value'] == 1800.0
        assert data['pnl'] == 0.0


class TestPositionTransactions:
    """测试持仓交易明细端点"""

    def test_get_transactions_success(self, client, db):
        """有交易记录时返回正确列表"""
        ledger = Ledger(name='测试账户', ledger_type='stock')
        db.add(ledger)
        db.commit()

        pos = Position(
            symbol='000001',
            name='平安银行',
            asset_type='stock',
            account_name='测试账户',
            market='CN_A',
            quantity=100,
            avg_price=10.0,
            current_price=12.0,
            confirm_date=date.today(),
        )
        db.add(pos)
        db.commit()

        # 创建两笔交易（显式错开 created_at，避免同刻插入时排序依赖数据库行为）
        txn1 = Transaction(
            symbol='000001',  # 新增
            position_name='平安银行',
            account_name='测试账户',
            asset_type='stock',
            txn_type='buy',
            quantity=Money.shares_to_min_unit(100),
            price=Money.yuan_to_price_units(10.0),
            amount=Money.yuan_to_cents(1000.0),
            position_id=pos.id,
            confirm_date=date.today(),
            created_at=datetime.now() - timedelta(minutes=5),
        )
        txn2 = Transaction(
            symbol='000001',
            position_name='平安银行',
            account_name='测试账户',
            asset_type='stock',
            txn_type='sell',
            quantity=Money.shares_to_min_unit(50),
            price=Money.yuan_to_price_units(12.0),
            amount=Money.yuan_to_cents(600.0),
            position_id=pos.id,
            confirm_date=date.today(),
            created_at=datetime.now(),
        )
        db.add_all([txn1, txn2])
        db.commit()

        resp = client.get(f'/api/positions/{pos.id}/transactions/')
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert len(data) == 2
        # 契约：最近交易在前（#982）——txn2(sell) 的 created_at 更晚，应排第一
        assert data[0]['txn_type'] == 'sell'
        assert data[1]['txn_type'] == 'buy'

    def test_get_transactions_empty(self, client, db):
        """无关联交易时返回空数组"""
        ledger = Ledger(name='空账户', ledger_type='stock')
        db.add(ledger)
        db.commit()

        pos = Position(
            symbol='000002',
            name='万科A',
            asset_type='stock',
            account_name='空账户',
            market='CN_A',
            quantity=200,
            avg_price=8.0,
            current_price=8.0,
            confirm_date=date.today(),
        )
        db.add(pos)
        db.commit()

        resp = client.get(f'/api/positions/{pos.id}/transactions/')
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data == []

    def test_get_transactions_position_not_found(self, client):
        """不存在的持仓返回404"""
        resp = client.get('/api/positions/99999/transactions/')
        assert resp.status_code == 404


class TestDeletePosition:
    """测试删除持仓端点"""

    def test_delete_position_only(self, client, db):
        ledger = Ledger(name='测试账户', ledger_type='stock')
        db.add(ledger)
        db.commit()

        pos = Position(
            symbol='000001',
            name='平安银行',
            asset_type='stock',
            account_name='测试账户',
            market='CN_A',
            quantity=100,
            avg_price=10.0,
            current_price=12.0,
            confirm_date=date.today(),
        )
        db.add(pos)
        db.commit()

        txn = Transaction(
            symbol='000001',
            position_name='平安银行',
            account_name='测试账户',
            asset_type='stock',
            txn_type='buy',
            quantity=100,
            price=10.0,
            amount=1000.0,
            position_id=pos.id,
            confirm_date=date.today(),
        )
        db.add(txn)
        db.commit()

        pos_id = pos.id
        txn_id = txn.id

        resp = client.delete(f'/api/positions/{pos_id}/?delete_transactions=false')
        assert resp.status_code == 200

        # 用 exists 查询验证，绕过 session 缓存
        pos_exists = db.query(exists().where(Position.id == pos_id)).scalar()
        assert not pos_exists

        txn_exists = db.query(exists().where(Transaction.id == txn_id)).scalar()
        assert txn_exists

    def test_delete_position_with_transactions(self, client, db):
        ledger = Ledger(name='测试账户', ledger_type='stock')
        db.add(ledger)
        db.commit()

        pos = Position(
            symbol='000002',
            name='万科A',
            asset_type='stock',
            account_name='测试账户',
            market='CN_A',
            quantity=200,
            avg_price=8.0,
            current_price=8.0,
            confirm_date=date.today(),
        )
        db.add(pos)
        db.commit()

        txn = Transaction(
            symbol='000002',
            position_name='万科A',
            account_name='测试账户',
            asset_type='stock',
            txn_type='buy',
            quantity=200,
            price=8.0,
            amount=1600.0,
            confirm_date=date.today(),
            position_id=pos.id,
        )
        db.add(txn)
        db.commit()

        # 保存 ID
        pos_id = pos.id
        txn_id = txn.id

        resp = client.delete(f'/api/positions/{pos_id}/?delete_transactions=true')
        assert resp.status_code == 200

        # 用 exists 查询验证，使用本地 ID 避免访问过期对象
        pos_exists = db.query(exists().where(Position.id == pos_id)).scalar()
        assert not pos_exists

        txn_exists = db.query(exists().where(Transaction.id == txn_id)).scalar()
        assert not txn_exists

    def test_delete_position_not_found(self, client):
        """删除不存在的持仓返回404"""
        resp = client.delete('/api/positions/99999/')
        assert resp.status_code == 404


class TestTransactionAssetType:
    """历史债回归：手动路径流水 asset_type 必须正确落库。

    背景：PositionCreate.asset_type 使用 validation_alias='type'，
    model_dump() 输出 key 为 `asset_type`（而非别名 `type`），
    历史实现 `data.get('type')` 恒为 None → 流水 asset_type 写 NULL。
    修复后统一经 _get_asset_type 兼容两个 key。
    """

    def test_buy_creates_txn_with_asset_type(self, client):
        """手动买入（请求体用 asset_type）→ 流水 asset_type 正确落库"""
        resp = _post(
            client,
            '/api/positions/',
            {
                'symbol': '000001',
                'name': '某基金',
                'asset_type': 'fund',
                'market': 'CN_A',
                'account_name': '测试账户',
                'quantity': 1000,
                'avg_price': 1.5,
                'trade_date': '2026-05-01',
                'op_type': 'buy',
            },
        )
        assert resp.status_code == 200
        pos_id = resp.get_json()['data']['id']

        # 验证流水 asset_type 已正确落库（修复前为 NULL）
        with client.application.app_context():
            from app.core.database import get_db

            with get_db() as db:
                txn = db.query(Transaction).filter(Transaction.position_id == pos_id).first()
                assert txn is not None
                assert txn.asset_type == 'fund'

    def test_sell_creates_txn_with_asset_type(self, client, db, make_position):
        """手动卖出 → 流水 asset_type 正确落库"""
        pos = make_position(
            symbol='000001',
            name='某股票',
            asset_type='stock',
            account_name='测试账户',
            market='CN_A',
            quantity=100,
            avg_price=10.0,
            current_price=10.0,
        )
        resp = _post(
            client,
            '/api/positions/',
            {
                'position_id': pos.id,
                'asset_type': 'stock',
                'quantity': 100,
                'avg_price': 11.0,
                'trade_date': '2026-05-02',
                'op_type': 'sell',
            },
        )
        assert resp.status_code == 200

        txn = db.query(Transaction).filter(Transaction.position_id == pos.id).first()
        assert txn is not None
        assert txn.asset_type == 'stock'

    def test_manual_money_fund_creates_position_not_orphan(self, client, db):
        """#1233 决策 5：手动记账货基 → 建持仓 + 流水关联持仓（不再记孤儿流水）。

        旧语义（改造前）货基手动记账只记孤儿资金流水；#1233 后手动记账路径
        force_create_position=True，建持仓且流水 position_id 非空，asset_type 正确落库。
        """
        resp = _post(
            client,
            '/api/positions/',
            {
                'symbol': '511880',
                'name': '银华日利',
                'asset_type': 'money_fund',
                'market': 'CN_A',
                'account_name': '证券账户',
                'quantity': 10000,
                'avg_price': 100.0,
                'trade_date': '2026-05-03',
                'op_type': 'buy',
            },
        )
        assert resp.status_code == 200
        data = resp.get_json()['data']
        # 建持仓且 asset_type 正确
        assert data['type'] == 'money_fund'
        # 流水关联持仓（position_id 非空），不再孤儿
        txn = db.query(Transaction).filter_by(position_id=data['id']).first()
        assert txn is not None
        assert txn.asset_type == 'money_fund'
        assert txn.position_id == data['id']
        assert txn.entry_status is None or txn.entry_status != 'orphan'


class TestManualMoneyFundPosition:
    """#1233 决策 5：记一笔（手动记账）对货基/逆回购也建持仓，流水关联持仓。

    交易导入路径默认 force_create_position=False 保持「只记孤儿资金流水」；
    手动记账 POST /api/positions/ → process_buy_or_deposit(force_create_position=True)，
    应照常建持仓，且不与孤儿净额口径重复计数（summary 用 position_id IS NULL 判定孤儿）。
    """

    def _buy_money_fund(self, client, symbol='511880', quantity=10000, avg_price=1.0, **overrides):
        body = {
            'symbol': symbol,
            'name': '银华日利',
            'asset_type': 'money_fund',
            'market': 'CN_A',
            'account_name': '证券账户',
            'quantity': quantity,
            'avg_price': avg_price,
            'trade_date': '2026-05-03',
            'op_type': 'buy',
        }
        body.update(overrides)
        return _post(client, '/api/positions/', body)

    def test_manual_money_fund_creates_position(self, client, db):
        """手动记账货基 → 建持仓 + 流水关联持仓（position_id 非空）。"""
        resp = self._buy_money_fund(client)
        assert resp.status_code == 200
        data = resp.get_json()['data']
        # 货基不走 normalizer 标准化，symbol 保留原值
        assert data['symbol'] == '511880'
        assert data['type'] == 'money_fund'
        assert data['quantity'] == 10000

        # 流水关联持仓，非孤儿
        txn = db.query(Transaction).filter_by(position_id=data['id']).first()
        assert txn is not None
        assert txn.asset_type == 'money_fund'
        assert txn.entry_status is None or txn.entry_status != 'orphan'
        assert txn.position_id == data['id']
        # 持仓 id 有流水，不再计入孤儿净额口径（summary 按 position_id IS NULL 判定）
        orphan = db.query(Transaction).filter(Transaction.entry_status == 'orphan').first()
        assert orphan is None

    def test_manual_money_fund_without_nav_falls_back_to_1(self, client, db):
        """货基手动建仓缺净值时兜底为 1.0（净值恒 1.0，避免净值接口不可用导致无法记账）。"""
        resp = self._buy_money_fund(client, avg_price=None)
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['avg_price'] == 1.0
        txn = db.query(Transaction).filter_by(position_id=data['id']).first()
        assert txn is not None
        assert txn.price == Money.yuan_to_price_units(1.0)

    def test_import_path_money_fund_still_orphan(self, db):
        """回归护栏：交易导入路径（force_create_position 默认 False）货基仍只记孤儿流水、不建持仓。"""
        ledger = Ledger(name='导入账户', ledger_type='stock')
        db.add(ledger)
        db.flush()
        result = PositionService.process_buy_or_deposit(
            db,
            {
                'symbol': '511880',
                'name': '银华日利',
                'asset_type': 'money_fund',
                'ledger_id': ledger.id,
                'account_name': '导入账户',
                'quantity': 10000,
                'avg_price': 1.0,
                'trade_date': datetime(2026, 5, 3),
                'confirm_date': date(2026, 5, 3),
                'family_id': 1,
            },
        )
        assert result is None
        pos = db.query(Position).filter_by(symbol='511880').first()
        assert pos is None
        txn = db.query(Transaction).filter(Transaction.entry_status == 'orphan').first()
        assert txn is not None
        assert txn.asset_type == 'money_fund'
        assert txn.position_id is None


class TestPositionImportHash:
    """Issue #928：持仓去重哈希 + 溯源字段 + 撞 key upsert 语义。

    持仓是汇总结果，import_hash = source|ledger_id|symbol|snapshot_date，
    不含数量/成本，故同一天同一产品只保留一条汇总记录（撞 key 转 upsert）。
    """

    def _make_ledger(self, db, name='证券账户A'):
        ledger = db.query(Ledger).filter_by(name=name).first()
        if ledger is None:
            ledger = Ledger(name=name, ledger_type='stock', family_id=1)
            db.add(ledger)
            db.flush()
        return ledger.id

    def _buy(self, db, ledger_id, source, symbol='600519', qty=100, price=1800.0, asset_type='stock', name='贵州茅台'):
        data = {
            'symbol': symbol,
            'name': name,
            'asset_type': asset_type,
            'market': 'CN_A',
            'ledger_id': ledger_id,
            'family_id': 1,
            'quantity': qty,
            'avg_price': price,
            'op_type': 'buy',
            'source': source,
        }
        return PositionService.process_buy_or_deposit(db, data)

    def test_import_hash_generated_and_source_persisted(self, db):
        """新建持仓应生成 import_hash 并落库 source 字段（白名单透传）。"""
        ledger_id = self._make_ledger(db)
        pos = self._buy(db, ledger_id, source='manual')
        db.commit()
        assert pos.import_hash is not None
        assert len(pos.import_hash) == 32  # md5 hex
        assert pos.source == 'manual'
        # 与 compute_position_hash 口径一致（无 confirm_date 降级为落库当日）
        expected = compute_position_hash(
            source='manual', ledger_id=ledger_id, symbol='SH600519', snapshot_date=date.today()
        )
        assert pos.import_hash == expected

    def test_buy_quantity_stored_in_min_units(self, db):
        """回归护栏（#1103）：process_buy_or_deposit 的 quantity 必须以最小单位（份×10000）落库。

        2026-06-16 d4d2b86 之前的版本曾把「份」数值直接入库（少乘 10000），
        导致 66 笔历史交易数量缩小一万倍；此断言防止该单位 bug 复发。
        """
        ledger_id = self._make_ledger(db)
        pos = self._buy(
            db,
            ledger_id,
            source='manual',
            symbol='023887',
            qty=9771.0,
            price=1.02,
            asset_type='fund',
            name='永赢北证50成分指数C',
        )
        db.commit()
        # 持仓与交易流水均须为最小单位口径
        assert pos.quantity == 97710000
        txn = db.query(Transaction).filter_by(position_id=pos.id).one()
        assert txn.quantity == 97710000
        # 金额自洽：quantity(最小单位) × price(0.0001元) / 1_000_000 ≈ amount(分)
        assert abs(txn.quantity * txn.price / 1_000_000 - txn.amount) <= txn.amount * 0.02

    def test_duplicate_import_hash_upserts_not_duplicate(self, db):
        """同内容两次导入（不同 source，同 ledger/symbol/同日）撞 hash → upsert 合并，不产生两条。"""
        ledger_id = self._make_ledger(db)
        # 第一次：手动录入
        p1 = self._buy(db, ledger_id, source='manual', qty=100, price=1800.0)
        # 第二次：交割单导入，同 ledger/symbol/同日 → 相同 import_hash → 应 upsert
        # 注意：二次买入 100 股（A股一手起买），验证买入不受持有量限制、且撞 hash 合并
        p2 = self._buy(db, ledger_id, source='manual', qty=100, price=1800.0)
        db.commit()
        positions = db.query(Position).filter_by(ledger_id=ledger_id, symbol='SH600519').all()
        assert len(positions) == 1  # 未产生两条
        assert positions[0].id == p1.id == p2.id  # upsert 同一记录
        # 数量累加 100+100=200
        assert positions[0].quantity == Money.shares_to_min_unit(200)
        # 溯源字段保留（以末次写入的 source 为准）
        assert positions[0].source == 'manual'

    def test_different_day_distinct_hash(self, db):
        """不同快照日 → 不同 import_hash（即便 source/ledger/symbol 相同）。"""
        ledger_id = self._make_ledger(db)
        h_today = compute_position_hash('manual', ledger_id, 'SH600519', date.today())
        h_yesterday = compute_position_hash('manual', ledger_id, 'SH600519', date.today() - timedelta(days=1))
        assert h_today != h_yesterday

    def test_missing_confirm_date_falls_back_to_today(self, db):
        """未提供 confirm_date 时快照日降级为落库当日（不产生 'unknown' 占位）。"""
        ledger_id = self._make_ledger(db)
        pos = self._buy(db, ledger_id, source='manual')
        db.commit()
        expected = compute_position_hash(
            source='manual', ledger_id=ledger_id, symbol='SH600519', snapshot_date=date.today()
        )
        assert pos.import_hash == expected

    def test_buy_qty_not_limited_by_holdings(self, db):
        """回归：买入数量只校验自身合法（>0、起买单位/步长），不受当前持有量限制。

        历史上 validate_buy 误把 current_hold 卷入买入校验，导致「已持有 100 股时
        再次买入被错误拦截」。本测试确认：即便已持有，再次买入一手仍成功，且
        「买入不能超过持仓」这种错误约束不存在（那是卖出的职责）。
        """
        ledger_id = self._make_ledger(db)
        p1 = self._buy(db, ledger_id, source='manual', qty=100, price=1800.0)
        db.commit()
        assert p1 is not None
        # 已持有 100 股，再次买入一手（100 股）应成功，而非被「超过持有」误拦
        p2 = self._buy(db, ledger_id, source='manual', qty=100, price=1800.0)
        db.commit()
        # 撞 import_hash upsert 合并为 200 股，证明买入未被持有量上限拦截
        assert p2.id == p1.id
        assert p2.quantity == Money.shares_to_min_unit(200)


class TestBalanceModeBuild:
    """#1174 / D2：balance 模式建仓——无需份额/净值，只传金额。

    市值直接由录入金额写入 market_value_override；quantity/avg_price 恒为 0，
    不触发 lot check、不触发均价除零。对应验收第 2 条。
    """

    def _make_ledger(self, db, name='证券账户A'):
        ledger = db.query(Ledger).filter_by(name=name).first()
        if ledger is None:
            ledger = Ledger(name=name, ledger_type='stock', family_id=1)
            db.add(ledger)
            db.flush()
        return ledger.id

    def _buy_balance(self, db, ledger_id, amount, symbol='SH600519', name='某余额产品'):
        data = {
            'symbol': symbol,
            'name': name,
            'asset_type': 'stock',
            'market': 'CN_A',
            'ledger_id': ledger_id,
            'family_id': 1,
            'valuation_mode': ValuationMode.BALANCE.value,
            'amount': amount,
            'op_type': 'buy',
            'source': 'manual',
        }
        return PositionService.process_buy_or_deposit(db, data)

    def test_balance_build_requires_only_amount(self, db):
        """balance 模式不传 quantity/avg_price，只传 amount，应成功建仓并写入市值。"""
        ledger_id = self._make_ledger(db)
        pos = self._buy_balance(db, ledger_id, amount=50000.0)
        db.commit()
        assert pos is not None
        assert pos.valuation_mode == ValuationMode.BALANCE.value
        assert pos.quantity == 0
        assert pos.avg_price == 0
        # amount(元) → 分：50000 × 100 = 5_000_000
        assert pos.market_value_override == Money.yuan_to_cents(50000.0)
        assert pos.value_override_at is not None
        # 交易流水金额取用户录入金额（非 price×qty，balance 无份额）
        txn = db.query(Transaction).filter_by(position_id=pos.id).one()
        assert txn.amount == Money.yuan_to_cents(50000.0)

    def test_balance_build_requires_positive_amount(self, db):
        """balance 模式缺 amount（或 <=0）必须报错，不能静默建仓。"""
        ledger_id = self._make_ledger(db)
        with pytest.raises(ValueError):
            self._buy_balance(db, ledger_id, amount=0)
        db.rollback()

    def test_nav_build_still_requires_price(self, db):
        """回归护栏：nav 模式（默认）缺 avg_price 仍必须报错（既有行为不变）。"""
        ledger_id = self._make_ledger(db)
        data = {
            'symbol': 'SH600519',
            'name': '贵州茅台',
            'asset_type': 'stock',
            'market': 'CN_A',
            'ledger_id': ledger_id,
            'family_id': 1,
            'quantity': 100,
            'op_type': 'buy',
            'source': 'manual',
        }
        with pytest.raises(ValueError):
            PositionService.process_buy_or_deposit(db, data)
        db.rollback()

    def test_balance_build_merges_accumulate_override(self, db):
        """同一标的两次 balance 建仓 → upsert 合并，override 累加、quantity 仍 0。"""
        ledger_id = self._make_ledger(db)
        p1 = self._buy_balance(db, ledger_id, amount=30000.0)
        db.commit()
        p2 = self._buy_balance(db, ledger_id, amount=20000.0)
        db.commit()
        assert p2.id == p1.id
        assert p2.quantity == 0
        assert p2.market_value_override == Money.yuan_to_cents(50000.0)


class TestPortfolioBalanceMode:
    """投顾组合持仓：**只允许 balance**（D70 / #2740）。

    为什么这条要被测住：`portfolio` 以前既没有「进 positions」的正面实现，也没有拦截——
    建仓时 `validate_buy` 对未知品类放行，于是能落成 `nav` 模式的持仓。那一行的
    市值由 `position_price` job 派生的份额×净值算出，而投顾组合**永远没有净值**
    ⇒ 市值恒 0，但 `has_position` 仍为 true、详情页照常渲染。失败形态是静默的 0 元。
    """

    def _make_ledger(self, db, name='投顾账户A'):
        ledger = db.query(Ledger).filter_by(name=name).first()
        if ledger is None:
            ledger = Ledger(name=name, ledger_type='fund', family_id=1)
            db.add(ledger)
            db.flush()
        return ledger.id

    def _buy_portfolio(self, db, ledger_id, amount, mode=ValuationMode.BALANCE.value, symbol='ZH012926'):
        data = {
            'symbol': symbol,
            'name': '远足',
            'asset_type': 'portfolio',
            'market': '',
            'ledger_id': ledger_id,
            'family_id': 1,
            'valuation_mode': mode,
            'amount': amount,
            'op_type': 'buy',
            'source': 'manual',
        }
        return PositionService.process_buy_or_deposit(db, data)

    def test_balance_build_succeeds_and_keeps_no_shares(self, db):
        """balance 建仓：不传份额/净值，只传金额；市值落 override，身份键为 NO_VENUE。"""
        ledger_id = self._make_ledger(db)
        pos = self._buy_portfolio(db, ledger_id, amount=20000.0)
        db.commit()
        assert pos.valuation_mode == ValuationMode.BALANCE.value
        assert pos.quantity == 0 and pos.avg_price == 0
        assert pos.market_value_override == Money.yuan_to_cents(20000.0)
        # 投顾组合没有交易所归属（core/venues._NO_VENUE_ASSET_TYPES）→ 身份键 NO_VENUE
        assert pos.symbol_norm == 'NO_VENUE:ZH012926'

    def test_nav_mode_is_rejected(self, db):
        """nav 模式建投顾组合必须当场报错，而不是静默建出一个市值恒 0 的行。"""
        ledger_id = self._make_ledger(db)
        with pytest.raises(ValueError, match='投顾组合'):
            self._buy_portfolio(db, ledger_id, amount=20000.0, mode=ValuationMode.NAV.value)
        db.rollback()

    def test_repeat_buy_merges_into_single_row(self, db):
        """同一组合重复买入 → 合并为一行、市值累加（NO_VENUE 身份唯一约束生效）。"""
        ledger_id = self._make_ledger(db)
        p1 = self._buy_portfolio(db, ledger_id, amount=10000.0)
        db.commit()
        p2 = self._buy_portfolio(db, ledger_id, amount=5000.0)
        db.commit()
        assert p2.id == p1.id
        assert p2.market_value_override == Money.yuan_to_cents(15000.0)
        assert db.query(Position).filter_by(ledger_id=ledger_id, asset_type='portfolio').count() == 1

    def test_legacy_nav_row_self_heals_on_next_buy(self, db, make_position):
        """存量 nav 行（写入约束落地前建的）在下一次买入时被纠正为 balance。

        只改模式不改金额：自愈的目的是让「同一组合两种计价模式并存」不永久留库，
        市值仍由本次及后续 balance 买入累加（D70）。
        """
        pos = make_position(
            symbol='ZH012926',
            name='远足',
            asset_type='portfolio',
            account_name='存量投顾账户',
            valuation_mode=ValuationMode.NAV.value,
            market_value_override=0,
        )
        p2 = self._buy_portfolio(db, pos.ledger_id, amount=8000.0)
        db.commit()
        assert p2.id == pos.id
        assert p2.valuation_mode == ValuationMode.BALANCE.value
        assert p2.market_value_override == Money.yuan_to_cents(8000.0)

    def test_portfolio_does_not_merge_into_other_asset_type(self, db):
        """组合码与既有证券同码时**报错**，不合并进那一行（否则会串账）。

        `NO_VENUE` 的 venue 查重按设计不做品类过滤（对空串套用「无场所实体」集合
        会误伤 crypto 等未知品类），故这条防线只能放在写入侧。
        """
        ledger_id = self._make_ledger(db)
        PositionService.process_buy_or_deposit(
            db,
            {
                'symbol': 'SH600519',
                'name': '贵州茅台',
                'asset_type': 'stock',
                'market': 'CN_A',
                'ledger_id': ledger_id,
                'family_id': 1,
                'quantity': 100,
                'avg_price': 1800.0,
                'op_type': 'buy',
                'source': 'manual',
            },
        )
        db.commit()
        with pytest.raises(ValueError, match='不能按投顾组合记账'):
            self._buy_portfolio(db, ledger_id, amount=1000.0, symbol='SH600519')
        db.rollback()

        stock = db.query(Position).filter_by(ledger_id=ledger_id, asset_type='stock').one()
        # 股票行没被 balance 记账污染（override 仍为空，市值仍走份额×净值）
        assert stock.valuation_mode == ValuationMode.NAV.value
        assert stock.market_value_override is None


class TestSymbolNormAutoFill:
    """#1662 后续（#1677）：`symbol_norm` 由 ORM 事件自动填充 —— 唯一约束「永不静默失效」的保证。

    本类**刻意绕过 `PositionService`**、直接用 `Position(**kwargs)` 落库：本仓写持仓的入口有 6 处，
    靠「各写入路径自觉赋值」必然漏，漏掉的那行 `symbol_norm` 落空串 → 唯一约束对那行静默失效
    （正是 #1662 的复发形态）。事件挂在 mapper 上，任何 ORM 写路径都会经过。
    """

    def test_direct_orm_insert_fills_symbol_norm(self, db, make_position):
        """直接构造 Position 也必须被填充（含场外前缀变体的归一）。"""
        pos = make_position(symbol='SZ004369', name='前海开源聚财宝B', asset_type='fund', account_name='自动填充账户')
        assert pos.symbol_norm == 'OTC:004369'

    def test_otc_and_exchange_get_distinct_identities(self, db, make_position):
        """场外基金与场内 ETF 的身份必须不同（身份不是 symbol 的字面拷贝）。"""
        otc = make_position(symbol='004369', name='场外货基', asset_type='fund', account_name='双身份账户')
        etf = make_position(symbol='SZ159915', name='深市 ETF', asset_type='etf', account_name='双身份账户')
        assert otc.symbol_norm == 'OTC:004369'
        assert etf.symbol_norm == 'EXCHANGE:SZ159915'

    def test_update_recomputes_identity(self, db, make_position):
        """`before_update` 重算：symbol / asset_type 变了身份必须跟着变（否则约束指向旧身份）。"""
        pos = make_position(symbol='SZ159915', name='深市 ETF', asset_type='etf', account_name='重算账户')
        pos.symbol = '600519'
        pos.asset_type = 'stock'
        db.commit()
        assert pos.symbol_norm == 'EXCHANGE:SH600519'

    def test_same_identity_in_same_ledger_rejected_by_db(self, db, make_position):
        """约束层真的生效：同账户、同归一身份的第二行被 **DB** 拒绝。

        两行 symbol **字面不同**（`004369` vs `SZ004369`），旧的 `uq_positions_ledger_symbol`
        拦不住 —— 本用例证明新索引 `uq_positions_ledger_symbol_norm` 才是拦截者。
        """
        make_position(symbol='004369', name='前海开源聚财宝B', asset_type='fund', account_name='去重账户')
        with pytest.raises(IntegrityError):
            make_position(symbol='SZ004369', name='前海开源聚财宝B', asset_type='fund', account_name='去重账户')
        db.rollback()

    def test_same_symbol_in_different_ledgers_allowed(self, db, make_position):
        """跨账户同码是**正常业务**（同一只基金在多个账户各持一份），不得被误拦。"""
        a = make_position(symbol='004369', name='前海开源聚财宝B', asset_type='fund', account_name='账户甲')
        b = make_position(symbol='004369', name='前海开源聚财宝B', asset_type='fund', account_name='账户乙')
        assert a.symbol_norm == b.symbol_norm == 'OTC:004369'
        assert a.ledger_id != b.ledger_id


class TestBankWealthMaturityDate:
    """银行理财可带到期日（#931 / D121）：schema → service → 落库全链路。"""

    def test_bank_wealth_position_accepts_maturity_date(self, client, db):
        """理财走 balance 记账并落到期日；字段若不在写入白名单里会被静默过滤掉。"""
        resp = _post(
            client,
            '/api/positions/',
            {
                'symbol': 'Z7001234ABCD',
                'name': '朝朝宝',
                'type': 'bank_wealth',
                'market': '',
                'account_name': '招商银行',
                'amount': 50000,
                'valuation_mode': 'balance',
                'maturity_date': '2027-01-15',
                'trade_date': '2026-11-19',
                'op_type': 'buy',
            },
        )
        assert resp.status_code == 200, resp.get_json()
        pos = db.query(Position).filter_by(symbol='Z7001234ABCD').one()
        assert pos.maturity_date == date(2027, 1, 15)
        assert pos.valuation_mode == ValuationMode.BALANCE.value
