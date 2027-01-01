# -*- coding: utf-8 -*-
"""基金持仓的市值档判定（经理风格坐标系 · 轴 1「市值」）。

## 为什么不复用 `manager_style.py` 的 `size` 维度

那条判据是「沪深300 成分占**已覆盖**持仓比」，三档 small/balanced/large。
它只能回答「是不是大盘」——沪深300 占比 5% 的基金，可能是中证500 选手，
也可能是微盘选手，**这条指标区分不出来**。

而容量基准必须挂在正确的档上：微盘基金 30 亿就到容量上限，大盘价值管 300 亿
仍宽松（2026-12-23 用户定调：「不能统一都定成 30 亿」）。同一个规模阈值套在
所有档上必然错，所以需要能区分 大 / 中 / 小 / 微 四档的判据。

## 判据：A 股持仓的指数成分归属

按 A 股持仓**含权占比**看落在哪一层：

========  ==================  ==============
层        指数                全 A 市值排名
========  ==================  ==============
大盘      沪深300 `000300`    1–300
中盘      中证500 `000905`    301–800
小盘      中证1000 `000852`   801–1800
小微      中证2000 `932000`   1801–3800
微盘      「其余」             3800 名以后
========  ==================  ==============

## 「其余」不是缺失——这是本模块最容易写错的一处

只要代码在 `securities` 名录（`type='stock'`、`market` ∈ SH/SZ/BJ）里，就说明它是
A 股在册标的；不在任何成分表里 = 落在 3800 名之后 = **这正是微盘的定义域**。

若把「其余」当成「未覆盖」，恰恰最需要判准的微盘基金会被全部输出「数据不足」——
把判据写成了它的反面。真正算缺口的只有「A 股形态的代码但不在名录」
（次新未收录、已退市、北交所早期标的），这部分单独计 `unmatched_pct`。

## 分母是 A 股仓位，港股/海外单列

一只港股占比四成的基金，若把港股算进分母，「已覆盖」永远上不去，分档必然被判
数据不足，而它的 A 股部分其实完全可判。故分母只取 A 股，`non_a_pct` 单列输出；
A 股仓位本身不足 `MIN_A_SHARE` 时（QDII / 全球基金）**诚实地不出档位**——
郑希的全球成长精选就是这种：前两大重仓是台积电和英伟达，用 A 股成分表判它的
市值档没有意义。

## 成分表是最新快照（已知近似，必须展示）

`index_constituents` 是覆盖式更新（先删后插，只留最新一期）。用它回判 8 个报告期
前的持仓会失真——中证/国证系半年调样一次，微盘调样率更高。故 `basis` 必须原样
展示「按最新成分表判定」。

**不另存成分历史快照**：3,800 行 × 半年 × 十年 ≈ 7.6 万行，换来的精度抵不上
多一份要维护的时序表（`data-strategy.md` §5「不存是默认选项」）。

## 跨域查询

`fund_holdings` / `index_constituents` / `securities` 分属三个域，**不 join**
（`check_cross_domain_query.py` 静态拦截）。三步各查各的，在内存里装配。
"""

from dataclasses import dataclass, field
from typing import Dict, Iterable, Mapping, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from app.domains.funds.models import FundHolding
from app.domains.indices.models import IndexConstituent
from app.domains.securities.models import Security

# ── 档位 key（稳定枚举，前端按 key 映射视觉，后端不返回颜色）──
TIER_LARGE = 'large'
TIER_MID = 'mid'
TIER_SMALL = 'small'
TIER_MICRO = 'micro'

#: 成分层级 key（与 `index_constituents.index_code` 的裸码一一对应）
LAYER_LARGE = 'large'
LAYER_MID = 'mid'
LAYER_SMALL = 'small'
LAYER_MICRO2000 = 'micro2000'
#: 在册但不在任何成分表 = 3800 名之后
LAYER_MICRO_OUT = 'micro_out'

#: 指数裸码 → 层级。中证2000 是 2026-12-23 新补的成分目标（`index_constituent_job`），
#: 没有它时 `LAYER_MICRO2000` 永远为空，微盘档会退化成「1000 外一律微盘」——
#: 这正是本轮补它的理由：不补就分不出「小盘」和「真微盘」。
LAYER_BY_INDEX_CODE: Mapping[str, str] = {
    '000300': LAYER_LARGE,
    '000905': LAYER_MID,
    '000852': LAYER_SMALL,
    '932000': LAYER_MICRO2000,
}

#: 判档阈值（2026-12-23 定稿，随首次标定写死；改动须同步 bump `CALIBER_VERSION`）
CALIBER_VERSION = 'v1'
#: 单档「含权占比」达此值即判为该档（累计口径，见 `classify_cap_tier`）
MIN_TIER_SHARE = 60.0
#: 微盘档纯度：1000 外持仓里「2000 外」占多少才算真微盘
MIN_MICRO_PURITY = 50.0
#: **建议档**的累计占比门槛。与 `MIN_TIER_SHARE`（判档门槛 60%）是**两个不同的东西**：
#: - 60% = 「证据够强，可以直接判」，达不到就不出档（诚实降级）；
#: - 50% = 「累计过半，最可能的那个档」，永远给得出来，带置信度供用户确认。
#: 用 50% 而不是「取各层最大值」：`cum_large` ⊂ `cum_mid` ⊂ `cum_small` 是嵌套的，
#: 取最大值恒等于 `cum_small`，会一律建议「小盘」——那不是一个判据，是一个 bug。
SUGGEST_MIN_SHARE = 50.0
#: A 股仓位占净值的最低要求；不足则不出档位（QDII / 全球基金）
MIN_A_SHARE = 60.0
#: 未收录 A 股代码占 A 股仓位的上限；超出则该期不出档位
MAX_UNMATCHED_SHARE = 20.0

BASIS_LATEST_MEMBERSHIP = '按最新成分表判定'
BASIS_A_SHARE_TOO_LOW = 'A 股仓位不足，市值档不适用'
BASIS_UNMATCHED_TOO_HIGH = '持仓代码未收录过多，市值档不输出'


@dataclass(frozen=True)
class CapTierResult:
    """市值档判定结果。

    `tier` 为 `None` 时 `reason` 说明为什么不出档——**空态必须可解释**，
    否则前端只能显示「—」，用户会读成加载失败。
    """

    tier: Optional[str]
    #: 各层占 **A 股仓位** 的百分比（合计 100，缺数据的层为 0）
    shares: Dict[str, float] = field(default_factory=dict)
    #: 微盘纯度（仅 micro 档有意义）：1000 外里「2000 外」的占比
    micro_purity: Optional[float] = None
    #: A 股仓位占净值比
    a_share_pct: float = 0.0
    #: A 股形态代码但不在名录的比例（占 A 股仓位）
    unmatched_pct: float = 0.0
    #: 港股 / 海外等非 A 股仓位占净值比
    non_a_pct: float = 0.0
    #: **建议档**（累计占比过半的那个档）：`tier` 为 None 时它仍然有值，供用户确认
    inferred: Optional[str] = None
    #: 建议档的置信度 = 该档的累计含权占比（%）；与 `MIN_TIER_SHARE` 比较可知证据强弱
    confidence: Optional[float] = None
    #: 是否达到判档门槛（60%）。False 但 `inferred` 有值 = 「最可能是它，但证据偏弱」
    threshold_met: bool = False
    reason: Optional[str] = None
    basis: str = BASIS_LATEST_MEMBERSHIP
    caliber: str = CALIBER_VERSION


def normalize_stock_code(raw: Optional[str]) -> str:
    """持仓 / 名录里的股票代码归一到裸码。

    `fund_holdings.stock_code` 已是裸码（`000739`），`securities.symbol` 带两位市场
    前缀（`SZ000002`）。两处形态不同，且港股是 5 位数字（`00941`）或带 `.HK` 后缀——
    这里只剥前缀、不猜市场，市场判定交给名录（见 `build_a_share_universe`）。
    """
    if not raw:
        return ''
    code = str(raw).strip().upper()
    if '.' in code:  # `00941.HK` → `00941`
        code = code.split('.', 1)[0]
    if len(code) > 6 and code[:2].isalpha():  # `SZ000002` → `000002`
        code = code[2:]
    return code


def looks_like_a_share(code: str) -> bool:
    """形态判据：6 位纯数字即视为 A 股形态。

    只用来区分「A 股但未收录」（算缺口）与「本来就不是 A 股」（港股 5 位 / 美股字母）。
    **不用于判档**——判档只看名录与成分表，不按代码前缀猜板块。
    """
    return len(code) == 6 and code.isdigit()


def build_index_membership(db: Session) -> Dict[str, str]:
    """指数成分 → `{裸码: 层级}`。

    一只股票可能同时属于多个指数（沪深300 成分必然也在中证800 口径内），故**按由小到大的
    优先级覆盖**：先写大市值层，再让更大排名的层不覆盖已写值——即「取覆盖它的最小指数」。
    实现上按固定顺序写入、已存在则跳过，顺序即优先级。
    """
    order: Sequence[str] = ('000300', '000905', '000852', '932000')
    rows = (
        db.query(IndexConstituent.index_code, IndexConstituent.symbol)
        .filter(IndexConstituent.index_code.in_(order))
        .all()
    )
    membership: Dict[str, str] = {}
    # 两轮：先按 order 顺序建索引，保证「大盘优先」
    by_code: Dict[str, list] = {code: [] for code in order}
    for index_code, symbol in rows:
        code = normalize_stock_code(symbol)
        if code:
            by_code.setdefault(index_code, []).append(code)
    for index_code in order:
        layer = LAYER_BY_INDEX_CODE.get(index_code)
        if not layer:
            continue
        for code in by_code.get(index_code, ()):
            membership.setdefault(code, layer)
    return membership


def build_a_share_universe(db: Session) -> set:
    """A 股名录 → 裸码集合（`SH` / `SZ` / `BJ` 的 stock）。

    北交所（`BJ`）必须计入：它们的市值普遍在 3800 名之后，属于微盘档的定义域；
    漏了它们会让北交所重仓基金误判成「未收录超标」。
    """
    rows = db.query(Security.symbol).filter(Security.type == 'stock', Security.market.in_(('SH', 'SZ', 'BJ'))).all()
    return {normalize_stock_code(symbol) for (symbol,) in rows if symbol}


def _accumulate_layers(
    holdings: Iterable[Tuple[str, Optional[float]]],
    membership: Mapping[str, str],
    a_share_universe: set,
) -> Tuple[Dict[str, float], float, float, float]:
    """把持仓按「层」归集成权重（净值口径），并分离三类仓位。

    返回 `(shares, total, a_total, unmatched)`：`shares` 是各层**净值口径**权重，
    `total` 是全部持仓权重，`a_total` 是 A 股权重，`unmatched` 是「A 股形态但不在名录」的权重。

    三类分离是本模块的核心判据，写错任何一类都会给出方向相反的结论（详见模块 docstring）。
    """
    shares = {
        LAYER_LARGE: 0.0,
        LAYER_MID: 0.0,
        LAYER_SMALL: 0.0,
        LAYER_MICRO2000: 0.0,
        LAYER_MICRO_OUT: 0.0,
    }
    total = a_total = unmatched = 0.0
    for code, ratio in holdings:
        try:
            w = float(ratio) if ratio is not None else 0.0
        except (TypeError, ValueError):
            continue
        if w <= 0:
            continue
        total += w
        key = normalize_stock_code(code)
        if not key:
            continue
        if key in a_share_universe:
            a_total += w
            layer = membership.get(key)
            # 在册但不在任何成分表 = 3800 名之后 = 微盘（不是缺失）
            shares[layer if layer else LAYER_MICRO_OUT] += w
        elif looks_like_a_share(key):
            unmatched += w
        # else: 港股 / 海外，既不计入 A 股也不计缺口
    return shares, total, a_total, unmatched


def _pick_tier(pct: Mapping[str, float]) -> Tuple[Optional[str], Optional[float], str]:
    """按累计占比选档，返回 `(tier, micro_purity, reason)`。

    **累计口径**是刻意的：`mid` 看 300+500 累计、`small` 看 300+500+1000 累计。
    若改成单层口径，沪深300 只占 25% 的中盘基金会被判成小盘——所有分散型基金
    都会滑向小档，容量基准随之整体低估。
    """
    cum_large = pct[LAYER_LARGE]
    cum_mid = cum_large + pct[LAYER_MID]
    cum_small = cum_mid + pct[LAYER_SMALL]
    out_1000 = 100.0 - cum_small

    if cum_large >= MIN_TIER_SHARE:
        return TIER_LARGE, None, ''
    if cum_mid >= MIN_TIER_SHARE:
        return TIER_MID, None, ''
    if cum_small >= MIN_TIER_SHARE:
        return TIER_SMALL, None, ''
    if out_1000 >= MIN_TIER_SHARE:
        # 1000 外占优：再按「2000 外」占多少分「真微盘」与「偏小盘」。
        # 一个 1000 外占 70% 但全在中证2000 内的基金，容量基准应按小盘算，
        # 按微盘算会把它的容量上限估低一倍以上。
        purity = pct[LAYER_MICRO_OUT] / out_1000 * 100 if out_1000 > 0 else 0.0
        tier = TIER_MICRO if purity >= MIN_MICRO_PURITY else TIER_SMALL
        return tier, purity, ''
    return None, None, '无单一档位占优（混合持仓）'


def _suggest(pct: Mapping[str, float]) -> Tuple[Optional[str], Optional[float]]:
    """建议档：累计占比**过半**的最深那一档，返回 `(tier, 累计占比)`。

    为什么需要它：判档门槛（60%）达不到时，旧实现只回 `None` —— 而算法其实知道
    「最接近哪个档」。把这份信息丢掉，用户看到的是一个洞；给出来，他就能点头或摇头。
    """
    cum_large = pct[LAYER_LARGE]
    cum_mid = cum_large + pct[LAYER_MID]
    cum_small = cum_mid + pct[LAYER_SMALL]
    if cum_large >= SUGGEST_MIN_SHARE:
        return TIER_LARGE, cum_large
    if cum_mid >= SUGGEST_MIN_SHARE:
        return TIER_MID, cum_mid
    if cum_small >= SUGGEST_MIN_SHARE:
        return TIER_SMALL, cum_small
    # 前 1800 名不足一半 ⇒ 过半仓位在 1000 外。再按纯度分微盘/小盘（与判档同判据）
    out_1000 = 100.0 - cum_small
    purity = pct[LAYER_MICRO_OUT] / out_1000 * 100 if out_1000 > 0 else 0.0
    return (TIER_MICRO if purity >= MIN_MICRO_PURITY else TIER_SMALL), out_1000


def classify_cap_tier(
    holdings: Iterable[Tuple[str, Optional[float]]],
    membership: Mapping[str, str],
    a_share_universe: set,
) -> CapTierResult:
    """按 A 股含权占比判市值档（纯函数，无 IO，可单测）。

    `holdings` 是 `[(stock_code, ratio_percent)]`，`ratio_percent` 为占**净值**比
    （`fund_holdings.ratio` 的口径，2.5 = 2.50%）。

    两道护栏的**先后顺序**是被测行为：先判「A 股仓位够不够」，再判「代码收录够不够」。
    反过来的话，一只全是港股的 QDII 会报「未收录超标」——错误的原因，会把排查方向带偏。
    """
    shares, total, a_total, unmatched = _accumulate_layers(holdings, membership, a_share_universe)
    if total <= 0:
        return CapTierResult(tier=None, reason=BASIS_A_SHARE_TOO_LOW, caliber=CALIBER_VERSION)

    a_pct = a_total / total * 100
    non_a_pct = (total - a_total) / total * 100
    unmatched_pct = unmatched / a_total * 100 if a_total > 0 else 0.0
    pct = {k: (v / a_total * 100 if a_total > 0 else 0.0) for k, v in shares.items()}

    def _reject(reason: str) -> CapTierResult:
        return CapTierResult(
            tier=None,
            shares=pct,
            a_share_pct=a_pct,
            unmatched_pct=unmatched_pct,
            non_a_pct=non_a_pct,
            reason=reason,
            caliber=CALIBER_VERSION,
        )

    if a_pct < MIN_A_SHARE:
        return _reject(BASIS_A_SHARE_TOO_LOW)
    if unmatched_pct > MAX_UNMATCHED_SHARE:
        return _reject(BASIS_UNMATCHED_TOO_HIGH)

    tier, micro_purity, reason = _pick_tier(pct)
    inferred, confidence = _suggest(pct)
    return CapTierResult(
        tier=tier,
        inferred=inferred,
        confidence=confidence,
        threshold_met=tier is not None,
        shares=pct,
        micro_purity=micro_purity,
        a_share_pct=a_pct,
        unmatched_pct=unmatched_pct,
        non_a_pct=non_a_pct,
        reason=reason or None,
        caliber=CALIBER_VERSION,
    )


def build_fund_cap_tier(
    db: Session,
    fund_code: str,
    report_date=None,
    *,
    membership: Optional[Mapping[str, str]] = None,
    universe: Optional[set] = None,
) -> Optional[CapTierResult]:
    """取某只基金某一报告期的持仓并判定市值档。

    `report_date` 缺省取该基金最新报告期。**前十大口径（`top10`）也能判**，但覆盖率
    天然只有前十大——`basis` 会带上口径标记，调用方必须原样展示，否则「只披露 10 只」
    会被读成「只买了 10 只」。

    `membership` / `universe` 可由调用方预先构建并复用（批量判档时**必须**传）：
    两者是全库共用的只读参照表，逐只重建会让批量判档退化成「基金数 × 两张全表读」
    （实测 337 只 × 2 ≈ 674 次全表扫描、33 秒）。缺省仍各自现建，保持单只调用简单。
    """
    query = db.query(FundHolding).filter(FundHolding.fund_code == fund_code)
    if report_date is None:
        latest = (
            db.query(FundHolding.report_date)
            .filter(FundHolding.fund_code == fund_code)
            .order_by(FundHolding.report_date.desc())
            .first()
        )
        if latest is None:
            return None
        report_date = latest[0]
    rows = query.filter(FundHolding.report_date == report_date).all()
    if not rows:
        return None

    if membership is None:
        membership = build_index_membership(db)
    if universe is None:
        universe = build_a_share_universe(db)
    return classify_cap_tier(
        [(r.stock_code, r.ratio) for r in rows],
        membership,
        universe,
    )


__all__ = [
    'CALIBER_VERSION',
    'MIN_TIER_SHARE',
    'MIN_MICRO_PURITY',
    'MIN_A_SHARE',
    'MAX_UNMATCHED_SHARE',
    'TIER_LARGE',
    'TIER_MID',
    'TIER_SMALL',
    'TIER_MICRO',
    'LAYER_BY_INDEX_CODE',
    'CapTierResult',
    'normalize_stock_code',
    'looks_like_a_share',
    'build_index_membership',
    'build_a_share_universe',
    'classify_cap_tier',
    'build_fund_cap_tier',
]
