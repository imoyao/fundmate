# -*- coding: utf-8 -*-
"""季报/年报原文硬编码标注与 QC 跳过（D211）。"""

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from app.services.manager import manager_narrative as mn  # noqa: E402
from app.services.manager import manager_narrative_prompt as mn_prompt  # noqa: E402
from app.services.manager import manager_verbatim as mv  # noqa: E402
from tests.services.test_manager_narrative import BUNDLE, _payload, _validate  # noqa: E402

QUOTE = '基金经理在季报中写道：我们将分批买入优质制造龙头，并在回调时加仓。'


def _bundle() -> dict:
    bundle = copy.deepcopy(BUNDLE)
    bundle['evidence_anchors']['anchors'][0]['quote'] = QUOTE
    return bundle


def _validate_text(text: str, bundle=None):
    payload = _payload()
    payload['prompt_version'] = mn.PROMPT_VERSION
    payload['thesis']['text'] = text
    return _validate(payload, bundle or _bundle())


def test_mark_fact_bundle_only_marks_report_quotes_without_mutating_input():
    bundle = _bundle()
    snapshot = copy.deepcopy(bundle)
    marked = mv.mark_fact_bundle(bundle)
    assert bundle == snapshot
    assert marked['evidence_anchors']['anchors'][0]['quote'] == f'{mv.VERBATIM_OPEN}{QUOTE}{mv.VERBATIM_CLOSE}'
    assert marked['subject']['fund_name'] == bundle['subject']['fund_name']


def test_user_content_and_prompt_carry_hardcoded_marker():
    content = mn_prompt.build_user_content(_bundle(), legs='default', fact_fingerprint='f' * 64)
    assert f'{mv.VERBATIM_OPEN}{QUOTE}{mv.VERBATIM_CLOSE}' in content
    assert mv.VERBATIM_OPEN in mn_prompt.SYSTEM_PROMPT
    assert mn_prompt.PROMPT_VERSION == mn.PROMPT_VERSION == 'lm-v7'


def test_verbatim_original_text_skips_banned_words_and_numbers():
    text = f'季报原文：「{mv.VERBATIM_OPEN}我们将分批买入优质制造龙头，并在回调时加仓{mv.VERBATIM_CLOSE}」，此处仅作事实陈述。'
    report = _validate_text(text)
    assert report.ok, report.violations


def test_verbatim_substring_of_original_quote_passes():
    text = f'经理季报原文：{mv.VERBATIM_OPEN}分批买入优质制造龙头{mv.VERBATIM_CLOSE}。'
    report = _validate_text(text)
    assert report.ok, report.violations


def test_instruction_outside_verbatim_marker_is_still_blocked():
    text = f'原文{mv.VERBATIM_OPEN}回调时加仓{mv.VERBATIM_CLOSE}；但建议现在买。'
    report = _validate_text(text)
    assert not report.ok
    assert any('禁用措辞' in v and '现在买' in v for v in report.violations)


def test_self_authored_instruction_inside_marker_is_rejected():
    text = f'{mv.VERBATIM_OPEN}建议现在买，分批买入三成{mv.VERBATIM_CLOSE}。'
    report = _validate_text(text)
    assert not report.ok
    assert any('禁用措辞' in v for v in report.violations)
    assert any('原文标注未闭合或非原文' in v for v in report.violations)


def test_unclosed_marker_is_rejected():
    report = _validate_text(f'原文{mv.VERBATIM_OPEN}回调时加仓')
    assert not report.ok
    assert any('原文标注未闭合或非原文' in v for v in report.violations)


def test_strip_for_audience_removes_markers_only():
    payload = _payload()
    payload['thesis']['text'] = f'{mv.VERBATIM_OPEN}回调时加仓{mv.VERBATIM_CLOSE}'
    shown = mn.strip_for_audience(payload, mn.AUDIENCE_PUBLIC)
    assert shown['thesis']['text'] == '回调时加仓'
    assert shown['representative_products'] is None


@pytest.mark.parametrize(
    'text',
    [
        f'{mv.VERBATIM_CLOSE}回调时加仓{mv.VERBATIM_OPEN}',
        f'{mv.VERBATIM_OPEN}回调时加仓',
        f'回调时加仓{mv.VERBATIM_CLOSE}',
    ],
)
def test_malformed_markers_never_exempt(text):
    report = _validate_text(text)
    assert not report.ok
    assert any('禁用措辞' in v for v in report.violations)
