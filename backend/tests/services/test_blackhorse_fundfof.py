# -*- coding: utf-8 -*-
"""#3718 纯函数回归网：年化计算 / 公司名映射 / 任期解析 / 门槛 / 代表作选择。

不联网、不碰库。fake 数据只是**输入夹具**（验算公式与门槛边界），产品代码里
没有任何 mock 行；空输入一律走「无候选」而不是假 0。
"""

from __future__ import annotations

import pytest

from app.services.fundfof import fundfof_manager_tenure as provider
from app.services.manager.representative_fund import pick_representative_fund


class TestCompanyMapping:
    def test_known_alias_and_missing_suffix(self):
        assert provider.normalize_company_name('前海联合') == '前海联合基金'
        assert provider.normalize_company_name('财通资管') == '财通资管'
        assert provider.normalize_company_name('易方达基金') == '易方达基金'
        assert provider.normalize_company_name('中欧基金') == '中欧基金'
        assert provider.normalize_company_name('') == ''

    def test_candidates_are_deduped_and_ordered(self):
        assert provider.company_name_candidates('前海联合') == ['前海联合', '前海联合基金']
        assert provider.company_name_candidates('财通资管') == ['财通资管']
        assert provider.company_name_candidates('') == []

    @pytest.mark.parametrize(
        ('symbol', 'expected'),
        [('110011J.OF', '110011'), ('004901.OF', '004901'), ('005827.OF', '005827'), ('', '')],
    )
    def test_fund_code_normalization(self, symbol, expected):
        assert provider.normalize_fund_code(symbol) == expected


class TestAnnualizedReturn:
    def test_formula_matches_user_calibration(self):
        # RETURN_IN_OFFICE=6.34592515864115 / DAYS_IN_OFFICE=3269 → 约 24.9%，
        # 与张坤 110011J 实测一致；用严格值而非「差不多」钉住口径。
        value = provider.annualized_return(6.34592515864115, 3269)
        assert value is not None
        assert abs(value - 0.2494) < 0.0002

    def test_zero_return_is_zero_not_none(self):
        # 0 是真实结论「不赚不亏」，与「算不出来」必须区分
        assert provider.annualized_return(0.0, 1000) == 0.0

    @pytest.mark.parametrize(
        ('cumulative', 'days'),
        [(None, 1000), (0.1, 0), (0.1, -5), (-1.0, 1000), ('0.1', 1000), (0.1, '1000'), (True, 1000)],
    )
    def test_invalid_inputs_return_none_not_zero(self, cumulative, days):
        assert provider.annualized_return(cumulative, days) is None


class TestTenurePayload:
    def _payload(self, rows):
        return {'success': True, 'message': 'ok', 'data': rows}

    def test_parse_real_shaped_row(self):
        rows = provider.parse_tenure_payload(
            self._payload(
                [
                    {
                        'FUND_SYMBOL': '110011J.OF',
                        'FUND_NAME': '易方达中小盘混合',
                        'BEGIN_DATE': '2012-09-28',
                        'END_DATE': '2021-09-10',
                        'DAYS_IN_OFFICE': 3269,
                        'RETURN_IN_OFFICE': 6.34592515864115,
                    },
                    {
                        'FUND_SYMBOL': '005827.OF',
                        'FUND_NAME': '易方达蓝筹精选',
                        'BEGIN_DATE': '2018-09-05',
                        'END_DATE': None,
                        'DAYS_IN_OFFICE': 2975,
                        'RETURN_IN_OFFICE': 0.3811,
                    },
                ]
            )
        )
        assert len(rows) == 2
        assert rows[0]['fund_code'] == '110011'
        assert rows[0]['is_current'] is False
        assert rows[0]['end_date'] == '2021-09-10'
        assert rows[1]['is_current'] is True
        assert rows[1]['end_date'] is None
        assert abs(rows[0]['annualized_return'] - 0.2494) < 0.0002
        # RETURN_IN_OFFICE=0.3811 是小数，不是 38.11 的百分数
        assert 0 < rows[1]['annualized_return'] < 0.1

    def test_missing_return_is_skipped_not_zero(self):
        rows = provider.parse_tenure_payload(
            self._payload([{'FUND_SYMBOL': '016605.OF', 'DAYS_IN_OFFICE': 215, 'RETURN_IN_OFFICE': None}])
        )
        assert rows == []

    @pytest.mark.parametrize(
        'payload',
        [None, [], {'success': False, 'data': []}, {'success': True, 'data': {}}, {'success': True}],
    )
    def test_bad_payload_degrades_to_empty(self, payload):
        assert provider.parse_tenure_payload(payload) == []

    def test_kill_switch_sends_no_request(self, monkeypatch):
        monkeypatch.setenv('BLACKHORSE_FUNDOF_ENABLED', '0')
        monkeypatch.setattr(
            provider.requests,
            'get',
            lambda *a, **kw: pytest.fail('关停后不得发请求'),
        )
        assert provider.enabled() is False
        assert provider.fetch_manager_tenures('张坤', '易方达基金') == []

    def test_empty_api_result_falls_back_to_second_company_name(self, monkeypatch):
        calls = []

        def fake_get(url, **kwargs):
            calls.append(kwargs['params']['inst_name'])
            payload = (
                {'success': True, 'data': []}
                if kwargs['params']['inst_name'] == '前海联合'
                else {
                    'success': True,
                    'data': [
                        {
                            'FUND_SYMBOL': '005827.OF',
                            'FUND_NAME': '某基金',
                            'DAYS_IN_OFFICE': 1000,
                            'RETURN_IN_OFFICE': 0.2,
                        }
                    ],
                }
            )
            resp = type('Resp', (), {})()
            resp.raise_for_status = lambda: None
            resp.json = lambda: payload
            return resp

        monkeypatch.setenv('BLACKHORSE_FUNDOF_ENABLED', '1')
        monkeypatch.setattr(provider.requests, 'get', fake_get)
        rows = provider.fetch_manager_tenures('某某', '前海联合')
        assert calls == ['前海联合', '前海联合基金']
        assert rows[0]['fund_code'] == '005827'


def _row(code, annualized, days=1000, current=True):
    return {
        'fund_code': code,
        'fund_name': f'基金{code}',
        'annualized_return': annualized,
        'days_in_office': days,
        'is_current': current,
    }


class TestRepresentativeFund:
    def test_picks_highest_annualized_current_fund(self):
        rows = [
            _row('000001', 0.15, 1200),
            _row('000002', 0.19, 1100),
            _row('000003', 0.30, 3000, current=False),
            _row('000004', 0.25, 200),  # 不足一年
        ]
        picked = pick_representative_fund(rows)
        assert picked['fund_code'] == '000002'
        assert picked['annualized_return'] == 0.19

    def test_no_eligible_current_fund_returns_none(self):
        assert pick_representative_fund([_row('000001', 0.3, current=False)]) is None
        assert pick_representative_fund([]) is None

    def test_negative_return_fund_is_not_representative(self):
        rows = [_row('000001', -0.05, 1400), _row('000002', 0.04, 1200)]
        assert pick_representative_fund(rows)['fund_code'] == '000002'
        assert pick_representative_fund([_row('000001', -0.05, 1400)]) is None

    def test_tie_break_is_deterministic(self):
        rows = [_row('000002', 0.12, 1200), _row('000001', 0.12, 1200)]
        assert pick_representative_fund(rows)['fund_code'] == '000001'
