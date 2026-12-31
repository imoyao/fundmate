# -*- coding: utf-8 -*-
"""逐目标抓取失败必须在 stats.errors 留痕（#3600）。

5 个 job 曾用「adapter 把异常吞成 [] + job 把 [] 当跳过」把「上游挂了」和
「本来就没数据」写成同形；本文件钉死两层修复：

1. 每个 job 的部分失败（N=5 / M=3 抛错）⇒ errors 三条、status 仍 success；
2. 合法空（全部「无覆盖」、无异常）⇒ errors == 0，记 skipped_targets；
3. index_constituent 的 csindex 无覆盖 → sina 有数据 ⇒ errors == 0（回退链路）。
"""

from datetime import date

from app.domains.indices.models import IndexConstituent, IndexValuation, IndexValuationBaseline
from app.services.common.job_base import JobStatus
from app.services.sync.jobs.convertible_bond_job import ConvertibleBondSyncJob
from app.services.sync.jobs.index_constituent_job import IndexConstituentSyncJob
from app.services.sync.jobs.index_valuation_job import IndexValuationSyncJob
from app.services.sync.jobs.index_valuation_lg_job import IndexValuationLgSyncJob
from app.services.sync.jobs.manager_tenure_job import ManagerTenureSyncJob

CODES = ['C1', 'C2', 'C3', 'C4', 'C5']
FAIL = {'C1', 'C3', 'C5'}


def _errors(result):
    return result['stats']['errors']


# ── index_constituent ────────────────────────────────────────────────────────


class _ConstAdapter:
    def __init__(self, fail=FAIL, sina_codes=None):
        self.fail = fail
        self.sina_codes = set(sina_codes or [])

    def fetch_index_constituents_csindex(self, code):
        if code in self.fail:
            raise RuntimeError(f'csindex 上游挂了 {code}')
        return []

    def fetch_index_constituents_sina(self, code):
        if code in self.sina_codes:
            return [{'symbol': '000001', 'stock_name': '平银', 'index_name': code}]
        return []


def test_index_constituent_partial_failure(db):
    job = IndexConstituentSyncJob(_ConstAdapter(sina_codes=set(CODES) - FAIL), db)
    result = job.run(full_sync=True, targets=CODES)
    assert result['status'] == JobStatus.SUCCESS.value
    assert len(_errors(result)) == 3
    assert {e['target'] for e in _errors(result)} == FAIL
    assert db.query(IndexConstituent).filter(IndexConstituent.index_code.in_(set(CODES) - FAIL)).count() == 2


def test_index_constituent_all_no_coverage_not_error(db):
    job = IndexConstituentSyncJob(_ConstAdapter(fail=set(), sina_codes=[]), db)
    result = job.run(full_sync=True, targets=CODES)
    assert _errors(result) == []
    assert set(result['stats']['skipped_targets']) == set(CODES)


def test_index_constituent_csindex_empty_sina_has_data_not_error(db):
    """csindex 无覆盖 → sina 有数据，属正常回退，errors 必须为空。"""
    job = IndexConstituentSyncJob(_ConstAdapter(fail=set(), sina_codes={'000001'}), db)
    result = job.run(full_sync=True, targets=['000001'])
    assert _errors(result) == []
    assert db.query(IndexConstituent).filter_by(index_code='000001').count() == 1


# ── index_valuation ──────────────────────────────────────────────────────────


class _ValAdapter:
    def __init__(self, fail=FAIL, data_codes=('C2',)):
        self.fail = fail
        self.data_codes = data_codes

    def fetch_index_valuation_csindex(self, code):
        if code in self.fail:
            raise RuntimeError(f'估值上游挂了 {code}')
        if code in self.data_codes:
            return [{'index_code': code, 'trade_date': date.today(), 'pe_1': 12.0, 'source': 'csindex'}]
        return []


def test_index_valuation_partial_failure(db):
    job = IndexValuationSyncJob(_ValAdapter(), db)
    result = job.run(targets=CODES)
    assert result['status'] == JobStatus.SUCCESS.value
    assert len(_errors(result)) == 3
    assert {e['target'] for e in _errors(result)} == FAIL
    assert db.query(IndexValuation).filter_by(index_code='C2').count() == 1


def test_index_valuation_all_no_file_not_error(db):
    job = IndexValuationSyncJob(_ValAdapter(fail=set(), data_codes=()), db)
    result = job.run(targets=CODES)
    assert _errors(result) == []
    assert set(result['stats']['skipped_targets']) == set(CODES)


# ── index_valuation_lg ───────────────────────────────────────────────────────


class _LgAdapter:
    def __init__(self, fail=FAIL, data_codes=('C4',)):
        self.fail = fail
        self.data_codes = data_codes

    def fetch_index_pe_lg(self, code):
        if code in self.fail:
            raise RuntimeError(f'乐咕上游挂了 {code}')
        if code in self.data_codes:
            return [{'index_code': code, 'trade_date': date.today(), 'pe_ttm': 10.0, 'source': 'lg'}]
        return []


def test_index_valuation_lg_partial_failure(db):
    job = IndexValuationLgSyncJob(_LgAdapter(), db)
    result = job.run(targets=CODES)
    assert result['status'] == JobStatus.SUCCESS.value
    assert len(_errors(result)) == 3
    assert {e['target'] for e in _errors(result)} == FAIL
    assert db.query(IndexValuationBaseline).filter_by(index_code='C4').count() == 1


def test_index_valuation_lg_all_no_coverage_not_error(db):
    job = IndexValuationLgSyncJob(_LgAdapter(fail=set(), data_codes=()), db)
    result = job.run(targets=CODES)
    assert _errors(result) == []
    assert set(result['stats']['skipped_targets']) == set(CODES)


# ── manager_tenure ───────────────────────────────────────────────────────────


class _TenureAdapter:
    def __init__(self, fail=FAIL):
        self.fail = fail

    def get_name(self):
        return 'stub'

    def get_version(self):
        return '0'

    def fetch_tenures(self, code):
        if code in self.fail:
            raise RuntimeError(f'F10 上游挂了 {code}')
        return []


def test_manager_tenure_partial_failure(db):
    job = ManagerTenureSyncJob(_TenureAdapter(), db)
    result = job.run(full_sync=True, targets=CODES)
    assert result['status'] == JobStatus.SUCCESS.value
    assert len(_errors(result)) == 3
    assert {e['target'] for e in _errors(result)} == FAIL
    assert 'unavailable' not in result['stats']


def test_manager_tenure_all_no_tenure_not_error(db):
    job = ManagerTenureSyncJob(_TenureAdapter(fail=set()), db)
    result = job.run(full_sync=True, targets=CODES)
    assert _errors(result) == []
    assert set(result['stats']['skipped_targets']) == set(CODES)


# ── convertible_bond ─────────────────────────────────────────────────────────


class _BondAdapter:
    def __init__(self, fail_sources=('basic',), empty=False):
        self.fail_sources = fail_sources
        self.empty = empty

    @staticmethod
    def _row(code):
        return {'bond_code': code, 'name': code, 'source': 'test'}

    def fetch_convertible_bond_basic(self):
        if 'basic' in self.fail_sources:
            raise RuntimeError('东财 basic 挂了')
        if self.empty:
            return []
        return [self._row('113050')]

    def fetch_convertible_bond_redeem(self):
        if 'redeem' in self.fail_sources:
            raise RuntimeError('集思录 redeem 挂了')
        if 'basic' in self.fail_sources and not self.empty:
            # basic 挂了但 redeem 正常 → 有产出，属部分失败（终态仍 SUCCESS）
            return [self._row('113050')]
        return []

    def fetch_convertible_bond_terms(self):
        if 'terms' in self.fail_sources:
            raise RuntimeError('东财 terms 挂了')
        return []


def test_convertible_bond_source_failure_recorded(db):
    job = ConvertibleBondSyncJob(_BondAdapter(fail_sources=('basic',)), db)
    result = job.run()
    assert result['status'] == JobStatus.SUCCESS.value
    assert len(_errors(result)) == 1
    assert _errors(result)[0]['stage'] == 'convertible_bond_fetch'


def test_convertible_bond_all_sources_fail_recorded_not_skipped(db):
    job = ConvertibleBondSyncJob(_BondAdapter(fail_sources=('basic', 'redeem', 'terms')), db)
    result = job.run()
    assert len(_errors(result)) == 3
    assert 'skipped_targets' not in result['stats'], '全源失败不该同时记合法空'


def test_convertible_bond_all_sources_empty_not_error(db):
    job = ConvertibleBondSyncJob(_BondAdapter(fail_sources=(), empty=True), db)
    result = job.run()
    assert _errors(result) == []
    assert 'convertible_bond_sources' in result['stats'].get('skipped_targets', [])
