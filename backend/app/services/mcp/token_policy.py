# -*- coding: utf-8 -*-
"""MCP 凭据归属策略：**用户能自己连的服务，一律用用户自己的 Token**（源 issue #1679）。

## 为什么单独一个模块

路由（``credentials.resolve_token``）、凭据存储（``user_credentials``）与连接页
（``provider_catalog``）三处要读同一份「谁归用户」的事实；写在任一处都会让另外两处
各自抄一遍，接第 N 家服务时必然有一处漏掉。本模块**零依赖**（不 import 模型 / DB /
凭据），故可以被这三处任意顺序导入，不会成环。

## 两条事实

1. **用户可连接的 provider**（:data:`USER_CONNECTABLE`）：数据连接页上架的服务
   （同花顺 ``tzzb`` / 且慢 ``qieman`` / 万得 ``wind``）。这些 provider 的**用户上下文
   调用**只认用户自己的 Token —— 用户没连就报「需要你本人配置 Token」，绝不借平台
   额度（`resolve_token` 的 ``user_id is not None`` 分支）。
2. **分域别名**（:data:`CREDENTIAL_ALIAS`）：万得同一张 Bearer 对指数 / 股票 / 基金 /
   宏观各 vserver 都有效，但协议形状不同被拆成四家 provider；用户在连接页连的是
   ``wind`` 一张卡，故 ``wind_*`` 的凭据读写都落到 ``wind`` 那一行上
   （:func:`credential_key`）—— 否则用户连了却查不到（查的是空行）。

判据是「**有没有用户身份**」而不是 scope：scope 回答的是「没有用户上下文时该不该抛错」，
公开能力那一档（指数 / 估值）在有用户身份时同样要用用户的 Token，否则平台额度被所有
登录用户白用，这正是本 issue 要治的形态。后台 job / 定时采样 / 探针没有用户身份
（``user_id is None``），继续走平台 Token，行为与改动前逐字一致。
"""

from typing import Optional

#: 用户可自带凭据连接的 provider（数据连接页上架的服务）。
#: ETF/指数数据四家（htbr/efund/etfirst/fsfund）同样开放用户自带 Key：
#: 用户上下文调用烧自己的额度，后台批量 job 无身份走系统 Key（见 etf_connectors.service）。
USER_CONNECTABLE: frozenset[str] = frozenset(
    {'tzzb', 'qieman', 'wind', 'htbr', 'efund', 'etfirst', 'fsfund'}
)

#: 卡片 provider → 展示名（能力卡的「需连接 X」与数据连接页同口径）。
#: ``ttfund`` 是扫码登录连接器（不在 MCP provider 注册表里），同样是用户自带凭据。
CARD_NAMES: dict[str, str] = {
    'tzzb': '同花顺投资账本',
    'qieman': '且慢',
    'wind': '万得',
    'ttfund': '天天基金',
    'htbr': '华泰柏瑞ETF',
    'efund': '易方达指数直通车',
    'etfirst': '南方基金ETFirst',
    'fsfund': '华宝基金ETF指数',
}

#: 分域别名 → 用户实际连接的那张卡。
CREDENTIAL_ALIAS: dict[str, str] = {
    'wind_stock': 'wind',
    'wind_fund': 'wind',
    'wind_index': 'wind',
}


def is_user_connectable(provider: str) -> bool:
    """该 provider 是否「用户可自带凭据连接」（上架服务或其分域别名）。"""
    return provider in USER_CONNECTABLE or provider in CREDENTIAL_ALIAS


def credential_key(provider: str) -> str:
    """用户凭据实际存在哪张卡上（分域别名折叠到 ``wind``）。"""
    return CREDENTIAL_ALIAS.get(provider, provider)


def credential_domains(card: str) -> tuple[str, ...]:
    """该卡片背后还有哪些分域（``wind`` → 三个直连域；其余卡没有分域）。

    读者是连接校验（``connection_check``）：用户连了一张卡，要把这张卡旗下**每个**
    vserver 的 ``tools/list`` 都采样一遍，否则他那张卡连上了、Agent 工具面却没装载
    （白名单条目按 provider 匹配采样行）。
    """
    return tuple(name for name, key in CREDENTIAL_ALIAS.items() if key == card)


def card_name(provider: str) -> str:
    """该 provider 对应的数据连接卡片中文名（未登记回落 provider 原名，不猜中文）。"""
    card = credential_key(provider)
    return CARD_NAMES.get(card, card or provider)


#: provider → 用户连接页上的卡片 key（能力卡「去连接」跳转用，与 provider 同名）。
CONNECT_CARD = {
    'tzzb': 'tzzb',
    'qieman': 'qieman',
    'wind': 'wind',
    'htbr': 'htbr',
    'efund': 'efund',
    'etfirst': 'etfirst',
    'fsfund': 'fsfund',
}


def connect_card(provider: str) -> Optional[str]:
    """该 provider 的「去连接」指向哪张卡片；用户连不了的服务返回 ``None``。

    判据是 :func:`is_user_connectable`：平台自带 Token 的服务（jnami / seefundgo）
    不给「去连接」入口 —— 那会诱导用户去连一个根本不用连的服务。
    """
    if not is_user_connectable(provider):
        return None
    return CONNECT_CARD.get(credential_key(provider), credential_key(provider))


def uses_user_token(provider: str, user_id: Optional[object]) -> bool:
    """这次调用该不该用用户自己的 Token（判据：有用户身份 + 该服务用户能自己连）。"""
    return user_id is not None and is_user_connectable(provider)


__all__ = [
    'CARD_NAMES',
    'CREDENTIAL_ALIAS',
    'USER_CONNECTABLE',
    'CONNECT_CARD',
    'card_name',
    'connect_card',
    'credential_domains',
    'credential_key',
    'is_user_connectable',
    'uses_user_token',
]
