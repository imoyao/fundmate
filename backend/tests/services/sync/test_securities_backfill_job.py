# -*- coding: utf-8 -*-
"""名录定向补录 job（离线，用假 adapter，不真联网）。

覆盖：补上的写进 securities、查不到的进 stats['failed'] 并保留缺口、
缺口为空时正常结束、已存在的记录走 upsert 更新而不是重复插入。
"""

from app.domains.securities.models import Security
from app.services.adapters import eastmoney_security_lookup as lookup
from app.services.sync.jobs.securities_backfill_job import SecuritiesBackfillJob


class _FakeLookupAdapter:
    """假数据源：按 symbol 回放固定记录 / 失败原因，其余视为「上游没有」。"""

    def __init__(self, mapping, reasons=None):
        self.mapping = mapping
        self.reasons = reasons or {}
        self.asked = []

    def get_name(self):
        return 'fake_lookup'

    def get_version(self):
        return 'fake-v1'

    def lookup_security_by_symbol(self, symbol):
        self.asked.append(symbol)
        return self.mapping.get(symbol), self.reasons.get(symbol)

    def fetch_security_by_symbol(self, symbol):
        """旧契约（其它调用方仍按 Optional 用），与上面同源。"""
        return self.lookup_security_by_symbol(symbol)[0]


def _make_job(db, mapping, reasons=None):
    return SecuritiesBackfillJob(_FakeLookupAdapter(mapping, reasons), db)


class TestBackfillJob:
    def test_name(self, db):
        assert _make_job(db, {}).get_name() == 'securities_backfill'

    def test_writes_found_symbols(self, db):
        job = _make_job(
            db,
            {
                'SH600519': {
                    'symbol': 'SH600519',
                    'name': '贵州茅台',
                    'market': 'CN_A',
                    'type': 'stock',
                    'currency': 'CNY',
                }
            },
        )

        job.run(full_sync=False, targets=['SH600519', 'SH999999'])

        assert db.query(Security).filter_by(symbol='SH600519').count() == 1
        # 查不到的不写库
        assert db.query(Security).filter_by(symbol='SH999999').count() == 0

    def test_unresolved_kept_visible_as_failed(self, db):
        """补上的 1 个 + 查不到的 1 个：分母必须是 2，不能显示成 1/1 全成功。"""
        job = _make_job(
            db,
            {
                'SH600519': {
                    'symbol': 'SH600519',
                    'name': '贵州茅台',
                    'market': 'CN_A',
                    'type': 'stock',
                    'currency': 'CNY',
                }
            },
        )

        result = job.run(full_sync=False, targets=['SH600519', 'SH999999'])

        stats = result['stats']
        assert stats['total'] == 2
        assert stats['success'] == 1
        assert stats['failed'] == 1
        assert stats['errors'][0]['symbol'] == 'SH999999'

    def test_empty_targets_is_not_an_error(self, db):
        """缺口为空是正常态（名录已齐），不是故障。"""
        job = _make_job(db, {})
        result = job.run(full_sync=False, targets=[])
        assert result['stats']['success'] == 0

    def test_link_failure_is_not_reported_as_missing_code(self, db):
        """链路故障不能写成「未上市 / 已退市」（#3627）：文案误导会让人查错方向。

        旧实现把所有 None 统一成一句「名录查不到（未上市 / 已退市 / 代码不存在）」，
        于是「上游根本没连上」在 `sync_logs` 里与「这个代码本来就不存在」一模一样。
        """
        job = _make_job(db, {}, {'SH999999': lookup.UNAVAILABLE})

        result = job.run(full_sync=False, targets=['SH999999'])

        message = result['stats']['errors'][0]['error']
        assert '链路故障' in message, f'链路故障要显性写出来，实际文案 {message!r}'
        assert '未上市' not in message, f'链路故障不得伪装成数据边界，实际文案 {message!r}'

    def test_not_listed_keeps_data_boundary_wording(self, db):
        """上游明确没有（未上市 / 已退市）仍按数据边界记，不要被上面的分流带跑。"""
        job = _make_job(db, {}, {'SH999999': lookup.NOT_LISTED})

        result = job.run(full_sync=False, targets=['SH999999'])

        message = result['stats']['errors'][0]['error']
        assert '未上市' in message, f'上游确认不存在时应保留数据边界文案，实际 {message!r}'

    def test_existing_record_updated_not_duplicated(self, db):
        """upsert 语义（继承自 StockListSyncJob）：名称/品类变化要更新，不能插第二行。"""
        db.add(Security(symbol='SH600519', name='旧名', market='CN_A', type='stock'))
        db.commit()

        job = _make_job(
            db,
            {
                'SH600519': {
                    'symbol': 'SH600519',
                    'name': '贵州茅台',
                    'market': 'CN_A',
                    'type': 'etf',  # 故意改成 etf，验证 type 也会被纠正
                    'currency': 'CNY',
                }
            },
        )
        job.run(full_sync=False, targets=['SH600519'])

        rows = db.query(Security).filter_by(symbol='SH600519').all()
        assert len(rows) == 1
        assert rows[0].name == '贵州茅台'
        assert rows[0].type == 'etf'
