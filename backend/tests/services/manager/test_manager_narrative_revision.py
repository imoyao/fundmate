# -*- coding: utf-8 -*-
"""QC 违规「带理由修订」重试判据（#4270）。

核心口径：没有失败理由的重试只是重掷骰子。只有 QC 吐出具体 violations 时，
才把「逐条违规 + 首轮原文 + 原事实包与路径索引」反馈给模型修订一次；
空正文 / 服务不可用没有可反馈的理由，绝不盲目重试。
QC 判据本身一条不放宽，修订轮仍跑完整 parse_narrative。
"""

import json

import pytest

from app.services.manager import manager_narrative
from app.services.manager import manager_narrative_generate as gen
from app.services.manager import manager_report_debug as dbg
from tests.services.manager.test_manager_narrative_generate import BUNDLE, FINGERPRINT, _payload


def _broken_payload():
    """制造多条具体违规：禁用措辞 + 不存在的 fact_ref + 未命中数字。"""
    bad = _payload()
    bad['thesis']['text'] = '建议加仓，年化 α 99.88%。'
    bad['thesis']['fact_refs'] = ['conclusion.tier.does_not_exist']
    return bad


def _diagnostics(directory):
    if not directory.exists():
        return []
    return [json.loads(p.read_text(encoding='utf-8')) for p in sorted(directory.glob('*.json'))]


@pytest.fixture
def debug_dir(tmp_path, monkeypatch):
    directory = tmp_path / 'logs'
    monkeypatch.setenv('LOG_DIR', str(directory))
    monkeypatch.setenv(dbg.DEBUG_ENV, '1')
    return directory / dbg.DEBUG_SUBDIR


def _call_with_violations(fact_bundle, *, second=None):
    """跑 invoke_and_parse，返回调用记录与结果/异常。"""
    seen = []
    bad_raw = json.dumps(_broken_payload(), ensure_ascii=False)
    ok_raw = json.dumps(_payload(), ensure_ascii=False)

    def invoke(content, system_prompt, thinking='disabled', model=None):
        seen.append({'text': content[0]['text'], 'system': system_prompt, 'model': model})
        return bad_raw if len(seen) == 1 else (second or ok_raw)

    try:
        payload = gen.invoke_and_parse(
            dict(fact_bundle),
            fact_fingerprint=FINGERPRINT,
            legs='default',
            prompt_version=manager_narrative.PROMPT_VERSION,
            invoke=invoke,
            task_id=77,
        )
        return seen, payload, None
    except manager_narrative.NarrativeQCError as exc:
        return seen, None, exc


def test_qc_violation_feedback_is_delivered_and_repairs_output(debug_dir):
    """首轮违规 → 第二轮必须收到逐条理由 + 首轮原文 + 原事实包，修订通过才返回。"""
    seen, payload, exc = _call_with_violations(BUNDLE)
    assert exc is None
    assert payload is not None
    assert len(seen) == 2
    feedback = seen[1]['text']
    first_raw = seen[0]['text']
    assert feedback.startswith(first_raw)  # 原事实包与路径索引原样保留
    assert FINGERPRINT in feedback  # 原事实包未丢
    assert 'fact_ref_path_hint' in feedback  # 路径索引未丢
    assert first_raw in feedback  # 首轮原文回传
    assert '禁用措辞' in feedback and '加仓' in feedback
    assert 'fact_ref 不存在' in feedback and 'conclusion.tier.does_not_exist' in feedback
    assert '数字未命中' in feedback and '99.88%' in feedback

    rows = _diagnostics(debug_dir)
    assert [(r['status'], r['attempt']) for r in rows] == [('qc_failed', 1), ('ok', 2)]
    assert rows[0]['qc_violations'] and rows[1]['qc_violations'] is None


def test_two_failed_rounds_raise_last_violations_with_two_diagnostics(debug_dir):
    """两轮都不合规：只修订一次，抛最后一轮的 violations，两轮诊断都留痕。"""
    seen = []
    first_payload = _broken_payload()
    second_payload = _payload()
    second_payload['thesis']['text'] = '建议减仓。'  # 另一条禁用措辞

    def invoke(content, system_prompt, thinking='disabled', model=None):
        seen.append(content[0]['text'])
        return json.dumps(first_payload if len(seen) == 1 else second_payload, ensure_ascii=False)

    with pytest.raises(manager_narrative.NarrativeQCError) as err:
        gen.invoke_and_parse(
            dict(BUNDLE),
            fact_fingerprint=FINGERPRINT,
            legs='default',
            prompt_version=manager_narrative.PROMPT_VERSION,
            invoke=lambda content, sp, thinking='disabled', model=None: invoke(content, sp),
            task_id=78,
        )
    assert len(seen) == 2
    assert any('减仓' in v for v in err.value.violations)
    assert not any('99.88%' in v for v in err.value.violations)
    rows = _diagnostics(debug_dir)
    assert [r['attempt'] for r in rows] == [1, 2]
    assert all(r['status'] == 'qc_failed' for r in rows)
    assert '加仓' in rows[0]['raw'] and '减仓' in rows[1]['raw']


def test_success_and_empty_response_never_trigger_blind_retry(debug_dir):
    """首轮成功、空正文、LLM 异常都没有可反馈理由，绝不盲目重试。"""
    ok_raw = json.dumps(_payload(), ensure_ascii=False)
    seen = []

    def invoke_once(content, system_prompt, thinking='disabled', model=None):
        seen.append(content[0]['text'])
        return ok_raw

    payload = gen.invoke_and_parse(
        dict(BUNDLE),
        fact_fingerprint=FINGERPRINT,
        legs='default',
        prompt_version=manager_narrative.PROMPT_VERSION,
        invoke=invoke_once,
    )
    assert payload is not None and len(seen) == 1

    seen.clear()
    with pytest.raises(Exception):
        gen.invoke_and_parse(
            dict(BUNDLE),
            fact_fingerprint=FINGERPRINT,
            legs='default',
            prompt_version=manager_narrative.PROMPT_VERSION,
            invoke=lambda *a, **kw: seen.append('call') or None,
        )
    assert len(seen) == 1

    seen.clear()
    with pytest.raises(RuntimeError, match='upstream'):
        gen.invoke_and_parse(
            dict(BUNDLE),
            fact_fingerprint=FINGERPRINT,
            legs='default',
            prompt_version=manager_narrative.PROMPT_VERSION,
            invoke=lambda *a, **kw: seen.append('call') or (_ for _ in ()).throw(RuntimeError('upstream')),
        )
    assert len(seen) == 1


def test_revision_prompt_keeps_fact_bundle_and_truncates_oversized_raw():
    """修订请求保留原事实包与路径索引；异常超长首轮原文按上限截断。"""
    from app.services.manager import manager_narrative_revision as rev

    base = '{"mgr_code":"abcdef123456","fact_ref_path_hint":"conclusion.tier"}'
    text = rev.build_revision_content(base, 'X' * 30000, ['禁用措辞（thesis.text）: 加仓'])
    assert text.startswith(base)
    assert '禁用措辞（thesis.text）: 加仓' in text
    assert text.index('X' * 100) < text.index('违规理由')  # 理由置末（近因位置），防模型照抄原文
    assert '禁止照抄违规句' in text
    assert 'X' * rev.MAX_PREVIOUS_RAW_CHARS in text
    assert '已截断' in text
    assert len(text) < 30000
