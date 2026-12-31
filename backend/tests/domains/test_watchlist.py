# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/5/13
# File : test_watchlist.py
"""自选模块 API 测试 — v2.1"""

from datetime import date, timedelta

from app.core.database import get_db
from app.core.symbol_utils import get_normalizer
from app.domains.funds.models import ChannelLink, FundCompany, Manager
from app.domains.positions.models import Position
from app.domains.price_history.models import PriceHistory
from app.domains.securities.models import ConvertibleBondAdjustLog
from app.domains.watchlist.models import WatchlistGroup, WatchlistItem, WatchlistItemGroup
from app.services.watchlist.watchlist_service import lookup_manager, resolve_display_name

normalizer = get_normalizer()


# ─────────────── 辅助函数 ───────────────
def _post(client, url, data):
    resp = client.post(url if url.endswith('/') else url + '/', json=data)
    if resp.status_code != 200:
        # 临时诊断输出，定位后删除
        print(f'\n[ERROR] POST {url} -> {resp.status_code}')
        print(f'Response: {resp.get_json()}')
        print(f'Request data: {data}\n')
    return resp


def _get(client, url, params=None):
    return client.get(url if url.endswith('/') else url + '/', query_string=params)


class TestHomeSummary:
    def test_home_summary_pinned_first(self, client, app):
        """首页摘要：置顶资产优先显示"""
        with get_db() as db:
            # 创建两个持仓，并加入自选
            pos1 = Position(
                symbol='SH600519',
                name='茅台',
                asset_type='stock',
                account_name='华泰',
                quantity=100,
                avg_price=1800,
                current_price=1800,
            )
            pos2 = Position(
                symbol='HK00700',
                name='腾讯',
                asset_type='stock',
                account_name='富途',
                quantity=200,
                avg_price=300,
                current_price=310,
            )
            db.add_all([pos1, pos2])
            db.commit()

            item1 = WatchlistItem(symbol='SH600519', market='SH', status='HOLDING', is_pinned=False)
            item2 = WatchlistItem(
                symbol='HK00700', market='HK', status='HOLDING', is_pinned=True, pinned_at=date.today()
            )
            db.add_all([item1, item2])
            db.commit()

        resp = client.get('/api/watchlist/home-summary/')
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert len(data) == 2
        # 置顶的腾讯应该排在第一位
        assert data[0]['symbol'] == 'HK00700'
        assert data[0]['is_pinned']
        assert data[1]['symbol'] == 'SH600519'

    def test_home_summary_fallback_to_market_value(self, client, app):
        """无置顶时，按持仓市值降序排列，最多5条"""
        with get_db() as db:
            # 持仓1：100份(1000000最小单位) × 1800元(180000分) = 180000元
            pos1 = Position(
                symbol='SH600519',
                name='茅台',
                asset_type='stock',
                account_name='华泰',
                quantity=1000000,
                avg_price=18000000,
                current_price=18000000,
            )
            # 持仓2：200份(2000000最小单位) × 310元(31000分) = 62000元
            pos2 = Position(
                symbol='HK00700',
                name='腾讯',
                asset_type='stock',
                account_name='富途',
                quantity=2000000,
                avg_price=3000000,
                current_price=3100000,
            )
            db.add_all([pos1, pos2])
            db.commit()

            item1 = WatchlistItem(symbol='SH600519', market='SH', status='HOLDING', is_pinned=False)
            item2 = WatchlistItem(symbol='HK00700', market='HK', status='HOLDING', is_pinned=False)
            db.add_all([item1, item2])
            db.commit()

        resp = client.get('/api/watchlist/home-summary/')
        data = resp.get_json()['data']
        assert len(data) == 2
        # 茅台市值更高，应排前面
        assert data[0]['symbol'] == 'SH600519'
        assert data[0]['position_market_value'] == 180000.0
        assert data[1]['symbol'] == 'HK00700'

    def test_home_summary_limit_five(self, client, app):
        """最多返回5条"""
        with get_db() as db:
            for i in range(7):
                sym = f'SH00000{i}'
                pos = Position(
                    symbol=sym,
                    name=f'股票{i}',
                    asset_type='stock',
                    account_name='华泰',
                    quantity=100,
                    avg_price=10,
                    current_price=10,
                )
                db.add(pos)
                db.commit()
                item = WatchlistItem(symbol=sym, market='SH', status='HOLDING')
                db.add(item)
            db.commit()

        resp = client.get('/api/watchlist/home-summary/')
        data = resp.get_json()['data']
        assert len(data) == 5

    def test_home_summary_empty(self, client):
        resp = client.get('/api/watchlist/home-summary/')
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data == []

    def test_home_summary_downstream_type_label(self, client, app):
        """#1954：首页摘要必须下发 type_label / 归一后的 asset_type / price_as_of。

        回归背景：`build_home_summary` 此前只返回 asset_type 原值（历史存大写）且
        **完全没有 type_label**，前端 ProductDisplay 恒收到 undefined ——
        产品信息列所有品类都不显示类别（基金之所以有「基」标签，是前端按
        venue==='OTC' 单独兜的，场内股票/ETF/可转债一律落空）。
        """
        from app.core.constants import TYPE_LABELS

        with get_db() as db:
            pos = Position(
                symbol='SH601899',
                name='紫金矿业',
                asset_type='stock',
                account_name='华泰',
                quantity=1000000,  # 100份
                avg_price=14000000,  # 1400元
                current_price=14895000,  # 1489.5元
            )
            db.add(pos)
            db.add(
                WatchlistItem(
                    symbol='SH601899',
                    market='SH',
                    status='HOLDING',
                    # 历史数据是大写，与 enrich_item 的归一行为对齐验证
                    asset_type='STOCK',
                )
            )
            db.commit()

        resp = client.get('/api/watchlist/home-summary/')
        assert resp.status_code == 200
        row = resp.get_json()['data'][0]
        assert row['symbol'] == 'SH601899'
        # asset_type 对外统一小写（前端 pricePrecision 依赖小写判定精度）
        assert row['asset_type'] == 'stock'
        # 单一来源 TYPE_LABELS，与 enrich_item 同一口径
        assert row['type_label'] == TYPE_LABELS['stock'] == '股票'
        # 行情字段（无 price_history 时 latest_price 为 None，日期同为 None）
        assert 'price_as_of' in row
        # 持仓三项：有持仓时全部有值（100份 × (1489.5-1400) = +8950元）
        assert row['holding_quantity'] == 100.0
        assert row['holding_cost_price'] == 1400.0
        assert row['holding_pnl'] == 8950.0
        assert row['holding_pnl_percent'] == 6.39

    def test_home_summary_no_holding_nulls(self, client, app):
        """#1954：无持仓（纯观察）时持仓三项为 None，供前端渲染 -- 而非 ¥0.00。

        构造：置顶但完全没有 positions 记录的自选项——即「只加入自选、未建仓」。
        摘要接口的取数口径是「置顶 ∪ 持仓」，置顶即可入选，无需持仓。
        """
        with get_db() as db:
            db.add(
                WatchlistItem(
                    symbol='000001',
                    market='SZ',
                    status='WATCHING',
                    venue='OTC',
                    asset_type='FUND',
                    is_pinned=True,
                    pinned_at=date.today(),
                )
            )
            db.commit()

        resp = client.get('/api/watchlist/home-summary/')
        row = resp.get_json()['data'][0]
        assert row['type_label'] == '基金'
        # 无持仓：数量/成本/盈亏/收益率全 None，市值口径与自选页一致为 0.0
        assert row['holding_quantity'] is None
        assert row['holding_cost_price'] is None
        assert row['holding_pnl'] is None
        assert row['holding_pnl_percent'] is None
        assert row['position_market_value'] == 0.0


# ─────────────── 资产 CRUD ───────────────
class TestWatchlistItemCRUD:
    def test_add_item_standardize_hk(self, client, db):
        resp = _post(
            client,
            '/api/watchlist/items/',
            {
                'symbol': '00700.HK',
                'name': '腾讯控股',
                'venue': 'EXCHANGE',  # 必须提供
            },
        )
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['symbol'] == 'HK00700'

    def test_enrich_type_label(self, client, db):
        """#1332：enrich 下发资产类型中文标签 type_label，供前端「资产类型」列展示。"""
        from app.core.constants import TYPE_LABELS

        resp = _post(
            client,
            '/api/watchlist/items/',
            {'symbol': '600519', 'name': '贵州茅台', 'venue': 'EXCHANGE', 'asset_type': 'stock'},
        )
        assert resp.status_code == 200
        data = resp.get_json()['data']
        # type_label 与 asset_type 经 TYPE_LABELS 单一来源收口一致；
        # 合法值命中标签，空值回落空串。#1527 后新写入已封死未知值，
        # 这里的 fallback 仅服务于历史存量数据。
        assert data['type_label'] == TYPE_LABELS.get(data['asset_type'])
        assert isinstance(data['type_label'], str)

        # #1527：未知 asset_type 纳入白名单约束，API 入口直接 422 拒绝，
        # 不再「回退为原字符串」兜底——收掉此前 review 标注的 TODO，封死随手乱编的口子。
        resp2 = _post(
            client,
            '/api/watchlist/items/',
            {'symbol': '999999', 'name': '未知类型标的', 'venue': 'EXCHANGE', 'asset_type': 'mystery'},
        )
        assert resp2.status_code == 422

    def test_enrich_advisor_metrics(self, client, db):
        """#1392：投顾组合 enrich 输出区间收益/回撤/超额/集中度；非投顾标的恒为 None。

        先建自选拿到归一化后的 symbol，再建 AdvisorPortfolio（code 对齐），最后经
        GET /items/ 重新 enrich（POST 时 advisor 尚未落库），避免 symbol 归一化干扰。
        """
        from app.domains.funds.models import AdvisorHolding, AdvisorPortfolio

        resp = _post(
            client,
            '/api/watchlist/items/',
            {'symbol': 'ZH013136', 'venue': 'OTC', 'asset_type': 'portfolio'},
        )
        assert resp.status_code == 200
        symbol = resp.get_json()['data']['symbol']

        adv = AdvisorPortfolio(
            code=symbol,
            platform='QIEMAN',
            name='测试组合',
            strategy_type='均衡',
            return_1w=1.23,
            return_1m=-2.5,
            return_1y=12.34,
            return_ytd=5.6,
            return_since_incep=30.1,
            max_drawdown=-15.2,
            excess_return=3.3,
            benchmark='沪深300',
        )
        db.add(adv)
        db.commit()
        db.refresh(adv)
        # 两个持仓各 50% → HHI = 2500 + 2500 = 5000.0
        db.add(
            AdvisorHolding(
                portfolio_id=adv.id,
                as_of_date=date.today(),
                fund_code='000001',
                after_ratio=50.0,
                source='qieman_manual',
            )
        )
        db.add(
            AdvisorHolding(
                portfolio_id=adv.id,
                as_of_date=date.today(),
                fund_code='000002',
                after_ratio=50.0,
                source='qieman_manual',
            )
        )
        db.commit()

        list_resp = _get(client, '/api/watchlist/items/')
        item = next(i for i in list_resp.get_json()['data'] if i['symbol'] == symbol)
        assert item['advisor_platform'] == 'QIEMAN'
        assert item['return_1w'] == 1.23
        assert item['return_1m'] == -2.5
        assert item['return_1y'] == 12.34
        assert item['return_ytd'] == 5.6
        assert item['return_since_incep'] == 30.1
        assert item['max_drawdown'] == -15.2
        assert item['excess_return'] == 3.3
        assert item['advisor_benchmark'] == '沪深300'
        assert item['advisor_holding_count'] == 2
        assert item['advisor_concentration'] == 5000.0

        # 非投顾标的：指标恒为 None（不编造）
        resp2 = _post(
            client,
            '/api/watchlist/items/',
            {'symbol': 'SH600519', 'venue': 'EXCHANGE', 'asset_type': 'stock'},
        )
        assert resp2.status_code == 200
        d2 = resp2.get_json()['data']
        assert d2['return_1w'] is None
        assert d2['advisor_holding_count'] is None
        assert d2['advisor_concentration'] is None

    def test_add_item_standardize_sh(self, client, db):
        resp = _post(
            client,
            '/api/watchlist/items/',
            {
                'symbol': '600519',
                'name': '贵州茅台',
                'venue': 'EXCHANGE',
            },
        )
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['symbol'] == 'SH600519'

    def test_add_duplicate_rejected(self, client, db):
        _post(client, '/api/watchlist/items/', {'symbol': '00700.HK', 'venue': 'EXCHANGE'})
        resp = _post(client, '/api/watchlist/items/', {'symbol': '00700.HK', 'venue': 'EXCHANGE'})
        assert resp.status_code == 409

    def test_add_item_with_holding_position(self, client, db):
        position = Position(
            symbol='SH600519',
            name='贵州茅台',
            market='CN_A',
            asset_type='stock',
            account_name='华泰',
            quantity=100,
            avg_price=1800,
            current_price=1800,
        )
        db.add(position)
        db.commit()
        resp = _post(client, '/api/watchlist/items/', {'symbol': '600519', 'venue': 'EXCHANGE'})
        assert resp.status_code == 200
        assert resp.get_json()['data']['status'] == 'HOLDING'

    def test_enrich_holding_stats(self, client, db, make_position):
        """真实持仓统计补全（watchlist-table-redesign P0/P1）：数量/成本/盈亏/添加日行情。

        quantity 最小单位(0.0001 份)、avg_price/current_price 分 → 对外份/元；
        price_at_added 取 price_history ≤ created_at 的最近交易日收盘价。
        """
        from datetime import timedelta

        from app.domains.price_history.models import PriceHistory
        from app.domains.securities.models import Security

        make_position(
            symbol='SH600519',
            name='贵州茅台',
            asset_type='stock',
            account_name='华泰',
            quantity=200,  # → 200 份
            avg_price=18,  # → 18 元
            current_price=20,  # → 20 元
        )
        # price_history.security_id NOT NULL：先建证券主档再写行情
        sec = Security(symbol='SH600519', name='贵州茅台', market='SH', type='stock')
        db.add(sec)
        db.flush()
        db.add(
            PriceHistory(
                security_id=sec.id,
                symbol='SH600519',
                trade_date=date.today() - timedelta(days=1),  # 最近交易日（早于今天创建的自选）
                open=18.8,
                high=19.2,
                low=18.6,
                close=1900.0,
                adj_close=1900.0,
            )
        )
        db.commit()

        resp = _post(client, '/api/watchlist/items/', {'symbol': '600519', 'venue': 'EXCHANGE'})
        assert resp.status_code == 200
        data = resp.get_json()['data']
        # 真实持仓统计（区别于迁移透传的 quantity/cost_price 观察参考值）
        assert data['holding_quantity'] == 200.0  # 份
        assert data['holding_cost_price'] == 18.0  # 元
        assert data['holding_pnl'] == 400.0  # (20-18)×200 元
        assert abs(data['holding_pnl_percent'] - 11.11) < 0.01  # 11.11%
        assert data['price_at_added'] == 1900.0  # 元

        # 列表接口同样携带（逐行盈亏/收益比列的数据源）
        list_resp = _get(client, '/api/watchlist/items/')
        item = next(i for i in list_resp.get_json()['data'] if i['symbol'] == 'SH600519')
        assert item['holding_quantity'] == 200.0
        assert item['price_at_added'] == 1900.0

    def test_enrich_holding_stats_empty_falls_back_null(self, client, db):
        """无真实持仓时新字段为 null（前端对应列降级显示 --，不误用迁移透传值）。"""
        resp = _post(client, '/api/watchlist/items/', {'symbol': '00700.HK', 'venue': 'EXCHANGE'})
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['holding_quantity'] is None
        assert data['holding_cost_price'] is None
        assert data['holding_pnl'] is None
        assert data['holding_pnl_percent'] is None
        # price_history 无数据（未回填）→ 降级
        assert data['price_at_added'] is None

    def test_add_item_with_observe_reference(self, client, db):
        """探市迁移透传：cost_price/quantity 落库并随列表返回"""
        resp = _post(
            client,
            '/api/watchlist/items/',
            {'symbol': '00700.HK', 'venue': 'EXCHANGE', 'cost_price': 400.5, 'quantity': 100},
        )
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['cost_price'] == 400.5
        assert data['quantity'] == 100

        list_resp = _get(client, '/api/watchlist/items/')
        item = next(i for i in list_resp.get_json()['data'] if i['symbol'] == 'HK00700')
        assert item['cost_price'] == 400.5
        assert item['quantity'] == 100

    def test_list_items_filter_by_status(self, client, db):
        _post(client, '/api/watchlist/items/', {'symbol': '00700.HK', 'venue': 'EXCHANGE'})
        _post(client, '/api/watchlist/items/', {'symbol': 'AAPL', 'venue': 'EXCHANGE'})
        resp = _get(client, '/api/watchlist/items/', {'status': 'WATCHING'})
        assert len(resp.get_json()['data']) >= 2

    def test_list_items_filter_by_asset_types(self, client, db):
        """「类型」弹层多选（2026-09-09）：asset_types 逗号分隔小写枚举过滤，
        历史大写行（STOCK）也须命中（lower 后比较）。"""
        _post(client, '/api/watchlist/items/', {'symbol': 'SH600519', 'asset_type': 'stock', 'venue': 'EXCHANGE'})
        _post(client, '/api/watchlist/items/', {'symbol': '001594', 'asset_type': 'fund'})
        # 模拟历史大写残留行（#1171 归一前的旧数据）
        with get_db() as db_:
            legacy = WatchlistItem(symbol='OF.000001', market='CN_A', asset_type='FUND', venue='OTC', family_id=1)
            db_.add(legacy)
            db_.commit()

        # 单类型：只命中基金行（含大写历史行）
        resp = _get(client, '/api/watchlist/items/', {'asset_types': 'fund'})
        symbols = {i['symbol'] for i in resp.get_json()['data']}
        assert symbols == {'001594', 'OF.000001'}

        # 多类型：股票 + 基金，逗号分隔
        resp2 = _get(client, '/api/watchlist/items/', {'asset_types': 'stock,fund'})
        symbols2 = {i['symbol'] for i in resp2.get_json()['data']}
        assert 'SH600519' in symbols2 and '001594' in symbols2

        # 大小写不敏感：大写枚举同样命中
        resp3 = _get(client, '/api/watchlist/items/', {'asset_types': 'STOCK'})
        symbols3 = {i['symbol'] for i in resp3.get_json()['data']}
        assert symbols3 == {'SH600519'}

    def test_list_items_manager_display_name(self, client, db):
        """基金经理行（#1286 MGR_ 命名空间）：display_name 取 managers.name、
        manager_company 取所属公司，绝不把 sha256 派生码甩给用户（2026-09-10 反馈）。

        mgr_code 大小写不敏感——搜索侧原样输出、历史行混存大小写。
        """
        company = FundCompany(code='YFD', name='易方达基金管理有限公司')
        db.add(company)
        db.commit()
        db.add(Manager(mgr_code='abcd1234efgh', name='张坤', company_id=company.id))
        db.commit()

        _post(client, '/api/watchlist/items/', {'symbol': 'MGR_abcd1234efgh', 'asset_type': 'manager'})

        resp = _get(client, '/api/watchlist/items/')
        # #4060：经理新写入统一 `MGR_<小写哈希>`（保留 MGR_ 命名空间），
        # 旧大写行仍可正常解析，不产生身份分裂
        item = next(i for i in resp.get_json()['data'] if i['symbol'] == 'MGR_abcd1234efgh')
        assert item['display_name'] == '张坤'
        assert item['manager_company'] == '易方达基金管理有限公司'
        assert item['type_label'] == '基金经理'

        # 大小写不敏感回查：历史大写与小写新码都能命中同一位经理
        assert lookup_manager('MGR_ABCD1234EFGH', db).name == '张坤'
        assert lookup_manager('MGR_abcd1234efgh', db).name == '张坤'
        # 已有小写自选行时，再以大写写法添加应判重，不得建出第二条
        assert (
            _post(client, '/api/watchlist/items/', {'symbol': 'MGR_ABCD1234EFGH', 'asset_type': 'manager'}).status_code
            != 200
        )
        # 非经理符号不受影响
        assert lookup_manager('SH600519', db) is None

        # 展示名解析链单一实现：投顾/market 侧标的仍走各自分支，不被 Manager 分支劫持
        assert resolve_display_name('MGR_abcd1234efgh', db) == '张坤'
        assert resolve_display_name('MGR_UNKNOWNCODE00', db) == 'MGR_UNKNOWNCODE00'

    def test_resolve_display_name_bare_code_fallback(self, client, db):
        """场内 ETF/场内基金名称落到裸码回退（#1497，2026-09-14 用户反馈）。

        根因：watchlist.symbol 是**带前缀**形态（SZ159857），而 funds.fund_code 按
        **裸 6 位码**存储（159857）→ 原实现等值查 funds 必落空，展示名退化成代码本身，
        自选页「代码/名称」列首行直接显示 SZ159857。
        """
        from app.domains.funds.models import Fund

        db.add(Fund(fund_code='159857', name='光伏ETF天弘'))
        db.add(Fund(fund_code='513130', name='恒生科技ETF华泰柏瑞'))
        # 场外基金也可能 histor 带前缀（SZ004369/前海开源聚财宝B）
        db.add(Fund(fund_code='004369', name='前海开源聚财宝B'))
        db.commit()

        # 带前缀 → 裸码回退命中
        assert resolve_display_name('SZ159857', db) == '光伏ETF天弘'
        assert resolve_display_name('SH513130', db) == '恒生科技ETF华泰柏瑞'
        assert resolve_display_name('SZ004369', db) == '前海开源聚财宝B'
        # 裸码本身仍可查（不能因新增回退而破坏原有精确匹配）
        assert resolve_display_name('159857', db) == '光伏ETF天弘'
        # 都查不到时仍回退 symbol（不编造）
        assert resolve_display_name('SZ999999', db) == 'SZ999999'

    def test_resolve_display_name_index_not_hijacked_by_fund(self, client, db):
        """#1497 核心边界：裸码跨表不唯一，指数必须优先 index_catalog。

        实测 `SH000906` 的裸码 `000906` **同时**命中：
          - index_catalog  → 000906 = 中证800
          - funds          → 000906 = 广发全球精选股票(QDII)美元A
        若不分类型一律先查 funds，指数行会被错标成一只场外基金名。
        asset_type='index' 时必须先查 index_catalog 并以之为准。
        """
        from app.domains.funds.models import Fund
        from app.domains.indices.models import IndexCatalog

        db.add(Fund(fund_code='000906', name='广发全球精选股票(QDII)美元A'))
        db.add(IndexCatalog(index_code='000906', name='中证800', exchange='SH'))
        db.commit()

        # 传 'index' → 走 index_catalog，绝不落到同码基金
        assert resolve_display_name('SH000906', db, 'index') == '中证800'
        # asset_type 大小写不敏感（历史行存大写）
        assert resolve_display_name('SH000906', db, 'INDEX') == '中证800'
        # 缺 asset_type 时保守：不启用指数分支，落 funds（宁可显示同码基金名也不猜错）
        # —— 该行为由调用方显式传 asset_type 规避（views/_enrich_item 均已传）
        assert resolve_display_name('SH000906', db) == '广发全球精选股票(QDII)美元A'

    def test_resolve_display_name_index_missing_must_not_fall_to_fund(self, client, db):
        """#1497 review 补漏：指数语义已确定时，index_catalog 未命中**不得**回退 funds。

        漏掉的边界：`asset_type='index'` 且裸码不在 index_catalog，此前的实现会继续
        落进 funds 精确/裸码回退 → 指数行被错标成一只同裸码的**无关**场外基金名。
        本库实测 index_catalog 与 funds 同码重叠 258 条，且撞主流码：
          000300 指数=沪深300     / funds=德邦德利货币A
          000905 指数=中证500     / funds=鹏华安盈宝货币A
        预期：宁可退回 symbol 显示代码，也不给一个错的名字。
        """
        from app.domains.funds.models import Fund
        from app.domains.indices.models import IndexCatalog

        # funds 有同裸码，index_catalog 没有 → 回退会误命中
        db.add(Fund(fund_code='000300', name='德邦德利货币A'))
        # 另一个：index_catalog 有，确认指数分支仍正常
        db.add(IndexCatalog(index_code='000906', name='中证800', exchange='SH'))
        db.commit()

        # 回归点：此前返回 '德邦德利货币A'（错名），修复后返回 symbol（显示代码）
        assert resolve_display_name('SH000300', db, 'index') == 'SH000300'
        # 大小写不敏感，同样不回退
        assert resolve_display_name('SH000300', db, 'INDEX') == 'SH000300'
        # 指数命中 index_catalog 时不受影响
        assert resolve_display_name('SH000906', db, 'index') == '中证800'
        # 非指数类型仍照常回退 funds（回退能力未被削弱）
        assert resolve_display_name('SH000300', db, 'etf') == '德邦德利货币A'
        assert resolve_display_name('SH000300', db) == '德邦德利货币A'

    def test_resolve_display_name_platform_code_not_hijacked_by_bare_fund(self, client, db):
        """#2029：平台原生码（投顾组合 / 基金经理）不得被同裸码基金劫持。

        实测 invest.db：``ZH012926``（且慢「远足」）的裸码 ``012926`` 是真实基金
        「民生加银中证500指数增强A」。原实现的裸码回退**没有形态闸门**（#1497 只特判了
        指数），且基金分支排在 AdvisorPortfolio **之前** → 组合分支沦为死代码，
        自选页/详情页显示成一只无关基金。库里 ``advisor_portfolios.name`` 一直是对的，
        错在读取端反查——本库 114 个投顾组合中 18 个裸码撞基金。
        """
        from app.domains.funds.models import AdvisorPortfolio, Fund

        db.add(Fund(fund_code='012926', name='民生加银中证500指数增强A'))
        db.add(AdvisorPortfolio(platform='QIEMAN', code='ZH012926', name='远足'))
        db.commit()

        # 调用方带 asset_type（自选列表 / 产品详情页都传）
        assert resolve_display_name('ZH012926', db, 'portfolio') == '远足'
        # 历史调用点不传 asset_type，同样不得被同裸码基金劫持
        assert resolve_display_name('ZH012926', db) == '远足'
        # 基金经理码里的数字与市场码无关（lookup_manager 未命中时同样落到闸门）
        assert resolve_display_name('MGR_012926', db, 'manager') == 'MGR_012926'
        # 组合目录里没有的码：宁可退回代码，也不编造一个基金名
        assert resolve_display_name('ZH999999', db, 'portfolio') == 'ZH999999'
        # 闸门不得削弱 #1497 的能力：裸码 / 带前缀基金码照常解析
        assert resolve_display_name('012926', db, 'fund') == '民生加银中证500指数增强A'
        assert resolve_display_name('SZ012926', db, 'fund') == '民生加银中证500指数增强A'

    def test_list_items_portfolio_display_name_not_hijacked(self, client, db):
        """#2029 端到端：自选列表里投顾组合显示组合名，不是同裸码基金名。

        POST 时**不带 name**（模拟 `name IS NULL` 的存量行：搜索回显没给名字），
        读取端只能靠 resolve_display_name 反查——正是本 bug 的现场。
        """
        from app.domains.funds.models import AdvisorPortfolio, Fund

        resp = _post(
            client,
            '/api/watchlist/items/',
            {'symbol': 'ZH012926', 'venue': 'OTC', 'asset_type': 'portfolio'},
        )
        assert resp.status_code == 200
        symbol = resp.get_json()['data']['symbol']

        # 建档（真实库里两行都一直在，只是读取端反查错了）
        db.add(Fund(fund_code='012926', name='民生加银中证500指数增强A'))
        db.add(AdvisorPortfolio(platform='QIEMAN', code=symbol, name='远足'))
        db.commit()

        item = next(i for i in _get(client, '/api/watchlist/items/').get_json()['data'] if i['symbol'] == symbol)
        # 回归点：此前这里是 '民生加银中证500指数增强A'（错名），修复后是 '远足'
        assert item['display_name'] == '远足'

    def test_list_items_etf_display_name(self, client, db):
        """端到端：#1497 自选列表里场内 ETF 名显示中文而非代码。"""
        from app.domains.funds.models import Fund

        db.add(Fund(fund_code='159857', name='光伏ETF天弘'))
        db.commit()

        # etf 是交易性资产，必须带 venue（normalize_and_infer_venue 对非 fund 类型要求显式 venue）
        _post(client, '/api/watchlist/items/', {'symbol': 'SZ159857', 'asset_type': 'etf', 'venue': 'EXCHANGE'})
        resp = _get(client, '/api/watchlist/items/')
        assert resp.status_code == 200
        item = next(i for i in resp.get_json()['data'] if i['symbol'] == 'SZ159857')
        # 回归点：此前这里是 'SZ159857'（代码），修复后为基金名
        assert item['display_name'] == '光伏ETF天弘'

    def test_resolve_display_name_convertible_bond(self, client, db):
        """可转债名取自 convertible_bond_terms（#1499）。

        根因：`securities` 表**只装股票**，可转债不在其中；名称在
        `convertible_bond_terms.name`。原解析链无此分支 → 名称退化成代码。
        该表 symbol 与 watchlist.symbol 同构（SH110081 带前缀），等值匹配即可。
        """
        from app.domains.securities.models import ConvertibleBondTerm

        db.add(ConvertibleBondTerm(symbol='SZ128100', bond_code='128100', name='搜特转债'))
        db.add(ConvertibleBondTerm(symbol='SH110081', bond_code='110081', name='闻泰转债'))
        db.commit()

        assert resolve_display_name('SZ128100', db, 'bond') == '搜特转债'
        assert resolve_display_name('SH110081', db, 'bond') == '闻泰转债'
        # 不带 asset_type 也能命中（bond 分支不依赖类型，走 symbol 精确匹配）
        assert resolve_display_name('SZ128100', db) == '搜特转债'
        # 表中没有的转债仍回退 symbol，不编造
        assert resolve_display_name('SZ999999', db, 'bond') == 'SZ999999'

    def test_list_items_convertible_bond_display_name(self, client, db):
        """端到端：#1499 自选列表里可转债名显示中文而非代码。"""
        from app.domains.securities.models import ConvertibleBondTerm

        db.add(ConvertibleBondTerm(symbol='SZ128100', bond_code='128100', name='搜特转债'))
        db.commit()

        _post(client, '/api/watchlist/items/', {'symbol': 'SZ128100', 'asset_type': 'bond', 'venue': 'EXCHANGE'})
        resp = _get(client, '/api/watchlist/items/')
        assert resp.status_code == 200
        item = next(i for i in resp.get_json()['data'] if i['symbol'] == 'SZ128100')
        assert item['display_name'] == '搜特转债'

    def test_home_summary_shares_display_name_chain(self, client, app):
        """首页自选摘要（/home-summary/）与列表页**共用**同一展示名解析链。

        防回归：两条链曾各写一份实现，只有列表页补了 Manager/AdvisorPortfolio 分支，
        导致列表页正常、首页自选组件对经理行仍显示 MGR_ 派生码，对投顾组合显示
        ZHxxxx 原始码（2026-09-10 复盘：同一展示需求两处实现必然漂移）。
        """
        with get_db() as db:
            company = FundCompany(code='ZOFC', name='中欧基金管理有限公司')
            db.add(company)
            db.commit()
            db.add(Manager(mgr_code='2a175148a49a', name='蓝小康', company_id=company.id))
            db.commit()
            db.add(WatchlistItem(symbol='MGR_2A175148A49A', status='WATCHING', is_pinned=True, pinned_at=date.today()))
            db.commit()

        resp = client.get('/api/watchlist/home-summary/')
        assert resp.status_code == 200
        item = next(i for i in resp.get_json()['data'] if i['symbol'] == 'MGR_2A175148A49A')
        assert item['display_name'] == '蓝小康'

    def test_list_items_pagination(self, client, db):
        """#1048 回归：后端按 page/per_page 切片，total 为真实总数（翻页非假按钮）。"""
        for sym in ['AAA', 'BBB', 'CCC', 'DDD', 'EEE']:
            _post(client, '/api/watchlist/items/', {'symbol': f'{sym}.HK', 'venue': 'EXCHANGE'})

        # 第一页：每页 2 条，total 应为 5
        resp1 = _get(client, '/api/watchlist/items/', {'status': 'WATCHING', 'page': 1, 'per_page': 2})
        body1 = resp1.get_json()
        assert body1['total'] == 5
        assert len(body1['data']) == 2

        # 第三页：剩余 1 条
        resp3 = _get(client, '/api/watchlist/items/', {'status': 'WATCHING', 'page': 3, 'per_page': 2})
        body3 = resp3.get_json()
        assert body3['total'] == 5
        assert len(body3['data']) == 1

        # 不同页返回不同数据
        page1_symbols = {i['symbol'] for i in body1['data']}
        page3_symbols = {i['symbol'] for i in body3['data']}
        assert page1_symbols.isdisjoint(page3_symbols)

    def test_update_item_notes(self, client, db):
        resp = _post(client, '/api/watchlist/items/', {'symbol': '00700.HK', 'venue': 'EXCHANGE'})
        item_id = resp.get_json()['data']['id']
        patch_resp = client.patch(f'/api/watchlist/items/{item_id}/', json={'notes': '测试笔记'})
        assert patch_resp.get_json()['data']['notes'] == '测试笔记'

    def test_delete_item(self, client, db):
        resp = _post(client, '/api/watchlist/items/', {'symbol': '00700.HK', 'venue': 'EXCHANGE'})
        item_id = resp.get_json()['data']['id']
        del_resp = client.delete(f'/api/watchlist/items/{item_id}/')
        assert del_resp.status_code == 200
        list_resp = _get(client, '/api/watchlist/items/')
        assert len(list_resp.get_json()['data']) == 0


# ─────────────── 分组 CRUD ───────────────
class TestWatchlistGroups:
    def test_create_group(self, client, db):
        resp = _post(client, '/api/watchlist/groups/', {'name': '科技股', 'color': '#B5C4B1'})
        assert resp.status_code == 200
        assert resp.get_json()['data']['name'] == '科技股'

    def test_list_groups(self, client, db):
        _post(client, '/api/watchlist/groups/', {'name': 'G1'})
        _post(client, '/api/watchlist/groups/', {'name': 'G2'})
        resp = _get(client, '/api/watchlist/groups/')
        data = resp.get_json()['data']
        # 现在接口返回系统分组 + 自定义分组，自定义分组至少有 2 个
        custom_groups = [g for g in data if not g['is_system']]
        assert len(custom_groups) >= 2

    def test_update_group(self, client, db):
        resp = _post(client, '/api/watchlist/groups/', {'name': 'Old'})
        group_id = resp.get_json()['data']['id']
        patch_resp = client.patch(f'/api/watchlist/groups/{group_id}/', json={'name': 'New'})
        assert patch_resp.get_json()['data']['name'] == 'New'

    def test_delete_group(self, client, db):
        resp = _post(client, '/api/watchlist/groups/', {'name': 'ToDelete'})
        group_id = resp.get_json()['data']['id']
        del_resp = client.delete(f'/api/watchlist/groups/{group_id}/')
        assert del_resp.status_code == 200

    def test_create_group_appends_after_manual_order(self, client, db):
        """新建分组落到末尾：sort_order = 当前最大值 + 1（不再恒为 0 插到最前）。"""
        ids = [_post(client, '/api/watchlist/groups/', {'name': n}).get_json()['data']['id'] for n in ('A', 'B', 'C')]
        # 手动把 C 拖到最前，再新建 D
        assert (
            client.patch('/api/watchlist/groups/reorder/', json={'ordered_ids': [ids[2], ids[0], ids[1]]}).status_code
            == 200
        )
        d_id = _post(client, '/api/watchlist/groups/', {'name': 'D'}).get_json()['data']['id']
        custom = [g for g in _get(client, '/api/watchlist/groups/').get_json()['data'] if not g['is_system']]
        assert [g['id'] for g in custom] == [ids[2], ids[0], ids[1], d_id]

    def test_reorder_groups(self, client, db):
        """拖拽/键盘重排：按 ordered_ids 写 sort_order，列表接口按新顺序返回。"""
        ids = [_post(client, '/api/watchlist/groups/', {'name': n}).get_json()['data']['id'] for n in ('X', 'Y', 'Z')]
        resp = client.patch('/api/watchlist/groups/reorder/', json={'ordered_ids': [ids[2], ids[1], ids[0]]})
        assert resp.status_code == 200
        custom = [g for g in _get(client, '/api/watchlist/groups/').get_json()['data'] if not g['is_system']]
        assert [g['id'] for g in custom] == [ids[2], ids[1], ids[0]]

    def test_reorder_groups_ignores_foreign_ids(self, client, db):
        """非法 id（不存在 / 他人分组）静默忽略，不得报错也不得改动别的分组。"""
        gid = _post(client, '/api/watchlist/groups/', {'name': 'Mine'}).get_json()['data']['id']
        # 另一个家庭的同名分组
        from app.domains.watchlist.models import WatchlistGroup

        db.add(WatchlistGroup(name='Other', family_id=999, is_system=False, sort_order=0))
        db.flush()
        other = db.query(WatchlistGroup).filter_by(family_id=999).one()
        resp = client.patch('/api/watchlist/groups/reorder/', json={'ordered_ids': [other.id, gid]})
        assert resp.status_code == 200
        db.refresh(other)
        assert other.sort_order == 0
        custom = [g for g in _get(client, '/api/watchlist/groups/').get_json()['data'] if not g['is_system']]
        assert [g['id'] for g in custom] == [gid]

    def test_reorder_groups_does_not_touch_system_groups(self, client, db):
        """系统分组不参与排序（即便前端误传 id 也不改）。"""
        sys_gid = _get(client, '/api/watchlist/groups/').get_json()['data'][0].get('id')
        resp = client.patch('/api/watchlist/groups/reorder/', json={'ordered_ids': [sys_gid] if sys_gid else []})
        assert resp.status_code == 200

    def test_reorder_groups_rejects_bad_body(self, client, db):
        """ordered_ids 缺失/类型不对 → 422 统一错误信封。"""
        resp = client.patch('/api/watchlist/groups/reorder/', json={'ordered_ids': 'not-a-list'})
        assert resp.status_code == 422
        body = resp.get_json()
        assert set(body) >= {'data', 'message', 'error_code'}


# ─────────────── 标签 CRUD ───────────────
class TestWatchlistTags:
    def test_create_tag(self, client, db):
        resp = _post(client, '/api/watchlist/tags/', {'name': '高股息', 'color': '#E8D5C4'})
        assert resp.status_code == 200

    def test_list_tags(self, client, db):
        _post(client, '/api/watchlist/tags/', {'name': 'T1'})
        resp = _get(client, '/api/watchlist/tags/')
        assert len(resp.get_json()['data']) == 1

    def test_delete_tag(self, client, db):
        resp = _post(client, '/api/watchlist/tags/', {'name': 'T2'})
        tag_id = resp.get_json()['data']['id']
        del_resp = client.delete(f'/api/watchlist/tags/{tag_id}/')
        assert del_resp.status_code == 200


# ─────────────── 资产-分组关联 ───────────────
class TestItemGroupLink:
    def test_add_item_to_group(self, client, db):
        item = _post(client, '/api/watchlist/items/', {'symbol': '00700.HK', 'venue': 'EXCHANGE'})
        group = _post(client, '/api/watchlist/groups/', {'name': '港股'})
        item_id = item.get_json()['data']['id']
        group_id = group.get_json()['data']['id']
        resp = _post(client, f'/api/watchlist/items/{item_id}/groups/{group_id}/', {})
        assert resp.status_code == 200
        # 再查，应该出现在该分组筛选结果中
        list_resp = _get(client, '/api/watchlist/items/', {'group_id': group_id})
        assert len(list_resp.get_json()['data']) == 1

    def test_remove_item_from_group(self, client, db):
        item = _post(client, '/api/watchlist/items/', {'symbol': '00700.HK', 'venue': 'EXCHANGE'})
        group = _post(client, '/api/watchlist/groups/', {'name': '港股'})
        item_id = item.get_json()['data']['id']
        group_id = group.get_json()['data']['id']
        _post(client, f'/api/watchlist/items/{item_id}/groups/{group_id}/', {})
        del_resp = client.delete(f'/api/watchlist/items/{item_id}/groups/{group_id}/')
        assert del_resp.status_code == 200
        list_resp = _get(client, '/api/watchlist/items/', {'group_id': group_id})
        assert len(list_resp.get_json()['data']) == 0


# ─────────────── 创建即归组（#2106 AI 批量导入选分组） ───────────────
class TestCreateItemWithGroups:
    """POST /api/watchlist/items/ 带 group_ids：同一事务内写关联，省去「先建后逐条关联」。

    边界（issue #2106 验收标准）：
    - group_ids **可选**：不传 / 空数组 = 维持现状（只落「全部」虚拟口径）；
    - 传入的 id 必须是**本家庭**的**自定义**分组，否则 4xx；
    - 非法 id 必须**不落库**（不能出现「进了自选但没进分组」的半截数据）——
      故归属校验在插入 item **之前**完成（见 watchlist_service.resolve_create_group_ids）。
    """

    def test_create_links_selected_groups(self, client, db):
        gid_a = _post(client, '/api/watchlist/groups/', {'name': 'AI导入A'}).get_json()['data']['id']
        gid_b = _post(client, '/api/watchlist/groups/', {'name': 'AI导入B'}).get_json()['data']['id']

        resp = _post(
            client,
            '/api/watchlist/items/',
            {'symbol': '110011', 'venue': 'OTC', 'group_ids': [gid_a, gid_b]},
        )
        assert resp.status_code == 200
        assert set(resp.get_json()['data']['group_ids']) == {gid_a, gid_b}

        for gid in (gid_a, gid_b):
            in_group = _get(client, '/api/watchlist/items/', {'group_id': gid}).get_json()['data']
            assert [i['symbol'] for i in in_group] == ['110011']

    def test_created_item_stays_in_all_scope(self, client, db):
        """归组后仍在「全部」中：「全部」是自选∪持仓的虚拟口径，不因归组而消失。"""
        gid = _post(client, '/api/watchlist/groups/', {'name': '归组后仍可见'}).get_json()['data']['id']
        assert (
            _post(client, '/api/watchlist/items/', {'symbol': '110022', 'venue': 'OTC', 'group_ids': [gid]}).status_code
            == 200
        )

        symbols = [i['symbol'] for i in _get(client, '/api/watchlist/items/').get_json()['data']]
        assert '110022' in symbols

    def test_create_without_group_ids_unchanged(self, client, db):
        """不传 / 空数组：既有行为不变，不写任何关联。"""
        assert _post(client, '/api/watchlist/items/', {'symbol': '110023', 'venue': 'OTC'}).status_code == 200
        resp = _post(client, '/api/watchlist/items/', {'symbol': '110024', 'venue': 'OTC', 'group_ids': []})
        assert resp.status_code == 200
        assert resp.get_json()['data']['group_ids'] == []

        assert db.query(WatchlistItemGroup).count() == 0

    def test_create_rejects_missing_group_and_rolls_back(self, client, db):
        resp = client.post('/api/watchlist/items/', json={'symbol': '161725', 'venue': 'OTC', 'group_ids': [999999]})
        assert resp.status_code == 400
        # 关键：非法分组不能留下「进了自选没进分组」的半截数据
        assert db.query(WatchlistItem).filter_by(symbol='161725').first() is None
        assert db.query(WatchlistItemGroup).count() == 0

    def test_create_rejects_other_family_group(self, client, db):
        db.add(WatchlistGroup(name='别人家的组', family_id=999, is_system=False))
        db.commit()
        foreign_gid = db.query(WatchlistGroup).filter_by(family_id=999).one().id

        resp = client.post(
            '/api/watchlist/items/', json={'symbol': '161726', 'venue': 'OTC', 'group_ids': [foreign_gid]}
        )
        assert resp.status_code == 400
        assert db.query(WatchlistItem).filter_by(symbol='161726').first() is None

    def test_create_rejects_system_group(self, client, db):
        """系统分组（全部/持仓/…）是虚拟口径，没有关联关系，不接受 id。"""
        db.add(WatchlistGroup(name='持仓', family_id=1, is_system=True))
        db.commit()
        sys_gid = db.query(WatchlistGroup).filter_by(family_id=1, is_system=True).one().id

        resp = client.post('/api/watchlist/items/', json={'symbol': '161727', 'venue': 'OTC', 'group_ids': [sys_gid]})
        assert resp.status_code == 400
        assert db.query(WatchlistItem).filter_by(symbol='161727').first() is None


# ─────────────── 资产-标签关联 ───────────────
class TestItemTagLink:
    def test_add_tag_to_item(self, client, db):
        item = _post(client, '/api/watchlist/items/', {'symbol': '00700.HK', 'venue': 'EXCHANGE'})
        tag = _post(client, '/api/watchlist/tags/', {'name': '高股息'})
        item_id = item.get_json()['data']['id']
        tag_id = tag.get_json()['data']['id']
        resp = _post(client, f'/api/watchlist/items/{item_id}/tags/{tag_id}/', {})
        assert resp.status_code == 200

    def test_list_items_by_tag(self, client, db):
        item = _post(client, '/api/watchlist/items/', {'symbol': '00700.HK', 'venue': 'EXCHANGE'})
        tag = _post(client, '/api/watchlist/tags/', {'name': 'T1'})
        item_id = item.get_json()['data']['id']
        tag_id = tag.get_json()['data']['id']
        _post(client, f'/api/watchlist/items/{item_id}/tags/{tag_id}/', {})
        resp = _get(client, '/api/watchlist/items/', {'tag_id': tag_id})
        assert len(resp.get_json()['data']) == 1


# ─────────────── 特别关注与智能提示 ───────────────
class TestBookmarkAndSmartPrompt:
    def test_toggle_bookmark_on(self, client, db):
        item = _post(client, '/api/watchlist/items/', {'symbol': '00700.HK', 'venue': 'EXCHANGE'})
        item_id = item.get_json()['data']['id']
        resp = _post(client, f'/api/watchlist/items/{item_id}/favorite/', {})
        data = resp.get_json()['data']
        assert data['favorite']
        assert data['favorite_at'] is not None

    def test_smart_prompt_conditions(self, client, db):
        # 添加资产并写入笔记、交易记录
        item = _post(client, '/api/watchlist/items/', {'symbol': '00700.HK', 'venue': 'EXCHANGE'})
        item_id = item.get_json()['data']['id']
        # 更新笔记
        client.patch(f'/api/watchlist/items/{item_id}/', json={'notes': '测试笔记'})
        # 插入一些交易记录（需要手动添加，但由于API无交易，我们直接通过db来构造）
        # 简化：只需检查 has_notes 触发
        resp = _get(client, f'/api/watchlist/items/{item_id}/smart-prompt-conditions/')
        data = resp.get_json()['data']
        assert data['has_notes']
        assert data['should_prompt']

    def test_smart_prompt_no_conditions(self, client, db):
        item = _post(client, '/api/watchlist/items/', {'symbol': '00700.HK', 'venue': 'EXCHANGE'})
        item_id = item.get_json()['data']['id']
        resp = _get(client, f'/api/watchlist/items/{item_id}/smart-prompt-conditions/')
        data = resp.get_json()['data']
        assert not data['should_prompt']


class TestWatchlistItemStandardization:
    """测试代码标准化逻辑（基金不添加前缀）"""

    def test_missing_type_returns_400(self, client, db):
        resp = _post(client, '/api/watchlist/items/', {'symbol': '000001'})
        assert resp.status_code == 400
        assert '缺少 asset_type 或 venue' in resp.get_json()['message']

    def test_fund_code_not_standardized(self, client, db):
        """6位纯数字基金代码不应被标准化为 SH/SZ 前缀"""
        resp = _post(
            client,
            '/api/watchlist/items/',
            {
                'symbol': '001414',
                'asset_type': 'fund',
                'venue': 'OTC',
            },
        )
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['symbol'] == '001414'
        assert data['venue'] == 'OTC'

    def test_stock_code_still_standardized(self, client, db):
        """股票代码仍然正常标准化"""
        resp = _post(
            client,
            '/api/watchlist/items/',
            {
                'symbol': '600519',
                'venue': 'EXCHANGE',
            },
        )
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['symbol'] == 'SH600519'
        assert data['market'] == 'SH'

    def test_etf_with_venue_exchange_still_standardized(self, client, db):
        """ETF（场内基金）传 venue=EXCHANGE 仍走标准化"""
        resp = _post(
            client,
            '/api/watchlist/items/',
            {
                'symbol': '510050',
                'venue': 'EXCHANGE',
                'asset_type': 'fund',  # ETF 也是 fund，但 venue 是场内
            },
        )
        assert resp.status_code == 200
        data = resp.get_json()['data']
        # ETF 代码 510050 通常会被标准化为 SH510050
        assert data['symbol'] == 'SH510050'
        assert data['venue'] == 'EXCHANGE'

    def test_empty_venue_infers_from_asset_type(self, client, db):
        """空串 venue 视同未指定：详情只读 resolver 对场内品种不回填 venue，
        添加自选须按 core/venues 单一权威推断，而非报「无效的 venue 值: 」。"""
        cases = [
            ('SH603259', 'stock', ('SH603259', 'SH', 'EXCHANGE')),
            ('SZ159915', 'etf', ('SZ159915', 'SZ', 'EXCHANGE')),
            ('004369', 'fund', ('004369', 'CN_A', 'OTC')),
            ('SH970164', 'money_fund', ('SH970164', 'SH', 'EXCHANGE')),
            ('CSI930950', 'index', ('CSI930950', 'CSI', '')),
            ('ZH0001', 'portfolio', ('ZH0001', '', '')),
            ('Z_123456', 'bank_wealth', ('Z_123456', '', '')),
        ]
        for symbol, asset_type, expected in cases:
            resp = _post(
                client,
                '/api/watchlist/items/',
                {'symbol': symbol, 'asset_type': asset_type, 'venue': ''},
            )
            assert resp.status_code == 200, (symbol, resp.get_json())
            data = resp.get_json()['data']
            assert (data['symbol'], data['market'], data['venue']) == expected, symbol

    def test_invalid_venue_still_400(self, client, db):
        """非空非法 venue 仍拒绝，不放宽为猜测。"""
        resp = _post(
            client,
            '/api/watchlist/items/',
            {'symbol': 'SH603259', 'asset_type': 'stock', 'venue': 'WEIRD'},
        )
        assert resp.status_code == 400
        assert '无效的 venue 值' in resp.get_json()['message']


# ─────────────── 持仓分组 = 全部真实持仓（方案 A）───────────────
class TestHoldingGroupRealPositions:
    """持仓分组展示 positions 表全部 active 持仓（按 symbol 聚合），不再依赖 watchlist.status 快照。

    虚拟行约定：id=None（无自选记录），前端据此禁用置顶/关注/标签/移除等行操作。
    """

    def test_holding_group_lists_all_active_positions(self, client, db, make_position):
        """持仓分组返回 positions 全部 active 持仓，而非 watchlist.status 快照"""
        # 两个真实持仓，其中一个不在自选表（旧快照口径会漏掉）
        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='华泰',
            quantity=100,
            avg_price=18,
            current_price=18,
        )
        make_position(
            symbol='HK00700',
            name='腾讯',
            asset_type='stock',
            market='HK',
            account_name='富途',
            quantity=200,
            avg_price=3,
            current_price=3.1,
        )
        # 自选表只有一条 HOLDING 快照
        db.add(WatchlistItem(symbol='SH600519', market='SH', status='HOLDING'))
        db.commit()

        resp = _get(client, '/api/watchlist/items/', {'status': 'HOLDING'})
        assert resp.status_code == 200
        body = resp.get_json()
        assert body['total'] == 2
        symbols = {d['symbol'] for d in body['data']}
        assert symbols == {'SH600519', 'HK00700'}
        by_symbol = {d['symbol']: d for d in body['data']}
        # SH600519 已入自选 → 持仓行回填真实自选记录（id 非空，可打标签/备注）
        maotai = by_symbol['SH600519']
        assert maotai['id'] is not None
        assert maotai['status'] == 'HOLDING'
        assert maotai['is_pinned'] is False
        assert maotai['favorite'] is False
        assert maotai['group_ids'] == []
        assert maotai['tag_ids'] == []
        assert maotai['display_name'] == '茅台'
        # HK00700 未入自选 → 仍是虚拟行（id=None，行操作禁用，前端据此提示一键加入）
        tencent = by_symbol['HK00700']
        assert tencent['id'] is None
        assert tencent['status'] == 'HOLDING'
        assert tencent['display_name'] == '腾讯'

    def test_reconcile_services_remain_available(self, client, db, make_position):
        """服务层显式对齐工具仍可用（原 HTTP 端点与缺口横幅已随 #3855 下线）。

        `ensure_watchlist_for_positions` / `reconcile_watchlist_status` 不再是写路径的
        静默副作用，但仍是 `WATCHLIST_AUTO_FROM_POSITIONS=1` 回滚路径依赖的服务函数。
        """
        from app.services.watchlist.watchlist_service import (
            ensure_watchlist_for_positions,
            reconcile_watchlist_status,
        )

        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='华泰',
            quantity=100,
            avg_price=18,
            current_price=18,
        )

        # 显式补齐：为活跃持仓建 HOLDING 自选行
        created = ensure_watchlist_for_positions(db, 1)
        db.commit()
        assert created == 1

        # 持仓分组该行回填真实自选记录（id 非空，可打标签/备注）
        items_resp = _get(client, '/api/watchlist/items/', {'status': 'HOLDING'})
        rows = {d['symbol']: d for d in items_resp.get_json()['data']}
        assert rows['SH600519']['id'] is not None

        # 仅观察、无持仓的 HOLDING 项对齐为 WATCHING
        db.add(WatchlistItem(symbol='HK00700', market='HK', status='HOLDING'))
        db.commit()
        _, demoted = reconcile_watchlist_status(db, 1)
        db.commit()
        assert demoted == 1
        row = db.query(WatchlistItem).filter_by(symbol='HK00700', market='HK').first()
        assert row.status == 'WATCHING'

    def test_holding_gap_endpoints_removed(self, client):
        """缺口横幅下线后两个端点不再存在（GET 404 / POST 404），避免死接口残留。"""
        assert _get(client, '/api/watchlist/holding-gaps/').status_code == 404
        assert _post(client, '/api/watchlist/reconcile/', {}).status_code == 404

    def test_holding_group_aggregates_multi_account_symbol(self, client, db, make_position):
        """同一 symbol 多账户多行按 symbol 聚合为一行"""
        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='华泰',
            quantity=100,
            avg_price=18,
            current_price=18,
        )
        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='招商',
            quantity=50,
            avg_price=18,
            current_price=18,
        )

        resp = _get(client, '/api/watchlist/items/', {'status': 'HOLDING'})
        data = resp.get_json()['data']
        assert len(data) == 1
        assert data[0]['symbol'] == 'SH600519'
        assert data[0]['holding_quantity'] == 150.0  # 两账户数量合并

    def test_holding_group_venue_and_search_filter(self, client, db, make_position):
        """持仓分组支持 venue / search 过滤"""
        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='华泰',
            quantity=100,
            avg_price=18,
            current_price=18,
        )
        make_position(
            symbol='001414',
            name='某基金',
            asset_type='fund',
            market='CN_A',
            account_name='天天',
            quantity=100,
            avg_price=1,
            current_price=1,
        )

        # venue=EXCHANGE 只留股票（基金无自选记录时推断 OTC）
        resp = _get(client, '/api/watchlist/items/', {'status': 'HOLDING', 'venue': 'EXCHANGE'})
        assert {d['symbol'] for d in resp.get_json()['data']} == {'SH600519'}

        # search 按 symbol 过滤
        resp = _get(client, '/api/watchlist/items/', {'status': 'HOLDING', 'q': '0014'})
        assert {d['symbol'] for d in resp.get_json()['data']} == {'001414'}

    def test_holding_group_tag_filter(self, client, db, make_position):
        """持仓分组标签筛选生效：只留挂了所选标签的持仓行（与其余分组同口径）。"""
        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='华泰',
            quantity=100,
            avg_price=18,
            current_price=18,
        )
        make_position(
            symbol='HK00700',
            name='腾讯',
            asset_type='stock',
            market='HK',
            account_name='富途',
            quantity=200,
            avg_price=3,
            current_price=3.1,
        )
        db.add_all(
            [
                WatchlistItem(symbol='SH600519', market='SH', status='HOLDING'),
                WatchlistItem(symbol='HK00700', market='HK', status='HOLDING'),
            ]
        )
        db.commit()
        maotai_id = db.query(WatchlistItem).filter_by(symbol='SH600519').one().id
        tencent_id = db.query(WatchlistItem).filter_by(symbol='HK00700').one().id
        core_id = _post(client, '/api/watchlist/tags/', {'name': '核心'}).get_json()['data']['id']
        watch_id = _post(client, '/api/watchlist/tags/', {'name': '观察'}).get_json()['data']['id']
        _post(client, f'/api/watchlist/items/{maotai_id}/tags/{core_id}/', {})
        _post(client, f'/api/watchlist/items/{tencent_id}/tags/{watch_id}/', {})

        # 无标签条件：两行都在（基线）
        resp = _get(client, '/api/watchlist/items/', {'status': 'HOLDING'})
        assert {d['symbol'] for d in resp.get_json()['data']} == {'SH600519', 'HK00700'}

        # 单选标签：只留茅台
        resp = _get(client, '/api/watchlist/items/', {'status': 'HOLDING', 'tag_ids': core_id})
        assert resp.status_code == 200
        assert {d['symbol'] for d in resp.get_json()['data']} == {'SH600519'}

        # 多选标签 OR 语义：两行都在
        resp = _get(client, '/api/watchlist/items/', {'status': 'HOLDING', 'tag_ids': f'{core_id},{watch_id}'})
        assert {d['symbol'] for d in resp.get_json()['data']} == {'SH600519', 'HK00700'}

        # 导出同口径：导出当前筛选只含被选标签的行
        resp = client.get('/api/watchlist/items/export/', query_string={'status': 'HOLDING', 'tag_ids': core_id})
        assert resp.status_code == 200
        assert b'SH600519' in resp.data
        assert b'HK00700' not in resp.data

        # 非法格式与其余分支一样回 400
        resp = _get(client, '/api/watchlist/items/', {'status': 'HOLDING', 'tag_ids': 'x'})
        assert resp.status_code == 400

    def test_holding_group_search_by_name(self, client, db, make_position):
        """持仓分组 / 全部视图支持按名称（非代码）搜索，命中持仓完整列表中的产品（#1244）"""
        make_position(
            symbol='SH600519',
            name='贵州茅台',
            asset_type='stock',
            market='SH',
            account_name='华泰',
            quantity=100,
            avg_price=18,
            current_price=18,
        )
        make_position(
            symbol='001414',
            name='某指数基金',
            asset_type='fund',
            market='CN_A',
            account_name='天天',
            quantity=100,
            avg_price=1,
            current_price=1,
        )

        # 持仓分组按名称「茅台」搜索：应命中 SH600519（而非仅按代码匹配，#1244）
        resp = _get(client, '/api/watchlist/items/', {'status': 'HOLDING', 'q': '茅台'})
        assert {d['symbol'] for d in resp.get_json()['data']} == {'SH600519'}

        # 「全部」视图（无 status）按名称搜索，持仓补集也应被命中
        resp = _get(client, '/api/watchlist/items/', {'q': '某指数基金'})
        assert {d['symbol'] for d in resp.get_json()['data']} == {'001414'}

        # 仍保留按代码搜索（回归保护）
        resp = _get(client, '/api/watchlist/items/', {'status': 'HOLDING', 'q': '0014'})
        assert {d['symbol'] for d in resp.get_json()['data']} == {'001414'}

    def test_holding_group_count_matches_positions(self, client, db, make_position):
        """分组列表「持仓」count = positions active 去重 symbol 数"""
        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='华泰',
            quantity=100,
            avg_price=18,
            current_price=18,
        )
        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='招商',
            quantity=50,
            avg_price=18,
            current_price=18,
        )
        make_position(
            symbol='HK00700',
            name='腾讯',
            asset_type='stock',
            market='HK',
            account_name='富途',
            quantity=200,
            avg_price=3,
            current_price=3.1,
        )

        resp = _get(client, '/api/watchlist/groups/')
        holding = next(g for g in resp.get_json()['data'] if g['key'] == 'holding')
        assert holding['count'] == 2  # 去重后 2 个 symbol

    def test_holding_group_export(self, client, db, make_position):
        """持仓分组导出 CSV 与列表一致（虚拟行字段从 dict 取）"""
        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='华泰',
            quantity=100,
            avg_price=18,
            current_price=18,
        )

        resp = client.get('/api/watchlist/items/export/', query_string={'status': 'HOLDING'})
        assert resp.status_code == 200
        text = resp.get_data(as_text=True)
        # BOM + 表头 + 一行数据
        assert '\ufeff' in text
        assert '代码,名称,市场,类型,场内/场外,状态,置顶,特别关注,标签' in text
        assert 'SH600519,茅台,SH,股票,场内,持仓中,否,否,' in text

    def test_holding_row_change_pct_from_latest_two_price_points(self, client, db, make_position):
        """持仓行「今日涨跌幅」= 最新两价点变化，与非 HOLDING 行 enrich_item 同源（#2211）。

        根因：_build_holding_row 曾把 change_pct 写死 None 且全函数不再赋值 →
        持仓分组整列渲染 --。≥2 个价格点时必须算出涨跌幅，且既有 holding 行
        字段（持仓统计 / 市值 / 现价 / 展示名）不因本修复回归。
        """
        from app.domains.securities.models import Security

        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='华泰',
            quantity=100,
            avg_price=18,
            current_price=18,
        )
        # price_history.security_id NOT NULL：先建证券主档再写行情
        sec = Security(symbol='SH600519', name='贵州茅台', market='SH', type='stock')
        db.add(sec)
        db.flush()
        # 最近两根：1100（最新）/ 1000（前一根）→ (1100-1000)/1000 = +10%
        db.add_all(
            [
                PriceHistory(
                    security_id=sec.id,
                    symbol='SH600519',
                    trade_date=date.today() - timedelta(days=1),
                    close=1100.0,
                ),
                PriceHistory(
                    security_id=sec.id,
                    symbol='SH600519',
                    trade_date=date.today() - timedelta(days=2),
                    close=1000.0,
                ),
            ]
        )
        db.commit()

        resp = _get(client, '/api/watchlist/items/', {'status': 'HOLDING'})
        assert resp.status_code == 200
        row = next(d for d in resp.get_json()['data'] if d['symbol'] == 'SH600519')
        assert row['change_pct'] == 10.0
        # 既有 holding 行字段不回归：虚拟行约定 + 持仓统计 + 市值 + 展示名
        assert row['id'] is None
        assert row['status'] == 'HOLDING'
        assert row['holding_quantity'] == 100.0  # 份
        assert row['holding_cost_price'] == 18.0  # 元
        assert row['holding_pnl'] == 0.0  # (18-18)×100
        assert row['position_market_value'] == 1800.0
        # 持仓行 current_price 仍取持仓均价快照（本卡不改该口径，只补 change_pct）
        assert row['current_price'] == 18.0
        assert row['display_name'] == '茅台'

    def test_holding_row_change_pct_none_when_price_points_insufficient(self, client, db, make_position):
        """价格点不足（0 或 1 根）的持仓行 change_pct 仍为 None → 前端 --（#2211 正确降级）。"""
        from app.domains.securities.models import Security

        make_position(
            symbol='HK00700',
            name='腾讯',
            asset_type='stock',
            market='HK',
            account_name='富途',
            quantity=200,
            avg_price=3,
            current_price=3.1,
        )
        make_position(
            symbol='SZ000001',
            name='平安银行',
            asset_type='stock',
            market='SZ',
            account_name='平安',
            quantity=100,
            avg_price=10,
            current_price=10,
        )
        sec = Security(symbol='HK00700', name='腾讯', market='HK', type='stock')
        db.add(sec)
        db.flush()
        # 只有 1 根 K 线：无前价可比 → _build_quote 返回 change_pct=None
        db.add(
            PriceHistory(
                security_id=sec.id,
                symbol='HK00700',
                trade_date=date.today() - timedelta(days=1),
                close=300.0,
            )
        )
        # SZ000001 不建 Security、不写行情 → 完全无价点，quote 即 None
        db.commit()

        resp = _get(client, '/api/watchlist/items/', {'status': 'HOLDING'})
        assert resp.status_code == 200
        by_symbol = {d['symbol']: d for d in resp.get_json()['data']}
        assert by_symbol['HK00700']['change_pct'] is None  # 1 个价点
        assert by_symbol['SZ000001']['change_pct'] is None  # 0 个价点
        # 降级只影响涨跌幅列：单根收盘价有效时最新价照常展示
        assert by_symbol['HK00700']['current_price'] == 3.1
        assert by_symbol['SZ000001']['current_price'] == 10.0


# ─────────────── 「全部」分组 = 自选 ∪ 持仓（方案 A 延续）───────────────
class TestAllGroupUnionPositions:
    """「全部」分组 = 自选清单 ∪ 真实持仓（同一 symbol 自选记录优先，无附加筛选时补虚拟行）。"""

    def test_all_group_union_with_watchlist_priority(self, client, db, make_position):
        """自选 1 条 + 持仓 2 条（1 条在自选、1 条不在）→ 全部返回 2 条且自选记录优先（id 非 null）"""
        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='华泰',
            quantity=100,
            avg_price=18,
            current_price=18,
        )
        make_position(
            symbol='HK00700',
            name='腾讯',
            asset_type='stock',
            market='HK',
            account_name='富途',
            quantity=200,
            avg_price=3,
            current_price=3.1,
        )
        # 只有茅台在自选（HOLDING 快照），腾讯仅存在于持仓表
        db.add(WatchlistItem(symbol='SH600519', market='SH', status='HOLDING'))
        db.commit()

        resp = _get(client, '/api/watchlist/items/')
        assert resp.status_code == 200
        body = resp.get_json()
        assert body['total'] == 2
        assert {d['symbol'] for d in body['data']} == {'SH600519', 'HK00700'}
        # 自选记录优先：茅台 id 非 null（有自选记录），腾讯是补集虚拟行 id=None
        moutai = next(d for d in body['data'] if d['symbol'] == 'SH600519')
        tencent = next(d for d in body['data'] if d['symbol'] == 'HK00700')
        assert moutai['id'] is not None
        assert tencent['id'] is None

    def test_all_group_no_virtual_rows_when_additional_filter(self, client, db, make_position):
        """带附加筛选（tag_ids / symbol 查重）时不补虚拟行——筛选口径是自选内子集"""
        make_position(
            symbol='HK00700',
            name='腾讯',
            asset_type='stock',
            market='HK',
            account_name='富途',
            quantity=200,
            avg_price=3,
            current_price=3.1,
        )
        db.commit()

        # tag_ids 筛选：自选表为空 + 标签筛选 → 不补持仓虚拟行，返回空
        resp = _get(client, '/api/watchlist/items/', {'tag_ids': '1'})
        assert resp.status_code == 200
        assert resp.get_json()['data'] == []

        # symbol 查重调用（AddToWatchlistModal/OcrImportModal 依赖）：只查自选，不因持仓补行误判「已存在」
        resp = _get(client, '/api/watchlist/items/', {'symbol': 'HK00700'})
        assert resp.status_code == 200
        assert resp.get_json()['data'] == []

    def test_all_group_sort_pinned_first(self, client, db, make_position):
        """混合排序：置顶优先，其次持仓市值降序"""
        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='华泰',
            quantity=100,
            avg_price=18,
            current_price=18,
        )
        make_position(
            symbol='HK00700',
            name='腾讯',
            asset_type='stock',
            market='HK',
            account_name='富途',
            quantity=200,
            avg_price=3,
            current_price=3.1,
        )
        db.add(WatchlistItem(symbol='HK00700', market='HK', status='HOLDING', is_pinned=True))
        db.commit()

        resp = _get(client, '/api/watchlist/items/')
        data = resp.get_json()['data']
        assert [d['symbol'] for d in data] == ['HK00700', 'SH600519']  # 置顶的腾讯在前

    def test_all_group_count_matches_list(self, client, db, make_position):
        """分组「全部」count = watchlist 行数 + 不在自选中的持仓 symbol 数"""
        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='华泰',
            quantity=100,
            avg_price=18,
            current_price=18,
        )
        make_position(
            symbol='HK00700',
            name='腾讯',
            asset_type='stock',
            market='HK',
            account_name='富途',
            quantity=200,
            avg_price=3,
            current_price=3.1,
        )
        db.add(WatchlistItem(symbol='SH600519', market='SH', status='HOLDING'))
        db.commit()

        resp = _get(client, '/api/watchlist/groups/')
        all_group = next(g for g in resp.get_json()['data'] if g['key'] == 'all')
        assert all_group['count'] == 2

    def test_all_group_export_includes_virtual_rows(self, client, db, make_position):
        """「全部」导出与列表口径一致：含持仓补集虚拟行"""
        make_position(
            symbol='SH600519',
            name='茅台',
            asset_type='stock',
            market='SH',
            account_name='华泰',
            quantity=100,
            avg_price=18,
            current_price=18,
        )
        make_position(
            symbol='HK00700',
            name='腾讯',
            asset_type='stock',
            market='HK',
            account_name='富途',
            quantity=200,
            avg_price=3,
            current_price=3.1,
        )
        db.commit()

        resp = client.get('/api/watchlist/items/export/')
        assert resp.status_code == 200
        text = resp.get_data(as_text=True)
        assert 'SH600519,茅台,SH,股票,场内,持仓中,否,否,' in text
        assert 'HK00700,腾讯,HK,股票,场内,持仓中,否,否,' in text


# ─────────────── 用户列内排序（#991）纯函数测试 ───────────────
class TestListItemsDeferredDisplayEnrich:
    """列表接口「展示专用字段延后到分页之后」的不变式（性能改造）。

    背景：展示专用 enrich（基金回撤 / 可转债条款 / 指数估值 / 跨渠道关联）按 symbol 逐行
    查库，基金回撤还要扫 3 年 daily_worth 序列，实测占 `GET /items/` 总耗时约 55%。
    它们**均不在 `_USER_SORTABLE_FIELDS` 白名单内**（排序不依赖），故改为
    「先排序定序 → 分页 → 只对页内行补算」；`?fields=lite` 连页内行也跳过
    （供前端全量拉取算估值汇总，汇总只消费价格/持仓/市值）。

    本组用例锁死这两条，避免日后有人把耗时的 enricher 挪回基础 enrich 而悄悄回退性能。
    """

    @staticmethod
    def _seed_index_with_link(db):
        """指数自选行 + 一条 channel_links，作为「展示专用字段」的可观测探针。"""
        db.add(WatchlistItem(symbol='SH000300', market='SH', asset_type='index', status='WATCHING'))
        db.add(
            ChannelLink(
                link_type='index_etf',
                from_symbol='000300',
                to_symbol='510300',
                from_name='沪深300',
                to_name='沪深300ETF',
                match_type='name_longest_core',
                source='auto',
            )
        )
        db.commit()

    def test_page_rows_carry_display_only_fields(self, client, db):
        """默认（非 lite）：页内行必须带上展示专用字段——延后补算不能漏算。"""
        self._seed_index_with_link(db)

        body = _get(client, '/api/watchlist/items/', {'page': 1, 'per_page': 20}).get_json()
        row = next(d for d in body['data'] if d['symbol'] == 'SH000300')
        assert row['link_count'] == 1
        assert row['links'][0]['code'] == '510300'
        assert row['links'][0]['link_type'] == 'index_etf'

    def test_fields_lite_keeps_base_fields_and_skips_display_only(self, client, db):
        """fields=lite：基础字段照常下发，展示专用字段不下发（避免为汇总白算）。"""
        self._seed_index_with_link(db)

        full = _get(client, '/api/watchlist/items/', {'per_page': 20}).get_json()['data'][0]
        lite = _get(client, '/api/watchlist/items/', {'per_page': 20, 'fields': 'lite'}).get_json()['data'][0]

        assert lite['symbol'] == full['symbol'] == 'SH000300'
        assert lite['type_label'] == full['type_label']
        assert lite['position_market_value'] == full['position_market_value']
        assert lite['current_price'] == full['current_price']
        # 展示专用字段：仅 full 下发
        assert full['link_count'] == 1
        assert lite.get('link_count') is None

    def test_display_only_enrich_runs_only_for_page_rows(self, client, db, monkeypatch):
        """只对页内行补算：page=2&per_page=1 时补算 1 行，而非全量 3 行；lite 则 0 行。

        `apply_deferred_display_fields` 正是耗时归属处，用它当观测点——一旦退化成
        「全量行都算」（本次改造前的行为），本用例立即失败。

        打桩点随拆包迁移：页级补算的调用点在 `watchlist_display.rows`，
        包级 `__init__` 只是再导出，patch 那里观察不到内部调用。
        """
        from app.services.watchlist_display import rows as display_rows

        for i in range(3):
            db.add(WatchlistItem(symbol=f'SH60000{i}', market='SH', asset_type='stock', status='WATCHING'))
        db.commit()

        calls: list[str] = []
        original = display_rows.apply_deferred_display_fields

        def spy(out, symbol, asset_type, db_, ctx=None):
            calls.append(symbol)
            return original(out, symbol, asset_type, db_, ctx)

        monkeypatch.setattr(display_rows, 'apply_deferred_display_fields', spy)

        body = _get(client, '/api/watchlist/items/', {'page': 2, 'per_page': 1}).get_json()
        assert len(body['data']) == 1
        assert calls == [body['data'][0]['symbol']]

        calls.clear()
        _get(client, '/api/watchlist/items/', {'page': 1, 'per_page': 1, 'fields': 'lite'})
        assert calls == []


class TestBondAdjustDisplayFields:
    """下修历史三列（#2585 PR2）：API 下发口径 / 缺值口径 / 多次记录取最近一次。

    真值锚点沿用集思录 adj_logs 实测的洪涛转债 128013（3 次下修：底价
    2.320 / 3.120 / 3.100，与 test_bond_adjust_log_job.py 的源侧回归同源）。
    """

    @staticmethod
    def _seed_hongtao(db):
        """洪涛转债自选行 + 3 条实测下修记录（股东大会日升序写入，读侧须按日取最近）。"""
        db.add(WatchlistItem(symbol='SZ128013', market='SZ', asset_type='bond', status='WATCHING'))
        db.add_all(
            [
                ConvertibleBondAdjustLog(
                    symbol='SZ128013',
                    bond_code='128013',
                    name='洪涛转债',
                    shareholder_meeting_date=date(2019, 11, 20),
                    convert_price_before=9.970,
                    convert_price_after=8.000,
                    effective_date=date(2019, 11, 21),
                    adjust_floor_price=3.100,
                    source='jsl',
                ),
                ConvertibleBondAdjustLog(
                    symbol='SZ128013',
                    bond_code='128013',
                    name='洪涛转债',
                    shareholder_meeting_date=date(2020, 6, 29),
                    convert_price_before=8.000,
                    convert_price_after=3.120,
                    effective_date=date(2020, 6, 30),
                    adjust_floor_price=3.120,
                    source='jsl',
                ),
                ConvertibleBondAdjustLog(
                    symbol='SZ128013',
                    bond_code='128013',
                    name='洪涛转债',
                    shareholder_meeting_date=date(2021, 2, 23),
                    convert_price_before=3.100,
                    convert_price_after=2.320,
                    effective_date=date(2021, 2, 24),
                    adjust_floor_price=2.320,
                    source='jsl',
                ),
            ]
        )
        db.commit()

    def test_adjust_fields_delivered_with_latest_event(self, client, db):
        """有下修史：次数 = 落库条数，日期 / 底价取**最近一次**（写入顺序无关）。"""
        self._seed_hongtao(db)

        body = _get(client, '/api/watchlist/items/', {'page': 1, 'per_page': 20}).get_json()
        row = next(d for d in body['data'] if d['symbol'] == 'SZ128013')
        assert row['bond_adjust_count'] == 3
        assert row['bond_last_adjust_date'] == '2021-02-23'
        assert row['bond_adjust_floor_price'] == 2.32

    def test_adjust_fields_stay_null_without_logs(self, client, db):
        """job 未抓过 / 确无下修记录：三列保持 null（前端显 `—`，不用 0 兜底）。"""
        db.add(WatchlistItem(symbol='SH113050', market='SH', asset_type='bond', status='WATCHING'))
        db.commit()

        body = _get(client, '/api/watchlist/items/', {'page': 1, 'per_page': 20}).get_json()
        row = next(d for d in body['data'] if d['symbol'] == 'SH113050')
        assert row['bond_adjust_count'] is None
        assert row['bond_last_adjust_date'] is None
        assert row['bond_adjust_floor_price'] is None

    def test_adjust_fields_independent_of_terms_table(self, client, db):
        """下修记录与条款表**解耦**：条款未落库的券只要有下修史，三列照常下发。"""
        self._seed_hongtao(db)
        # 不造 convertible_bond_terms 行（_seed_hongtao 也没有）——上面两个用例已覆盖
        # 「有条款无下修」「都无」两种，这里显式断言「无条款有下修」不下发条款字段。
        body = _get(client, '/api/watchlist/items/', {'page': 1, 'per_page': 20}).get_json()
        row = next(d for d in body['data'] if d['symbol'] == 'SZ128013')
        assert row['bond_premium_rate'] is None
        assert row['bond_adjust_count'] == 3


class TestApplyUserSort:
    """apply_user_sort：白名单校验 / 置顶前置 / None 恒排末尾 / 派生列现算"""

    @staticmethod
    def _row(symbol, **kw):
        row = {'symbol': symbol, 'is_pinned': False}
        row.update(kw)
        return row

    def test_unknown_or_missing_field_keeps_order(self):
        from app.services.watchlist_display import apply_user_sort

        data = [self._row('A', current_price=2.0), self._row('B')]
        # 非白名单字段 / 未传 sort_by：原序返回（走默认置顶+更新时间）
        assert apply_user_sort(data, 'notes', 'desc') == data
        assert apply_user_sort(data, None, 'asc') == data

    def test_sort_by_current_price_desc(self):
        from app.services.watchlist_display import apply_user_sort

        data = [
            self._row('A', current_price=1.0),
            self._row('B', current_price=3.0),
            self._row('C', current_price=2.0),
        ]
        result = apply_user_sort(data, 'current_price', 'desc')
        assert [r['symbol'] for r in result] == ['B', 'C', 'A']

    def test_pinned_stays_first_after_user_sort(self):
        from app.services.watchlist_display import apply_user_sort

        data = [
            self._row('A', current_price=1.0),
            self._row('P', current_price=0.5, is_pinned=True),
            self._row('B', current_price=3.0),
        ]
        result = apply_user_sort(data, 'current_price', 'desc')
        # 用户排序生效（B > A），但置顶行仍恒在顶部
        assert [r['symbol'] for r in result] == ['P', 'B', 'A']

    def test_none_values_last_regardless_of_direction(self):
        from app.services.watchlist_display import apply_user_sort

        data = [
            self._row('N', change_pct=None),
            self._row('A', change_pct=1.0),
            self._row('B', change_pct=-1.0),
        ]
        desc = apply_user_sort(data, 'change_pct', 'desc')
        asc = apply_user_sort(data, 'change_pct', 'asc')
        assert [r['symbol'] for r in desc] == ['A', 'B', 'N']
        assert [r['symbol'] for r in asc] == ['B', 'A', 'N']

    def test_added_return_derived_metric(self):
        from app.services.watchlist_display import apply_user_sort

        data = [
            # 收益 = (现价 - 成本) × 数量：A=100，B=400，C 缺数量 → None
            self._row('A', current_price=11.0, price_at_added=10.0, holding_quantity=100),
            self._row('B', current_price=6.0, price_at_added=5.0, holding_quantity=400),
            self._row('C', current_price=9.0, price_at_added=8.0, holding_quantity=None),
        ]
        result = apply_user_sort(data, 'added_return', 'desc')
        assert [r['symbol'] for r in result] == ['B', 'A', 'C']

    def test_sort_by_product_by_symbol(self):
        from app.services.watchlist_display import apply_user_sort

        # 「代码/名称」列（#1331）按 symbol（代码）字典序排，稳定且不耦合名称
        data = [
            self._row('SH600519'),
            self._row('HK00700'),
            self._row('OF.123456'),
        ]
        asc = apply_user_sort(data, 'product', 'asc')
        desc = apply_user_sort(data, 'product', 'desc')
        assert [r['symbol'] for r in asc] == ['HK00700', 'OF.123456', 'SH600519']
        assert [r['symbol'] for r in desc] == ['SH600519', 'OF.123456', 'HK00700']

    def test_sort_by_product_pinned_stays_first(self):
        from app.services.watchlist_display import apply_user_sort

        # 故意把置顶行设为「字典序本应排最后」者（SH600519），以验证「置顶恒前置」
        # 真正生效：若置顶逻辑失效，asc 下 SH 应落末尾，本断言会失配（旧用例用 HK00700
        # 恰好字典序最小，asc 下无论有无置顶逻辑结果都相同，属空断言，见 PR #1342 review）。
        data = [
            self._row('SH600519', is_pinned=True),
            self._row('HK00700'),
            self._row('OF.123456'),
        ]
        asc = apply_user_sort(data, 'product', 'asc')
        desc = apply_user_sort(data, 'product', 'desc')
        # 置顶行恒在顶部，与升降序无关
        assert [r['symbol'] for r in asc] == ['SH600519', 'HK00700', 'OF.123456']
        assert [r['symbol'] for r in desc] == ['SH600519', 'OF.123456', 'HK00700']

    def test_non_whitelist_sort_by_warns_and_keeps_order(self):
        import loguru

        from app.services.watchlist_display import apply_user_sort

        # 非白名单字段（#1331 新增告警分支）：原序返回 + 告警，消除「点击无反应」式
        # 静默失败。用临时 sink 捕获真实格式化后的日志，验证 loguru「{!r}」占位符确实
        # 把 sort_by 值带进日志——旧实现误用「%r」会被 loguru 忽略，值丢失、告警无效。
        data = [self._row('A'), self._row('B'), self._row('C')]
        captured = []
        sink_id = loguru.logger.add(lambda m: captured.append(str(m)), level='WARNING')
        try:
            result = apply_user_sort(data, 'unknown_field', 'asc')
        finally:
            loguru.logger.remove(sink_id)
        # 非白名单不重排，维持原序
        assert [r['symbol'] for r in result] == ['A', 'B', 'C']
        # 确实告警，且日志含被忽略的字段名（证明占位符生效）
        assert captured, '非白名单排序应触发 logger.warning'
        assert any('unknown_field' in line for line in captured)

    def test_sort_by_product_missing_symbol_last(self):
        from app.services.watchlist_display import apply_user_sort

        # symbol 缺失 → 排序键 None → 无论升降序都排末尾
        data = [
            self._row(None),
            self._row('SH600519'),
            self._row('HK00700'),
        ]
        asc = apply_user_sort(data, 'product', 'asc')
        desc = apply_user_sort(data, 'product', 'desc')
        assert [r['symbol'] for r in asc] == ['HK00700', 'SH600519', None]
        assert [r['symbol'] for r in desc] == ['SH600519', 'HK00700', None]

    # ─────────────── #1332：#993 候选列排序（成本价/资产类型/所属分组/更新时间）───────────────
    # 以下为 apply_user_sort 纯函数单测（与既有 sort 测试同款），直接构造 dict 行、不依赖 db 夹具；
    # 4 个候选列对应的后端排序白名单见 views._USER_SORTABLE_FIELDS（已放开 holding_cost_price/
    # type_label/updated_at/groups），前端 columnDefs 四列均标 sortable:"custom" 透传后端。
    def test_sort_by_holding_cost_price(self):
        from app.services.watchlist_display import apply_user_sort

        # 加权成本均价（数值）：降序 B(5) > C(3) > A(1)
        data = [
            self._row('A', holding_cost_price=1.0),
            self._row('B', holding_cost_price=5.0),
            self._row('C', holding_cost_price=3.0),
        ]
        result = apply_user_sort(data, 'holding_cost_price', 'desc')
        assert [r['symbol'] for r in result] == ['B', 'C', 'A']

    def test_sort_by_type_label(self):
        from app.services.watchlist_display import apply_user_sort

        # 资产类型中文标签（字符串字典序）：typeA < typeB < typeC
        data = [
            self._row('A', type_label='typeC'),
            self._row('B', type_label='typeA'),
            self._row('C', type_label='typeB'),
        ]
        result = apply_user_sort(data, 'type_label', 'asc')
        assert [r['symbol'] for r in result] == ['B', 'C', 'A']

    def test_sort_by_updated_at_desc(self):
        from app.services.watchlist_display import apply_user_sort

        # 后端 updated_at 为 ISO 字符串，字典序即时间序
        data = [
            self._row('A', updated_at='2026-09-01 10:00:00'),
            self._row('B', updated_at='2026-09-03 10:00:00'),
            self._row('C', updated_at='2026-09-02 10:00:00'),
        ]
        result = apply_user_sort(data, 'updated_at', 'desc')
        assert [r['symbol'] for r in result] == ['B', 'C', 'A']

    def test_sort_by_groups_first_name(self):
        from app.services.watchlist_display import apply_user_sort

        # 列 key="groups"（分组 id 经 ctx.groupNames 映射）；后端按 group_names 首个名排序
        data = [
            self._row('A', group_names=['groupC', 'core']),
            self._row('B', group_names=['groupA']),
            self._row('C', group_names=[]),
        ]
        result = apply_user_sort(data, 'groups', 'asc')
        assert [r['symbol'] for r in result] == ['B', 'A', 'C']

    def test_sort_by_groups_first_id(self):
        from app.services.watchlist_display import apply_user_sort

        # 所属分组（多值，#1332）：按首个分组 id 字典序；无分组恒排末尾
        data = [
            self._row('A', group_ids=[3, 'core']),
            self._row('B', group_ids=[1]),
            self._row('C', group_ids=[]),
        ]
        result = apply_user_sort(data, 'groups', 'asc')
        # B(1) < A(3) < C(无分组→末尾)
        assert [r['symbol'] for r in result] == ['B', 'A', 'C']


# ─────────────── 迷你走势图批量序列（#990） ───────────────
class TestTrends:
    def test_trends_batch_series(self, client, db):
        """/trends/：窗口过滤 + 时间升序 + 无数据 symbol 键缺省 + close None 跳过"""
        from app.domains.securities.models import Security

        # price_history.security_id 非空且无按 symbol 自动关联，须显式建档案并回填 id
        sec_moutai = Security(symbol='SH600519', name='贵州茅台', market='CN_A', type='stock')
        sec_tencent = Security(symbol='HK00700', name='腾讯', market='CN_HK', type='stock')
        db.add_all([sec_moutai, sec_tencent])
        db.flush()

        today = date.today()
        rows = []
        for i in range(5):
            rows.append(
                PriceHistory(
                    security_id=sec_moutai.id,
                    symbol='SH600519',
                    trade_date=today - timedelta(days=i),
                    close=1800.0 + i,
                )
            )
        # 超出 60 日窗口的记录应被排除
        rows.append(
            PriceHistory(
                security_id=sec_moutai.id,
                symbol='SH600519',
                trade_date=today - timedelta(days=100),
                close=999.0,
            )
        )
        db.add_all(rows)
        # HK00700 建了档案但无窗口内行情 → 无数据 symbol 键缺省
        # （price_history.close 为 NOT NULL，端点的 close None 守卫仅为防御性代码）
        db.commit()

        resp = _get(
            client,
            '/api/watchlist/trends/',
            {'symbols': 'SH600519,HK00700,NOTEXIST', 'days': 60},
        )
        assert resp.status_code == 200
        data = resp.get_json()['data']
        # 无数据的 symbol 键缺省（前端降级 --）
        assert set(data.keys()) == {'SH600519'}
        series = data['SH600519']
        assert len(series) == 5
        # 时间升序：i 越大日期越早、close 越大（1800+i），故首元素为最早日的 1804
        assert series == [1804.0, 1803.0, 1802.0, 1801.0, 1800.0]

    def test_trends_empty_symbols(self, client):
        resp = _get(client, '/api/watchlist/trends/', {'symbols': ''})
        assert resp.status_code == 200
        assert resp.get_json()['data'] == {}

    def test_trends_otc_fund_bare_code(self, client, db):
        """场外基金走**裸 6 位码**（#1864）：此前只认 `OF.` 前缀 ⇒ daily_worth 一次没查。

        自选表存裸码、前端传裸码 → 前缀 filter 永远匹配不到 → 走势列恒 `--`。
        这里钉住「裸码能出序列，且键就是传入的 symbol」。
        """
        from app.domains.funds.models import DailyWorth

        db.add(WatchlistItem(symbol='001414', market='CN_A', asset_type='fund', venue='OTC', status='WATCHING'))
        today = date.today()
        for i, nav in enumerate([1.10, 1.11, 1.12]):
            db.add(
                DailyWorth(
                    fund_code='001414',
                    date=today - timedelta(days=2 - i),
                    unit_nav=nav,
                    acc_nav=nav,
                )
            )
        db.commit()

        resp = _get(client, '/api/watchlist/trends/', {'symbols': '001414', 'days': 90})
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['001414'] == [1.10, 1.11, 1.12]
        # 键是调用方 symbol，不再拼 OF. 前缀（前端按 symbol 回查）
        assert not any(k.startswith('OF.') for k in data)


class TestNameSnapshot:
    """名称快照（#1508）：创建时落库 → 读取端优先 → 缺失回退，端到端。

    根因回顾：watchlist 此前**无 name 列**，展示名只能读时跨
    funds/index_catalog/securities/convertible_bond_terms/advisor_portfolios/managers
    六张**码空间重叠**的表按裸码反查（index_catalog 与 funds 同码重叠 258 条）→
    任何一次「未命中就回退别表」都可能给出错名（#1497 / #1499 的根因）。
    修复：创建时随搜索回显把 name 落库，读取端 resolve_item_display_name 优先用快照。
    """

    def test_create_persists_name_snapshot(self, client, db):
        """POST 带 name → 落库；响应 display_name 直接用快照。"""
        resp = _post(
            client,
            '/api/watchlist/items/',
            {'symbol': 'SZ159857', 'name': '光伏ETF天弘', 'asset_type': 'etf', 'venue': 'EXCHANGE'},
        )
        assert resp.status_code == 200
        assert resp.get_json()['data']['display_name'] == '光伏ETF天弘'

        row = db.query(WatchlistItem).filter_by(symbol='SZ159857').one()
        assert row.name == '光伏ETF天弘'

    def test_snapshot_wins_over_bare_code_table_collision(self, client, db):
        """快照优先的**判别用例**：裸码撞表时快照给出真实名称（#1497/#1499 根因场景）。

        构造 `SH000906`：funds 有同裸码 `000906`（广发全球精选股票(QDII)美元A），
        index_catalog 里没有 000906。
        - 对照（不传 name）：asset_type=index 时 #1497 保证不回退 funds → 退回 symbol
          （既有行为：宁可显示代码，也不给错名）；
        - 传 name：直接用快照 → 真实指数名，且既非 symbol 也非同裸码基金名。

        要点：本用例在「还原快照实现」后必然失败（那时只能退化成代码），以此守住边界；
        仅断言「指数优先查 index_catalog」不足以判别——那条已被 #1497 的修复兜住。
        """
        from app.domains.funds.models import Fund

        db.add(Fund(fund_code='000906', name='广发全球精选股票(QDII)美元A'))
        db.commit()

        # 对照：不传 name → 反查链退回 symbol
        _post(
            client,
            '/api/watchlist/items/',
            {'symbol': 'SH000906', 'asset_type': 'index', 'venue': 'EXCHANGE'},
        )
        resp = _get(client, '/api/watchlist/items/')
        item = next(i for i in resp.get_json()['data'] if i['symbol'] == 'SH000906')
        assert item['display_name'] == 'SH000906'

        # 传 name → 快照胜出（裸码同样撞 000906，但快照不需要任何查表）
        _post(
            client,
            '/api/watchlist/items/',
            {'symbol': 'CSI000906', 'name': '中证800', 'asset_type': 'index', 'venue': 'EXCHANGE'},
        )
        resp = _get(client, '/api/watchlist/items/')
        item = next(i for i in resp.get_json()['data'] if i['symbol'] == 'CSI000906')
        assert item['display_name'] == '中证800'
        assert item['display_name'] not in ('CSI000906', '广发全球精选股票(QDII)美元A')

    def test_missing_snapshot_falls_back_to_resolution(self, client, db):
        """无快照（老客户端）→ 行为与快照引入前一致：仍走反查链，不倒退。"""
        from app.domains.funds.models import Fund

        db.add(Fund(fund_code='159857', name='光伏ETF天弘'))
        db.commit()

        _post(
            client,
            '/api/watchlist/items/',
            {'symbol': 'SZ159857', 'asset_type': 'etf', 'venue': 'EXCHANGE'},
        )
        row = db.query(WatchlistItem).filter_by(symbol='SZ159857').one()
        assert row.name is None

        resp = _get(client, '/api/watchlist/items/')
        item = next(i for i in resp.get_json()['data'] if i['symbol'] == 'SZ159857')
        assert item['display_name'] == '光伏ETF天弘'

    def test_blank_snapshot_normalized_to_none(self, client, db):
        """纯空白 name 归一为 None——否则空串会被当成「已命名」而跳过反查兜底。"""
        from app.domains.funds.models import Fund

        db.add(Fund(fund_code='159857', name='光伏ETF天弘'))
        db.commit()

        _post(
            client,
            '/api/watchlist/items/',
            {'symbol': 'SZ159857', 'name': '   ', 'asset_type': 'etf', 'venue': 'EXCHANGE'},
        )
        row = db.query(WatchlistItem).filter_by(symbol='SZ159857').one()
        assert row.name is None

        resp = _get(client, '/api/watchlist/items/')
        item = next(i for i in resp.get_json()['data'] if i['symbol'] == 'SZ159857')
        assert item['display_name'] == '光伏ETF天弘'

    def test_ensure_from_position_fills_snapshot(self, db):
        """买入自动入自选：新行直接带 positions.name 快照（不再落回读时反查）。"""
        from app.services.watchlist.watchlist_service import ensure_watchlist_for_positions

        db.add(
            Position(
                symbol='SH600519',
                name='贵州茅台',
                asset_type='stock',
                account_name='华泰',
                quantity=100,
                avg_price=1800,
                current_price=1800,
            )
        )
        db.commit()

        created = ensure_watchlist_for_positions(db, 1)
        db.commit()
        assert created == 1
        row = db.query(WatchlistItem).filter_by(symbol='SH600519').one()
        assert row.name == '贵州茅台'

    def test_ensure_from_position_backfills_existing_blank_snapshot(self, db):
        """存量补写：已有自选行但快照为空时，买入路径顺手回填一次（只补不改）。"""
        from app.services.watchlist.watchlist_service import ensure_watchlist_for_positions

        db.add(WatchlistItem(symbol='SH600519', market='CN_A', venue='EXCHANGE', status='WATCHING', family_id=1))
        db.add(
            Position(
                symbol='SH600519',
                name='贵州茅台',
                asset_type='stock',
                account_name='华泰',
                quantity=100,
                avg_price=1800,
                current_price=1800,
            )
        )
        db.commit()

        created = ensure_watchlist_for_positions(db, 1)
        db.commit()
        assert created == 0  # 已存在 → 只升级状态 + 回填快照
        row = db.query(WatchlistItem).filter_by(symbol='SH600519').one()
        assert row.name == '贵州茅台'
        assert row.status == 'HOLDING'


class TestResolveItemDisplayName:
    """resolve_item_display_name：快照优先、缺失回退（#1508 单元级）。"""

    def test_snapshot_preferred(self, db):
        from app.services.watchlist.watchlist_service import resolve_item_display_name

        item = WatchlistItem(symbol='SZ159857', name='自定义快照名', market='CN_A', venue='EXCHANGE')
        db.add(item)
        db.commit()
        assert resolve_item_display_name(item, db) == '自定义快照名'

    def test_blank_snapshot_falls_back(self, db):
        from app.domains.funds.models import Fund
        from app.services.watchlist.watchlist_service import resolve_item_display_name

        db.add(Fund(fund_code='159857', name='光伏ETF天弘'))
        item = WatchlistItem(symbol='SZ159857', name='   ', market='CN_A', venue='EXCHANGE')
        db.add(item)
        db.commit()
        # 空白快照不算数 → 落回反查链
        assert resolve_item_display_name(item, db) == '光伏ETF天弘'

    def test_none_snapshot_falls_back_to_symbol(self, db):
        from app.services.watchlist.watchlist_service import resolve_item_display_name

        item = WatchlistItem(symbol='SZ999999', market='CN_A', venue='EXCHANGE')
        db.add(item)
        db.commit()
        assert resolve_item_display_name(item, db) == 'SZ999999'

    def test_hk_exchange_form_resolves_to_contract_security_name(self, db):
        """港股代码形态差：watchlist 存 HK00700，securities 契约存 00700.HK。"""
        from app.domains.securities.models import Security

        db.add(Security(symbol='00700.HK', name='腾讯控股', market='CN_HK', type='stock', currency='HKD'))
        db.commit()

        assert resolve_display_name('HK00700', db) == '腾讯控股'
        # 契约形态入参幂等，不能因转换而查不到
        assert resolve_display_name('00700.HK', db) == '腾讯控股'
        # 未命中仍诚实回退代码
        assert resolve_display_name('HK99999', db) == 'HK99999'


class TestBiasProviderWatchlistProducts:
    """get_user_products(include_watchlist=True) 的回归（#1508 顺带修复）。

    历史缺陷：2026-08-07 多用户改造新增 family 隔离块时**漏删** 2026-07-31 的旧块，
    两段同 `if include_watchlist:` 代码并存，旧块引用当时**并不存在**的
    `WatchlistItem.name` 列且**不带 family_id 过滤**。该函数当前全仓零调用 → 缺陷
    未暴露；但 #1508 补上 name 列后旧块不再 AttributeError，会静默产生重复条目。
    """

    def test_include_watchlist_no_duplicates_and_family_scoped(self, db):
        from app.services.bias.provider import ProductProvider

        db.add(
            WatchlistItem(
                symbol='SH600519',
                name='贵州茅台',
                asset_type='stock',
                market='CN_A',
                venue='EXCHANGE',
                family_id=1,
            )
        )
        # 其他家庭的标的不应混入
        db.add(
            WatchlistItem(
                symbol='SZ000001',
                name='平安银行',
                asset_type='stock',
                market='CN_A',
                venue='EXCHANGE',
                family_id=2,
            )
        )
        db.commit()

        rows = ProductProvider.get_user_products(db, include_holdings=False, include_watchlist=True, family_id=1)
        symbols = [s for s, _t, _n in rows]
        # 旧块会与 family 块各追加一次 → 重复；修复后每个 symbol 只出现一次
        assert symbols == ['SH600519']
        assert rows[0][2] == '贵州茅台'  # 名称来自快照而非 symbol 兜底


# ─────────────── #1527 asset_type 强约束 ───────────────
class TestWatchlistAssetTypeConstraint:
    def test_add_item_rejects_unknown_asset_type(self, client):
        """非法 asset_type 必须在 API 入口被 pydantic 校验拒绝（422）。"""
        resp = _post(
            client,
            '/api/watchlist/items/',
            {'symbol': 'SH600519', 'asset_type': 'not_a_type', 'venue': 'EXCHANGE'},
        )
        assert resp.status_code == 422

    def test_add_item_accepts_known_asset_type(self, client):
        """合法 asset_type 正常落库，行为不倒退。"""
        resp = _post(
            client,
            '/api/watchlist/items/',
            {'symbol': 'SH600519', 'asset_type': 'stock', 'venue': 'EXCHANGE'},
        )
        assert resp.status_code == 200
        assert resp.get_json()['data']['asset_type'] == 'stock'

    def test_add_item_empty_asset_type_allowed(self, client):
        """空 asset_type 兼容存量/可选（不传则放行，读取端走反查链）。"""
        resp = _post(
            client,
            '/api/watchlist/items/',
            {'symbol': 'SH600519', 'venue': 'EXCHANGE'},
        )
        assert resp.status_code == 200


# ─────────────── #3817 P3：自选行指数价格链路 ───────────────
class TestWatchlistIndexQuote:
    """指数加进自选后「最新价 / 涨跌幅」必须非空（此前恒 `—`）。

    根因：自选行取价按 symbol 原样查 `price_history` / `daily_worth`，而指数点位在
    `index_daily` 存数据源原生形态（`000300.SH` / `881001.WI`）⇒ 两条链路都查不到。
    本用例走**真实 HTTP 端点**（列表 + 首页摘要），不只测服务函数。
    """

    def _seed_index_daily(self, db, code: str, closes):
        from app.domains.indices.models import IndexDaily

        for i, close in enumerate(closes):
            db.add(
                IndexDaily(
                    index_code=code,
                    trade_date=date.today() - timedelta(days=i),
                    close=close,
                    source='jiucaishuo',
                )
            )
        db.commit()

    def test_wind_index_watchlist_row_has_price_and_change(self, client, db):
        """万得全A（881001）→ index_daily `881001.WI`：列表行最新价/涨跌幅非空。"""
        self._seed_index_daily(db, '881001.WI', [5000.0, 4000.0])
        _post(client, '/api/watchlist/items/', {'symbol': '881001', 'name': '万得全A', 'asset_type': 'index'})

        resp = _get(client, '/api/watchlist/items/')
        assert resp.status_code == 200
        row = next(d for d in resp.get_json()['data'] if d['symbol'] == '881001')
        assert row['current_price'] == 5000.0
        assert row['change_pct'] == 25.0
        assert row['price_as_of'] == date.today().isoformat()

    def test_exchange_index_watchlist_row_has_quote(self, client, db):
        """沪深300（SH000300）→ index_daily `000300.SH`：同样接得上。"""
        self._seed_index_daily(db, '000300.SH', [4100.0, 4000.0])
        _post(client, '/api/watchlist/items/', {'symbol': 'SH000300', 'name': '沪深300', 'asset_type': 'index'})

        row = next(d for d in _get(client, '/api/watchlist/items/').get_json()['data'] if d['symbol'] == 'SH000300')
        assert row['current_price'] == 4100.0
        assert row['change_pct'] == 2.5

    def test_index_without_daily_stays_none(self, client, db):
        """名录里有、点位还没回补 → 仍 None（显 `—`），不编造数字。"""
        _post(client, '/api/watchlist/items/', {'symbol': 'CSI930950', 'name': '偏股基金', 'asset_type': 'index'})
        row = next(d for d in _get(client, '/api/watchlist/items/').get_json()['data'] if d['symbol'] == 'CSI930950')
        assert row['current_price'] is None
        assert row['change_pct'] is None

    def test_batch_prefetch_and_single_path_agree(self, client, db):
        """批量预取（BatchContext）与逐行 `compute_latest_quote` 必须同口径。

        两条路径分叉时，列表页与详情/首页会显示不同价——比缺失更贵的错。
        """
        from app.services.watchlist.watchlist_service import compute_latest_quote

        self._seed_index_daily(db, '881001.WI', [5000.0, 4000.0])
        _post(client, '/api/watchlist/items/', {'symbol': '881001', 'name': '万得全A', 'asset_type': 'index'})

        row = next(d for d in _get(client, '/api/watchlist/items/').get_json()['data'] if d['symbol'] == '881001')
        single = compute_latest_quote(db, '881001')
        assert row['current_price'] == round(single['close'], 4)
        assert row['change_pct'] == single['change_pct']


class TestFundTypeAndManagerDisplay:
    """列表行补基金小类名与经理展示字段（源 CNB #1864）。

    - `fund_type`：此前只有 `type_label`（大类「基金」），抽屉里看不出股票型 / 混合型；
    - 经理行：此前只有 `manager_company`，代表作 / 从业年限 / 最佳回报在别处或没有。
    两条都必须**逐行路径与批量预取同口径**（列表页走批量 ctx）。
    """

    def test_fund_row_carries_fund_type_subclass(self, client, db):
        from app.domains.funds.models import Fund, FundType

        ftype = FundType(name='混合型-偏股')
        db.add(ftype)
        db.flush()
        db.add(Fund(fund_code='001414', name='国联鑫起点混合C', fund_type_id=ftype.id))
        db.commit()
        db.add(WatchlistItem(symbol='001414', market='CN_A', asset_type='fund', venue='OTC', status='WATCHING'))
        db.commit()

        row = next(d for d in _get(client, '/api/watchlist/items/').get_json()['data'] if d['symbol'] == '001414')
        assert row['fund_type'] == '混合型-偏股'
        # 大类标签保持不变（前端缺 fund_type 时回退它）
        assert row['type_label'] == '基金'

    def test_fund_type_missing_stays_none(self, client, db):
        """名录未收录 / 未同步类型 ⇒ 字段 None（前端回退大类标签，不编造）。"""
        db.add(WatchlistItem(symbol='009999', market='CN_A', asset_type='fund', venue='OTC', status='WATCHING'))
        db.commit()

        row = next(d for d in _get(client, '/api/watchlist/items/').get_json()['data'] if d['symbol'] == '009999')
        assert row['fund_type'] is None

    def test_non_fund_row_has_no_fund_type(self, client, db):
        db.add(WatchlistItem(symbol='SH600519', market='SH', asset_type='stock', venue='EXCHANGE', status='WATCHING'))
        db.commit()

        row = next(d for d in _get(client, '/api/watchlist/items/').get_json()['data'] if d['symbol'] == 'SH600519')
        assert row['fund_type'] is None

    def test_manager_row_carries_representative_and_tenure(self, client, db):
        from app.domains.funds.models import Fund, FundManager, Manager

        company = FundCompany(code='YFD', name='易方达基金管理有限公司')
        db.add(company)
        db.flush()
        mgr = Manager(
            mgr_code='abcd1234efgh',
            name='张坤',
            company_id=company.id,
            appointment_date=date(2012, 5, 1),
            best_return=43.59,
        )
        db.add(mgr)
        db.flush()
        fund = Fund(fund_code='005827', name='易方达蓝筹精选混合')
        db.add(fund)
        db.flush()
        db.add(FundManager(fund_id=fund.id, mgr_id=mgr.id, is_classic=True))
        db.commit()

        _post(client, '/api/watchlist/items/', {'symbol': 'MGR_abcd1234efgh', 'asset_type': 'manager'})
        # #4060：新写入自选的经理 symbol 统一为小写 MGR_<lower>
        row = next(
            d for d in _get(client, '/api/watchlist/items/').get_json()['data'] if d['symbol'] == 'MGR_abcd1234efgh'
        )
        assert row['manager_representative_funds'] == ['易方达蓝筹精选混合']
        assert row['manager_best_return_display'].startswith('+')
        # 从业年限是「X 年…」展示文本（库内是起始日，换算收口在 tenure_display）
        assert '年' in row['manager_tenure_display']

    def test_manager_without_data_degrades_honestly(self, client, db):
        """经理没有代表作 / 无任职起始日 ⇒ 空列表 / None，不写 0 不编数。"""
        db.add(Manager(mgr_code='ffff00001111', name='无数据经理'))
        db.commit()
        _post(client, '/api/watchlist/items/', {'symbol': 'MGR_ffff00001111', 'asset_type': 'manager'})

        row = next(
            d for d in _get(client, '/api/watchlist/items/').get_json()['data'] if d['symbol'] == 'MGR_ffff00001111'
        )
        assert row['manager_representative_funds'] == []
        assert row['manager_tenure_display'] is None
        assert row['manager_best_return_display'] is None

    def test_non_manager_row_has_empty_manager_fields(self, client, db):
        db.add(WatchlistItem(symbol='SH600519', market='SH', asset_type='stock', venue='EXCHANGE', status='WATCHING'))
        db.commit()

        row = next(d for d in _get(client, '/api/watchlist/items/').get_json()['data'] if d['symbol'] == 'SH600519')
        assert row['manager_representative_funds'] == []
        assert row['manager_tenure_display'] is None
