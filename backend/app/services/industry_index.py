# -*- coding: utf-8 -*-
"""个股 → 申万一级行业指数（#3803）。

## 这张卡要解决的具体错配

用户问「隆基绿能所属行业指数（光伏产业指数）的估值」时，链路里其实**两种口径混在一起**：

- 「电力设备」是**申万一级行业**（`security_industry_maps.scheme='sw1'`：`601012` → `801730`），
  本地有数据、有代码空间；
- 「光伏产业指数 `931151.CSI`」是**主题指数**，与行业归属不是同一件事，二者不能互相顶替；
- 而 Agent 只把「所属行业指数」这段**模糊名称**塞进 Wind 的 `get_index_fundamentals`
  （上游认名称不认语义），2026-12-20 实测该问句直接返回
  `McpBadResponse … 没找到数据`：既没拿到估值，也没告诉用户「这是两个口径」。

本模块提供**唯一一条确定性通道**：证券代码 → `sw1` 行业码 → 申万行业指数代码（`801730.SI`）。

## 为什么按代码对齐，不按中文名

`security_industry_maps.industry_code`（申万来源）与申万行业指数代码**共用 801xxx 代码空间**，
所以一次等值匹配即可；名称不可靠——实测同一行业两边写法不同（Wind 估值接口回
`电力设备(申万)`，`bias/constants.py` 写 `电气设备`），按名对齐会把「同一行业」判成两个。

## 名录为什么留在代码里，不落库

`services/bias/constants.SW_LEVEL1_INDUSTRIES`（31 个，2021 版口径）已是仓内既有单一真相源，
乖离率 / 温度计估值（`thermometer/wind_valuation.py` 直接把它的 `.SI` 代码喂给 Wind）/
行业拥挤度三条链路都在用它。落库需要新增同步 job + 填充率承诺，而 31 行准静态名录没有
「按需增长」的诉求（data-strategy：参考名录按需取）。故本模块**直接复用**那份常量：
不新建表、不改 `core/db_factory.DATA_DOMAIN_REGISTRY`（#3803 验收第 3 条的前提未触发）。

## 后缀 `.SI` 是实测过的，不是猜的

2026-12-20 用生产路径 `wind_index_valuation.fetch_index_valuations(['801730.SI'])` 实测：

    801730.SI → {"name": "电力设备(申万)", "pe": 22.17, "pb": 2.08, "dividend_yield": 1.6036}

同一次实测里改写后的问句（「电力设备（801730.SI）行业指数的估值」）也直接命中，
而未改写的「隆基绿能所属行业指数（光伏产业指数）的估值」返回非 JSON「没找到数据」。

## 不做什么

- 不做「行业名 → 主题指数」的语义匹配（`电力设备` ≠ `光伏产业`，那是两个口径）；
- 不改 `security_industry_maps` 的口径；
- 不补申万二级（`8017xx`）名录——仓内没有权威清单，缺就回「缺」，不猜。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger
from sqlalchemy import func, literal

from app.core.symbol_utils import bare_code
from app.domains.securities.models import Security, SecurityIndustryMap
from app.services.bias.constants import SW_LEVEL1_INDUSTRIES

#: 行业分类体系。同一取值在 `product_industry_profile.SW1_SCHEME` 另有一份：刻意不 import——
#: 「详情页行业背景」与「Agent 入参层」各自持有自己的读口径，一侧调整不该拖另一侧发布。
SW1_SCHEME = 'sw1'

#: 申万行业指数在 Wind 侧的代码后缀（实测见模块 docstring）
SW1_INDEX_SUFFIX = 'SI'

#: 现行申万一级行业数（2021 版口径）；名录漂移只告警、不抛错（口径可能调整）
EXPECTED_SW1_COUNT = 31

#: 名称匹配的最短长度：2 字名在自然语言问句里误命中率过高（与 `tool_arg_normalizer` 同口径）
MIN_SECURITY_NAME_LEN = 3

#: 解析状态（固定枚举，调用方按值分类，不再从文本里猜）
STATUS_OK = 'ok'
STATUS_NO_SECURITY = 'no_security'
STATUS_NO_INDUSTRY_MAPPING = 'no_industry_mapping'
STATUS_INDUSTRY_CATALOG_MISS = 'industry_catalog_miss'

#: 问句里的 6 位代码（前后不得贴字母数字，避免从 `931151.CSI` 这类带后缀串里截出片段）
_CODE_TOKEN_RE = re.compile(r'(?<![0-9A-Za-z])(\d{6})(?![0-9A-Za-z])')


@dataclass(frozen=True)
class Resolution:
    """一次「证券 → 行业指数」解析的结论（含失败态，失败也带原因）。"""

    status: str
    symbol: Optional[str] = None
    industry_code: Optional[str] = None
    name: Optional[str] = None
    detail: str = ''

    @property
    def ok(self) -> bool:
        return self.status == STATUS_OK and bool(self.industry_code)

    @property
    def wind_code(self) -> Optional[str]:
        """可交给上游的显式代码（`801730.SI`）；**只有解析成功才有值**。

        失败态里也带 `industry_code`（便于复盘「它到底是哪个码」），但绝不能让它拼出
        一个看起来能用的代码——`800000.SI` 这种形态交给上游只会换一种方式失败。
        """
        return f'{self.industry_code}.{SW1_INDEX_SUFFIX}' if self.ok else None


def _build_catalog() -> Dict[str, str]:
    """`{'801730': '电气设备'}`：裸六位码 → 行业名；键与申万行业指数代码同构。

    唯一真相源是 `bias/constants.SW_LEVEL1_INDUSTRIES`（键形如 `801730.SI`），这里只去掉后缀，
    **不复制一份新表**——两处各写一份清单，迟早只改一处。
    """
    catalog: Dict[str, str] = {}
    for key, name in SW_LEVEL1_INDUSTRIES.items():
        code = bare_code(key)
        if code:
            catalog[code] = str(name).strip()
    if len(catalog) != EXPECTED_SW1_COUNT:
        logger.warning(
            '申万一级行业名录为 {} 个（预期 {}），口径可能已调整，请核对 bias/constants.py',
            len(catalog),
            EXPECTED_SW1_COUNT,
        )
    return catalog


#: 模块级常量表（const，调用方只读）
SW1_INDEX_CATALOG: Dict[str, str] = _build_catalog()


def sw1_index_catalog() -> Dict[str, str]:
    """申万一级行业指数名录副本（裸码 → 名称）；返回副本，避免调用方改到模块常量。"""
    return dict(SW1_INDEX_CATALOG)


def resolve_industry_index(db: Any, symbol: Optional[str]) -> Resolution:
    """证券代码 → 所属申万一级行业指数；**唯一命中才返回代码**，否则带回失败原因。

    Args:
        db: 只读会话（`securities` / `security_industry_maps` 均为 market 域，同域直查）
        symbol: 证券代码（可带交易所前缀 / 后缀，内部按裸码查）
    """
    code = bare_code(symbol)
    if not code:
        return Resolution(status=STATUS_NO_SECURITY, symbol=symbol, detail='证券代码为空')
    row = (
        db.query(SecurityIndustryMap.industry_code, SecurityIndustryMap.industry_name)
        .filter(SecurityIndustryMap.scheme == SW1_SCHEME, SecurityIndustryMap.symbol == code)
        .first()
    )
    if row is None:
        return Resolution(
            status=STATUS_NO_INDUSTRY_MAPPING,
            symbol=code,
            detail=f'{code} 在 security_industry_maps 里没有 sw1 映射',
        )
    raw_code, raw_name = row
    industry_code = bare_code(raw_code or '')
    if industry_code not in SW1_INDEX_CATALOG:
        return Resolution(
            status=STATUS_INDUSTRY_CATALOG_MISS,
            symbol=code,
            industry_code=industry_code or None,
            name=raw_name,
            detail=f'{code} 的行业码 {industry_code or "空"} 不在申万一级行业名录内',
        )
    return Resolution(
        status=STATUS_OK,
        symbol=code,
        industry_code=industry_code,
        name=SW1_INDEX_CATALOG[industry_code],
    )


def _securities_by_tokens(db: Any, tokens: List[str]) -> List[str]:
    """6 位代码 → 名录里命中的证券裸码（带交易所前缀与裸码两种形态都查）。"""
    forms = set()
    for token in tokens:
        forms.update((token, f'SH{token}', f'SZ{token}', f'BJ{token}'))
    rows = db.query(Security.symbol).filter(Security.symbol.in_(sorted(forms))).all()
    return sorted({bare_code(symbol) for (symbol,) in rows} - {''})


def _mapped_by_tokens(db: Any, tokens: List[str]) -> List[str]:
    """行业映射表里出现过的代码也算「是只证券」。

    为什么需要这一路：`securities` 是按需补录的（持仓 / 自选触发），而
    `security_industry_maps` 有独立的全市场刷新通道，两者覆盖不完全一致。
    只认 `securities` 会把「有映射但没进名录」的证券误判成「认不出是哪只证券」。
    """
    rows = (
        db.query(SecurityIndustryMap.symbol).filter(SecurityIndustryMap.symbol.in_(tokens)).all()  # 任意 scheme
    )
    return sorted({bare_code(symbol) for (symbol,) in rows} - {''})


def _match_by_code_token(db: Any, text: str) -> Optional[str]:
    """问句里的 6 位代码 → 对应证券（唯一才返回，多候选视为认不出）。

    注意这里刻意**不按 scheme 过滤**：认出「这是哪只证券」与「它有没有申万映射」是两件事，
    后者由 :func:`resolve_industry_index` 回独立失败态（`no_industry_mapping`）。
    """
    tokens = sorted(set(_CODE_TOKEN_RE.findall(text or '')))
    if not tokens:
        return None
    hits = _securities_by_tokens(db, tokens) or _mapped_by_tokens(db, tokens)
    return hits[0] if len(hits) == 1 else None


def _match_by_security_name(db: Any, text: str) -> Tuple[Optional[str], Optional[str]]:
    """问句里出现的证券简称（`securities.name`）→ (裸码, 命中原文)；唯一才返回。

    为什么要求唯一：`securities` 存在同名多码的存量脏数据（实测「平安银行」挂了 3 个代码），
    这类输入不能挑一个交出去——「唯一命中才返回代码」是这张卡的验收判据。
    """
    compact = re.sub(r'\s+', '', text or '')
    if not compact:
        return None, None
    name_col = func.replace(Security.name, ' ', '')
    rows = (
        db.query(Security.symbol, Security.name)
        .filter(func.length(Security.name) >= MIN_SECURITY_NAME_LEN)
        .filter(literal(compact).contains(name_col))
        .all()
    )
    by_code: Dict[str, str] = {}
    for symbol, name in rows:
        code = bare_code(symbol)
        if code:
            by_code.setdefault(code, str(name or '').strip())
    if len(by_code) != 1:
        return None, None
    code = next(iter(by_code))
    return code, by_code[code]


def _security_name(db: Any, code: str) -> Optional[str]:
    """证券裸码 → 名录里的简称（查不到返回 None，不猜）。"""
    forms = [code, f'SH{code}', f'SZ{code}', f'BJ{code}']
    rows = db.query(Security.symbol, Security.name).filter(Security.symbol.in_(forms)).all()
    for symbol, name in rows:
        if bare_code(symbol or '') == code and name:
            return str(name).strip()
    return None


def find_stock_mention(db: Any, text: str) -> Tuple[Optional[str], Optional[str]]:
    """问句里可唯一识别的证券 → (裸码, 命中原文)；认不出或多候选返回 `(None, None)`。

    代码优先于名称（显式写代码时用户意图最明确）；但当同一只证券的**简称也出现在问句里**时，
    返回简称——它是改写时要摘掉的「主语」，用代码去摘会剩下半个括号。
    """
    code = _match_by_code_token(db, text)
    if code:
        name = _security_name(db, code)
        if name and name in re.sub(r'\s+', '', text or ''):
            return code, name
        return code, code
    return _match_by_security_name(db, text)


__all__ = [
    'EXPECTED_SW1_COUNT',
    'MIN_SECURITY_NAME_LEN',
    'SW1_INDEX_CATALOG',
    'SW1_INDEX_SUFFIX',
    'SW1_SCHEME',
    'STATUS_INDUSTRY_CATALOG_MISS',
    'STATUS_NO_INDUSTRY_MAPPING',
    'STATUS_NO_SECURITY',
    'STATUS_OK',
    'Resolution',
    'find_stock_mention',
    'resolve_industry_index',
    'sw1_index_catalog',
]
