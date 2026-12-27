# -*- coding: utf-8 -*-
"""LM 判断层输出契约与机器质检（#4066 后续 / docs/spec/manager-report-lm-contract.md）。"""

import copy
import json

import pytest

from app.services.manager import manager_narrative as mn

FINGERPRINT = 'f' * 64

BUNDLE = {
    'mgr_code': 'abcdef123456',
    'legs': {'key': 'default', 'label': '默认因子腿', 'style_label': '成长', 'size_label': '小盘'},
    'window': {'start': '2022-11-01', 'end': '2026-12-22', 'years': 4},
    'subject': {'fund_code': '005827', 'fund_name': '测试基金'},
    'conclusion': {
        'tier': 'watch',
        'summary': '值得跟踪：4 条判据满足 3 条',
        'rules': [
            {
                'key': 'alpha_significance',
                'observed': 'α 年化 12.34%，t = 2.56',
                'passed': True,
                'criterion': 't ≥ 2.0',
            }
        ],
    },
    'attribution': {'alpha_annual': 12.34, 'alpha_t': 2.56, 'ratio': 0.1234},
    'drawdown': {'max_drawdown': -21.5},
    'review_conditions': {
        'downgrade': {'signals': [{'key': 'underperform', 'criterion': '连续两季跑输基准 5%'}]},
    },
    'manager_funds': {
        'active_codes': ['005827', '008261'],
        'known_codes': ['005827', '008261', '000001'],
        'classic_codes': ['005827'],
    },
}


def _payload() -> dict:
    return {
        'contract_version': 'v1',
        'prompt_version': 'lm-v2',
        'mgr_code': 'abcdef123456',
        'legs': 'default',
        'fact_fingerprint': FINGERPRINT,
        'summary': {
            'text': '任职以来年化 α 12.34%，统计显著（t = 2.56），最大回撤 -21.5%。',
            'fact_refs': ['attribution.alpha_annual', 'attribution.alpha_t', 'drawdown.max_drawdown'],
        },
        'sections': [
            {
                'id': 'verdict',
                'text': '确定性结论为「值得跟踪」，核心依据是 α 显著。',
                'fact_refs': ['conclusion.tier', 'conclusion.rules.0.observed'],
            }
        ],
        'positioning': [
            {
                'key': 'offense',
                'label': '进攻仓',
                'fit_for': '能承受较大回撤的长期资金',
                'not_fit_for': '需要稳健底仓体验的人',
                'fact_refs': ['drawdown.max_drawdown', 'legs.label'],
            }
        ],
        'falsifiable_conditions': [
            {
                'key': 'underperform_two_quarters',
                'condition': '连续两季跑输基准 5%',
                'invalidates': '「超额来自风格轮动」判断作废，需要重看',
                'fact_refs': ['review_conditions.downgrade.signals.0.criterion'],
            }
        ],
        'representative_products': {
            'by_direction': [
                {
                    'direction': 'offense',
                    'primary': {
                        'fund_code': '005827',
                        'reason': '经理任职最久的在管产品',
                        'fact_refs': ['subject.fund_code'],
                    },
                    'backup': {'fund_code': '008261', 'reason': '同方向备选', 'fact_refs': ['subject.fund_code']},
                }
            ],
            'excluded': [],
        },
        'highlights': [{'text': '最大回撤 -21.5%', 'fact_refs': ['drawdown.max_drawdown']}],
        'chart_bindings': [{'section': 'return', 'chart': 'nav', 'note': '累计净值与基准'}],
        'caveats': ['不构成投资建议'],
    }


def _validate(payload, bundle=None, **kwargs):
    return mn.validate_narrative(payload, bundle or BUNDLE, **kwargs)


def test_valid_payload_passes_and_parses_fenced_json():
    payload = _payload()
    report = _validate(payload, expected_fingerprint=FINGERPRINT)
    assert report.ok, report.violations

    fenced = '```json\n' + json.dumps(payload, ensure_ascii=False) + '\n```'
    parsed = mn.parse_narrative(fenced, BUNDLE, expected_fingerprint=FINGERPRINT)
    assert parsed.contract_version == 'v1'
    assert parsed.positioning[0].key == 'offense'
    assert mn.narrative_cache_key('m', 'default', FINGERPRINT) == ('m', 'default', FINGERPRINT, 'lm-v2')


def test_unknown_fact_ref_and_empty_ref_rejected():
    payload = _payload()
    payload['summary']['fact_refs'] = ['attribution.not_there']
    report = _validate(payload)
    assert not report.ok
    assert any('fact_ref 不存在' in v for v in report.violations)

    payload = _payload()
    payload['summary']['fact_refs'] = ['']
    report = _validate(payload)
    assert not report.ok
    assert any('fact_ref 不存在' in v for v in report.violations)


def test_invented_number_rejected_but_rounding_and_percent_allowed():
    payload = _payload()
    payload['summary']['text'] = '任职以来年化 α 99.9%，统计显著。'
    report = _validate(payload)
    assert not report.ok
    assert any('数字未命中 fact bundle' in v and '99.9' in v for v in report.violations)

    # 四舍五入到 1 位小数与「小数存储 ↔ 百分数」写法都必须命中
    payload = _payload()
    payload['summary'] = {
        'text': '年化 α 12.3%，某占比 12.34%。',
        'fact_refs': ['attribution.alpha_annual', 'attribution.ratio'],
    }
    report = _validate(payload)
    assert report.ok, report.violations


@pytest.mark.parametrize(
    'phrase',
    ['建议买入', '分 3 笔进场', '买多少', '买哪只', '仓位上限 10%', '择机加仓', '抄底'],
)
def test_banned_wording_rejected(phrase):
    payload = _payload()
    payload['summary']['text'] = f'综合来看，{phrase}。'
    report = _validate(payload)
    assert not report.ok
    assert any('禁用措辞' in v for v in report.violations)


def test_missing_falsifiable_condition_or_empty_text_rejected():
    payload = _payload()
    payload['falsifiable_conditions'] = []
    report = _validate(payload)
    assert not report.ok
    assert any('falsifiable_conditions' in v for v in report.violations)

    payload = _payload()
    payload['falsifiable_conditions'][0]['invalidates'] = ''
    report = _validate(payload)
    assert not report.ok
    assert any('schema' in v for v in report.violations)


def test_representative_products_structure_constraints():
    # direction 不在 positioning 中
    payload = _payload()
    payload['representative_products']['by_direction'][0]['direction'] = 'value'
    report = _validate(payload)
    assert not report.ok
    assert any('不在 positioning' in v for v in report.violations)

    # 主推与备选重复
    payload = _payload()
    payload['representative_products']['by_direction'][0]['backup']['fund_code'] = '005827'
    report = _validate(payload)
    assert any('主推/备选 fund_code 重复' in v for v in report.violations)

    # 排除与主推重叠
    payload = _payload()
    payload['representative_products']['excluded'] = [
        {'fund_code': '005827', 'reason': '挂名产品', 'fact_refs': ['subject.fund_code']}
    ]
    report = _validate(payload)
    assert any('同时出现在主推与排除' in v for v in report.violations)

    # by_direction 为空但对象存在
    payload = _payload()
    payload['representative_products'] = {'by_direction': [], 'excluded': []}
    report = _validate(payload)
    assert any('by_direction 不能为空' in v for v in report.violations)


def test_skip_tier_with_representative_products_is_contradiction():
    bundle = copy.deepcopy(BUNDLE)
    bundle['conclusion']['tier'] = 'skip'
    report = _validate(_payload(), bundle)
    assert not report.ok
    assert any('自相矛盾' in v for v in report.violations)

    payload = _payload()
    payload['representative_products'] = None
    report = _validate(payload, bundle)
    assert report.ok, report.violations


def test_metadata_mismatch_and_unknown_field_rejected():
    payload = _payload()
    payload['prompt_version'] = 'lm-v0'
    report = _validate(payload)
    assert any('prompt_version' in v for v in report.violations)

    payload = _payload()
    payload['mgr_code'] = 'other'
    payload['legs'] = 'other_legs'
    report = _validate(payload, expected_fingerprint='0' * 64)
    joined = '\n'.join(report.violations)
    assert 'mgr_code' in joined and 'legs' in joined and 'fact_fingerprint' in joined

    payload = _payload()
    payload['contract_version'] = 'v2'
    report = _validate(payload)
    assert any('contract_version' in v for v in report.violations)

    payload = _payload()
    payload['free_form'] = '模型自由发挥的字段'
    report = _validate(payload)
    assert not report.ok
    assert any('schema' in v for v in report.violations)


def test_sections_and_chart_bindings_constraints():
    payload = _payload()
    payload['sections'].append({'id': 'verdict', 'text': '重复的结论节。', 'fact_refs': ['conclusion.tier']})
    payload['chart_bindings'] = [
        {'section': 'return', 'chart': 'nav', 'note': '图一'},
        {'section': 'return', 'chart': 'nav', 'note': '图二'},
        {'section': 'bogus', 'chart': 'bogus', 'note': '图三'},
    ]
    report = _validate(payload)
    joined = '\n'.join(report.violations)
    assert 'sections.id 重复' in joined
    assert 'chart_bindings.section 重复' in joined
    assert 'section 非法' in joined and 'chart 非法' in joined


def test_parse_narrative_rejects_garbage_and_qc_failures():
    with pytest.raises(mn.NarrativeQCError, match='找不到 JSON'):
        mn.parse_narrative('这里没有任何结构化内容', BUNDLE)

    bad = _payload()
    bad['summary']['text'] = '年化 α 99.9%。'
    with pytest.raises(mn.NarrativeQCError) as exc:
        mn.parse_narrative(json.dumps(bad, ensure_ascii=False), BUNDLE)
    assert any('数字未命中 fact bundle' in v for v in exc.value.violations)


def test_strip_for_audience_public_drops_products_private_keeps():
    payload = _payload()
    report = _validate(payload)
    assert report.ok, report.violations

    public = mn.strip_for_audience(payload, 'public')
    assert public['representative_products'] is None
    assert payload['representative_products'] is not None  # 原 dict 不被改写

    private = mn.strip_for_audience(payload, 'private')
    assert private['representative_products']['by_direction'][0]['primary']['fund_code'] == '005827'

    model = mn.NarrativePayload.model_validate(payload)
    assert mn.strip_for_audience(model, 'public')['representative_products'] is None

    with pytest.raises(ValueError, match='未知 audience'):
        mn.strip_for_audience(payload, 'everyone')
