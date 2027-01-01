# -*- coding: utf-8 -*-
"""统一聚合搜索 /api/search/assets/ 测试（#1286）。

覆盖五类 Provider 命中、空查询、统一信封形状与无市场实体空串约定。
"""

from app.domains.funds.models import AdvisorPortfolio, Fund, FundCompany, Manager
from app.domains.indices.models import IndexAlias, IndexCatalog
from app.domains.positions.models import Position
from app.domains.securities.models import Security


def _seed(db):
    db.add(Security(symbol='SH600519', name='贵州茅台', market='CN_A', type='stock'))
    db.add(Fund(fund_code='110011', name='易方达优质精选混合'))
    db.add(IndexCatalog(index_code='000300', name='沪深300', exchange='SH', source='sina'))
    db.add(AdvisorPortfolio(platform='TIANTIAN', code='XCOVSEX', name='越海', is_active=True))
    company = FundCompany(code='80000235', name='易方达基金')
    db.add(company)
    db.flush()
    db.add(Manager(mgr_code='abc123def456', name='张坤', company_id=company.id))
    db.commit()


class TestSearchAssets:
    def test_empty_q_returns_empty(self, client, db):
        resp = client.get('/api/search/assets/', query_string={'q': ''})
        assert resp.status_code == 200
        body = resp.get_json()
        # 统一信封契约 {data, message, error_code}（#1362 评审：防止信封字段被裁掉）
        assert {'data', 'message', 'error_code'} <= set(body)
        assert body['error_code'] == 0
        assert body['data'] == []

    def test_securities_hit(self, client, db):
        _seed(db)
        resp = client.get('/api/search/assets/', query_string={'q': '600519'})
        data = resp.get_json()['data']
        hit = next(i for i in data if i['code'] == 'SH600519')
        assert hit['asset_type'] == 'stock'
        assert hit['market'] == 'CN_A'
        assert hit['venue'] == 'EXCHANGE'

    def test_fund_hit(self, client, db):
        _seed(db)
        resp = client.get('/api/search/assets/', query_string={'q': '110011'})
        hit = next(i for i in resp.get_json()['data'] if i['code'] == '110011')
        assert hit['asset_type'] == 'fund'
        assert hit['venue'] == 'OTC'

    def test_index_hit_normalized_code(self, client, db):
        _seed(db)
        resp = client.get('/api/search/assets/', query_string={'q': '沪深300'})
        hit = next(i for i in resp.get_json()['data'] if i['code'] == 'SH000300')
        assert hit['asset_type'] == 'index'
        assert hit['extra']['exchange'] == 'SH'

    def test_index_alias_hit_keeps_envelope(self, client, db):
        """#3802：别名（正式名 + 指数后缀）也应命中，且返回项与名称命中同形。"""
        _seed(db)
        db.add(IndexCatalog(index_code='931151', name='光伏产业', exchange='CSI', source='csindex'))
        db.add(
            IndexAlias(
                index_code='931151',
                alias='光伏产业指数',
                normalized_alias='光伏产业指数',
                alias_kind='derived',
            )
        )
        db.commit()
        resp = client.get('/api/search/assets/', query_string={'q': '光伏产业指数'})
        body = resp.get_json()
        assert {'data', 'message', 'error_code'} <= set(body)
        hit = next(i for i in body['data'] if i['code'] == 'CSI931151')
        assert hit['name'] == '光伏产业'
        assert hit['asset_type'] == 'index'
        assert hit['market'] == 'CSI'
        assert hit['venue'] == ''

    def test_index_csi_prefix(self, client, db):
        """中证专属代码（三源合并 #1365）：code 带 CSI 命名空间前缀。"""
        _seed(db)
        db.add(IndexCatalog(index_code='930950', name='中证偏股基金指数', exchange='CSI', source='csindex'))
        db.commit()
        resp = client.get('/api/search/assets/', query_string={'q': '偏股基金'})
        hit = next(i for i in resp.get_json()['data'] if i['code'] == 'CSI930950')
        assert hit['asset_type'] == 'index'
        assert hit['market'] == 'CSI'
        assert hit['venue'] == ''

    def test_index_prefix_code_search(self, client, db):
        """#1362 评审 #5/#6 回归：按命名空间前缀码（SH000300 / CSI930950）也应命中，
        且中证/国证等空 venue 指数返回的 venue 为空串，与加入自选时一致。"""
        _seed(db)
        db.add(IndexCatalog(index_code='930950', name='中证偏股基金指数', exchange='CSI', source='csindex'))
        db.commit()
        # 中证前缀码
        resp = client.get('/api/search/assets/', query_string={'q': 'CSI930950'})
        hit = next((i for i in resp.get_json()['data'] if i['code'] == 'CSI930950'), None)
        assert hit is not None
        assert hit['asset_type'] == 'index'
        assert hit['market'] == 'CSI'
        assert hit['venue'] == ''
        # 交易所前缀码
        resp2 = client.get('/api/search/assets/', query_string={'q': 'SH000300'})
        hit2 = next((i for i in resp2.get_json()['data'] if i['code'] == 'SH000300'), None)
        assert hit2 is not None
        assert hit2['venue'] == 'EXCHANGE'

    def test_index_core_whitelist_ordering(self, client, db):
        """核心白名单置顶（is_core/core_rank，#1365）：核心排前、extra 携带标记。"""
        _seed(db)
        # _seed 已含 000300（非核心），直接升格为核心
        seeded_300 = db.query(IndexCatalog).filter_by(index_code='000300').one()
        seeded_300.is_core = True
        seeded_300.core_rank = 1
        db.add_all(
            [
                IndexCatalog(
                    index_code='000905', name='中证500', exchange='SH', source='sina', is_core=True, core_rank=2
                ),
                IndexCatalog(index_code='399001', name='深证成指', exchange='SZ', source='sina'),
            ]
        )
        db.commit()
        resp = client.get('/api/search/assets/', query_string={'q': '000'})
        index_hits = [
            i for i in resp.get_json()['data'] if i['asset_type'] == 'index' and i['extra'].get('is_core') is not None
        ]
        core_first = [i['code'] for i in index_hits if i['extra']['is_core']]
        # 核心按 core_rank 升序置顶：沪深300(1) 先于 中证500(2)
        assert core_first[:2] == ['SH000300', 'SH000905']

    def test_index_publisher(self, client, db):
        """指数编制/发布机构（#1425 方案 B）：名录存机构代码，搜索下发中文名；
        未回填/未知（NULL）→ 不下发该维度，前端不展示（宁缺勿错）。"""
        _seed(db)
        db.add_all(
            [
                IndexCatalog(
                    index_code='930950', name='中证偏股基金指数', exchange='CSI', source='csindex', publisher='CSI'
                ),
                IndexCatalog(index_code='399317', name='国证A指', exchange='CNI', source='cni', publisher='CNI'),
                # 未回填（如 sina 源）：publisher 为 NULL → 搜索不下发该维度
                IndexCatalog(index_code='399303', name='国证2000', exchange='SZ', source='sina'),
            ]
        )
        db.commit()

        def _index_hit(q: str):
            resp = client.get('/api/search/assets/', query_string={'q': q})
            hits = {i['code']: i for i in resp.get_json()['data'] if i['asset_type'] == 'index'}
            return hits

        assert _index_hit('930950')['CSI930950']['extra']['publisher'] == '中证指数公司'
        assert _index_hit('399317')['CNI399317']['extra']['publisher'] == '国证指数'
        assert 'publisher' not in _index_hit('399303')['SZ399303']['extra']

    def test_portfolio_hit_with_platform(self, client, db):
        _seed(db)
        resp = client.get('/api/search/assets/', query_string={'q': '越海'})
        hit = next(i for i in resp.get_json()['data'] if i['code'] == 'XCOVSEX')
        assert hit['asset_type'] == 'portfolio'
        # 无市场实体：market/venue 空串（#1286 约定）
        assert hit['market'] == ''
        assert hit['venue'] == ''
        assert hit['extra']['platform'] == 'TIANTIAN'

    def test_manager_hit_with_prefix(self, client, db):
        _seed(db)
        resp = client.get('/api/search/assets/', query_string={'q': '张坤'})
        hit = next(i for i in resp.get_json()['data'] if i['code'] == 'MGR_abc123def456')
        assert hit['asset_type'] == 'manager'
        assert hit['market'] == ''
        assert hit['extra']['company'] == '易方达基金'

    def test_manager_hit_by_prefixed_code(self, client, db):
        """粘贴带 MGR_ 前缀的码（watchlist.symbol 形态）也要命中，输出 code 仍为 `MGR_<mgr_code>`。

        前缀的剥除走 `common.manager_symbol`（#4060 单一实现），本处只钉契约不钉实现。
        """
        _seed(db)
        for q in ('MGR_abc123def456', 'MGR_ABC123DEF456'):
            resp = client.get('/api/search/assets/', query_string={'q': q})
            hit = next(i for i in resp.get_json()['data'] if i['asset_type'] == 'manager')
            assert hit['code'] == 'MGR_abc123def456'
            assert hit['name'] == '张坤'

    def test_single_source_failure_does_not_block(self, client, db, monkeypatch):
        """单源抛错不阻断其他品种（Partial failure 容忍）。"""
        _seed(db)
        import app.services.asset.asset_search as mod

        def _boom(db, q):
            raise RuntimeError('boom')

        original = mod.SEARCH_PROVIDERS[0]
        mod.SEARCH_PROVIDERS[0] = _boom
        try:
            resp = client.get('/api/search/assets/', query_string={'q': '110011'})
            assert resp.status_code == 200
            assert any(i['code'] == '110011' for i in resp.get_json()['data'])
        finally:
            mod.SEARCH_PROVIDERS[0] = original


class TestIndexSearchRelevance:
    """指数结果相关性定档（#3817）。

    背景：名录 ~4.2k 条、同名前缀高度重复（「银行」75 条、「医药」76 条），
    原先 `ORDER BY is_core, core_rank, index_code` + LIMIT 10 等于「按代码序取前 10」——
    用户真正想找的那只经常排在第 11 位之后，界面上**永远看不到**。
    """

    @staticmethod
    def _index_hits(client, q: str, page=None):
        params = {'q': q} if page is None else {'q': q, 'page': page}
        data = client.get('/api/search/assets/', query_string=params).get_json()['data']
        return [i for i in data if i['asset_type'] == 'index']

    def test_exact_name_ranks_before_code_order(self, client, db):
        """名称完全相等优先于「代码更小」：搜「银行」先给名字就叫「银行」的那只。"""
        db.add_all(
            [
                IndexCatalog(index_code='000001', name='银行ETF联接', exchange='SH', source='sina'),
                IndexCatalog(index_code='999999', name='银行', exchange='CSI', source='csindex'),
            ]
        )
        db.commit()
        assert [i['code'] for i in self._index_hits(client, '银行')][:2] == ['CSI999999', 'SH000001']

    def test_prefix_ranks_before_contains(self, client, db):
        """名称前缀优先于名称包含：同一档内才轮到核心白名单与代码序。"""
        db.add_all(
            [
                IndexCatalog(index_code='000002', name='中证银行主题指数', exchange='SH', source='sina'),
                IndexCatalog(index_code='999998', name='银行优选', exchange='CSI', source='csindex'),
            ]
        )
        db.commit()
        assert [i['code'] for i in self._index_hits(client, '银行')][:2] == ['CSI999998', 'SH000002']

    def test_exact_code_ranks_above_contains(self, client, db):
        """粘贴代码应命中第一档，不被「名字里带同样片段」的标的挤下去。"""
        db.add_all(
            [
                IndexCatalog(index_code='999996', name='000300 增强', exchange='CSI', source='csindex'),
                IndexCatalog(index_code='000300', name='沪深300', exchange='SH', source='sina'),
            ]
        )
        db.commit()
        codes = [i['code'] for i in self._index_hits(client, '000300')]
        # 裸码 000300 完全相等 → 第 1 档；'000300 增强' 只是名称包含 → 第 4 档
        assert codes[0] == 'SH000300'
        assert 'CSI999996' in codes and codes.index('SH000300') < codes.index('CSI999996')

    def test_core_whitelist_only_breaks_ties_within_same_rank(self, client, db):
        """核心白名单只做同档加权：不能让「包含」的核心指数压过「前缀」命中的普通指数。"""
        db.add_all(
            [
                IndexCatalog(
                    index_code='000004', name='中证银行主题', exchange='SH', source='sina', is_core=True, core_rank=1
                ),
                IndexCatalog(index_code='999997', name='银行精选', exchange='CSI', source='csindex'),
            ]
        )
        db.commit()
        assert [i['code'] for i in self._index_hits(client, '银行')][:2] == ['CSI999997', 'SH000004']

    def test_index_provider_limit_is_not_ten(self, client, db):
        """指数源上限高于其它品种的 10 条（#3817）：40 条同前缀指数应回满 30 条。"""
        db.add_all(
            [
                IndexCatalog(index_code=f'93{i:04d}', name=f'测试行业{i}指数', exchange='CSI', source='csindex')
                for i in range(40)
            ]
        )
        db.commit()
        hits = self._index_hits(client, '测试行业')
        assert len(hits) == 30
        # 其它品种仍是 10 条：同名证券只回 10 条（防止「只改指数」被顺手改成全局放开）
        db.add_all(
            [Security(symbol=f'SH60{i:04d}', name=f'测试行业{i}股份', market='CN_A', type='stock') for i in range(40)]
        )
        db.commit()
        stock_hits = [
            i
            for i in client.get('/api/search/assets/', query_string={'q': '测试行业'}).get_json()['data']
            if i['asset_type'] == 'stock'
        ]
        assert len(stock_hits) == 10

    def test_overseas_index_namespace(self, client, db):
        """境外指数（#3851）：名录 `exchange='HK'` → 返回码 `HKHSI`、market='HK'、venue 空串。

        三者必须与 `index_quote.index_daily_candidates`（`HKHSI` → `HSI.HK`）和
        `index_daily` 的后缀同口径，否则「搜得到却加不进/没行情」。
        """
        db.add_all(
            [
                IndexCatalog(index_code='HSI', name='恒生指数', exchange='HK', source='overseas'),
                IndexCatalog(index_code='N225', name='日经225', exchange='JP', source='overseas'),
            ]
        )
        db.commit()

        hits = {i['code']: i for i in self._index_hits(client, '恒生')}
        assert hits['HKHSI']['market'] == 'HK'
        assert hits['HKHSI']['venue'] == ''
        # 直接粘贴带前缀的码也要命中（前缀码拼接口径）
        assert [i['code'] for i in self._index_hits(client, 'JPN225')] == ['JPN225']

    def test_whitespace_compact_match_still_ranks(self, client, db):
        """带空格查询（「万得全 A」）与库内名（「万得全A」）去空白后等同，仍落在第一档。"""
        db.add_all(
            [
                IndexCatalog(index_code='000005', name='万得全A增强', exchange='SH', source='sina'),
                IndexCatalog(index_code='881001', name='万得全A', exchange=None, source='wind', publisher='WIND'),
            ]
        )
        db.commit()
        hits = self._index_hits(client, '万得全 A')
        assert [i['code'] for i in hits][:2] == ['881001', 'SH000005']

    def test_page_two_reaches_items_after_thirty(self, client, db):
        """第 31 条起不可达（#3817 原文）已修：`page=2` 拿到的是第 31~40 条，不重复不遗漏。"""
        db.add_all(
            [
                IndexCatalog(index_code=f'93{i:04d}', name=f'测试行业{i}指数', exchange='CSI', source='csindex')
                for i in range(45)
            ]
        )
        db.commit()
        p1 = [i['code'] for i in self._index_hits(client, '测试行业')]
        p2 = [i['code'] for i in self._index_hits(client, '测试行业', page=2)]
        assert len(p1) == 30 and len(p2) == 15
        assert not (set(p1) & set(p2)), '翻页不得重复（候选全量取回再切片，名次不随页变）'
        assert len(set(p1) | set(p2)) == 45

    def test_page_beyond_end_is_empty_not_error(self, client, db):
        db.add(IndexCatalog(index_code='939999', name='测试行业唯一', exchange='CSI', source='csindex'))
        db.commit()
        assert self._index_hits(client, '测试行业', page=9) == []

    def test_bad_page_value_falls_back_to_first_page(self, client, db):
        db.add(IndexCatalog(index_code='939998', name='测试行业唯一', exchange='CSI', source='csindex'))
        db.commit()
        assert len(self._index_hits(client, '测试行业', page='abc')) == 1
        assert len(self._index_hits(client, '测试行业', page=0)) == 1

    def test_page_does_not_leak_into_other_providers(self, client, db):
        """`page=2` 只切指数：同名证券第 2 页仍只回 10 条（不为了分页改 8 个 Provider 签名）。"""
        db.add_all(
            [Security(symbol=f'SH60{i:04d}', name=f'测试行业{i}股份', market='CN_A', type='stock') for i in range(25)]
        )
        db.commit()
        data = client.get('/api/search/assets/', query_string={'q': '测试行业', 'page': 2}).get_json()['data']
        assert len([i for i in data if i['asset_type'] == 'stock']) == 10


class TestBankWealthSearch:
    """银行理财搜索（#931 / D121）：code=理财登记编码，产品名可搜。"""

    def _seed(self, db, *, family_id: int = 1):
        db.add(
            Position(
                symbol='Z7001234ABCD',
                name='朝朝宝',
                asset_type='bank_wealth',
                valuation_mode='balance',
                family_id=family_id,
            )
        )
        # 同名不同期：编码不同 ⇒ 两条持仓（D121 明确不做名称合并）
        db.add(
            Position(
                symbol='Z7005678WXYZ',
                name='朝朝宝',
                asset_type='bank_wealth',
                valuation_mode='balance',
                family_id=family_id,
            )
        )
        # 干扰项：非银行理财持仓，名字里带同样的字
        db.add(Fund(fund_code='110011', name='朝朝宝增强混合'))
        db.commit()

    @staticmethod
    def _hits(client, q):
        resp = client.get('/api/search/assets/', query_string={'q': q})
        return [i for i in resp.get_json()['data'] if i['asset_type'] == 'bank_wealth']

    def test_hit_by_product_name(self, client, db):
        """按产品名搜到，返回的 code 是登记编码而不是产品名。"""
        self._seed(db)
        hits = self._hits(client, '朝朝宝')
        assert {h['code'] for h in hits} == {'Z7001234ABCD', 'Z7005678WXYZ'}
        assert all(h['name'] == '朝朝宝' for h in hits)
        # 无市场实体：market/venue 空串（NO_VENUE 约定）
        assert all(h['market'] == '' and h['venue'] == '' for h in hits)

    def test_hit_by_registration_code_segment(self, client, db):
        """粘贴登记编码片段也要命中——用户手上有的就是这个码。"""
        self._seed(db)
        hits = self._hits(client, 'Z7001234')
        assert [h['code'] for h in hits] == ['Z7001234ABCD']

    def test_does_not_rewrite_other_sources(self, client, db):
        """新源不得改写别的源的结果：同名基金仍以 fund 身份返回。"""
        self._seed(db)
        data = client.get('/api/search/assets/', query_string={'q': '朝朝宝'}).get_json()['data']
        fund_hit = next(i for i in data if i['code'] == '110011')
        assert fund_hit['asset_type'] == 'fund'

    def test_family_scope(self, client, db):
        """别的家庭录的产品不出现在自己的搜索结果里。"""
        self._seed(db, family_id=2)
        assert self._hits(client, '朝朝宝') == []
