# -*- coding: utf-8 -*-
"""工具清单的**渲染格式**：签名式一行一工具 + 表头契约 + 能力全景。

为什么独立成模块
----------------
``tool_budget`` 的职责是「装哪些工具」（域判定与预筛），本模块的职责是「怎么把它们写成
文字」（序列化格式）。两者变化原因不同：改格式（JSON → 签名式、调表头措辞）不该动域表，
加域也不该动格式。体量守卫的基线冻结在 157 行，拆开才装得下新的渲染逻辑。

体积为什么重要（口径提醒）
--------------------------
8155 字符的 JSON schema 里约三成是 ``{"type":"object","properties":…,"required":[…]}``
的结构壳，每个工具重复一遍。签名式保留「参数名 / 是否必填 / 类型 / 语义」四类信息，
零语义损失，实测 8155 → 5089（−37.6%），且**比预筛更安全**：前缀稳定，缓存不被打断。

但**省字符 ≠ 省钱**。实测 24 条 GOLDEN、缓存命中 96% 时，字符 −30% 只换来成本 −10%
（命中部分本来只按 0.1× 计费）。把字符降幅当成本降幅报，是这份设计里最容易犯的错，
数据见 ``docs/design/agent-tool-context-budget.md`` §8.1。
"""

from typing import Dict, List

from app.services.ai_recognizer.tool_domains import PANORAMA_ORDER, TOOL_LABELS
from app.services.ai_recognizer.tool_visibility import is_agent_visible

#: 服务端注入参数的统一短标记。各工具的 ``family_id`` 描述原本各自写一遍
#: 「（服务端自动注入，调用方无需提供）」，全表 8 处合计约 240 字符；语义由
#: ``TOOL_LIST_HEADER`` 统一承担（它本来就写了这句），逐工具重复属纯冗余。
INJECT_TAG = '注入'

#: 工具清单小节的引导语。措辞与顺序属**行为契约**（「标注注入的参数不要由你提供」
#: 防的是模型自己编 family_id；「带 ? 的参数可省略」防的是它把可选参数当必填去追问），
#: 改文案前先跑 ``scripts/ab_tool_catalog.py``。
TOOL_LIST_HEADER = (
    '\n可用工具清单（tool_name 必须取自括号前的函数名；tool_params 的键与类型必须与'
    '括号内声明一致，带 ? 的参数可省略；标注「注入」的参数不要由你提供）：\n'
)

#: 能力全景的引导语（行为契约：「未列 schema ≠ 没这能力」防的是预筛静默降级）。
PANORAMA_HEADER = (
    '\n能力全景（即便本轮未列出某工具的 schema，也代表系统具备该能力；'
    '此时应说明「我可以查 X，请补充必需的参数」，不要回答「不支持」）：\n'
)


def render_capability_panorama() -> str:
    """能力全景：**派生渲染**，不手写。

    每个工具的短标签来自 ``tool_domains.TOOL_LABELS``（与域表同处一处），按
    ``PANORAMA_ORDER`` 分段拼出。为什么必须派生而不是手写文字：手写版与注册表是
    两份独立数据，新增工具忘改全景 = 模型对该能力的认知永远缺失（实测手写版就已经
    漏了 XIRR 口径的组合收益工具）。完整性与派生正确性由 ``test_tool_budget`` 的
    三条全景守卫钉住。
    """
    sections = []
    for header, names in PANORAMA_ORDER:
        # internal 工具（连接器自发现元工具）不进模型认知：连标签都不出现在全景里。
        cap = '、'.join(TOOL_LABELS[n] for n in names if TOOL_LABELS.get(n) and is_agent_visible(n))
        if cap:
            sections.append('%s：%s；' % (header, cap))
    return PANORAMA_HEADER + ''.join(s + '\n' for s in sections)


#: **常驻**，不参与域预筛——预筛最大的风险不是「少给工具」，而是模型不知道自己缺什么：
#: 它会答「当前不支持」，把系统缺陷伪装成能力边界（实测：「那它和市场比呢」会让
#: 5 个基金工具消失）。整段落在预筛前后的公共前缀内，不打断缓存。
CAPABILITY_PANORAMA = render_capability_panorama()


def _param_seg(name: str, spec: dict, required: bool) -> str:
    """单个参数的紧凑声明：``name:type（语义）``，可选参数加 ``?``。

    enum 参数追加「值必取自可选值」硬约束：executor 校验 enum（不在集内的值直接拒绝），
    但清单里若不显式声明，模型会把可选值当建议——约束必须与校验同见。
    """
    seg = '%s%s:%s' % (name, '' if required else '?', spec.get('type') or 'any')
    desc = (spec.get('description') or '').strip()
    if desc:
        seg += '（%s）' % (INJECT_TAG if '服务端自动注入' in desc else desc)
    if 'enum' in spec:
        seg += '（值必取自可选值）'
    return seg


def render_tool(meta: dict) -> str:
    """把一个工具渲染成一行签名：``name(参数; …) -> 描述``。

    确定性输出（同样的元数据两次渲染逐字相同）是硬要求：否则前缀缓存永远命不中，
    且「预筛前后逐字一致」的 fail-open 判据也失去意义。
    """
    params = meta.get('parameters') or {}
    props: Dict[str, dict] = params.get('properties') or {}
    required = set(params.get('required') or ())
    args = '; '.join(_param_seg(name, spec, name in required) for name, spec in props.items())
    return '%s(%s) -> %s' % (meta['name'], args, meta.get('description') or '')


def render_catalog(tools: List[dict]) -> str:
    """把工具列表渲染成签名清单（一行一个）。

    internal 工具（连接器自发现元工具，如华宝 list_apis/schema）在这里被拦：
    它们仍活在注册表（派生链完整），但模型看不到签名、无从调用。可见性单一真源见
    ``tool_visibility``——不在装配期剔除，而在「渲染给模型」这道边界统一过滤。
    """
    return '\n'.join(render_tool(m) for m in tools if is_agent_visible(m['name']))


__all__ = [
    'CAPABILITY_PANORAMA',
    'INJECT_TAG',
    'PANORAMA_HEADER',
    'TOOL_LIST_HEADER',
    'render_capability_panorama',
    'render_catalog',
    'render_tool',
]
