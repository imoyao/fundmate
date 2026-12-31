# -*- coding: utf-8 -*-
"""LM 判断层输出契约与机器质检 v2（#4166 / docs/spec/manager-report-lm-contract.md）。"""

import copy
import json

import pytest

from app.services.manager import manager_narrative as mn
from app.services.manager import manager_narrative_prompt as mn_prompt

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
    'attribution': {
        'alpha_annual': 12.34,
        'alpha_t': 2.56,
        'ratio': 0.1234,
        'shrinkage': {'low_annual': 1.2, 'high_annual': 9.8},
    },
    'drawdown': {'max_drawdown': -21.5},
    'scale': {'scale_percentile': {'percentile': 85.0}},
    'holdings_detail': {'coverage': 'partial', 'industry': {'cr3': 77.06}},
    'holder_structure': {'coverage': 'unavailable', 'institution_ratio': None},
    'evidence_anchors': {
        'coverage': 'available',
        'anchors': [{'quote': '原文引句：长期看好先进制造', 'report_date': '2026-09-30'}],
    },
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
        'contract_version': 'v2',
        'prompt_version': mn.PROMPT_VERSION,
        'mgr_code': 'abcdef123456',
        'legs': 'default',
        'fact_fingerprint': FINGERPRINT,
        'thesis': {
            'text': '先看能力层再看买点层，两层分开判断。',
            'fact_refs': ['attribution.alpha_annual'],
        },
        'verdict': {
            'manager_ability': {
                'text': '任职以来年化 α 12.34%，统计显著（t = 2.56），最大回撤 -21.5%。',
                'fact_refs': ['attribution.alpha_annual', 'attribution.alpha_t', 'drawdown.max_drawdown'],
            },
            'entry_timing': {
                'text': '规模处于同市值档 P85，容量约束信号已触发。',
                'fact_refs': ['scale.scale_percentile.percentile'],
            },
            'overall': {
                'text': '能力层成立、买点层不占优，暂留观察。',
                'fact_refs': ['conclusion.tier'],
            },
        },
        'approach': {
            'primary_direction': {
                'text': '优先看与风格暴露一致、规模未过载的同风格方向。',
                'fact_refs': ['attribution.alpha_t'],
            },
            'rhythm': {
                'text': '规模分位回落后再提高关注度。',
                'fact_refs': ['scale.scale_percentile.percentile'],
            },
        },
        'expectation': {
            'return_range': {
                'text': 'α 后验区间约 1.2% 到 9.8%/年。',
                'fact_refs': ['attribution.shrinkage.low_annual', 'attribution.shrinkage.high_annual'],
            },
            'risk_range': {
                'text': '历史最大回撤 -21.5%。',
                'fact_refs': ['drawdown.max_drawdown'],
            },
        },
        'dimension_judgements': [
            {
                'key': 'core_holding',
                'label': '核心仓方向',
                'scale': 'satellite',
                'why_include': {'text': '超额有显著性且风格暴露清晰。', 'fact_refs': ['attribution.alpha_t']},
                'why_limit': {
                    'text': '规模分位偏高，容量约束限制可承载体量。',
                    'fact_refs': ['scale.scale_percentile.percentile'],
                },
                'when_adjust': {
                    'text': '连续两季跑输基准时下调判断。',
                    'fact_refs': ['review_conditions.downgrade.signals.0.criterion'],
                },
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
        'key_numbers': [
            {'label': '年化 α', 'value': '12.34%', 'fact_refs': ['attribution.alpha_annual']},
            {'label': '最大回撤', 'value': '-21.5%', 'fact_refs': ['drawdown.max_drawdown']},
        ],
        'representative_products': {
            'by_direction': [
                {
                    'direction': 'core_holding',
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
        'sections': [
            {
                'id': 'verdict',
                'text': '确定性结论为「值得跟踪」，核心依据是 α 显著。',
                'fact_refs': ['conclusion.tier', 'conclusion.rules.0.observed'],
            }
        ],
        'chart_bindings': [{'section': 'return', 'chart': 'nav', 'note': '累计净值与基准'}],
        'caveats': ['持有人结构数据未接入，相关结论未展开。'],
    }


def _validate(payload, bundle=None, **kwargs):
    return mn.validate_narrative(payload, bundle or BUNDLE, **kwargs)


def test_valid_payload_passes_and_parses_fenced_json():
    payload = _payload()
    report = _validate(payload, expected_fingerprint=FINGERPRINT)
    assert report.ok, report.violations

    fenced = '```json\n' + json.dumps(payload, ensure_ascii=False) + '\n```'
    parsed = mn.parse_narrative(fenced, BUNDLE, expected_fingerprint=FINGERPRINT)
    assert parsed.contract_version == 'v2'
    assert parsed.dimension_judgements[0].key == 'core_holding'
    assert parsed.verdict.manager_ability.text
    assert mn.narrative_cache_key('m', 'default', FINGERPRINT) == ('m', 'default', FINGERPRINT, mn.PROMPT_VERSION)


def test_unknown_fact_ref_and_empty_ref_rejected():
    payload = _payload()
    payload['thesis']['fact_refs'] = ['attribution.not_there']
    report = _validate(payload)
    assert not report.ok
    assert any('fact_ref 不存在' in v for v in report.violations)

    payload = _payload()
    payload['thesis']['fact_refs'] = ['']
    report = _validate(payload)
    assert not report.ok
    assert any('fact_ref 不存在' in v for v in report.violations)


def test_invented_number_rejected_but_rounding_and_percent_allowed():
    payload = _payload()
    payload['thesis']['text'] = '任职以来年化 α 99.9%，统计显著。'
    report = _validate(payload)
    assert not report.ok
    assert any('数字未命中 fact bundle' in v and '99.9' in v for v in report.violations)

    # 四舍五入到 1 位小数与「小数存储 ↔ 百分数」写法都必须命中
    payload = _payload()
    payload['thesis'] = {
        'text': '年化 α 12.3%，某占比 12.34%。',
        'fact_refs': ['attribution.alpha_annual', 'attribution.ratio'],
    }
    report = _validate(payload)
    assert report.ok, report.violations


def test_key_numbers_number_anchored_and_count_bounded():
    payload = _payload()
    payload['key_numbers'][0]['value'] = '99.9%'
    report = _validate(payload)
    assert not report.ok
    assert any('数字未命中 fact bundle' in v and 'key_numbers[0].value' in v for v in report.violations)

    payload = _payload()
    payload['key_numbers'] = []
    report = _validate(payload)
    assert not report.ok
    assert any('key_numbers' in v for v in report.violations)

    payload = _payload()
    payload['key_numbers'] = [{'label': '年化 α', 'value': '12.34%', 'fact_refs': ['attribution.alpha_annual']}] * (
        mn.MAX_KEY_NUMBERS + 1
    )
    report = _validate(payload)
    assert not report.ok
    assert any('schema' in v for v in report.violations)


@pytest.mark.parametrize(
    'phrase',
    ['建议买入', '分 3 笔进场', '买多少', '买哪只', '仓位上限 10%', '择机加仓', '抄底'],
)
def test_banned_wording_rejected(phrase):
    payload = _payload()
    payload['thesis']['text'] = f'综合来看，{phrase}。'
    report = _validate(payload)
    assert not report.ok
    assert any('禁用措辞' in v for v in report.violations)


@pytest.mark.parametrize('phrase', ['按需求选产品'])
def test_evasive_wording_rejected(phrase):
    payload = _payload()
    payload['verdict']['overall']['text'] = f'结论：{phrase}。'
    report = _validate(payload)
    assert not report.ok
    assert any('回避式表述' in v for v in report.violations)


def test_decision_stance_phrases_allowed_and_still_banned_instructions_rejected():
    """决策闭环放开适配性/倾向性结论，但操作指令红线不松动。"""
    payload = _payload()
    payload['verdict']['overall']['text'] = '能力层成立、买点层不占优，适合卫星仓位，不宜追高。'
    payload['approach']['rhythm']['text'] = '适合能承受波动的长期资金，不适合短期资金；等待规模分位回落。'
    report = _validate(payload)
    assert report.ok, report.violations

    payload['approach']['rhythm']['text'] = '适合卫星仓位，但分 3 笔进场。'
    report = _validate(payload)
    assert not report.ok
    assert any('禁用措辞' in v for v in report.violations)


def test_decision_closure_requires_expectation_and_entry_anchors():
    """QC4：预期区间锚定收缩区间，介入姿态锚定买点层，防止临场发挥。"""
    payload = _payload()
    payload['expectation']['return_range']['fact_refs'] = ['attribution.alpha_annual']
    report = _validate(payload)
    assert not report.ok
    assert any('决策闭环缺预期锚点' in v for v in report.violations)

    payload = _payload()
    payload['verdict']['entry_timing']['fact_refs'] = ['attribution.alpha_annual']
    report = _validate(payload)
    assert not report.ok
    assert any('决策闭环缺买点层锚点（verdict.entry_timing' in v for v in report.violations)

    payload = _payload()
    payload['approach']['rhythm']['fact_refs'] = ['attribution.alpha_annual']
    report = _validate(payload)
    assert not report.ok
    assert any('决策闭环缺买点层锚点（approach.rhythm' in v for v in report.violations)


def test_evidence_anchor_required_and_actual_values_only():
    # 只挂 null 占位 → 不算证据锚点
    payload = _payload()
    payload['thesis']['fact_refs'] = ['holder_structure.institution_ratio']
    report = _validate(payload)
    assert not report.ok
    assert any('证据锚点不足（thesis）' in v for v in report.violations)

    # 只挂整块 dict → 不算锚点
    payload = _payload()
    payload['thesis']['fact_refs'] = ['attribution']
    report = _validate(payload)
    assert not report.ok
    assert any('证据锚点不足（thesis）' in v for v in report.violations)

    # 同一块里既有 null 也有实际值 → 通过
    payload = _payload()
    payload['thesis']['fact_refs'] = ['holder_structure.institution_ratio', 'attribution.alpha_annual']
    report = _validate(payload)
    assert report.ok, report.violations

    # 原文锚点引句可作证据
    payload = _payload()
    payload['thesis']['fact_refs'] = ['evidence_anchors.anchors.0.quote']
    report = _validate(payload)
    assert report.ok, report.violations

    # 关键数字同样要证据锚点
    payload = _payload()
    payload['key_numbers'][0]['fact_refs'] = ['holder_structure.institution_ratio']
    report = _validate(payload)
    assert not report.ok
    assert any('证据锚点不足（key_numbers[0]）' in v for v in report.violations)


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


def test_dimension_judgements_constraints():
    payload = _payload()
    payload['dimension_judgements'][0]['key'] = 'Core Holding'
    report = _validate(payload)
    assert not report.ok
    assert any('schema' in v for v in report.violations)

    payload = _payload()
    payload['dimension_judgements'][0]['scale'] = 'half'
    report = _validate(payload)
    assert not report.ok
    assert any('schema' in v for v in report.violations)

    payload = _payload()
    payload['dimension_judgements'].append(copy.deepcopy(payload['dimension_judgements'][0]))
    report = _validate(payload)
    assert not report.ok
    assert any('dimension_judgements.key 重复' in v for v in report.violations)

    payload = _payload()
    payload['dimension_judgements'] = []
    report = _validate(payload)
    assert not report.ok


def test_representative_products_structure_constraints():
    # direction 不在 dimension_judgements 中
    payload = _payload()
    payload['representative_products']['by_direction'][0]['direction'] = 'value'
    report = _validate(payload)
    assert not report.ok
    assert any('不在 dimension_judgements' in v for v in report.violations)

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
    payload['contract_version'] = 'v1'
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
    bad['thesis']['text'] = '年化 α 99.9%。'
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


# ── #4205 优化一：fact_ref 路径保守纠偏（仅纠明显笔误，不放宽 QC）─────────
def test_correct_fact_ref_only_for_unique_typo():
    # 已存在的路径不纠偏
    assert mn.correct_fact_ref(BUNDLE, 'attribution.alpha_annual') is None
    # 未知路径 / 空路径不纠偏
    assert mn.correct_fact_ref(BUNDLE, 'attribution.not_there') is None
    assert mn.correct_fact_ref(BUNDLE, '') is None
    assert mn.correct_fact_ref(BUNDLE, 'attribution..alpha_annual') is None

    bundle = copy.deepcopy(BUNDLE)
    bundle['scale_capacity'] = {'rolling_alpha': {'earliest': 1.2, 'latest': 9.8}}
    bundle['evidence_anchors']['source'] = {'summary': '季报摘要'}
    # 顶层名写错：后缀强匹配且唯一
    assert mn.correct_fact_ref(bundle, 'scale_trend.rolling_alpha.earliest') == 'scale_capacity.rolling_alpha.earliest'
    # 少一层中间层级：同前缀补一层且唯一
    assert mn.correct_fact_ref(bundle, 'evidence_anchors.summary') == 'evidence_anchors.source.summary'

    # 多候选时保守拒绝，不猜
    bundle['other_root'] = {'source': {'summary': '另一份摘要'}}
    assert mn.correct_fact_ref(bundle, 'foo.source.summary') is None


def test_parse_narrative_corrects_typo_path_before_qc():
    bundle = copy.deepcopy(BUNDLE)
    bundle['evidence_anchors']['source'] = {'summary': '季报摘要'}
    payload = _payload()
    payload['thesis']['fact_refs'] = ['evidence_anchors.summary']
    corrections = []
    parsed = mn.parse_narrative(json.dumps(payload, ensure_ascii=False), bundle, corrections_out=corrections)
    assert parsed.thesis.fact_refs == ['evidence_anchors.source.summary']
    assert corrections == ['evidence_anchors.summary -> evidence_anchors.source.summary']

    # 直接 validate_narrative 仍严格拒绝未知路径（纠偏不放宽 QC）
    report = mn.validate_narrative(payload, bundle)
    assert not report.ok
    assert any('fact_ref 不存在' in v for v in report.violations)


# ── #4205 优化二：禁用词对「客观描述/引用事实包字段」的误伤修复 ────────────
@pytest.mark.parametrize(
    'phrase',
    [
        '增减仓标签无法对应',
        '加仓标签与减仓字段均需核对',
        '按「知行合一加仓」「重点建仓」口径核对',
    ],
)
def test_objective_action_mention_not_rejected(phrase):
    bundle = copy.deepcopy(BUNDLE)
    bundle['evidence_anchors']['anchors'][0]['action_tag'] = '知行合一加仓'
    bundle['evidence_anchors']['anchors'][0]['action_tag_note'] = '重点建仓'
    payload = _payload()
    payload['thesis']['text'] = phrase
    report = _validate(payload, bundle)
    assert report.ok, report.violations


def test_objective_mention_cannot_hide_later_instruction():
    """同文本先客观引用、后出现操作指令时，操作指令必须仍被拦截（finditer 不漏检）。"""
    payload = _payload()
    payload['thesis']['text'] = '增减仓标签需核对，择机加仓。'
    report = _validate(payload)
    assert not report.ok
    assert any('禁用措辞' in v and '加仓' in v for v in report.violations)


# ── #4208：_Block 被输出成字符串（schema 类型错）────────────────────────
def test_prompt_defines_block_shape_and_forbids_string_blocks():
    """根因在提示词未定义 block 形态：须显式给出对象形态并禁止纯字符串。"""
    prompt = mn_prompt.SYSTEM_PROMPT
    assert '`block` 统一形态' in prompt
    assert '禁止把 block 写成纯字符串' in prompt
    assert mn_prompt.PROMPT_VERSION == mn.PROMPT_VERSION == 'lm-v7'
    assert '决策闭环五要素' in prompt
    assert '适合卫星仓位' in prompt and '不宜追高' in prompt


def test_parse_narrative_normalizes_json_string_block():
    """字符串内是完整 block JSON 时可无损归一；直接 validate 仍按原契约拒绝。"""
    payload = _payload()
    payload['dimension_judgements'][0]['why_include'] = json.dumps(
        {'text': '超额有显著性且风格暴露清晰。', 'fact_refs': ['attribution.alpha_t']},
        ensure_ascii=False,
    )
    corrections = []
    parsed = mn.parse_narrative(json.dumps(payload, ensure_ascii=False), BUNDLE, corrections_out=corrections)
    assert parsed.dimension_judgements[0].why_include.text == '超额有显著性且风格暴露清晰。'
    assert parsed.dimension_judgements[0].why_include.fact_refs == ['attribution.alpha_t']
    assert any('block 形状归一' in c for c in corrections)

    report = mn.validate_narrative(payload, BUNDLE)
    assert not report.ok
    assert any('schema' in v for v in report.violations)


def test_plain_string_block_still_rejected():
    """纯字符串 block 缺 fact_refs，属不可无损恢复：原样拒绝，不编造证据锚点。"""
    payload = _payload()
    payload['dimension_judgements'][0]['why_include'] = '超额有显著性且风格暴露清晰。'
    payload['dimension_judgements'][0]['why_limit'] = '规模分位偏高，容量约束限制可承载体量。'
    payload['dimension_judgements'][0]['when_adjust'] = '连续两季跑输基准时下调判断。'
    with pytest.raises(mn.NarrativeQCError) as exc:
        mn.parse_narrative(json.dumps(payload, ensure_ascii=False), BUNDLE)
    joined = '\n'.join(exc.value.violations)
    assert 'schema' in joined
    assert 'why_include' in joined and '_Block' in joined
