# -*- coding: utf-8 -*-
"""港股名录的本地补录来源与代码形态转换（零外部请求）。

## 为什么名录从本地抽，而不是抓港股全市场

用户的自选/持仓里已经出现的港股，其**准确名称与代码**其实已经在本地两张表里：
- ``fund_holdings``：基金季报/年报披露的港股，5 位裸码（如 ``00700``）+ 中文名；
- ``watchlist``：用户主动添加的港股，``HK00700`` 形态 + 名称快照。

而港股全市场名录接口（akshare ``stock_hk_spot_em``）在本机走东财 ``push2``，
实测连接失败；为一个"用户已经点名要的几只"去抓全市场既不稳也不必要。
故本模块只做**从已有数据反推名录**：覆盖面恰好等于用户触达集合，增量天然跟随
持仓/自选变化，零外部请求、零限流风险。

## 代码形态：securities 契约是 ``00700.HK``

``cross_domain.to_security_key`` 与库内唯一存量港股记录都用 ``00700.HK``；
watchlist / positions / price_history 的目标池用 ``HK00700``。两套形态是
#1491 就定下的**既有跨表契约**，不是本模块发明的。

**格式规则只有一份**：``to_security_code`` 是读取端把目标池形态映射到
securities 契约的薄封装——形态识别复用 ``StockCodeNormalizer``，补零 / 后缀
规则复用 ``cross_domain.to_security_key``（#1491 的唯一权威）。本模块不再
自带正则，避免「补零位数 / 大小写 / 后缀」两边各写一份、日后漂移。
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from app.core.symbol_utils import get_normalizer
from app.services.common.cross_domain import to_security_key

# **只判形态，不定义格式**：纯裸码（如 ``00700``）在别处可能与 A 股代码混淆，
# 必须带 HK 前缀或 .HK 后缀才认作港股；补零与后缀由 to_security_key 负责。
_HK_SHAPE = re.compile(r'^(?:HK\d{1,5}|\d{1,5}\.HK)$', re.IGNORECASE)


def to_security_code(symbol: str) -> Optional[str]:
    """把目标池港股形态映射到 securities 契约 ``00700.HK``；非港股返回 None。

    - ``HK00700`` / ``hk700`` / ``00700.HK`` → ``00700.HK``
    - ``00700``（纯裸码）→ None：不猜港股，由调用方按上下文补前缀
    - 补零 / 后缀规则不在本函数，复用 ``cross_domain.to_security_key``。
    """
    s = (symbol or '').strip()
    if not _HK_SHAPE.fullmatch(s):
        return None
    normalized, market, _ = get_normalizer().normalize(s)
    sec_key = to_security_key(market, normalized) if market else None
    return sec_key[1] if sec_key else None


def collect_hk_candidates(db) -> List[Dict[str, str]]:
    """从本地 fund_holdings + watchlist 抽港股候选（symbol 为契约形态）。

    一条候选 = ``{symbol, name}``；同一 symbol 取名称出现次数最多者（季报口径稳定），
    watchlist 快照只在没有基金持仓名称时兜底。只收 1~5 位纯数字港股码。
    """
    from collections import Counter

    from app.domains.funds.models import FundHolding
    from app.domains.watchlist.models import WatchlistItem

    names: Dict[str, Counter] = {}

    def _add(raw_code: str, name: Optional[str]) -> None:
        code = (raw_code or '').strip()
        if not code.isdigit() or not 1 <= len(code) <= 5:
            return
        symbol = f'{code.zfill(5)}.HK'
        clean = (name or '').strip()
        if clean:
            names.setdefault(symbol, Counter())[clean] += 1
        else:
            names.setdefault(symbol, Counter())

    # 基金持仓里的港股：5 位裸码 + 中文名（季报披露，名称最可靠）
    for code, name in db.query(FundHolding.stock_code, FundHolding.stock_name).all():
        _add(code, name)

    # 自选里的港股：HK00700 形态 + 名称快照
    for sym, name in db.query(WatchlistItem.symbol, WatchlistItem.name).all():
        hk = to_security_code(sym)
        if hk:
            _add(hk[:-3], name)

    result = []
    for symbol, counter in names.items():
        name = counter.most_common(1)[0][0] if counter else symbol[:-3]
        result.append({'symbol': symbol, 'name': name})
    return result
