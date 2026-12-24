# -*- coding: utf-8 -*-
"""账本精灵·决策轮工具装载预算（按问题域预筛）。

为什么需要
----------
决策轮 system prompt 每轮把整份 ``TOOLS_METADATA`` 序列化进 context
（``agent_loop._decision_system_prompt``）。2026-11-16 实测：**15 个工具、7213 字符**
（≈3.5k token），且**与提问无关**——问「000001 净值多少」也要付「再平衡 / 归因 / 宏观」
的 schema 钱。工具只会越加越多，不预筛则每轮固定成本随工具数单调上升。

三条硬约束（保证「省 token」不变成「丢能力」）
--------------------------------------------
1. **fail-open**：无域线索命中 → 原样返回全量，与预筛前**逐字相同**。只允许「有把握时
   少给」，绝不允许「拿不准就不给」——漏一个工具等于该能力本轮不可用。
2. **只影响「模型看见什么」**：``ToolExecutor`` 仍按全量 ``TOOLS_METADATA`` 校验派发。
3. **零 token**：域线索是正则，不额外调模型（与 ``safety.intent_guard`` 同哲学：顺序即成本）。

职责边界
--------
本模块只做**编排**（命中什么域 → 装哪些工具 → 拼进 prompt）。三块内容已下沉：
``tool_domains``（分域表与线索）、``catalog_render``（签名式渲染 / 表头契约 / 能力全景）、
``usage_stats``（上游 usage 归一化）——各自的变化原因不同，混在一个文件里改一处要读全文。

拼装顺序 = 角色 + L1 铁律 + 续接判据 + 能力全景 + 预筛后的清单 + Plan 指令，**这个顺序是契约**：
铁律必须在清单之前（清单里的工具描述会淹没铁律，``test_l1_prompt`` 钉着），
能力全景也必须在清单之前且不随预筛变化——它承担「模型知道自己有什么」的兜底，
是稳定前缀的一部分；续接判据（``continuity.RULES``）紧随铁律，先立真话边界再立对话纪律；末位**先**追加时间区间表（静态，见 ``time_scope``）**再**追加日期行（动态）——日期每天变，位置必须留在最末尾（见 ``prompt_time``）。

⚠️ 预筛的收益被高估过两次。**省字符 ≠ 省钱**：缓存命中率高时，被预筛裁掉的多是
「本来按 0.1× 计费的命中部分」。真实口径见 ``docs/design/agent-tool-context-budget.md``。
"""

from typing import List, Tuple

from app.services.ai_recognizer import continuity, prompt_time, skills_bridge, time_scope
from app.services.ai_recognizer.catalog_render import (
    CAPABILITY_PANORAMA,
    TOOL_LIST_HEADER,
    render_catalog,
    render_tool,  # noqa: F401  兼容导出（测试按原路径取用）
)
from app.services.ai_recognizer.tool_domains import CORE_TOOLS as _CORE_TOOLS
from app.services.ai_recognizer.tool_domains import DOMAIN_CUES as _DOMAIN_CUES
from app.services.ai_recognizer.tool_domains import DOMAIN_TOOLS as _DOMAIN_TOOLS
from app.services.ai_recognizer.tools import TOOLS_METADATA
from app.services.ai_recognizer.tools_mcp import MCP_TOOLS, ensure_mcp_tools

#: MCP 工具名集合（白名单真源）。TOOLS_METADATA 里凡在此集合内的条目都来自
#: 懒加载的 MCP 桥，渲染「全量」时单独成段（自有段预渲染 + MCP 段随缓存刷新）。
_MCP_NAMES = frozenset(MCP_TOOLS)

#: 自有工具段的预渲染。import 期 TOOLS_METADATA 尚无 MCP 条目（懒加载未触发），
#: 过滤只是防御；MCP 条目永远追加在尾部，自有段相对顺序不变，故可预渲染。
_FULL_CATALOG: str = render_catalog([m for m in TOOLS_METADATA if m['name'] not in _MCP_NAMES])


def decision_prompt(agent_prompt: str, l1_truth: str, plan_instruction: str, user_input: str = '') -> str:
    """拼决策轮 system prompt，顺序即契约（详见模块头「拼装顺序」）。

    ``user_input`` 为空 → 清单回全量（fail-open），这是二次注入重问用的入口。
    """
    head = agent_prompt + '\n' + l1_truth + '\n' + continuity.RULES + CAPABILITY_PANORAMA + TOOL_LIST_HEADER
    # L0 目录（#3731）：工具清单之后、日期行之前——稳定段，SKILLS_ENABLED=0 或空目录时为空串
    return (
        head
        + tool_catalog(user_input)
        + skills_bridge.build_skill_catalog_block()
        + plan_instruction
        + time_scope.period_table()
        + prompt_time.today_line()
    )


def matched_domains(user_input: str) -> Tuple[str, ...]:
    """命中的域名（按 ``_DOMAIN_TOOLS`` 声明顺序），空元组表示「无把握，走全量」。"""
    text = user_input or ''
    if not text.strip():
        return ()
    return tuple(domain for domain, cue in _DOMAIN_CUES.items() if cue.search(text))


def select_tools(user_input: str) -> List[dict]:
    """该轮要装进 prompt 的工具子集。

    无域命中 → **全量**（fail-open，与预筛前行为逐字一致）；
    有域命中 → 常驻工具 + 命中域工具，按 ``TOOLS_METADATA`` 原顺序输出
    （顺序不变，测试与人工核对都按原表读）。
    """
    ensure_mcp_tools()  # 懒装载：首次调用读采样表并同步注册表（TTL 缓存）
    domains = matched_domains(user_input)
    if not domains:
        return list(TOOLS_METADATA)
    wanted = set(_CORE_TOOLS)
    for domain in domains:
        wanted.update(_DOMAIN_TOOLS[domain])
    return [m for m in TOOLS_METADATA if m['name'] in wanted]


def tool_catalog(user_input: str) -> str:
    """决策轮 prompt 里的工具清单（签名式文本）。

    这是 ``agent_loop`` 的唯一入口：预筛只改这里序列化出来的内容。
    全量走预渲染常量：零重复渲染成本，且逐字可比。MCP 段单独追加在自有段之后
    （懒加载内容不进 import 期预渲染，随缓存刷新）；零 MCP 工具时全量口径与
    旧实现**逐字一致**（自有段 = 旧全量）。
    """
    tools = select_tools(user_input)
    all_names = {m['name'] for m in TOOLS_METADATA}
    if {m['name'] for m in tools} == all_names:
        mcp = [m for m in TOOLS_METADATA if m['name'] in _MCP_NAMES]
        return _FULL_CATALOG + ('\n' + render_catalog(mcp) if mcp else '')
    return render_catalog(tools)


def budget_stats(user_input: str) -> dict:
    """预筛效果（留痕 / 测试用）：命中域、工具数、字符数与相对全量的压缩比。"""
    tools = select_tools(user_input)
    chars = len(tool_catalog(user_input))
    full_chars = len(tool_catalog(''))
    return {
        'domains': matched_domains(user_input),
        'tools': len(tools),
        'chars': chars,
        'full_chars': full_chars,
        'saved_ratio': round(1 - chars / full_chars, 4) if full_chars else 0.0,
    }


__all__ = [
    'CAPABILITY_PANORAMA',
    'budget_stats',
    'decision_prompt',
    'matched_domains',
    'render_catalog',
    'render_tool',
    'select_tools',
    'tool_catalog',
]
