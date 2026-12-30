# -*- coding: utf-8 -*-
"""#1943 P1 组合结构清单：阈值边界 / 缺数记「数据不足」/ 不给总分 / 不做累加。

纯函数用合成块断言；集成用例落在 ``test_portfolio_source_concentration.py`` 的对端。
"""

from __future__ import annotations

from app.services.portfolio.portfolio_structure_checklist import (
    LEVEL_ALERT,
    LEVEL_LABELS,
    LEVEL_OK,
    LEVEL_UNKNOWN,
    LEVEL_WATCH,
    build_structure_checklist,
)

_THRESHOLDS = dict(
    manager_red_pct=40.0,
    manager_yellow_pct=25.0,
    company_red_pct=60.0,
    company_yellow_pct=40.0,
    min_funds=2,
    as_of='2026-12-23',
)


def _cons_block(groups=None, *, available=True, reason=None, red=40.0, yellow=25.0):
    return {
        'available': available,
        'reason': reason,
        'thresholds': {'red_pct': red, 'yellow_pct': yellow, 'min_funds': 2},
        'groups': groups or [],
        'warnings': [],
    }


def _weight_block(**over):
    base = {
        'available': True,
        'reason': None,
        'top1_pct': 30.0,
        'hhi': 0.3,
        'effective_fund_count': 3.3,
        'level': 'info',
        'thresholds': {'watch_pct': 20.0, 'caution_pct': 35.0},
    }
    base.update(over)
    return base


def _equity_block(**over):
    base = {'available': True, 'reason': None, 'equity_pct': 55.0, 'coverage_pct': 88.0}
    base.update(over)
    return base


def _build(**over):
    kwargs = dict(
        manager_block=_cons_block(),
        company_block=_cons_block(red=60.0, yellow=40.0),
        weight_block=_weight_block(),
        equity_block=_equity_block(),
        **_THRESHOLDS,
    )
    kwargs.update(over)
    return build_structure_checklist(**kwargs)


def _item(out, key):
    return next(i for i in out['items'] if i['key'] == key)


def test_alert_levels_come_from_fact_blocks_without_new_thresholds():
    out = _build(
        manager_block=_cons_block(
            [{'group_id': 'm1', 'name': '经理甲', 'exposure_pct': 50.0, 'fund_count': 2, 'level': 'red'}]
        ),
        weight_block=_weight_block(top1_pct=50.0, level='caution'),
    )
    manager = _item(out, 'manager_concentration')
    assert manager['level'] == LEVEL_ALERT
    assert manager['level_label'] == LEVEL_LABELS[LEVEL_ALERT]
    assert manager['value_pct'] == 50.0
    assert manager['subject'] == '经理甲'
    assert manager['threshold_text'] == '红 >40% / 黄 >25%'
    # 权重档 caution 换词表成 alert，阈值口径原样带出
    weight = _item(out, 'fund_weight')
    assert weight['level'] == LEVEL_ALERT
    assert weight['threshold_text'] == '留意 ≥20% / 偏高 ≥35%'


def test_watch_and_ok_levels_and_counts():
    out = _build(
        manager_block=_cons_block(
            [{'group_id': 'm1', 'name': '经理甲', 'exposure_pct': 30.0, 'fund_count': 2, 'level': 'yellow'}]
        ),
        company_block=_cons_block(
            [{'group_id': 'c1', 'name': '管理人A', 'exposure_pct': 70.0, 'fund_count': 3, 'level': 'red'}],
            red=60.0,
            yellow=40.0,
        ),
        weight_block=_weight_block(top1_pct=25.0, level='watch'),
    )
    assert _item(out, 'manager_concentration')['level'] == LEVEL_WATCH
    assert _item(out, 'company_concentration')['level'] == LEVEL_ALERT
    assert _item(out, 'fund_weight')['level'] == LEVEL_WATCH
    # 穿透股票仓位无目标区间可比 → 恒 unknown，不假装合格也不算违规
    assert _item(out, 'equity_exposure')['level'] == LEVEL_UNKNOWN
    assert out['counts'] == {LEVEL_ALERT: 1, LEVEL_WATCH: 2, LEVEL_OK: 0, LEVEL_UNKNOWN: 1}


def test_no_total_score_field_is_emitted():
    out = _build()
    # 不做 0~100 总分 / 不做 A-D 评级：清单只有逐项档位与计数
    assert 'score' not in out and 'grade' not in out
    for item in out['items']:
        assert 'score' not in item and 'deduction' not in item
    assert out['counts'] == {LEVEL_ALERT: 0, LEVEL_WATCH: 0, LEVEL_OK: 1, LEVEL_UNKNOWN: 3}


def test_missing_data_is_unknown_not_ok():
    out = _build(
        manager_block=_cons_block(available=False, reason='持仓基金暂无经理任职数据'),
        company_block=_cons_block(available=False, reason='持仓基金暂无管理人信息', red=60.0, yellow=40.0),
        weight_block=_weight_block(available=False, reason='暂无可用持仓市值（总额不可算，不补 0）'),
        equity_block=_equity_block(available=False, reason='持仓基金暂无股票仓位披露'),
    )
    for key in ('manager_concentration', 'company_concentration', 'fund_weight', 'equity_exposure'):
        item = _item(out, key)
        assert item['level'] == LEVEL_UNKNOWN, key
        assert item['value_pct'] is None, key
        assert item['note'], key  # 缺数要说清为什么，不是留空
    assert out['counts'][LEVEL_OK] == 0  # 缺数绝不算「合格」


def test_group_below_min_funds_is_unknown_not_ok():
    out = _build(manager_block=_cons_block(groups=[]))
    manager = _item(out, 'manager_concentration')
    assert manager['level'] == LEVEL_UNKNOWN
    assert manager['value_pct'] is None
    assert '组内基金数不足 2 只' in manager['note']


def test_equity_exposure_keeps_fact_value_without_target_range():
    out = _build(equity_block=_equity_block(equity_pct=46.0, coverage_pct=60.0))
    equity = _item(out, 'equity_exposure')
    assert equity['value_pct'] == 46.0
    assert equity['level'] == LEVEL_UNKNOWN
    assert equity['threshold_text'] == '无目标区间'
    assert equity['detail'] == '覆盖持仓市值 60.00%'
    assert equity['note'] == '未设风险偏好目标区间，只列事实值'


def test_overall_unavailable_degrades_all_four_items():
    out = _build(available=False, reason='持仓聚合失败，暂时取不到同源集中数据')
    assert out['available'] is False
    assert len(out['items']) == 4
    for item in out['items']:
        assert item['level'] == LEVEL_UNKNOWN
        assert item['note'] == '持仓聚合失败，暂时取不到同源集中数据'
    assert out['counts'][LEVEL_OK] == 0


def test_caveats_and_disclaimer_are_fixed():
    out = _build()
    assert out['disclaimer'] == '客观参考，非投资建议'
    joined = ' '.join(out['caveats'])
    # 同一份同源风险的两个视角不累加 + 无目标区间 + 阈值不含买卖含义
    assert '不做累加' in joined
    assert '风险偏好' in joined
    assert '不构成买卖建议' in joined
    assert out['source'] and out['as_of'] == '2026-12-23' and out['age_note']


def test_weight_block_ok_and_unknown_threshold_missing():
    out = _build(weight_block=_weight_block(level='info', thresholds=None))
    weight = _item(out, 'fund_weight')
    assert weight['level'] == LEVEL_OK
    assert weight['threshold_text'] is None
