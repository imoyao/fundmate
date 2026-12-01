# -*- coding: utf-8 -*-
"""深度思考档位的映射（D145）。

覆盖一件事：**档位 → 上游两态的映射**（thinking.param_for_mode）——这是「对外三档」
与「上游两态」之间唯一的转换点，映射错了就是「用户选 fast 却仍开着思考」。

为什么单独一个文件：它盯的是**钱与延迟**（开思考首字 27.7s，关 1.5s），
且不碰 agent_loop 的编排逻辑。
"""

from app.services.ai_recognizer import thinking


def test_auto_maps_to_no_param(monkeypatch):
    """auto = 不传该参数 = 服务端默认（= 本特性引入前的行为，一个字节都不变）。"""
    monkeypatch.setattr(thinking, 'OPS_FALLBACK', None)
    assert thinking.param_for_mode('auto') is None
    # 缺省 / 空串 / None 都归一到 auto
    assert thinking.param_for_mode(None) is None
    assert thinking.param_for_mode('') is None


def test_fast_maps_to_disabled(monkeypatch):
    """fast = 显式关思考（实测首字 27.7s → 1.5s）。"""
    monkeypatch.setattr(thinking, 'OPS_FALLBACK', None)
    assert thinking.param_for_mode('fast') == 'disabled'


def test_deep_maps_to_enabled(monkeypatch):
    """deep = 显式开思考。

    必须是**显式** enabled 而不是「不传=开」：服务端默认会随模型档变化
    （2026-11-17 换档实测），显式传参才可控。
    """
    monkeypatch.setattr(thinking, 'OPS_FALLBACK', None)
    assert thinking.param_for_mode('deep') == 'enabled'


def test_user_choice_overrides_ops_fallback(monkeypatch):
    """用户显式选的档位**压过**运维兜底总闸。"""
    monkeypatch.setattr(thinking, 'OPS_FALLBACK', 'enabled')
    assert thinking.param_for_mode('fast') == 'disabled'
    assert thinking.param_for_mode('deep') == 'enabled'


def test_auto_falls_back_to_ops_fallback(monkeypatch):
    """只有 auto 才落到运维兜底（运维设 disabled 时，未选档位的用户也走关思考）。"""
    monkeypatch.setattr(thinking, 'OPS_FALLBACK', 'disabled')
    assert thinking.param_for_mode('auto') == 'disabled'
    monkeypatch.setattr(thinking, 'OPS_FALLBACK', None)
    assert thinking.param_for_mode('auto') is None


def test_mode_is_case_and_space_insensitive(monkeypatch):
    """档位名归一：大小写 / 前后空白都认（前端不该因为一个空格走不通）。"""
    monkeypatch.setattr(thinking, 'OPS_FALLBACK', None)
    assert thinking.param_for_mode('FAST') == 'disabled'
    assert thinking.param_for_mode('  Deep  ') == 'enabled'
    assert thinking.param_for_mode(' AUTO ') is None


def test_unknown_mode_falls_back_to_auto(monkeypatch):
    """未知档位**降级到 auto**而不是抛错。

    为什么降级而不是拒绝：档位由客户端带，未来的旧版客户端可能带出我们不认识的
    值（如新增了一档），此时应当按「保持现行为」处理，而不是让整轮对话 422。
    非法值在**请求 schema 层**已被挡住（AgentChatRequest._check_thinking），
    这一层是第二道防线——服务内部调用方传错不该炸掉整轮。
    """
    monkeypatch.setattr(thinking, 'OPS_FALLBACK', None)
    assert thinking.param_for_mode('turbo') is None


def test_bind_injects_param_into_every_call(monkeypatch):
    """门面把档位绑进**每一次**模型调用（漏一处 = 一半调用仍开着思考）。"""
    seen = []

    def fake(*args, **kwargs):
        seen.append(kwargs.get('thinking'))
        return 'ok'

    monkeypatch.setattr('app.services.ai_recognizer.llm.call_llm', fake)
    call = thinking.bind('fast')
    call(content=[], system_prompt='x')
    call(content=[], system_prompt='x', thinking='enabled')  # 调用方显式传参时不被覆盖
    assert seen == ['disabled', 'enabled']


def test_bind_exposes_effective_param(monkeypatch):
    """门面挂出**实际生效**的上游参数（运维兜底也可能关思考，不能只看档位名）。"""
    monkeypatch.setattr(thinking, 'OPS_FALLBACK', 'disabled')
    assert thinking.bind('auto').thinking_param == 'disabled'
    assert thinking.bind('deep').thinking_param == 'enabled'
