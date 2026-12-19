# -*- coding: utf-8 -*-
"""跨语言文案契约：后端 `signal_alerts.ACTION_LABELS` ↔ 前端 `diagnosisModel.ts`。

WHY 需要这条测试
    状态词有**两份**实现，而且两份都必须存在：
    - 后端用它拼站内消息正文（消息是后端产出的，不能依赖前端在线）；
    - 前端用它渲染区间胶囊（页面不该为了四个词再打一次接口）。
    两份一旦漂移，用户会看到「消息说减仓区间、页面说减仓区间？」——或者更糟：
    某一侧的文案被改成了祈使语气（合规红线），而另一侧没人发现。

判据是**逐字相等**，不是「大致一致」；文件缺失时 skip（例如只 checkout 了 backend 的环境）。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services.strategy_engine.signal_alerts import (
    ACTION_DISPLAY,
    ACTION_EXPLAINS,
    ACTION_LABELS,
    STRATEGY_ACTION_DISPLAY,
    STRATEGY_ACTION_EXPLAINS,
)

#: `backend/tests/services/strategy_engine/` 上溯四级才是仓库根
REPO_ROOT = Path(__file__).resolve().parents[4]
MODEL_TS = REPO_ROOT / 'frontend' / 'src' / 'views' / 'asset' / 'strategy-config' / 'components' / 'diagnosisModel.ts'

#: 从 TS 源码里抽一个 `Record<...> = { k: "v", ... }` 形式的常量。
_BLOCK_RE = r'export const {name}\s*(?::[^=]+)?=\s*\{{(.*?)\n\}};'
_PAIR_RE = re.compile(r'(\w+)\s*:\s*"([^"]*)"')


def _read_model_ts() -> str:
    if not MODEL_TS.exists():  # 只 checkout 了 backend 的环境：无可比对对象
        pytest.skip(f'前端文案文件不存在，跳过跨语言契约检查: {MODEL_TS}')
    return MODEL_TS.read_text(encoding='utf-8')


def _extract_block(source: str, name: str) -> dict[str, str]:
    match = re.search(_BLOCK_RE.format(name=name), source, re.S)
    if match is None:
        pytest.fail(f'diagnosisModel.ts 里找不到常量 {name}（改名了吗？）')
    return {key: value for key, value in _PAIR_RE.findall(match.group(1))}


def test_action_labels_match_frontend():
    """`ACTION_LABELS` 两侧逐字相同（含未收录动作的兜底口径）。"""
    frontend = _extract_block(_read_model_ts(), 'ACTION_LABELS')
    assert frontend, '前端 ACTION_LABELS 解析为空，正则或格式变了'
    assert frontend == ACTION_LABELS, '前后端状态词已漂移：改文案必须同改两处（消息正文用后端、页面胶囊用前端）'


def test_action_display_and_explains_match_frontend():
    """消息用的显示名与解释，必须与页面上那一套逐字相同。

    这是 #3556 的核心判据：消息说「跌破长期线」，页面胶囊写的也必须是「跌破长期线」。
    允许两份实现（后端拼消息不能依赖前端在线），但不允许两份**内容**漂移——
    漂移的那天，用户会读到「消息说离场区间、页面找不到这个词」。
    """
    source = _read_model_ts()
    assert _extract_block(source, 'ACTION_DISPLAY') == ACTION_DISPLAY, (
        '显示名已漂移：改一处必须同改前端 diagnosisModel.ts / 后端 signal_alerts.py'
    )
    assert _extract_block(source, 'ACTION_EXPLAINS') == ACTION_EXPLAINS, (
        '区间解释已漂移：消息正文会引用后端这一句，页面展开用的是前端那一句'
    )


def test_frontend_has_display_names_for_every_action():
    """每个 action 都要有显示名与解释——否则页面上会出现一个没有解释的胶囊。"""
    source = _read_model_ts()
    display = _extract_block(source, 'ACTION_DISPLAY')
    explains = _extract_block(source, 'ACTION_EXPLAINS')
    assert set(display) == set(ACTION_LABELS)
    assert set(explains) == set(ACTION_LABELS)


#: 策略 code → 前端按策略拆出的平表常量前缀（跨语言契约解析用）
_FRONTEND_STRATEGY_BLOCKS = {
    'long_term_hold': 'LONG_TERM_HOLD',
    'swing_trading': 'SWING_TRADING',
    'value_investing': 'VALUE_INVESTING',
}


def test_strategy_action_tables_match_frontend():
    """策略 × 动作的显示名/解释两侧逐字一致（多策略消息与页面同一套人话）。"""
    source = _read_model_ts()
    assert STRATEGY_ACTION_DISPLAY['trend_following'] == ACTION_DISPLAY
    assert STRATEGY_ACTION_EXPLAINS['trend_following'] == ACTION_EXPLAINS
    for code, prefix in _FRONTEND_STRATEGY_BLOCKS.items():
        fe_display = _extract_block(source, f'{prefix}_ACTION_DISPLAY')
        fe_explains = _extract_block(source, f'{prefix}_ACTION_EXPLAINS')
        assert fe_display == STRATEGY_ACTION_DISPLAY[code], f'{code} 显示名已漂移'
        assert fe_explains == STRATEGY_ACTION_EXPLAINS[code], f'{code} 区间解释已漂移'


def test_every_registered_strategy_has_action_copy():
    """注册的每个策略都必须有显示名/解释表，不得靠未登记退回契约词裸奔。"""
    from app.services.strategy_engine import strategies  # noqa: F401
    from app.services.strategy_engine.registry import registry

    for code in registry.codes():
        assert code in STRATEGY_ACTION_DISPLAY, f'策略 {code} 缺显示名文案'
        assert code in STRATEGY_ACTION_EXPLAINS, f'策略 {code} 缺解释文案'
    source = _read_model_ts()
    for code in registry.codes():
        for table in (STRATEGY_ACTION_DISPLAY, STRATEGY_ACTION_EXPLAINS):
            assert table[code], f'策略 {code} 的文案表为空'
        assert code == 'trend_following' or code in _FRONTEND_STRATEGY_BLOCKS


def test_strategy_copy_is_compliant_on_both_sides():
    """多策略文案同样过合规禁词扫描（页面 + 后端两侧）。"""
    source = _read_model_ts()
    banned = ('建议买入', '建议卖出', '应该买', '应该卖', '赶紧', '赶快')
    frontend_blocks: dict[str, dict[str, str]] = {}
    for prefix in _FRONTEND_STRATEGY_BLOCKS.values():
        for kind in ('ACTION_DISPLAY', 'ACTION_EXPLAINS'):
            name = f'{prefix}_{kind}'
            frontend_blocks[name] = _extract_block(source, name)
    for name, mapping in frontend_blocks.items():
        for key, text in mapping.items():
            for word in banned:
                assert word not in text, f'{name}.{key} 含禁词「{word}」'
    for code, table in STRATEGY_ACTION_DISPLAY.items():
        for key, text in table.items():
            for word in banned:
                assert word not in text, f'后端 STRATEGY_ACTION_DISPLAY[{code}].{key} 含禁词「{word}」'
    for code, table in STRATEGY_ACTION_EXPLAINS.items():
        for key, text in table.items():
            for word in banned:
                assert word not in text, f'后端 STRATEGY_ACTION_EXPLAINS[{code}].{key} 含禁词「{word}」'
    # 策略工具单测里声明的阈值必须能在解释文案里复算出来
    assert '250' in STRATEGY_ACTION_EXPLAINS['long_term_hold']['watch']
    assert '30%' in STRATEGY_ACTION_EXPLAINS['long_term_hold']['reduce']
    assert '120' in STRATEGY_ACTION_EXPLAINS['swing_trading']['hold']
    assert '30%' in STRATEGY_ACTION_EXPLAINS['value_investing']['buy']
    assert '70%' in STRATEGY_ACTION_EXPLAINS['value_investing']['reduce']


def test_copy_is_compliant_on_both_sides():
    """合规禁词在两侧文案表里都命中 0（PRD 7.14）。"""
    source = _read_model_ts()
    banned = ('建议买入', '建议卖出', '应该买', '应该卖', '赶紧', '赶快')
    blocks = {
        name: _extract_block(source, name)
        for name in ('ACTION_LABELS', 'ACTION_DISPLAY', 'ACTION_EXPLAINS', 'METRIC_LABELS', 'METRIC_EXPLAINS')
    }
    for name, mapping in blocks.items():
        for key, text in mapping.items():
            for word in banned:
                assert word not in text, f'{name}.{key} 含禁词「{word}」'
    for key, text in ACTION_LABELS.items():
        for word in banned:
            assert word not in text, f'后端 ACTION_LABELS.{key} 含禁词「{word}」'
    # 消息正文用的是显示名与解释，两张表同样要过禁词扫描
    for table_name, table in (('ACTION_DISPLAY', ACTION_DISPLAY), ('ACTION_EXPLAINS', ACTION_EXPLAINS)):
        for key, text in table.items():
            for word in banned:
                assert word not in text, f'后端 {table_name}.{key} 含禁词「{word}」'


def test_metric_thresholds_match_backend():
    """文案里写的阈值必须与后端实现一致（20 天 / 60 窗口 / 90 / 250 天）。

    这两处一旦不一致，用户按页面上的说明自己复算会算不出同一个结论——
    那是比「没有解释」更坏的体验（解释变成了误导）。
    """
    source = _read_model_ts()
    explains = _extract_block(source, 'CLASSIFIED_EXPLAINS')
    assert '20' in explains['短线频繁交易']
    assert '89' in explains['波段交易']
    assert '249' in explains['趋势交易']
    assert '250' in explains['长期持有']

    action_explains = _extract_block(source, 'ACTION_EXPLAINS')
    assert '20 日线' in action_explains['buy']
    assert '60 日线' in action_explains['buy']
    assert '60' in action_explains['watch']
    # 2026-12-19 回测后的 5 日确认：解释里必须把阈值写出来，用户才能自己复算
    assert '5 日' in action_explains['reduce']
    assert '5 日' in action_explains['sell']


def test_action_labels_cover_backend_signal_actions():
    """后端 `SignalAction` 的五个取值一个都不能少（新增策略引入新动作时这里会红）。"""
    from app.services.strategy_engine.contracts import SignalAction

    assert {action.value for action in SignalAction} == set(ACTION_LABELS)
