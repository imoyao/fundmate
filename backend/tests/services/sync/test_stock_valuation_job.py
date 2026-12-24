# -*- coding: utf-8 -*-
"""测试 StockValuationSyncJob（#4035）：目标池过滤 / 覆盖式 upsert / 降级。"""

from app.domains.stocks.models import StockValuation
from app.services.sync.jobs import stock_valuation_job as job_mod
from app.services.sync.jobs.stock_valuation_job import StockValuationSyncJob


def _row(code='600519.SH', day='2026-12-24', pe=23.26, pb=8.03, pe_pct=43.52, pb_pct=31.30):
    return {
        'wind_code': code,
        'name': '贵州茅台',
        'date': day,
        'pe': pe,
        'pb': pb,
        'pe_percentile': pe_pct,
        'pb_percentile': pb_pct,
        'window': '5y',
        'source': 'wind_stock_valuation',
    }


def _stub_adapter(monkeypatch, rows=None, available=True, error=None):
    """模块级 adapter 直连 Wind（生产传 NullAdapter 占位），故 monkeypatch 模块级函数。"""
    calls = []
    monkeypatch.setattr(job_mod.adapter, 'is_available', lambda: available)

    def _fetch(codes):
        calls.append(list(codes))
        if error:
            raise error
        return [r for r in (rows or []) if r['wind_code'] in codes]

    monkeypatch.setattr(job_mod.adapter, 'fetch_stock_valuations', _fetch)
    return calls


def test_wind_codes_filters_non_stock(db):
    """目标池只保留 A 股股票，剔除 ETF / 可转债 / 非 A 股形态。"""
    job = StockValuationSyncJob(None, db)
    codes = job._wind_codes(['SH600519', 'SZ000568', 'SH510050', 'SZ159915', 'SH110011', 'BAD'])
    assert codes == ['600519.SH', '000568.SZ']


def test_stock_valuation_job_upsert_and_idempotent(db, monkeypatch):
    calls = _stub_adapter(monkeypatch, [_row()])
    job = StockValuationSyncJob(None, db)
    result = job.run(targets=['SH600519'])
    assert result['status'] == 'success'
    assert calls == [['600519.SH']]
    rows = db.query(StockValuation).all()
    assert len(rows) == 1
    assert float(rows[0].pe) == 23.26
    assert float(rows[0].pb) == 8.03
    assert float(rows[0].pe_percentile) == 43.52
    assert float(rows[0].pb_percentile) == 31.30
    assert rows[0].source == 'wind_stock_valuation'
    assert rows[0].window == '5y'

    # 同日重跑：覆盖式 upsert 不重复插入（每次 run 新建实例，SyncJob 单次执行后转终态）
    StockValuationSyncJob(None, db).run(targets=['SH600519'])
    assert db.query(StockValuation).count() == 1

    # 新交易日插入第二行
    _stub_adapter(monkeypatch, [_row(day='2026-12-25', pe=24.0)])
    StockValuationSyncJob(None, db).run(targets=['SH600519'])
    assert db.query(StockValuation).count() == 2


def test_stock_valuation_job_does_not_overwrite_with_none(db, monkeypatch):
    """上游某字段缺失（None）不抹掉上一轮已落库的值。"""
    _stub_adapter(monkeypatch, [_row(pe_pct=43.52)])
    StockValuationSyncJob(None, db).run(targets=['SH600519'])
    _stub_adapter(monkeypatch, [_row(pe_pct=None)])
    StockValuationSyncJob(None, db).run(targets=['SH600519'])
    row = db.query(StockValuation).one()
    assert float(row.pe_percentile) == 43.52


def test_stock_valuation_job_degraded_sources(db, monkeypatch):
    """数据源未配置 / 上游异常诚实记 FAILED（不假绿、不写 0）；空池合法 SUCCESS。"""
    _stub_adapter(monkeypatch, available=False)
    assert StockValuationSyncJob(None, db).run(targets=['SH600519'])['status'] == 'failed'
    assert db.query(StockValuation).count() == 0

    _stub_adapter(monkeypatch, error=RuntimeError('upstream down'))
    assert StockValuationSyncJob(None, db).run(targets=['SH600519'])['status'] == 'failed'
    assert db.query(StockValuation).count() == 0

    # 只有 ETF：过滤后无 Wind 代码 → 不请求上游，合法空 SUCCESS
    calls = _stub_adapter(monkeypatch, [_row()])
    assert StockValuationSyncJob(None, db).run(targets=['SH510050'])['status'] == 'success'
    assert calls == []
    assert db.query(StockValuation).count() == 0
