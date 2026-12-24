# -*- coding: utf-8 -*-
"""工具面的**服务端权威上下文**（P1 越权防线的唯一实现，从 ``tools.py`` 拆出）。

为什么单独成模块
----------------
``tools.py`` 被 ``scripts/guard_service_size.py`` 冻结（只减不增），而组合工具的
组合维度需要与既有核心工具**共用同一份**「服务端覆盖 / 可见集合」口径。

照 ``tool_session.py`` 的先例拆出来，而不是在新工具模块里另写一份
``params.get('visible_ledger_ids')``：那份三态语义（``None`` = 判定不出主体、
空集 = 一个账户都看不见）是 D127 的安全边界，抄第二份必漂——抄的人只会照抄
「有值就收窄」，把 ``None`` 也收窄成空集，于是本地 MCP / 离线直调突然什么数据
都拿不到（静默故障，不是报错）。

契约
----
- 模型 / 前端回传的参数只是**候选值**；本模块只认 ``server_ctx`` 注入的权威值，
  ``_INTERNAL_CTX_KEYS`` 一律先剔除候选里的伪造值再注入（伪造 ``user_id``
  等于借别人的凭证 / 额度，2026-12-16）；
- 覆盖只对「该工具 schema 声明过的键」生效——未声明的键仍按未知参数拒绝，
  两头都堵死；
- ``apply_server_context`` 需要 ``TOOLS_METADATA`` 查 schema，函数体内**局部导入**
  （``tools`` 在 import 期会经 ``tools_domain`` 反向 import 各域工具模块，
  模块级互相 import 会成环）。局部导入的成本是一次 ``sys.modules`` 查找。
"""

from typing import Optional

#: 服务端**内部**上下文键：不进任何工具的 schema（模型看不到、也传不进来），
#: 由 ``apply_server_context`` 强制注入、校验时放行。
#: 不进 schema：``visible_ledger_ids``/``user_id`` 是授权结果，模型若能填就等于自己发牌
#: （user_id 决定第三方 skill 用谁的凭证、烧谁额度，2026-12-16）；单独成集合是为校验放行。
_INTERNAL_CTX_KEYS = frozenset({'visible_ledger_ids', 'user_id'})


def apply_server_context(tool_name: str, params: dict, server_ctx: dict) -> dict:
    """服务端权威值覆盖候选参数（schema 声明键 + 内部键）；返回新 dict。

    安全红线：内部键（``visible_ledger_ids``/``user_id``）只认 server_ctx——先剔除
    候选里模型伪造的值再注入，否则伪造 user_id 就能借别人的凭证 / 额度（2026-12-16）。
    """
    from app.services.ai_recognizer.tools import TOOLS_METADATA

    meta = next((t for t in TOOLS_METADATA if t['name'] == tool_name), None)
    if not meta:
        return params  # 未知工具：原样交给 _validate_params 报「未知工具」
    props = meta['parameters'].get('properties', {})
    merged = dict(params)
    for key in _INTERNAL_CTX_KEYS:
        merged.pop(key, None)  # 内部键不进 schema；伪造值一律剔除
        if server_ctx and key in server_ctx:
            merged[key] = server_ctx[key]
    if server_ctx:
        merged.update({k: v for k, v in server_ctx.items() if k in props})
    return merged


def server_family_id(params: dict) -> int:
    """取注入后的 family_id；缺省回退 1（与 core.auth.get_family_id 口径一致）。"""
    try:
        return int(params.get('family_id') or 1)
    except (TypeError, ValueError):
        return 1


def server_visible_ids(params: dict) -> Optional[set]:
    """取注入后的可见账户集合；``None`` = 该路径没有身份上下文（不做可见性筛）。

    ``None`` 与空集的语义**必须**分开：空集是「这个用户一个账户都看不见」（真有可能，
    比如未登录且没有任何 shared 账户），此时应当什么都不返回；``None`` 是「判定不出主体」
    （MCP stdio 本地单用户、离线脚本），此时与改造前逐字一致。

    为什么缺键时选择「不筛」而不是「全部挡掉」：agent 的入口有两条，HTTP 路径必注入
    （``domains/agent/views.py``），MCP 路径只有 ``family_id`` 环境变量、没有用户身份。
    若把缺键读成空集，本地 MCP 的 agent 会突然什么数据都拿不到——那是故障不是安全。
    """
    value = params.get('visible_ledger_ids')
    if value is None:
        return None
    try:
        return {int(v) for v in value}
    except (TypeError, ValueError):
        return None


__all__ = [
    '_INTERNAL_CTX_KEYS',
    'apply_server_context',
    'server_family_id',
    'server_visible_ids',
]
