# -*- coding: utf-8 -*-
"""常驻工具 ``resolve_target``：名称 → 代码的**模型侧**入口。

为什么要单独给模型一个工具
--------------------------
2026-12-20 实测的失败链是「模型缺标的 → prompt 让它追问用户 → 用户也不知道编码 →
这一问无解」。执行前的槽位规范化（``param_slots``）只能兜住「模型已经把名称当参数发出来」
的情形；模型主动决定「先去查这个名字对应哪只基金」时需要一个**真实可调用**的工具，
否则它只能凭记忆编代码，或者放弃。

装配与可见性
------------
- 元数据与执行器在这里，装配走 ``tools_domain``（与各域工具同一条链），
  这样 ``tools.py`` 的体量基线不必增长。
- 可见性 ``AGENT_ONLY``：它是「工具的工具」，不该出现在用户的能力卡目录里
  （用户点一张「标的解析」卡没有意义），但模型在**任何域**都得看得见——
  故同时进 ``tool_domains.CORE_TOOLS``（常驻，不参与域预筛）。
"""

from typing import Callable, Dict, List, NamedTuple, Optional

from app.services.ai_recognizer.tool_visibility import ToolVisibility


class ResolveToolSpec(NamedTuple):
    """解析类工具声明（字段语义与 connector/etf 的 spec 表一致）。"""

    summary: str
    visibility: ToolVisibility = ToolVisibility.AGENT_ONLY


#: 白名单真源：可见性声明长在工具自己身上（``tool_visibility`` 直接读这张表）。
RESOLVE_TOOLS: Dict[str, ResolveToolSpec] = {
    'resolve_target': ResolveToolSpec(
        '把用户说的名称（基金名/投顾组合名/基金经理/指数/股票，支持拼音与代码）解析成工具要求的规范代码；'
        '需要标的代码但用户只给了名称时先调用本工具，不要向用户索要代码。'
        '返回 candidates 多于一个时，请列出候选让用户选，不要自己挑一个。'
    ),
}

#: 未指定 kind 时的探测顺序：基金最常见，其次投顾组合、指数、证券、经理。
_KIND_PROBE = ('fund', 'advisor', 'index', 'stock', 'manager')

#: 每个候选最多回多少字（避免把长名称整段塞进上下文）
_NAME_CAP = 40


def _clip(text: str) -> str:
    clean = ' '.join(str(text or '').split())
    return clean if len(clean) <= _NAME_CAP else clean[:_NAME_CAP] + '…'


def _resolve_one(kind: str, query: str) -> dict:
    # 会话交给 resolver 开（market 域）：基金/经理/指数/证券名录都在 market 库，
    # 在工具层开应用库会话会在双库模式下「查得到但一条都没有」。
    from app.services.ai_recognizer.target_resolver import resolve_slot

    resolution = resolve_slot(kind, query)
    return {
        'kind': resolution.kind,
        'status': resolution.status,
        'via': resolution.via,
        'candidates': [
            {'code': item.get('code'), 'name': _clip(item.get('name') or ''), 'kind': item.get('kind')}
            for item in resolution.candidates
        ],
    }


def _tool_resolve_target(params: dict) -> dict:
    """执行器：返回 candidates 供模型下一步使用（多候选也是成功，不是失败）。"""
    query = str((params or {}).get('query') or '').strip()
    if not query:
        return {'status': 'none', 'query': '', 'candidates': [], 'hint': 'query 为空：请传用户提到的名称或代码。'}
    kind = str((params or {}).get('kind') or '').strip()
    kinds = (kind,) if kind else _KIND_PROBE
    fallback: Optional[dict] = None
    for candidate_kind in kinds:
        result = _resolve_one(candidate_kind, query)
        if result['status'] in ('exact', 'unique', 'ambiguous'):
            result['query'] = query
            if result['status'] == 'ambiguous':
                result['hint'] = '多个候选：请让用户选择其中一个，或换一个更完整的名称。'
            return result
        fallback = fallback or result
    out = fallback or {'kind': kind or 'fund', 'status': 'none', 'via': None, 'candidates': []}
    out['query'] = query
    out['hint'] = (
        '本地资产/自选与名录里没有查到该标的：如实告知用户没有这个名字，不要凭空猜代码；'
        '可改用对应数据源自带的搜索工具，或请用户补充更完整的名称。'
    )
    return out


def install_resolve_tools(register: Callable[[str, Callable], None], metadata: List[dict]) -> None:
    """装配解析类工具（import 期，不读库、不触上游）。"""
    metadata.append(
        {
            'name': 'resolve_target',
            'description': RESOLVE_TOOLS['resolve_target'].summary
            + '（返回 {status, candidates:[{code,name}]}；status=ambiguous 表示多候选，必须让用户选）',
            'parameters': {
                'type': 'object',
                'properties': {
                    'query': {'type': 'string', 'description': '用户提到的名称/拼音/代码，原样传入，不要自己纠错'},
                    'kind': {
                        'type': 'string',
                        'enum': ['fund', 'advisor', 'manager', 'index', 'stock'],
                        'description': '标的种类；不确定时省略，由服务端按基金→投顾组合→指数→证券→经理顺序探测',
                    },
                },
                'required': ['query'],
            },
        }
    )
    register('resolve_target', _tool_resolve_target)


__all__ = ['RESOLVE_TOOLS', 'ResolveToolSpec', 'install_resolve_tools']
