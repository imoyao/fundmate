# -*- coding: utf-8 -*-
"""思考档位（对外三档）→ 上游 thinking 参数（两态）的**唯一出口**（D145）。

为什么要这一层：档位是**对外契约**（前端三选一：auto / fast / deep），
thinking 是**上游协议**（'enabled' / 'disabled' / 不传）。两者不该混在一层，
否则改档位名就要动上游参数，且「auto 到底传什么」会被各调用点各写一遍。

口径（唯一）：

===========  ==================  ==========================================
档位          上游 thinking       含义
===========  ==================  ==========================================
auto         运维兜底 / 不传     保持引入本特性前的行为（服务端默认）
fast         'disabled'          显式关思考（实测首字 27.7s → 1.5s）
deep         'enabled'           显式开思考（不依赖服务端默认）
===========  ==================  ==========================================

优先级：用户显式选的 fast/deep **压过**运维兜底 ``ARK_AGENT_THINKING``
（用户当轮的选择是更近的一层）；只有 auto 才落到运维兜底——运维需要
「不依赖发版、不依赖前端」的总闸（换模型档 / 事故止血）。

为什么 fast 要显式 'disabled' 而不是「不传」：服务端默认会随模型档变化
（2026-11-17 换档实测），只有显式传参才可控。

本模块只做**映射与传参**，不含任何模型行为判断（如「关思考时该补什么
prompt 约束」——那条在 narrative_blocks，因为那是叙事输出契约的一部分）。
"""

import os
from typing import Callable, Optional

from app.domains.agent.schemas import THINKING_MODES

# 对外三档：定义在接口层（请求 schema 是它的第一顺位主人），本模块只做映射
MODES = THINKING_MODES

# 运维兜底总闸：与 llm.call_llm 的缺省同源（同一个 env）。
# 空 = 不传该参数 = 服务端默认（即本特性引入前的行为，一个字节都不变）。
# 归一（strip/lower）：运维手写 env 可能带空格或大写；上游只认小写两态。
OPS_FALLBACK = os.getenv('ARK_AGENT_THINKING', '').strip().lower() or None


def param_for_mode(mode: Optional[str]) -> Optional[str]:
    """把对外档位映射成上游 thinking 参数。未知档位**降级为 auto**。

    为什么降级而不是拒绝：档位由客户端带，未来的旧版客户端可能带出我们不认识的
    值（如新增了一档），此时应当按「保持现行为」处理，而不是让整轮对话 422。
    非法值在**请求 schema 层**已被挡住（AgentChatRequest._check_thinking），
    这一层是第二道防线——服务内部调用方传错不该炸掉整轮。
    """
    normalized = (mode or 'auto').strip().lower()
    if normalized == 'fast':
        return 'disabled'
    if normalized == 'deep':
        return 'enabled'
    return OPS_FALLBACK


def bind(mode: Optional[str]) -> Callable[..., str]:
    """把档位绑进模型调用：返回的调用器**默认**带上本档的 thinking 参数。

    为什么是「返回一个调用器」而不是让调用方各自传参：本轮有四处模型调用
    （决策轮 / 叙事轮 / 记忆压缩器），逐处手写 ``thinking=...`` 必然漏一处——
    漏一处就意味着「用户选 fast 却有一半调用仍开着思考」，而这类不一致
    从外部完全看不出来（只在延迟上体现）。门面把这件事收成一处。

    **late binding 是刻意的**：调用时才取 ``llm.call_llm``，这样测试替换
    ``llm.call_llm`` 后本门面照样走替身（若在绑定时就把函数对象抓住，
    替身不会生效，测试会假绿）。
    """
    param = param_for_mode(mode)

    def _call(*args, **kwargs):
        # 局部导入：本模块保持零依赖（可被请求 schema 层直接引用），
        # 且 import 发生在**调用时**——测试替换 llm.call_llm 后照样走替身
        # （若在绑定时就把函数对象抓住，替身不会生效，测试会假绿）。
        from app.services.ai_recognizer import llm

        kwargs.setdefault('thinking', param)
        return llm.call_llm(*args, **kwargs)

    # 挂出本次生效的上游参数：调用方（如叙事的数值格式约束）需要知道
    # 「上游到底会不会关思考」——运维兜底也可能关，不能只看档位名。
    _call.thinking_param = param  # type: ignore[attr-defined]
    return _call


# ── 数值格式约束（仅在上游关思考时追加，见 numeric_format_clause） ──
# 为什么要有这条：关思考的已知副作用是**格式纪律退化**——2026-11-17 换档实测，
# 同一题把「34.38%」写成「百分之34.38」，而评估判据按字面匹配 → 一批「编造」红。
# 那不是模型算错，是表达不合判据；故要压延迟就得同时补这条约束（D145 裁决②）。
NUMERIC_FORMAT_CLAUSE = (
    '数值格式（硬要求）：所有数值一律用阿拉伯数字；百分比写成 34.38% 这样（数字后紧跟 %），'
    '不要写成「百分之34.38」或「百分之三十四」；金额写成 -10214.99 元，保留正负号。\n'
)


def numeric_format_clause(thinking_param: Optional[str]) -> str:
    """上游会关思考时返回数值格式约束，否则返回空串。

    判定看**上游 thinking 参数**而不是档位名：运维兜底 ARK_AGENT_THINKING=disabled
    时，用户选的 auto 也会真的关思考——那同样需要这条约束（否则运维一按总闸，
    立刻换来一批格式化判红）。

    为什么只在关思考时追加：开着思考时格式纪律未退化，追加约束只是白耗 token。
    """
    return NUMERIC_FORMAT_CLAUSE if thinking_param == 'disabled' else ''
