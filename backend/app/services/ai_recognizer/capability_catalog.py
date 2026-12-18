# -*- coding: utf-8 -*-
"""Agent 能力目录：单一真源，**全派生**，注册即发现。

为什么需要这一层
----------------
前端原先维护一份硬编码能力清单（``agentQuickActions.AGENT_CAPABILITIES``），
新增 Skill / 工具不会自动出现在界面上，用户无从发现。本模块把后端已注册的能力
（工具 + Skill + 连接器）聚合成一份对外清单，前端所有展示端（空态目录、能力抽屉、
对话中浮现）都从 ``GET /api/agent/capabilities/`` 消费它——**新增一个能力只要进
注册表，就自动出现在所有界面**，不再手改前端。

派生的三条纪律（对应 issue #3742 验收）
--------------------------------------
1. **标签不另抄一份**：工具的短标签来自 ``tool_domains.TOOL_LABELS``（与域表同源），
   Skill 的标签来自 manifest.description 首句；都不在这里维护第二份中文名。
2. **展示名 = 真实可调用名**：每个工具条目的 ``key`` 就是 ``TOOLS_METADATA`` 里的
   ``name``，Skill 条目就是 manifest.name。守卫测试钉住「清单里的名字都能被真实
   调用」，杜绝「展示了做不到的空入口」。
3. **arg_mode 从 schema 派生**：工具 required 为空 → ``none``；含 fund_code / 其他
   标的参数 → ``inline``；Skill 是分析框架 → ``none``；连接器需要用户授权/标的 →
   ``inline``。前端据此决定「点即发」还是「就地填参」。

本模块只读、无副作用、不调用任何工具、不触发模型；切换 ``SKILLS_ENABLED`` 不影响
清单本身，Skill 条目用 ``requires_flag`` 标记，呈现口径交给前端。
"""

from __future__ import annotations

from app.services.ai_recognizer.skills_bridge import get_registry
from app.services.ai_recognizer.tool_domains import DOMAIN_TOOLS, TOOL_LABELS
from app.services.ai_recognizer.tools import TOOLS_METADATA
from app.services.skills.manifest import SkillManifest

#: 能力分组（对外稳定枚举）。前端按 group 分节渲染。
GROUP_ACCOUNT = 'account'  # 账户与市场（数据查询）
GROUP_FUND = 'fund'  # 单只基金（数据查询）
GROUP_MACRO = 'macro'  # 宏观与市场温度
GROUP_ANALYSIS = 'analysis'  # 分析框架（Skill）
GROUP_EXTERNAL = 'external'  # 外部数据（连接器 / MCP）

GROUP_LABELS: dict[str, str] = {
    GROUP_ACCOUNT: '账户与市场',
    GROUP_FUND: '单只基金',
    GROUP_MACRO: '宏观与市场',
    GROUP_ANALYSIS: '分析框架',
    GROUP_EXTERNAL: '外部数据',
}

#: 工具域 → 对外分组。
_DOMAIN_GROUP: dict[str, str] = {
    'account': GROUP_ACCOUNT,
    'fund': GROUP_FUND,
    'market': GROUP_MACRO,
    'macro': GROUP_MACRO,
    'mcp': GROUP_EXTERNAL,
    'connector': GROUP_EXTERNAL,
}


#: 工具名 → 域（从 DOMAIN_TOOLS 反推，不另抄）。常驻工具归账户组。
def _tool_domain_map() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for domain, names in DOMAIN_TOOLS.items():
        for name in names:
            mapping[name] = domain
    return mapping


#: 近期新增、前端要标「新」的能力。新增工具/Skill 后在此登记一次即可。
#: 这不是能力清单的一部分（不决定「有没有」），只是展示标记；忘了登记不影响可用性。
NEW_CAPABILITY_KEYS: frozenset[str] = frozenset(
    {
        'get_fund_style',
        'get_manager_tenure_returns',
        # 8 个 duan-yongping Skill 全标新（#3732 首批）
        'good-business',
        'business-model-evaluator',
        'right-business-people-price',
        'capability-circle',
        'opportunity-cost',
        'stop-doing-list',
        'ownership-mindset',
        'equanimity-mindset',
    }
)

#: 需标的的参数名（出现在 required 里即判为 inline）。
_TARGET_PARAMS = ('fund_code', 'mgr_code', 'symbol')

#: hint 的最长字符数（超长截断，保证卡片文案简短）。
_HINT_MAX_CHARS = 60


def _strip_markdown(text: str) -> str:
    """清掉描述里的 markdown 强调符（``**全期**`` → 全期），避免展示成星号。"""
    return (text or '').replace('**', '')


def _first_sentence(text: str, limit: int = _HINT_MAX_CHARS) -> str:
    """取描述首句并限长，作为 Skill 的短标签 / hint。纯字符串运算。"""
    clean = ' '.join(_strip_markdown(text).split())
    if not clean:
        return ''
    head = clean.split('：')[0].split('。')[0].strip()
    chosen = head or clean
    return chosen[:limit] + ('…' if len(chosen) > limit else '')


def _clean_label(label: str) -> str:
    """短标签去掉来源后缀（``天天基金经理（天天基金）`` → 天天基金经理）。

    ``TOOL_LABELS`` 已给连接器工具加过 ``（天天基金）`` / ``（MCP/xxx）`` 后缀，
    这里展示层再按 source 分节渲染，重复后缀属噪声。只剥这一种括号后缀，
    不动「资产总览（含总盈亏）」这类有语义的括号。
    """
    for suffix in ('（天天基金）', '（MCP/'):
        if suffix in label:
            head = label.split('（', 1)[0]
            return head.strip() or label
    return label


def _arg_mode(meta: dict) -> tuple[str, dict]:
    """从工具 schema 派生参数模式与参数约束。"""
    params = meta.get('parameters') or {}
    required = set(params.get('required') or ())
    if not required:
        return 'none', {}
    target = [p for p in required if p in _TARGET_PARAMS]
    if target:
        return 'inline', {'symbol': target[0]}
    # 有必填参数但不是标的（如 macro indicator）：也按 inline 处理，参数名原样给出
    return 'inline', {'symbol': sorted(required)[0]}


def _triggers_from_tool(meta: dict, label: str) -> list[str]:
    """从工具标签与名字派生触发词（不用 description 全文，避免噪声）。"""
    words: list[str] = []
    for w in (label, meta['name']):
        if w:
            words.append(w)
    # 标签里「（…）」内的别名也作为触发词（如「资产总览（含总盈亏）」）
    if '（' in label and '）' in label:
        inner = label.split('（', 1)[1].split('）', 1)[0]
        if inner:
            words.append(inner)
    # 去重保序
    seen: set[str] = set()
    out: list[str] = []
    for w in words:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out


def _tool_capability(meta: dict, domain_map: dict[str, str]) -> dict:
    """把一个工具元数据渲染成能力条目（全派生）。"""
    name = meta['name']
    domain = domain_map.get(name, 'account')
    group = _DOMAIN_GROUP.get(domain, GROUP_ACCOUNT)
    label = _clean_label(TOOL_LABELS.get(name) or name)
    arg_mode, arg_schema = _arg_mode(meta)
    return {
        'key': name,
        'label': label,
        'hint': _first_sentence(meta.get('description') or ''),
        'group': group,
        'arg_mode': arg_mode,
        'arg_schema': arg_schema,
        'sample_ask': '',  # 由前端基于 label 生成「问一句」；后端不硬编码问句
        'triggers': _triggers_from_tool(meta, label),
        'source': 'tool',
        'boundary': '',
        'is_new': name in NEW_CAPABILITY_KEYS,
        'icon_key': name,
        'requires_flag': None,
    }


def _skill_capability(manifest: SkillManifest) -> dict:
    """把一个 Skill manifest 渲染成能力条目（分析框架，零参数）。

    短标签取 ``triggers[0]``（manifest 里就是「好生意」「能力圈」这类短词），
    而非整句 description——后者适合作 hint，当标题太长。零硬编码：新增 Skill
    只要写好 triggers 就自动有好标签。
    """
    hint = _first_sentence(manifest.description)
    label = manifest.triggers[0] if manifest.triggers else (hint or manifest.name)
    return {
        'key': manifest.name,
        'label': label,
        'hint': hint,
        'group': GROUP_ANALYSIS,
        'arg_mode': 'none',
        'arg_schema': {},
        'sample_ask': '',
        'triggers': list(manifest.triggers),
        'source': 'skill',
        'boundary': '仅提供分析框架，不提供数据、不给买卖结论',
        'is_new': manifest.name in NEW_CAPABILITY_KEYS,
        'icon_key': 'analysis',
        'requires_flag': 'SKILLS_ENABLED',
    }


def build_capability_catalog(*, include_skills: bool = True) -> list[dict]:
    """聚合全部能力，返回按 (group, key) 排序的清单（确定性输出）。

    每条都带唯一 ``key``；工具 key 与 `TOOLS_METADATA.name` 一致，Skill key 与
    manifest.name 一致。守卫测试校验「清单里的工具名都在注册表里」。

    ``include_skills=False`` 时剔除 Skill 条目：``SKILLS_ENABLED`` 关闭时这些
    框架不会被 Agent 加载，展示成可点卡片＝空入口。过滤放在真源而非前端，
    前端只管渲染「后端说能用的」。
    """
    domain_map = _tool_domain_map()
    capabilities: list[dict] = []

    for meta in TOOLS_METADATA:
        capabilities.append(_tool_capability(meta, domain_map))

    if include_skills:
        for manifest in get_registry().list_enabled():
            capabilities.append(_skill_capability(manifest))

    capabilities.sort(key=lambda c: (c['group'], c['key']))
    return capabilities


def catalog_summary(capabilities: list[dict]) -> dict:
    """清单摘要：总数 + 分组计数（对外只读信封用）。"""
    by_group: dict[str, int] = {}
    for cap in capabilities:
        by_group[cap['group']] = by_group.get(cap['group'], 0) + 1
    return {'count': len(capabilities), 'by_group': by_group}


__all__ = [
    'GROUP_LABELS',
    'NEW_CAPABILITY_KEYS',
    'build_capability_catalog',
    'catalog_summary',
]
