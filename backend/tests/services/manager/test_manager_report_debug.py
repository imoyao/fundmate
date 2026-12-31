# -*- coding: utf-8 -*-
"""经理研究报告判断层调试诊断落盘（#调试期可观测性）。

钉住几条核心承诺：
- QC 失败时落盘**模型原文全文**与**完整违规项**（不再截断到 3 条）；
- 成功 / LLM 异常 / worker 业务失败各有对应 status 的诊断；
- 测试进程默认不落盘，显式开关可打开；落盘失败不得影响主流程。
"""

import json

import pytest

from app.services.manager import manager_narrative
from app.services.manager import manager_narrative_generate as gen
from app.services.manager import manager_report_debug as dbg
from tests.services.manager.test_manager_narrative_generate import BUNDLE, FINGERPRINT, _payload


@pytest.fixture
def debug_dir(tmp_path, monkeypatch):
    """把诊断目录指到用例私有 tmp 并强制打开开关。"""
    directory = tmp_path / 'logs'
    monkeypatch.setenv('LOG_DIR', str(directory))
    monkeypatch.setenv(dbg.DEBUG_ENV, '1')
    return directory / dbg.DEBUG_SUBDIR


def _diagnostics(directory):
    if not directory.exists():
        return []
    return [json.loads(p.read_text(encoding='utf-8')) for p in sorted(directory.glob('*.json'))]


def test_default_disabled_in_test_process(tmp_path, monkeypatch):
    """pytest 进程默认不落盘（不污染仓库、不占保留窗口）。"""
    monkeypatch.setenv('LOG_DIR', str(tmp_path / 'logs'))
    monkeypatch.delenv(dbg.DEBUG_ENV, raising=False)
    assert dbg.debug_enabled() is False
    path = dbg.dump_generation(
        mgr_code='abcdef123456',
        legs='default',
        fact_fingerprint='f' * 64,
        prompt_version=manager_narrative.PROMPT_VERSION,
        status='qc_failed',
        raw='{}',
    )
    assert path is None
    assert not (tmp_path / 'logs' / dbg.DEBUG_SUBDIR).exists()


def test_explicit_off_flag_wins(tmp_path, monkeypatch):
    monkeypatch.setenv('LOG_DIR', str(tmp_path / 'logs'))
    monkeypatch.setenv(dbg.DEBUG_ENV, '0')
    assert dbg.debug_enabled() is False


def test_qc_failure_dumps_full_raw_and_all_violations(debug_dir):
    """QC 失败：原文全文 + 完整 violations + 上下文都要能回溯。"""
    raw = json.dumps(_payload(), ensure_ascii=False)
    # 制造多条违规：把 5 个数字改成 fact bundle 里不存在的值
    broken = json.loads(raw)
    broken['key_numbers'][0]['value'] = '99.11%'
    broken['caveats'] = ['买多少', '应回避', '负面案例', '按需求选产品', '止损']
    raw = json.dumps(broken, ensure_ascii=False)

    with pytest.raises(manager_narrative.NarrativeQCError):
        gen.invoke_and_parse(
            dict(BUNDLE),
            fact_fingerprint=FINGERPRINT,
            legs='default',
            prompt_version=manager_narrative.PROMPT_VERSION,
            invoke=lambda *args, **kwargs: raw,
            task_id=42,
        )

    rows = _diagnostics(debug_dir)
    assert len(rows) == 2  # 首轮 qc_failed + 带理由修订轮
    assert [r['attempt'] for r in rows] == [1, 2]
    row = rows[0]
    assert row['status'] == 'qc_failed'
    assert row['raw'] == raw  # 完整模型原文，不是摘要
    assert row['task_id'] == 42
    assert row['fact_fingerprint'] == FINGERPRINT
    assert row['prompt_version'] == manager_narrative.PROMPT_VERSION
    assert row['elapsed_s'] is not None
    assert len(row['qc_violations']) >= 4  # 完整列表，不截断到 3 条
    joined = '\n'.join(row['qc_violations'])
    assert '禁用措辞' in joined and '回避式表述' in joined and '数字未命中' in joined


def test_success_and_llm_error_both_dumped(debug_dir):
    """成功与 LLM 异常都留诊断，按时间串起一次任务的完整轨迹。"""
    ok_raw = json.dumps(_payload(), ensure_ascii=False)
    gen.invoke_and_parse(
        dict(BUNDLE),
        fact_fingerprint=FINGERPRINT,
        legs='default',
        prompt_version=manager_narrative.PROMPT_VERSION,
        invoke=lambda *args, **kwargs: ok_raw,
    )

    def boom(*args, **kwargs):
        raise RuntimeError('upstream 429')

    with pytest.raises(RuntimeError, match='429'):
        gen.invoke_and_parse(
            dict(BUNDLE),
            fact_fingerprint=FINGERPRINT,
            legs='default',
            prompt_version=manager_narrative.PROMPT_VERSION,
            invoke=boom,
        )

    rows = _diagnostics(debug_dir)
    assert [r['status'] for r in rows] == ['ok', 'llm_error']
    assert rows[0]['raw'] == ok_raw
    assert rows[0]['qc_violations'] is None
    assert '429' in rows[1]['error']


def test_dump_failure_never_breaks_caller(debug_dir, monkeypatch):
    """写盘异常只降级 warning，不改变主流程返回值。"""

    def fail_write(self, *args, **kwargs):
        raise OSError('disk full')

    monkeypatch.setattr('pathlib.Path.write_text', fail_write)
    assert (
        dbg.dump_generation(
            mgr_code='abcdef123456',
            legs='default',
            fact_fingerprint='f' * 64,
            prompt_version=manager_narrative.PROMPT_VERSION,
            status='ok',
            raw='{}',
        )
        is None
    )


def test_prune_keeps_most_recent_files(debug_dir, monkeypatch):
    """超过保留上限时清掉最旧文件，防止调试期写满磁盘。"""
    monkeypatch.setattr(dbg, 'MAX_DIAGNOSTIC_FILES', 3)
    for i in range(5):
        assert (
            dbg.dump_generation(
                mgr_code='abcdef123456',
                legs='default',
                fact_fingerprint='f' * 64,
                prompt_version=manager_narrative.PROMPT_VERSION,
                status='ok',
                raw=f'{{"i":{i}}}',
            )
            is not None
        )
    assert len(_diagnostics(debug_dir)) == 3


def test_empty_response_gets_distinct_diagnostic_status(debug_dir):
    """上游空正文落独立诊断 status，不能混进 qc_failed 误导排障。"""
    with pytest.raises(Exception):
        gen.invoke_and_parse(
            dict(BUNDLE),
            fact_fingerprint=FINGERPRINT,
            legs='default',
            prompt_version=manager_narrative.PROMPT_VERSION,
            invoke=lambda *args, **kwargs: None,
            task_id=43,
        )
    rows = _diagnostics(debug_dir)
    assert len(rows) == 1
    assert rows[0]['status'] == 'empty_response'
    assert rows[0]['qc_violations'] is None
    assert rows[0]['raw'] is None
    assert rows[0]['task_id'] == 43
