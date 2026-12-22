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

from app.services.ai_recognizer import param_slots
from app.services.ai_recognizer.skills_bridge import get_registry
from app.services.ai_recognizer.tool_domains import DOMAIN_TOOLS, TOOL_LABELS
from app.services.ai_recognizer.tool_visibility import is_catalog_visible
from app.services.ai_recognizer.tools import TOOLS_METADATA
from app.services.ai_recognizer.tools_connector import CONNECTOR_TOOLS
from app.services.ai_recognizer.tools_etf import ETF_TOOLS
from app.services.ai_recognizer.tools_mcp import MCP_TOOLS, ensure_mcp_tools
from app.services.mcp.token_policy import card_name, connect_card
from app.services.skills.manifest import SkillManifest

#: 能力分组（对外稳定枚举）。前端按 group 分节渲染。
GROUP_ACCOUNT = 'account'  # 账户与市场（数据查询）
GROUP_FUND = 'fund'  # 单只基金（数据查询）
GROUP_MACRO = 'macro'  # 宏观与市场温度
GROUP_ANALYSIS = 'analysis'  # 分析框架（Skill）
GROUP_EXTERNAL = 'external'  # 外部数据（连接器 / MCP）

#: 分组**展示名**用「用户要做什么」而不是「工具属于哪个域」（2026-12-19）。
#: 旧的「账户与市场 / 单只基金 / 宏观与市场 / 分析框架 / 外部数据」是数据源视角：
#: 用户想的是「我的钱怎么样了」，分组想的是「这条工具挂在哪个域」。实测 40 项能力
#: 里 14 项外部数据源（万得 / 天天 / 华泰 / 易方达 / 南方 / 华宝）挤在一节，
#: 名称又全是厂商名，翻起来像接口文档。
#: 只改展示名，**不动 group key**：key 是 API 契约，前端 GROUP_ORDER 与域表都按它走。
GROUP_LABELS: dict[str, str] = {
    GROUP_ACCOUNT: '查我的账',
    GROUP_FUND: '查某只基金',
    GROUP_MACRO: '看市场',
    GROUP_ANALYSIS: '分析框架',
    GROUP_EXTERNAL: '外部数据源',
}

#: 工具域 → 对外分组。
_DOMAIN_GROUP: dict[str, str] = {
    'account': GROUP_ACCOUNT,
    'fund': GROUP_FUND,
    'market': GROUP_MACRO,
    'macro': GROUP_MACRO,
    'mcp': GROUP_EXTERNAL,
    'connector': GROUP_EXTERNAL,
    'etf': GROUP_EXTERNAL,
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
        'get_fund_diagnosis',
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

#: hint 的最长字符数（超长截断，保证卡片文案简短）。
_HINT_MAX_CHARS = 60

#: 就地填参的字段说明最长字符数（能力卡占位符用，前端**不**再自己编文案）。
_PARAM_DESC_MAX_CHARS = 60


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
    for suffix in ('（天天基金）', '（MCP/', '（ETF数据）'):
        if suffix in label:
            head = label.split('（', 1)[0]
            return head.strip() or label
    return label


def _connection_card(name: str) -> str | None:
    """该能力需要用户先连接哪张卡片（provider key）；用户连不了的服务返回 ``None``。

    口径与凭据路由同一份（``token_policy``）：
    - 连接器工具（``tools_connector.CONNECTOR_TOOLS``）⇒ ``ttfund``（扫码登录，用户额度）；
    - MCP 白名单里**用户能自己连**的 provider（``tzzb`` / ``qieman`` / ``wind_*``）⇒
      折叠后的卡片 key（``wind_*`` → ``wind``）。有用户身份时这些能力用用户的 Token，
      没连就用不了 ⇒ 能力卡要标「需连接」并给「去连接」入口；
    - 用户连不了的服务（``jnami`` / ``seefundgo``，平台自带 Token）⇒ ``None``
      （挂上会诱导用户去连一个根本不用连的服务）。
    """
    if name in CONNECTOR_TOOLS:
        return 'ttfund'
    spec = MCP_TOOLS.get(name)
    if spec is None:
        return None
    return connect_card(spec.provider)


def _etf_provider(name: str) -> str:
    """ETF 工具对应的 provider（从 ``CAPABILITIES`` 反查，不另抄映射）。"""
    if name not in ETF_TOOLS:
        return ''
    from app.services.etf_connectors.service import CAPABILITIES

    return next((cap.provider for cap in CAPABILITIES if cap.key == name), '')


def _provider_name(name: str) -> str | None:
    """能力的提供商中文名（低调展示用；与「需连接」无关，平台凭据能力也可有）。

    - MCP 工具：取白名单条目的 provider，经 card_name 折叠分域别名并译中文
      （wind_stock/fund/index -> 万得，qieman -> 且慢，tzzb -> 同花顺投资账本）；
    - 连接器工具（天天基金）：ttfund -> 天天基金；
    - ETF 数据工具：从 ``CAPABILITIES`` 反查 provider 后译中文；
    - 自有工具 / Skill：无外部提供商，返回 None。
    """
    if name in CONNECTOR_TOOLS:
        return card_name('ttfund')
    provider = _etf_provider(name)
    if provider:
        return card_name(provider)
    spec = MCP_TOOLS.get(name)
    return card_name(spec.provider) if spec else None


def _connected_providers(user_id) -> frozenset[str]:
    """该用户已连接的卡片集合；无用户身份时返回空集（不猜「已连」）。

    只读状态列、不解密：走 ``user_credentials.connected_providers``。
    """
    if user_id is None:
        return frozenset()
    from app.services.mcp.user_credentials import connected_providers

    return connected_providers(user_id)


def _arg_mode(meta: dict) -> tuple[str, dict]:
    """从工具 schema 派生输入模式与就地填参字段（2026-12-20 槽位化，替代按参数名硬猜）。

    - 必填里有**标的**（基金/经理/指数/证券/组合）→ ``inline``：能力卡开搜索框，
      名称或代码都能收（名称由执行层 ``param_slots`` 换码）；
    - 必填里有**自由文本**（question/query/keyword…）→ ``text``：普通输入框，
      用户输入原文就是问句。旧实现把这类参数也当标的，于是宏观卡片要求输「6 位基金代码」；
    - 其余 → ``none``（只有服务端注入参数或非目标必填参数的工具）。
    """
    params = meta.get('parameters') or {}
    required = list(params.get('required') or ())
    props = params.get('properties') or {}
    targets = [name for name in required if param_slots.slot_kind(name) in param_slots.INLINE_KINDS]
    texts = [name for name in required if name in param_slots.FREE_TEXT_PARAMS]
    chosen = targets or texts
    if not chosen:
        return 'none', {}
    entries = [
        {
            'name': name,
            'kind': param_slots.slot_kind(name) or param_slots.KIND_TEXT,
            'required': True,
            'description': _first_sentence((props.get(name) or {}).get('description') or '', _PARAM_DESC_MAX_CHARS),
        }
        for name in chosen
    ]
    return ('inline' if targets else 'text'), {'params': entries, 'symbol': chosen[0]}


def _capability_card(name: str) -> str | None:
    """能力的连接卡片 key；ETF 工具从 ``CAPABILITIES`` 反查 provider，不另抄映射。"""
    card = _connection_card(name)
    if card is not None:
        return card
    provider = _etf_provider(name)
    return connect_card(provider) if provider else None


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


def _tool_capability(meta: dict, domain_map: dict[str, str], connected: frozenset[str] = frozenset()) -> dict:
    """把一个工具元数据渲染成能力条目（全派生）。

    ``connected`` 是「该用户已连接的卡片集合」：未连接的服务条目**仍然列出**
    （不隐藏 —— 隐藏 = 用户不知道有这能力 = 不会去连），只是 ``connected=False``
    并由前端给出「去连接」入口（跳数据连接页并带 ``?provider=``）。
    """
    name = meta['name']
    domain = domain_map.get(name, 'account')
    group = _DOMAIN_GROUP.get(domain, GROUP_ACCOUNT)
    label = _clean_label(TOOL_LABELS.get(name) or name)
    arg_mode, arg_schema = _arg_mode(meta)
    card = _capability_card(name)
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
        # 需连接第三方服务：卡片 key（未连时前端给「去连接」→ /settings/mcp-connections?provider=）
        # + 中文名（卡片文案「需连接 万得」）；平台凭据的能力两者都是 None。
        'requires_connection': card,
        'connection_name': card_name(card) if card else None,
        'connected': (card in connected) if card else True,
        'provider_name': _provider_name(name),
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
        'requires_connection': None,
        'connection_name': None,
        'connected': True,
        'provider_name': None,
    }


def build_capability_catalog(*, include_skills: bool = True, user_id=None) -> list[dict]:
    """聚合全部能力，返回按 (group, key) 排序的清单（确定性输出）。

    每条都带唯一 ``key``；工具 key 与 `TOOLS_METADATA.name` 一致，Skill key 与
    manifest.name 一致。守卫测试校验「清单里的工具名都在注册表里」。

    ``user_id`` 给了才读连接态（``connected`` 字段）；不给则所有「需连接」条目
    一律 ``connected=False``（不隐藏、不猜「已连」）。两次调用逐字相同的前提是
    同一用户、同一连接态 —— 连接态变了清单跟着变，这是**事实变化**不是抖动。

    ``include_skills=False`` 时剔除 Skill 条目：``SKILLS_ENABLED`` 关闭时这些
    框架不会被 Agent 加载，展示成可点卡片＝空入口。过滤放在真源而非前端，
    前端只管渲染「后端说能用的」。
    """
    domain_map = _tool_domain_map()
    capabilities: list[dict] = []
    connected = _connected_providers(user_id)
    # MCP 工具是懒加载的（采样表 ∩ 白名单）：冷进程没跑过对话时注册表里一条都没有，
    # 目录会少 57 条（#1679 缺口）。这里显式走同一入口（进程内注册 + TTL 缓存，
    # 不改库、不打上游），于是「冷进程 / 热进程」看到同一份清单。
    ensure_mcp_tools()

    for meta in TOOLS_METADATA:
        # 可见性分层：agent_only/internal 工具不进用户能力目录（单一真源见 tool_visibility）。
        # 这些工具仍可被 Agent 按自然语言调用，只是不作为可点卡片诱导主动点击。
        if not is_catalog_visible(meta['name']):
            continue
        capabilities.append(_tool_capability(meta, domain_map, connected))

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
