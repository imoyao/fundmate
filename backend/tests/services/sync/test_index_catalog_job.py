# -*- coding: utf-8 -*-
"""测试 IndexCatalogSyncJob：三源合并名录全量重建 + 注册表登记（#1286/#1365）。"""

from unittest.mock import MagicMock

import pytest

from app.core.db_factory import DATA_DOMAIN_REGISTRY
from app.domains.indices.models import IndexAlias, IndexCatalog
from app.services.sync.jobs.index_catalog_job import (
    OVERSEAS_INDEX_CATALOG,
    WIND_INDEX_CATALOG_PAIRS,
    IndexCatalogSyncJob,
)


def test_index_catalog_registered_as_market():
    assert DATA_DOMAIN_REGISTRY.get('index_catalog') == 'market'


def test_index_aliases_registered_as_market():
    assert DATA_DOMAIN_REGISTRY.get('index_aliases') == 'market'


SINA_ROWS = [{'index_code': '000300', 'name': '沪深300', 'exchange': 'SH', 'source': 'sina'}]
CSI_ROWS = [
    {'index_code': '930950', 'name': '中证偏股基金指数', 'exchange': 'CSI', 'source': 'csindex'},
    {'index_code': '932000', 'name': '中证2000', 'exchange': 'CSI', 'source': 'csindex'},
]
CNI_ROWS = [
    {'index_code': '399317', 'name': '国证A指', 'exchange': 'CNI', 'source': 'cni'},
    {'index_code': '399303', 'name': '国证2000', 'exchange': 'CNI', 'source': 'cni'},
]


class TestIndexCatalogSyncJob:
    @pytest.fixture
    def job(self, db):
        adapter = MagicMock()
        adapter.fetch_index_catalog.return_value = []
        adapter.fetch_index_catalog_csindex.return_value = []
        adapter.fetch_index_catalog_cni.return_value = []
        return IndexCatalogSyncJob(adapter, db)

    def test_three_source_merge(self, job, db):
        """三源合并：sina/中证/国证条目全部入库。
        风指数(18 条)通过 WIND_INDEX_CATALOG_PAIRS 追加，合计 = 5 + 18 = 23。
        """
        job.adapter.fetch_index_catalog.return_value = SINA_ROWS
        job.adapter.fetch_index_catalog_csindex.return_value = CSI_ROWS
        job.adapter.fetch_index_catalog_cni.return_value = CNI_ROWS

        result = job.run(full_sync=True, targets=['__full__'])
        assert result['status'] == 'success'
        # 5 源行 (SINA 1 + CSI 2 + CNI 2) + 万得静态 + 境外静态（#3851）
        expected = 5 + len(WIND_INDEX_CATALOG_PAIRS) + len(OVERSEAS_INDEX_CATALOG)
        assert db.query(IndexCatalog).count() == expected
        csi = db.query(IndexCatalog).filter_by(index_code='930950').one()
        assert csi.exchange == 'CSI'
        assert csi.source == 'csindex'
        # 境外指数静态行（#3851）：exchange 即市场命名空间，搜索码 = 前缀 + index_code
        hsi = db.query(IndexCatalog).filter_by(index_code='HSI').one()
        assert (hsi.exchange, hsi.source) == ('HK', 'overseas')

    def test_priority_sina_over_csi(self, job, db):
        """去重优先级：同代码时保留先到源（sina > csindex > cni）。"""
        job.adapter.fetch_index_catalog.return_value = SINA_ROWS
        job.adapter.fetch_index_catalog_csindex.return_value = [
            {'index_code': '000300', 'name': '沪深300(中证源)', 'exchange': 'CSI', 'source': 'csindex'}
        ]
        job.adapter.fetch_index_catalog_cni.return_value = []

        result = job.run(full_sync=True, targets=['__full__'])
        assert result['status'] == 'success'
        row = db.query(IndexCatalog).filter_by(index_code='000300').one()
        assert row.source == 'sina'
        assert row.exchange == 'SH'

    def test_single_source_failure_does_not_block(self, job, db):
        """单源抛错不阻断其他源（名录覆盖面优先）。
        SINA 失败，剩余 CSI 2 + CNI 2 + WIND 18 = 22。
        """
        job.adapter.fetch_index_catalog.side_effect = RuntimeError('sina down')
        job.adapter.fetch_index_catalog_csindex.return_value = CSI_ROWS
        job.adapter.fetch_index_catalog_cni.return_value = CNI_ROWS

        result = job.run(full_sync=True, targets=['__full__'])
        assert result['status'] == 'success'
        # 4 (CSI 2 + CNI 2) + 万得静态 + 境外静态（#3851）
        assert db.query(IndexCatalog).count() == 4 + len(WIND_INDEX_CATALOG_PAIRS) + len(OVERSEAS_INDEX_CATALOG)

    def test_replace_existing(self, job, db):
        """覆盖式重建：旧名录条目被清除。
        仅提供 SINA 源时，结果 = SINA 1 + WIND 18 = 19 条。
        """
        db.add(IndexCatalog(index_code='000016', name='旧指数', exchange='SH'))
        db.commit()
        job.adapter.fetch_index_catalog.return_value = SINA_ROWS
        job.adapter.fetch_index_catalog_csindex.return_value = []
        job.adapter.fetch_index_catalog_cni.return_value = []

        result = job.run(full_sync=True, targets=['__full__'])
        assert result['status'] == 'success'
        # SINA 1 + 万得静态 + 境外静态（#3851）
        codes = [c.index_code for c in db.query(IndexCatalog).order_by(IndexCatalog.index_code)]
        assert codes[0] == '000300'
        assert len(codes) == 1 + len(WIND_INDEX_CATALOG_PAIRS) + len(OVERSEAS_INDEX_CATALOG)

    def test_rebuild_preserves_core_flags(self, job, db):
        """覆盖式重建必须保留人工策展的 is_core/core_rank（#1365 白名单）。"""
        db.add(IndexCatalog(index_code='000300', name='沪深300', exchange='SH', is_core=True, core_rank=1))
        db.commit()
        job.adapter.fetch_index_catalog.return_value = [
            {'index_code': '000300', 'name': '沪深300', 'exchange': 'SH', 'source': 'sina'},
            {'index_code': '930950', 'name': '中证偏股基金指数', 'exchange': 'CSI', 'source': 'csindex'},
        ]
        job.adapter.fetch_index_catalog_csindex.return_value = []
        job.adapter.fetch_index_catalog_cni.return_value = []

        result = job.run(full_sync=True, targets=['__full__'])
        assert result['status'] == 'success'
        hs = db.query(IndexCatalog).filter_by(index_code='000300').one()
        assert hs.is_core is True and hs.core_rank == 1
        # 新增的非白名单条目默认 False/NULL
        csi = db.query(IndexCatalog).filter_by(index_code='930950').one()
        assert csi.is_core is False and csi.core_rank is None

    def test_all_sources_empty_keeps_existing(self, job, db):
        """三源全空（接口异常）时静默跳过，不清空既有名录。"""
        db.add(IndexCatalog(index_code='000300', name='沪深300', exchange='SH'))
        db.commit()
        result = job.run(full_sync=True, targets=['__full__'])
        assert result['status'] == 'success'
        assert db.query(IndexCatalog).count() == 1

    def test_publisher_backfilled_by_source(self, job, db):
        """编制/发布机构按来源回填（#1425 方案 B）：csindex→CSI、cni→CNI、sina→留空。

        sina 只是行情转发源，无法权威判定发布方（沪深300 若按 SH 前缀写成「上交所」
        即错误），留空 = 前端不展示该维度（可降级，宁缺勿错）。
        """
        job.adapter.fetch_index_catalog.return_value = SINA_ROWS
        job.adapter.fetch_index_catalog_csindex.return_value = CSI_ROWS
        job.adapter.fetch_index_catalog_cni.return_value = CNI_ROWS

        result = job.run(full_sync=True, targets=['__full__'])
        assert result['status'] == 'success'

        csi = db.query(IndexCatalog).filter_by(index_code='930950').one()
        assert csi.publisher == 'CSI'
        cni = db.query(IndexCatalog).filter_by(index_code='399317').one()
        assert cni.publisher == 'CNI'
        sina = db.query(IndexCatalog).filter_by(index_code='000300').one()
        assert sina.publisher is None

    def test_aliases_rebuilt_after_catalog_sync(self, job, db):
        """#3802：名录覆盖式重建后，派生别名必须同批刷新（旧别名不能残留）。"""
        db.add(IndexAlias(index_code='999999', alias='旧指数', normalized_alias='旧指数', alias_kind='derived'))
        db.commit()
        job.adapter.fetch_index_catalog.return_value = [
            {'index_code': '931151', 'name': '光伏产业', 'exchange': 'CSI', 'source': 'csindex'},
        ]
        job.adapter.fetch_index_catalog_csindex.return_value = []
        job.adapter.fetch_index_catalog_cni.return_value = []

        result = job.run(full_sync=True, targets=['__full__'])
        assert result['status'] == 'success'
        db.expire_all()
        assert db.query(IndexAlias).filter_by(index_code='999999').count() == 0
        aliases = {r.normalized_alias for r in db.query(IndexAlias).filter_by(index_code='931151')}
        assert {'光伏产业', '光伏产业指数'} <= aliases
