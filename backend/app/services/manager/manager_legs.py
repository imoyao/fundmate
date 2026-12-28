# -*- coding: utf-8 -*-
"""三因子腿的**口径注册表**：可选配置 + 单一实现（#4042）。

## 为什么要有注册表，而不是把指数代码当参数透传

用户 12-23 说「成长有哪些可选、价值有哪些可选，如果都是可选配置就更好了」。但「让用户
填任意指数代码」被否掉过一次：可复现性与数据质量都无法保证——某天填进去的代码没有历史、
或换了口径，同一页面两次打开给出不同 α，而界面上看不出差别。

注册表把「可选」限定在**预先标定、本地有完整历史、且知道它和默认口径差在哪**的几套组合上：

| `legs` | 风格腿 | 小盘腿 | 回答的问题 |
|---|---|---|---|
| `default` | 大盘成长 − 大盘价值（399372−399373，市值中性） | 万得微盘（8841431） | 默认口径 |
| `gem_style` | 创业板指 − 大盘价值（399006−399373） | 万得微盘 | 「成长」换成更偏成长的指数后，α 还站得住吗 |
| `csi500_size` | 与默认同 | 中证500（000905） | 「小盘」换成中盘后，小盘暴露还剩多少 |
| `gem_csi500` | 创业板指 − 大盘价值 | 中证500 | 两个维度同时换（极端口径，看 α 的稳健性） |

**只做这四套**是刻意的：注册表的价值在于「每一套都能说清它为什么存在」，不在于数量。

## 腿必须进指纹（否则缓存会串）

`ManagerAnalysisCache` 的唯一键含 fingerprint，而 fingerprint 的原料里有「各数据源最新
日期」。腿一换，用到的指数就换了一批，那些指数的截止日本来就不同——但**不能靠这个巧合**
去区分：两个口径刚好在同一天都有数据时就会撞同一个指纹，页面拿到的就是上一次口径的结论。
故 `legs` 作为显式字段进指纹（见 `AnalysisInputs.legs`）。

## 与 `ALGO_VERSION` 的关系

注册表本身带 `CALIBER_VERSION`：**新增/修改任何一套腿的构造都要 bump 它**，并同步
`manager_deep_analysis.ALGO_VERSION`——两者都在指纹里，任一变化即全量失效。
「口径变了但缓存没失效」是这类分析最贵的错误：旧值不是「旧」，是「错」。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Mapping, Tuple

#: 口径版本：新增腿 / 改腿构造 / 改股息漂移都要 bump（进指纹）
CALIBER_VERSION = 'v1'

#: 默认市场腿：偏股混合型基金指数（同类平均，比合同基准更能说明真实能力）
DEFAULT_MARKET = '885001.WI'
#: 默认比较基准的中文名（给界面展示用，不让用户只看一串指数代码）
DEFAULT_MARKET_LABEL = '偏股混合型基金指数'


@dataclass(frozen=True)
class LegPreset:
    """一套可选的因子腿组合。

    Attributes:
        key: 稳定标识（进指纹、进 URL 参数），改含义必须换 key。
        label: 界面上的短名。
        growth / value: 风格腿的两个端点（`style = growth − value − 股息漂移`）。
        small: 小盘腿指数（`size = small − market`）。
        style_label / size_label: 各维度的解释，用于「你正在看哪套口径」的说明。
        note: 与默认口径的差别（一句话），界面直接展示，避免用户以为只是换了颜色。
    """

    key: str
    label: str
    growth: str
    value: str
    small: str
    style_label: str
    size_label: str
    note: str


#: 注册表：**唯一**的腿配置来源（前端下拉、后端解析、文档都读它）
PRESETS: Mapping[str, LegPreset] = {
    'default': LegPreset(
        key='default',
        label='默认对比方案',
        growth='399372.SZ',
        value='399373.SZ',
        small='8841431.WI',
        style_label='大盘成长指数与大盘价值指数的走势差',
        size_label='万得微盘股指数',
        note='比较基准为偏股混合型基金指数；成长价值参照为大盘成长指数与大盘价值指数的走势差，小盘参照为万得微盘股指数',
    ),
    'gem_style': LegPreset(
        key='gem_style',
        label='成长改用创业板指对比',
        growth='399006.SZ',
        value='399373.SZ',
        small='8841431.WI',
        style_label='创业板指与大盘价值指数的走势差',
        size_label='万得微盘股指数',
        note='成长参照由大盘成长换成创业板指：对偏成长的经理更敏感，但会混入中盘股表现',
    ),
    'csi500_size': LegPreset(
        key='csi500_size',
        label='小盘改用中证500对比',
        growth='399372.SZ',
        value='399373.SZ',
        small='000905.SH',
        style_label='大盘成长指数与大盘价值指数的走势差',
        size_label='中证500指数',
        note='小盘参照由微盘股换成中证500：用来分辨小盘风格中有多少其实来自中盘股',
    ),
    'gem_csi500': LegPreset(
        key='gem_csi500',
        label='成长与小盘同时替换',
        growth='399006.SZ',
        value='399373.SZ',
        small='000905.SH',
        style_label='创业板指与大盘价值指数的走势差',
        size_label='中证500指数',
        note='同时替换成长与小盘参照指数：只用于检验超额结论是否稳健，不作为默认结论',
    ),
}

DEFAULT_KEY = 'default'


def resolve(key: str | None) -> LegPreset:
    """按 key 取预设；未知 / 空值回落默认（**不抛异常**：URL 参数不该把整页打成 500）。

    回落是显式的：返回的 `preset.key` 会原样出现在响应的 `legs` 里，用户能看出
    「我传的口径没被接受，用的是默认」。
    """
    return PRESETS.get((key or '').strip() or DEFAULT_KEY) or PRESETS[DEFAULT_KEY]


def options() -> List[Dict[str, str]]:
    """给前端的可选项（顺序即展示顺序，`default` 恒排第一）。"""
    return [
        {'key': p.key, 'label': p.label, 'note': p.note, 'style': p.style_label, 'size': p.size_label}
        for p in PRESETS.values()
    ]


def index_codes(preset: LegPreset) -> Tuple[str, str, str, str]:
    """`(market, small, growth, value)`——加载序列与写指纹都只认这一个顺序。"""
    return (DEFAULT_MARKET, preset.small, preset.growth, preset.value)


def describe(preset: LegPreset) -> Dict[str, str]:
    """出参里的 `legs` 块：让页面能说清「现在这套结论是按什么口径算的」。"""
    market, small, growth, value = index_codes(preset)
    return {
        'key': preset.key,
        'label': preset.label,
        'market': market,
        'market_label': DEFAULT_MARKET_LABEL,
        'small': small,
        'growth': growth,
        'value': value,
        'style_label': preset.style_label,
        'size_label': preset.size_label,
        'note': preset.note,
        'caliber_version': CALIBER_VERSION,
    }


__all__ = [
    'CALIBER_VERSION',
    'DEFAULT_KEY',
    'DEFAULT_MARKET',
    'PRESETS',
    'LegPreset',
    'describe',
    'index_codes',
    'options',
    'resolve',
]
