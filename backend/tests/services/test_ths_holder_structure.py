# -*- coding: utf-8 -*-
"""#4211 同花顺持有人结构轻通道单测。

钉死四条纪律：
1. **按结构校验**，只认 `var ownerconstr` 的日期→[机构, 个人] 字典，改版即空列表；
2. **报告截止日对齐**，与 `FundPeriodicReportMetrics.report_date` 同口径，不混公告日期；
3. **补空不覆盖**，不改写正文解析值、不碰经理自持/盈利投资者/加权利润率与来源标识；
4. **缺值显式 NULL**，不填 0、不估算；重复调用幂等。
"""

from __future__ import annotations

import pytest

from app.domains.funds.models import FundPeriodicReportMetrics
from app.services.adapters.ths_f10_holder_structure import (
    SOURCE,
    fetch_holder_ratio,
    parse_holder_ratio,
)
from app.services.fund.fund_periodic_report_store import (
    fill_periodic_report_holder_ratio,
    save_periodic_report_metrics,
)

FUND = '001513'

REAL_OWNERCONSTR = (
    'var ownerconstr = {"2026-06-30":["9.13","90.87"],"2025-12-31":["12.96","87.04"],'
    '"2025-06-30":["15.98","84.02"],"2024-12-31":["21.78","78.22"]};'
)

#: 2026-12-30 实测目标池 10 只同花顺最新一期机构/个人占比（与东财 F10 cyrjg 重叠 5 只一致）。
REAL_LATEST = {
    '001513': ('9.13', '90.87'),
    '001217': ('3.84', '96.16'),
    '009402': ('10.09', '89.91'),
    '006567': ('23.75', '76.25'),
    '005491': ('14.49', '85.51'),
    '001044': ('21.18', '78.82'),
    '002095': ('10.70', '89.30'),
    '161725': ('0.78', '99.22'),
    '001856': ('32.08', '67.92'),
    '118001': ('15.42', '84.58'),
}


class TestParseHolderRatio:
    def test_real_ownerconstr_sorted_desc(self):
        html = '<html><script>// 持有人结构\n' + REAL_OWNERCONSTR + '</script></html>'
        rows = parse_holder_ratio(html)
        assert [r['report_date'] for r in rows] == [
            '2026-06-30',
            '2025-12-31',
            '2025-06-30',
            '2024-12-31',
        ]
        assert rows[0]['institution_share_ratio'] == 9.13
        assert rows[0]['retail_share_ratio'] == 90.87

    def test_missing_values_stay_none(self):
        text = 'var ownerconstr = {"2026-06-30":["--","90.87"],"2025-12-31":["12.96"]};'
        rows = parse_holder_ratio(text)
        assert rows == [
            {
                'report_date': '2026-06-30',
                'institution_share_ratio': None,
                'retail_share_ratio': 90.87,
            }
        ]

    @pytest.mark.parametrize('text', ['', 'var other = {};', 'var ownerconstr = {bad json};', 'var ownerconstr = [];'])
    def test_unknown_or_malformed_returns_empty(self, text):
        assert parse_holder_ratio(text) == []

    def test_real_ten_codes_fixture(self):
        for code, (inst, retail) in REAL_LATEST.items():
            text = f'var ownerconstr = {{"2026-06-30":["{inst}","{retail}"]}};'
            rows = parse_holder_ratio(text)
            assert rows[0]['institution_share_ratio'] == float(inst)
            assert rows[0]['retail_share_ratio'] == float(retail)

    def test_fetch_uses_expected_url(self, monkeypatch):
        from app.services.adapters import ths_f10_holder_structure as mod

        seen = {}

        class FakeResp:
            text = REAL_OWNERCONSTR

            def raise_for_status(self):
                return None

        def fake_get(url, headers, timeout):
            seen['url'] = url
            seen['timeout'] = timeout
            return FakeResp()

        monkeypatch.setattr(mod.requests, 'get', fake_get)
        rows = fetch_holder_ratio('001513', timeout=9)
        assert seen['url'] == 'https://fund.10jqka.com.cn/001513/holder.html'
        assert seen['timeout'] == 9
        assert rows[0]['institution_share_ratio'] == 9.13


class TestFillHolderRatio:
    def test_fills_only_missing_ratio_and_keeps_body_fields(self, db):
        save_periodic_report_metrics(
            db,
            FUND,
            [
                {
                    'report_date': '2026-06-30',
                    'institution_share_ratio': None,
                    'retail_share_ratio': None,
                    'manager_holding_range': '10-50万份',
                    'profitable_investor_ratio': 62.3,
                    'weighted_avg_nav_profit_rate': 8.45,
                }
            ],
            commit=True,
        )
        inserted, updated = fill_periodic_report_holder_ratio(
            db,
            FUND,
            [{'report_date': '2026-06-30', 'institution_share_ratio': 9.13, 'retail_share_ratio': 90.87}],
            commit=True,
        )
        assert (inserted, updated) == (0, 1)
        row = db.query(FundPeriodicReportMetrics).filter(FundPeriodicReportMetrics.fund_code == FUND).one()
        assert float(row.institution_share_ratio) == 9.13
        assert float(row.retail_share_ratio) == 90.87
        assert row.manager_holding_range == '10-50万份'
        assert float(row.profitable_investor_ratio) == 62.3
        assert float(row.weighted_avg_nav_profit_rate) == 8.45
        assert row.source == 'em_notice_report'
        assert row.art_code is None

    def test_never_overwrites_existing_body_ratio(self, db):
        save_periodic_report_metrics(
            db,
            FUND,
            [{'report_date': '2026-06-30', 'institution_share_ratio': 8.88, 'retail_share_ratio': 91.12}],
            commit=True,
        )
        inserted, updated = fill_periodic_report_holder_ratio(
            db,
            FUND,
            [{'report_date': '2026-06-30', 'institution_share_ratio': 9.13, 'retail_share_ratio': 90.87}],
            commit=True,
        )
        assert (inserted, updated) == (0, 0)
        row = db.query(FundPeriodicReportMetrics).one()
        assert float(row.institution_share_ratio) == 8.88

    def test_creates_row_only_when_ratio_present_and_idempotent(self, db):
        rows = [{'report_date': '2026-06-30', 'institution_share_ratio': 9.13, 'retail_share_ratio': 90.87}]
        assert fill_periodic_report_holder_ratio(db, FUND, rows, commit=True) == (1, 0)
        assert fill_periodic_report_holder_ratio(db, FUND, rows, commit=True) == (0, 0)
        row = db.query(FundPeriodicReportMetrics).one()
        assert row.source == SOURCE
        assert row.manager_holding_range is None
        assert row.profitable_investor_ratio is None
        assert row.weighted_avg_nav_profit_rate is None
        assert fill_periodic_report_holder_ratio(
            db,
            FUND,
            [{'report_date': '2025-12-31', 'institution_share_ratio': None, 'retail_share_ratio': None}],
            commit=True,
        ) == (0, 0)
