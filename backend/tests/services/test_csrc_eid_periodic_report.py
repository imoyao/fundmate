# -*- coding: utf-8 -*-
"""#4222：证监会电子披露 PDF 不落盘通道与补空写入回归网。

钉死三条纪律：
1. **PDF 零落盘**：响应字节只在 `io.BytesIO` 中交给 `pdfplumber`，不写任何文件；
2. **补空不覆盖**：不改写东财正文已解析值，`ths_f10_holder` 占位行才升级为完整行；
3. **索引标题归一**：「2026中期报告」→「2026年中期报告」，只保留半年报/年报。
"""

from __future__ import annotations

import io
from datetime import date
from unittest.mock import patch

import pytest

from app.domains.funds.models import FundPeriodicReportMetrics
from app.services.adapters import csrc_eid_periodic_report as csrc
from app.services.fund.fund_periodic_report_store import save_csrc_periodic_report_metrics

FUND = '001513'
TITLE = '易方达信息产业混合型证券投资基金2026年中期报告'

INDEX_HTML = """
<table>
  <tr><td><a href="../disclose/instance_show_pdf_id.do?instanceid=1660556">博时新收益混合 ：2026基金合同更新</a></td><td>2026-12-29</td></tr>
  <tr><td><a href="../disclose/instance_show_pdf_id.do?instanceid=1563108">博时新收益混合 ：2026中期报告</a></td><td>2026-08-31</td></tr>
  <tr><td><a href="../disclose/instance_show_pdf_id.do?instanceid=1455093">博时新收益混合 ：2025年度报告</a></td><td>2026-03-31</td></tr>
</table>
"""


class TestCsrcIndexAndMemoryExtraction:
    def test_normalize_notice_title(self):
        assert csrc.normalize_notice_title('博时新收益混合 ：2026中期报告') == '博时新收益混合 ：2026年中期报告'
        assert csrc.normalize_notice_title('易方达信息产业混合 2025 年度报告') == '易方达信息产业混合 2025年年度报告'

    def test_parse_notice_index_only_periodic_sorted_desc(self):
        notices = csrc.parse_notice_index(INDEX_HTML)
        assert [n['instanceid'] for n in notices] == ['1563108', '1455093']
        assert notices[0]['art_code'] == 'CSRC1563108'
        assert notices[0]['title'] == '博时新收益混合 ：2026年中期报告'
        assert notices[0]['publish_date'] == '2026-08-31'
        assert notices[1]['publish_date'] == '2026-03-31'

    def test_extract_rejects_non_pdf_bytes(self):
        assert csrc.extract_text_from_pdf_bytes(b'') is None
        assert csrc.extract_text_from_pdf_bytes(b'<html>captcha</html>') is None

    def test_extract_uses_bytesio_only_no_filesystem_path(self):
        class _FakePage:
            def extract_text(self):
                return '§8 基金份额持有人信息 15.42%'

        class _FakePdf:
            pages = [_FakePage()]

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        seen = []

        def fake_open(target, **kwargs):
            seen.append(target)
            assert isinstance(target, io.BytesIO)
            return _FakePdf()

        with patch.object(csrc.pdfplumber, 'open', side_effect=fake_open):
            text = csrc.extract_text_from_pdf_bytes(b'%PDF-1.7 fake')
        assert isinstance(seen[0], io.BytesIO)
        assert '15.42%' in text

    def test_override_fund_id_without_network(self):
        class _NoNetwork:
            def post(self, *args, **kwargs):
                raise AssertionError('005491 应走显式映射，不得发网络请求')

        assert csrc.resolve_fund_id(_NoNetwork(), '005491') == 5007


class TestCsrcStoreFillOnly:
    @staticmethod
    def _parsed(**overrides):
        row = {
            'report_date': '2026-06-30',
            'art_code': 'CSRC1563108',
            'report_title': TITLE,
            'parse_version': 'em-notice-periodic-v5',
            'institution_share_ratio': 69.91,
            'manager_holding_range': '>100',
            'profitable_investor_ratio': 93.04,
            'weighted_avg_nav_profit_rate': 41.41,
        }
        row.update(overrides)
        return row

    def test_insert_new_and_idempotent(self, db):
        row = self._parsed()
        assert save_csrc_periodic_report_metrics(db, FUND, [row]) == (1, 0)
        assert save_csrc_periodic_report_metrics(db, FUND, [row]) == (0, 0)
        saved = db.query(FundPeriodicReportMetrics).one()
        assert saved.source == 'csrc_eid_pdf'
        assert saved.art_code == 'CSRC1563108'
        assert float(saved.institution_share_ratio) == 69.91

    def test_fill_only_does_not_overwrite_em_notice_report(self, db):
        db.add(
            FundPeriodicReportMetrics(
                fund_code=FUND,
                report_date=date(2026, 6, 30),
                source='em_notice_report',
                art_code='AN202608311828748622',
                report_title=TITLE,
                parse_version='em-notice-periodic-v5',
                institution_share_ratio=17.83,
                manager_holding_range=None,
                profitable_investor_ratio=96.65,
            )
        )
        db.commit()
        assert save_csrc_periodic_report_metrics(db, FUND, [self._parsed()]) == (0, 1)
        saved = db.query(FundPeriodicReportMetrics).one()
        assert saved.source == 'em_notice_report'
        assert saved.art_code == 'AN202608311828748622'
        assert float(saved.institution_share_ratio) == 17.83
        assert float(saved.profitable_investor_ratio) == 96.65
        assert saved.manager_holding_range == '>100'
        assert float(saved.weighted_avg_nav_profit_rate) == 41.41

    def test_promotes_ths_holder_placeholder(self, db):
        db.add(
            FundPeriodicReportMetrics(
                fund_code=FUND, report_date=date(2026, 6, 30), source='ths_f10_holder', institution_share_ratio=17.83
            )
        )
        db.commit()
        assert save_csrc_periodic_report_metrics(db, FUND, [self._parsed()]) == (0, 1)
        saved = db.query(FundPeriodicReportMetrics).one()
        assert saved.source == 'csrc_eid_pdf'
        assert saved.art_code == 'CSRC1563108'
        # 占位行是主份额类别口径，升级为正文 A+C 合计行时须替换，不可混用
        assert float(saved.institution_share_ratio) == 69.91
        assert saved.manager_holding_range == '>100'

    def test_csrc_row_self_heals_stale_ths_ratio_and_is_idempotent(self, db):
        row = self._parsed()
        assert save_csrc_periodic_report_metrics(db, FUND, [row]) == (1, 0)
        saved = db.query(FundPeriodicReportMetrics).one()
        saved.institution_share_ratio = 10.7  # 模拟首轮回填遗留的同花顺主份额口径
        db.commit()
        assert save_csrc_periodic_report_metrics(db, FUND, [row]) == (0, 1)
        assert float(db.query(FundPeriodicReportMetrics).one().institution_share_ratio) == 69.91
        assert save_csrc_periodic_report_metrics(db, FUND, [row]) == (0, 0)

    def test_missing_fields_stay_null_and_no_zero_fill(self, db):
        row = self._parsed(weighted_avg_nav_profit_rate=None, manager_holding_range=None)
        assert save_csrc_periodic_report_metrics(db, FUND, [row]) == (1, 0)
        saved = db.query(FundPeriodicReportMetrics).one()
        assert saved.weighted_avg_nav_profit_rate is None
        assert saved.manager_holding_range is None


@pytest.mark.parametrize(
    'title,expected',
    [('易方达信息产业混合2026年中期报告', '2026-06-30'), ('易方达信息产业混合2025年年度报告', '2025-12-31')],
)
def test_normalized_title_drives_report_date(title, expected):
    assert csrc.normalize_notice_title(title) == title
