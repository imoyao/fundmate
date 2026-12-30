# -*- coding: utf-8 -*-
"""下修历史**回填覆盖**标记（#1875）：把「未回填」与「确无下修」分开。

背景：明细表（``convertible_bond_adjust_logs``）里「空集」有两种完全不同的含义：
job 没抓过这只债（**未回填**），或抓过、源侧答复「暂无数据」（**确无下修**）。
D68 把这条列为已知限制（前端都是「—」）。#1875 给每只目标写一行结论
（``convertible_bond_adjust_coverages``），读侧 ``bond-profile`` 的
``adjust.coverage`` 才分得开。

本文件钉住四件事：
1. 四种结论各写一行（with_records / no_records / no_adjust / failed）；
2. **非转债目标（not_bond）不写**——它不归本 job 管，没有「抓过没有」可言；
3. 幂等：重复跑不长重复行，覆盖式更新；
4. **没有这一行 = 未回填**（读侧据此渲染「下修明细待补」而不是「无下修」）。
"""

from app.domains.securities.models import ConvertibleBondAdjustCoverage, ConvertibleBondAdjustLog
from app.services.adapters.jsl_bond_adjust_adapter import parse_adjust_logs
from app.services.bond.bond_adjust_coverage import (
    STATUS_FAILED,
    STATUS_NO_ADJUST,
    STATUS_NO_RECORDS,
    STATUS_WITH_RECORDS,
    record_coverage,
)
from app.services.sync.jobs.bond_adjust_log_job import BondAdjustLogSyncJob

#: 已生效下修（真实样本 128013 洪涛转债的一次）
REAL_HTML_128013 = (
    '<table class="tablesorter" style="width:440px;"><thead><tr><th>转债名称</th>'
    '<th>股东大会日</th><th>下修前<br>转股价</th><th>下修后<br>转股价</th>'
    '<th>新转股价<br>生效日期</th><th>下修底价</th></tr></thead><tbody>'
    '<tr><td>洪涛转债</td><td>2021-02-23</td><td>3.100</td><td>2.320</td><td>2021-02-24</td><td>2.320</td></tr>'
    '</tbody></table>'
)
#: 只有合并行（无已生效下修）
REAL_HTML_NOT_PASSED_ONLY = (
    '<table class="tablesorter" style="width:440px;"><thead><tr><th>转债名称</th>'
    '<th>股东大会日</th><th>下修前<br>转股价</th><th>下修后<br>转股价</th>'
    '<th>新转股价<br>生效日期</th><th>下修底价</th></tr></thead><tbody>'
    '<tr><td>天路转债</td><td>2022-05-31</td><td colspan="4" style="text-align:center">股东大会未通过</td></tr>'
    '</tbody></table>'
)
EMPTY_BODY = '暂无数据'


class _FakeAdapter:
    def __init__(self, rows_by_code=None, fail=()):
        self.rows_by_code = rows_by_code or {}
        self.fail = set(fail)

    def fetch_adjust_logs(self, bond_code):
        if bond_code in self.fail:
            raise RuntimeError('HTTP 403')
        return parse_adjust_logs(self.rows_by_code.get(bond_code, EMPTY_BODY))


def _coverage(db, symbol):
    return db.query(ConvertibleBondAdjustCoverage).filter_by(symbol=symbol).first()


# ── 四种结论各写一行 ──


def test_job_writes_with_records_coverage(db):
    """有已生效下修 ⇒ coverage=with_records + detail_rows 数出落库行数。"""
    adapter = _FakeAdapter({'128013': REAL_HTML_128013})
    BondAdjustLogSyncJob(adapter, db).run(targets=['SZ128013'])

    cov = _coverage(db, 'SZ128013')
    assert cov is not None
    assert cov.status == STATUS_WITH_RECORDS
    assert cov.detail_rows == 1
    assert cov.bond_code == '128013'
    assert cov.checked_at is not None


def test_job_writes_no_records_coverage(db):
    """源侧「暂无数据」⇒ coverage=no_records（**确无下修**，不是未回填）。"""
    adapter = _FakeAdapter({})
    BondAdjustLogSyncJob(adapter, db).run(targets=['SH113050'])

    cov = _coverage(db, 'SH113050')
    assert cov is not None
    assert cov.status == STATUS_NO_RECORDS
    assert db.query(ConvertibleBondAdjustLog).count() == 0


def test_job_writes_no_adjust_coverage(db):
    """源侧有行但无已生效 ⇒ coverage=no_adjust（与 no_records 分开，但**都**是确无下修）。"""
    adapter = _FakeAdapter({'110060': REAL_HTML_NOT_PASSED_ONLY})
    BondAdjustLogSyncJob(adapter, db).run(targets=['SH110060'])

    cov = _coverage(db, 'SH110060')
    assert cov is not None
    assert cov.status == STATUS_NO_ADJUST
    assert cov.detail_rows is None


def test_job_writes_failed_coverage(db):
    """抓取失败 ⇒ coverage=failed（结论不可信，**不是**「确无下修」）。"""
    adapter = _FakeAdapter({'110077': REAL_HTML_128013}, fail=('110077',))
    BondAdjustLogSyncJob(adapter, db).run(targets=['SH110077'])

    cov = _coverage(db, 'SH110077')
    assert cov is not None
    assert cov.status == STATUS_FAILED


# ── 非转债目标不写 ──


def test_not_bond_targets_do_not_write_coverage(db):
    """股票 / ETF 不是转债：不写覆盖标记（没抓过也没有「抓过没有」可言）。"""
    adapter = _FakeAdapter({'128013': REAL_HTML_128013})
    BondAdjustLogSyncJob(adapter, db).run(targets=['SH600519', 'SZ159915', 'SZ128013'])

    assert db.query(ConvertibleBondAdjustCoverage).count() == 1
    assert _coverage(db, 'SZ128013') is not None


# ── 幂等 / 覆盖 ──


def test_coverage_idempotent_and_overwrites(db):
    """重复跑不长重复行；结论变了（no_records → with_records）覆盖同一行。"""
    BondAdjustLogSyncJob(_FakeAdapter({}), db).run(targets=['SZ128013'])
    assert _coverage(db, 'SZ128013').status == STATUS_NO_RECORDS

    BondAdjustLogSyncJob(_FakeAdapter({'128013': REAL_HTML_128013}), db).run(targets=['SZ128013'])

    assert db.query(ConvertibleBondAdjustCoverage).count() == 1
    cov = _coverage(db, 'SZ128013')
    assert cov.status == STATUS_WITH_RECORDS
    assert cov.detail_rows == 1


def test_no_coverage_row_means_not_backfilled(db):
    """**没有这一行 = 未回填**——读侧据此把「未回填」与「确无下修」分开。

    跑一轮（种上 no_records 结论）后，另一只没跑过的债仍然没有行。
    """
    BondAdjustLogSyncJob(_FakeAdapter({}), db).run(targets=['SH113050'])

    assert _coverage(db, 'SH113050') is not None  # 抓过 → 确无下修
    assert _coverage(db, 'SH000001') is None  # 没抓过 → 未回填


def test_record_coverage_direct_is_idempotent(db):
    """直接调记录函数两次：只留一行，值以最后一次为准。"""
    record_coverage(db, 'SH113050', STATUS_NO_RECORDS, bond_code='113050')
    db.commit()
    record_coverage(db, 'SH113050', STATUS_WITH_RECORDS, bond_code='113050', detail_rows=3)
    db.commit()

    assert db.query(ConvertibleBondAdjustCoverage).count() == 1
    cov = _coverage(db, 'SH113050')
    assert cov.status == STATUS_WITH_RECORDS
    assert cov.detail_rows == 3
