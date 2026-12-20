# -*- coding: utf-8 -*-
"""回归网：``scripts/guard_tool_param_slots.py``（必填工具参数分类守卫）。

为什么这个守卫必须自证能红：它的判据是「有没有人分类」，而漏分类的**失败形态是静默**的
——新工具上线、卡片悄悄要求输「6 位基金代码」，没人报错、没人变红，直到用户点不动。
所以下面每个探针都问同一句话：「这条守卫在自己的判据被放松时，真的会红吗？」
"""

import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
GUARD_PATH = REPO_ROOT / 'scripts' / 'guard_tool_param_slots.py'


def _load_guard():
    spec = importlib.util.spec_from_file_location('guard_tool_param_slots', GUARD_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope='module')
def guard():
    return _load_guard()


@pytest.fixture(scope='module')
def param_slots(guard):
    return guard._import_backend()


def test_static_tools_are_fully_classified(guard, param_slots):
    """真实注册表全部必填参数都有归属（守卫的 CI 判据本体）。"""
    result = guard.audit(guard._load_static_schemas(), lambda p: guard.classify(param_slots, p))
    assert result['required_checked'] > 0
    assert result['violations'] == [], f'未分类的必填参数：{result["violations"]}'


def test_unclassified_required_param_turns_red(guard, param_slots):
    """探针：引入一个没人分类的必填参数 → 必须报出来（不是「新工具自动绿灯」）。"""
    schemas = [
        (
            'fake_new_tool',
            {'type': 'object', 'properties': {'mystery_param': {'type': 'string'}}, 'required': ['mystery_param']},
        )
    ]
    result = guard.audit(schemas, lambda p: guard.classify(param_slots, p))
    assert result['violations'] == [{'tool': 'fake_new_tool', 'param': 'mystery_param', 'type': 'string'}]


def test_known_param_passes_through_the_same_audit(guard, param_slots):
    """反向探针：已登记的 fund_code 不得被误报（防「什么都红」的假守卫）。"""
    schemas = [
        (
            'fake_known_tool',
            {'type': 'object', 'properties': {'fund_code': {'type': 'string'}}, 'required': ['fund_code']},
        )
    ]
    result = guard.audit(schemas, lambda p: guard.classify(param_slots, p))
    assert result['violations'] == []


def test_optional_params_are_reported_but_not_judged(guard, param_slots):
    """可选参数只计数：把可选项也判红会让守卫天天误伤，最终没人看。"""
    schemas = [
        (
            'fake_optional_tool',
            {
                'type': 'object',
                'properties': {'fund_code': {'type': 'string'}, 'mystery_optional': {'type': 'string'}},
                'required': ['fund_code'],
            },
        )
    ]
    result = guard.audit(schemas, lambda p: guard.classify(param_slots, p))
    assert result['violations'] == []
    assert result['optional_unclassified'] == 1


def test_missing_mcp_table_is_not_green(guard, tmp_path):
    """探针：``--with-mcp`` 拿不到采样表时必须退 2 并声明结论不完整（空 ≠ 没拿到）。"""
    assert guard.main(['--with-mcp', '--db', str(tmp_path / 'nope.db')]) == 2


def test_emptied_slot_table_turns_red(guard, param_slots, monkeypatch):
    """探针：分类表被清空时 R1 会「全绿」——R3 必须拦住这种假绿。"""
    monkeypatch.setattr(param_slots, 'PARAM_SLOTS', {})
    assert guard.main([]) == 1


def test_output_is_gbk_encodable(guard, capsys):
    """输出必须能被 GBK 编码：否则 Windows 控制台跑守卫会抛 UnicodeEncodeError，
    退出码 1 与「真违规」完全分不清（2026-12-20 实测：结尾的 ✓ 让守卫在本地「红」了）。"""
    assert guard.main([]) == 0
    capsys.readouterr().out.encode('gbk')
