# -*- coding: utf-8 -*-
"""用户持仓拥挤度 / 集中度（CNB `#37` / GitHub #967）：把「我的钱压在哪些行业」接进温度计维度。

## 回答的问题

「我的持仓落在哪些行业上、这些行业现在挤不挤」——持仓层的 **拥挤度** 与 **集中度**。
市场层的行业拥挤度（``industry_crowding``，申万一级）只回答「哪个行业热」，不回答
「我持有的行业热不热」；本模块把它和用户真实持仓按行业加权，补上后半句。

## 口径（每条都有实测依据，改动前先读完）

1. **行业口径用申万一级（sw1）**：市场拥挤度的 ``item_code`` 就是申万一级裸码
   （``801010`` 这类），按代码精确对齐。证监会门类（``csrc``）与申万语义不重叠，
   **禁止相加**（见 ``penetration`` 模块头口径 2）——组合穿透主口径仍走 ``csrc``，
   本模块只是按 sw1 另算一份行业暴露给拥挤度加权，**不改穿透的主口径**，也不复用它
   的行业聚合（口径不同）；复用的只有「持仓加载 / 分类」与「基金持仓映射」两个加载器
   （``_load_and_classify_positions`` / ``_load_holding_map``），保证口径只有一份。
2. **持仓 → 行业** 两条腿（#967 验收第 1 条「基金→前十大重仓股映射」已具备）：
   - 场外基金：``fund_holdings`` 各自最新报告期（同期 ``full`` 优先于 ``top10``，复用
     ``penetration._load_holding_map``），逐只查 ``security_industry_maps(sw1)``，
     按 ``ratio``（占净值比例）加权为市值；
   - 直持（股票 / 可转债）与场内 ETF：场内 ETF 没有 ``fund_holdings``（那套只采场外
     基金），但它自己有 sw1 映射 ⇒ 与直持一样按代码直查、**全额**归到其行业。
3. **现金等价物不参与**（货基 / 逆回购 / 场内货基 ETF）：本质无股票敞口，把现金算进
   某个行业的拥挤度是错的（与 ``penetration`` 同一纪律）。判定复用
   ``penetration._load_and_classify_positions``，不另写一份。
4. **两种拥挤度口径不可混**：``crowding_pct``（综合拥挤度分位）与 ``amount_pct_rank``
   （成交额占比分位）是两把尺子。主口径优先 ``crowding_pct``，它**一个值都没有**时才
   整体降级到 ``amount_pct_rank``；权重只对同口径的行业归一，绝不一部分用综合、
   一部分用成交额（同前端 ``marketContextModel.pickCrowding`` 的纪律）。
5. **覆盖率必须披露**：命中 sw1 映射的市值占总市值、能算出拥挤度的市值占已映射市值，
   两个都写清。未覆盖的逐条带 ``reason``，不拿 0 顶替、不假装 100%。
6. **拥挤度 = 持仓加权的行业拥挤度分位**（0-100）：Σ(行业市值占比 × 该行业拥挤度)，
   越高越挤；与温度计同量纲，五档复用 ``registry.zone_label``。
7. **纯读侧**：不写库、不触网、无副作用（数据全部来自本地 ``fund_holdings`` /
   ``security_industry_maps`` / ``market_multi_items``），可在请求路径上安全调用。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.money import Money
from app.core.symbol_utils import bare_code
from app.core.time_utils import today_shanghai
from app.domains.temperature.models import MarketMultiItem
from app.services.penetration import (
    REASON_CASH_EQUIVALENT,
    REASON_INDUSTRY_MAP_MISSING,
    _load_and_classify_positions,
    _load_holding_map,
    _share,
)
from app.services.product.product_industry_profile import _load_sw1  # 复用同一张 sw1 读取（勿另写一份）

#: 市场拥挤度源（申万一级 31 行业，item_code = 801010 这类裸六位码）
CROWDING_SOURCE = 'industry_crowding'
#: 拥挤度主口径 / 降级口径（两个字段名与 market_multi_items.data 一致）
BASIS_CROWDING = 'crowding_pct'
BASIS_AMOUNT = 'amount_pct_rank'
BASIS_LABELS: Dict[str, str] = {BASIS_CROWDING: '综合拥挤度', BASIS_AMOUNT: '成交额占比分位'}

#: 未覆盖原因（枚举，前端 / Agent 按此展示，禁止自由字符串）
REASON_FUND_HOLDINGS_MISSING = 'fund_holdings_missing'
REASON_FUND_RATIO_MISSING = 'fund_ratio_missing'
REASON_LABELS: Dict[str, str] = {
    REASON_CASH_EQUIVALENT: '现金等价物（货基/逆回购），本质无股票敞口，不参与行业拥挤度',
    REASON_FUND_HOLDINGS_MISSING: '基金无持仓明细（fund_holdings 未采集）',
    REASON_FUND_RATIO_MISSING: '基金持仓缺占净值比例（ratio 为空），无法加权',
    REASON_INDUSTRY_MAP_MISSING: '无申万一级行业映射（security_industry_maps 未覆盖）',
}

NOTES = [
    '行业口径为申万一级（sw1），与市场行业拥挤度的代码同构（801xxx）才按代码对齐；'
    '证监会门类（csrc）口径的组合穿透是另一套体系，两者不可相加。',
    '基金行业暴露来自其披露持仓（季报前十大 / 半年报年报全量，逐基金取各自最新报告期），不是基金官方申万行业权重。',
    '现金等价物（货基 / 逆回购 / 场内货基 ETF）不参与；基金披露的债券/现金部分计入非权益，不是数据缺口。',
    '拥挤度分位主口径为综合拥挤度（crowding_pct），它一个值都取不到时才整体降级到'
    '成交额占比分位（amount_pct_rank）——两种口径不混用。',
]


def _num(value: Any) -> Optional[float]:
    """数值安全转换：None / 非数值 / bool → None（不拿 0 顶替缺失）。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _cny(cents: int) -> float:
    return round(Money.cents_to_yuan(cents), 2)


def _ratio(part_cents: int, whole_cents: int) -> float:
    if whole_cents <= 0:
        return 0.0
    return round(part_cents / whole_cents, 4)


def load_crowding_map(db: Session) -> Dict[str, Dict[str, Any]]:
    """最新一个交易日的行业拥挤度（申万一级裸码 → 字段）。

    最新日期上若无有效行返回 ``{}``（上层据此降级为「无拥挤度」，不给 0 分）。
    整组标灰占位（``item_code='__NA__'``）与 stale 行一律跳过。
    """
    latest = (
        db.query(func.max(MarketMultiItem.collected_at))
        .filter(MarketMultiItem.source == CROWDING_SOURCE, MarketMultiItem.stale.is_(False))
        .scalar()
    )
    if latest is None:
        return {}
    rows = (
        db.query(MarketMultiItem.item_code, MarketMultiItem.item_name, MarketMultiItem.data)
        .filter(
            MarketMultiItem.source == CROWDING_SOURCE,
            MarketMultiItem.collected_at == latest,
            MarketMultiItem.stale.is_(False),
        )
        .all()
    )
    out: Dict[str, Dict[str, Any]] = {}
    for code, name, data in rows:
        code = str(code or '').strip()
        if not code or code == '__NA__':
            continue
        payload = data if isinstance(data, dict) else {}
        out[code] = {
            'name': str(name or ''),
            'crowding_pct': _num(payload.get(BASIS_CROWDING)),
            'amount_pct_rank': _num(payload.get(BASIS_AMOUNT)),
        }
    return out


def _gap(leg: Any, reason: str) -> Dict[str, Any]:
    return {
        'symbol': leg.symbol,
        'name': leg.name,
        'asset_type': leg.asset_type,
        'value_cny': _cny(leg.value_cents),
        'reason': reason,
        'reason_label': REASON_LABELS.get(reason, ''),
    }


class _Acc:
    """行业聚合累加器（基金腿与直持腿共用同一份累加）。"""

    def __init__(self) -> None:
        self.industry_cents: Dict[str, int] = defaultdict(int)
        self.industry_names: Dict[str, str] = {}
        self.gaps: List[Dict[str, Any]] = []
        self.non_equity_cents = 0
        self.unmapped_stock_cents = 0
        self.cash_equivalent_cents = 0
        self.basis_counter: Counter = Counter()

    def add_industry(self, code: str, name: str, cents: int) -> None:
        if cents <= 0:
            return
        self.industry_cents[code] += cents
        if name and code not in self.industry_names:
            self.industry_names[code] = name


def _fund_leg_industries(
    leg: Any,
    rec: Any,
    sw1: Dict[str, Tuple[str, str, Any]],
    acc: _Acc,
) -> None:
    """单只基金腿 → 行业市值；覆盖不了的分三种成因逐条记 gap（不混成一个）。"""
    if rec is None or not rec.rows:
        # 场内 ETF 没有 ``fund_holdings``（那套只采场外基金），但它自己有 sw1 映射
        # （与 ``product_industry_profile._build_direct`` 同一张表）⇒ 按映射全额归类，
        # 不把「本质上可得」的 ETF 记成缺口。
        mapped_etf = sw1.get(leg.code) if leg.asset_type == 'etf' else None
        if mapped_etf is not None:
            acc.add_industry(mapped_etf[0], mapped_etf[1], leg.value_cents)
            return
        acc.gaps.append(_gap(leg, REASON_FUND_HOLDINGS_MISSING))
        return
    total_ratio = 0.0
    mapped_ratio = 0.0
    for row in rec.rows:
        ratio = _num(row.ratio)
        if ratio is None or ratio <= 0:
            continue
        total_ratio += ratio
        mapped = sw1.get(bare_code(row.stock_code))
        if mapped is None:
            continue
        mapped_ratio += ratio
        acc.add_industry(mapped[0], mapped[1], _share(leg.value_cents, ratio))
    if total_ratio <= 0:
        acc.gaps.append(_gap(leg, REASON_FUND_RATIO_MISSING))
        return
    if mapped_ratio <= 0:
        acc.gaps.append(_gap(leg, REASON_INDUSTRY_MAP_MISSING))
    acc.unmapped_stock_cents += _share(leg.value_cents, max(total_ratio - mapped_ratio, 0.0))
    # 披露的股票以外部分（债券 / 现金 / 其他）：不是缺口，单列不摊进行业
    acc.non_equity_cents += max(leg.value_cents - _share(leg.value_cents, total_ratio), 0)
    acc.basis_counter[rec.basis] += 1


def _accumulate_funds(db: Session, fund_legs: List[Any], acc: _Acc) -> None:
    """基金腿 → 申万一级行业市值（按 ``fund_holdings.ratio`` 加权）。"""
    codes = [leg.code for leg in fund_legs if leg.code]
    holding_map = _load_holding_map(db, codes)
    stock_codes = [bare_code(row.stock_code) for rec in holding_map.values() for row in rec.rows]
    etf_only_codes = [
        leg.code
        for leg in fund_legs
        if leg.asset_type == 'etf' and leg.code and not (holding_map.get(leg.code) and holding_map[leg.code].rows)
    ]
    sw1 = _load_sw1(db, stock_codes + etf_only_codes)
    for leg in fund_legs:
        _fund_leg_industries(leg, holding_map.get(leg.code), sw1, acc)


def _accumulate_direct(db: Session, direct_legs: List[Any], acc: _Acc) -> None:
    """直持腿 → 申万一级行业市值（股票 / 可转债 / 场内 ETF 全额归其行业）。"""
    equity_legs = []
    for leg in direct_legs:
        if leg.reason == REASON_CASH_EQUIVALENT:
            # 现金等价物：无股票敞口，不参与（也不是缺口）
            acc.cash_equivalent_cents += leg.value_cents
            continue
        equity_legs.append(leg)
    sw1 = _load_sw1(db, [leg.code for leg in equity_legs if leg.code])
    for leg in equity_legs:
        mapped = sw1.get(leg.code)
        if mapped is None:
            acc.gaps.append(_gap(leg, REASON_INDUSTRY_MAP_MISSING))
            continue
        acc.add_industry(mapped[0], mapped[1], leg.value_cents)


def _weighted_crowding(
    industry_cents: Dict[str, int],
    crowding_map: Dict[str, Dict[str, Any]],
    key: str,
) -> Tuple[Optional[float], int]:
    """按**同一口径**加权求和：返回 ``(加权值, 参与加权市值)``；无可用行返回 ``(None, 0)``。"""
    weighted = 0.0
    covered = 0
    for code, cents in industry_cents.items():
        if cents <= 0:
            continue
        item = crowding_map.get(code) or {}
        value = item.get(key)
        if value is None:
            continue
        weighted += cents * value
        covered += cents
    if covered <= 0:
        return None, 0
    return round(weighted / covered, 1), covered


def _crowding_block(industry_cents: Dict[str, int], crowding_map: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """选一个口径出持仓拥挤度；两个口径不混用，覆盖率随值一起给。

    无已映射行业时也返回同形结构（``value=None``），**不返回 None**——前端与温度计卡
    按固定字段读，形状突变会被读成「接口坏了」而不是「没有可算的部分」。
    """
    mapped_total = sum(industry_cents.values())
    if mapped_total <= 0:
        return {
            'value': None,
            'basis': None,
            'basis_label': '',
            'covered_ratio': 0.0,
            'zone': '',
            'note': '没有可归到申万一级行业（sw1）的持仓，无法计算持仓拥挤度',
        }
    value, covered = _weighted_crowding(industry_cents, crowding_map, BASIS_CROWDING)
    basis = BASIS_CROWDING
    if value is None:
        value, covered = _weighted_crowding(industry_cents, crowding_map, BASIS_AMOUNT)
        basis = BASIS_AMOUNT
    if value is None:
        return {
            'value': None,
            'basis': None,
            'basis_label': '',
            'covered_ratio': 0.0,
            'zone': '',
            'note': '已映射行业里取不到任何拥挤度分位（market_multi_items 缺 industry_crowding）',
        }
    return {
        'value': value,
        'basis': basis,
        'basis_label': BASIS_LABELS[basis],
        'covered_ratio': _ratio(covered, mapped_total),
        'zone': _zone_of(value),
        'note': '',
    }


def _zone_of(value: float) -> str:
    """五档复用温度计统一口径（``registry.zone_label``），不另写一套阈值。"""
    from app.services.thermometer.registry import zone_label

    return zone_label(value)


def _concentration_block(industry_cents: Dict[str, int], names: Dict[str, str]) -> Optional[Dict[str, Any]]:
    """行业集中度：HHI = Σ(占比²)（已映射部分口径）+ Top 行业及占比。"""
    total = sum(industry_cents.values())
    if total <= 0:
        return None
    shares = {code: cents / total for code, cents in industry_cents.items() if cents > 0}
    if not shares:
        return None
    top_code = max(shares, key=lambda code: shares[code])
    return {
        'hhi': round(sum(share * share for share in shares.values()), 4),
        'top_industry': names.get(top_code) or top_code,
        'top_industry_code': top_code,
        'top_share': round(shares[top_code], 4),
        'industry_count': len(shares),
    }


def _industry_rows(
    industry_cents: Dict[str, int],
    names: Dict[str, str],
    crowding_map: Dict[str, Dict[str, Any]],
    basis: Optional[str],
) -> List[Dict[str, Any]]:
    """逐行业明细（按市值降序）；拥挤度列只取**当前主口径**，不混两种尺子。"""
    mapped_total = sum(industry_cents.values()) or 1
    rows = []
    for code, cents in sorted(industry_cents.items(), key=lambda kv: -kv[1]):
        item = crowding_map.get(code) or {}
        crowding = item.get(basis) if basis else None
        rows.append(
            {
                'code': code,
                'name': names.get(code) or code,
                'value_cny': _cny(cents),
                'share': _ratio(cents, mapped_total),
                'crowding': crowding,
                'crowding_basis': BASIS_LABELS.get(basis or '', ''),
            }
        )
    return rows


def build_portfolio_crowding(
    db: Session,
    family_id: int,
    *,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
) -> Dict[str, Any]:
    """家庭（或账户 / 组合）持仓的行业拥挤度与集中度。纯读、不写库。

    覆盖率硬上限是客观的（基金只披露前十大、港股/部分 ETF 无 sw1 映射、基金有债券
    仓位），所以出参必须同时带「已映射 / 未映射 / 非权益 / 现金等价物」四栏 —— 不假装
    100%，也不把「根本没有股票敞口」的现金等价物算成缺口。
    """
    fund_legs, direct_legs, total_cents = _load_and_classify_positions(db, family_id, ledger_id, portfolio_id)
    acc = _Acc()
    _accumulate_funds(db, fund_legs, acc)
    _accumulate_direct(db, direct_legs, acc)

    crowding_map = load_crowding_map(db)
    crowding = _crowding_block(acc.industry_cents, crowding_map)
    mapped_cents = sum(acc.industry_cents.values())
    basis = (crowding or {}).get('basis')

    return {
        'as_of': today_shanghai().isoformat(),
        'ledger_id': ledger_id,
        'portfolio_id': portfolio_id,
        'total_cny': _cny(total_cents),
        'mapped_cny': _cny(mapped_cents),
        'mapped_ratio': _ratio(mapped_cents, total_cents),
        'unmapped_stock_cny': _cny(acc.unmapped_stock_cents),
        'non_equity_cny': _cny(acc.non_equity_cents),
        'cash_equivalent_cny': _cny(acc.cash_equivalent_cents),
        'holdings_basis': dict(acc.basis_counter),
        'crowding': crowding,
        'concentration': _concentration_block(acc.industry_cents, acc.industry_names),
        'industries': _industry_rows(acc.industry_cents, acc.industry_names, crowding_map, basis),
        'gaps': sorted(acc.gaps, key=lambda gap: -gap['value_cny']),
        'notes': NOTES,
    }


def summarise(result: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """给温度计矩阵用的精简摘要（只留读数与覆盖率，不带逐行业明细）。"""
    if not result:
        return None
    crowding = result.get('crowding') or {}
    concentration = result.get('concentration') or {}
    return {
        'value': crowding.get('value'),
        'zone': crowding.get('zone') or '',
        'basis': crowding.get('basis'),
        'basis_label': crowding.get('basis_label') or '',
        'covered_ratio': crowding.get('covered_ratio') or 0.0,
        'mapped_ratio': result.get('mapped_ratio') or 0.0,
        'hhi': concentration.get('hhi'),
        'top_industry': concentration.get('top_industry') or '',
        'top_share': concentration.get('top_share'),
        'as_of': result.get('as_of'),
    }
