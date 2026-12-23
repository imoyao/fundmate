# -*- coding: utf-8 -*-
"""市值档判定（`manager_cap_tier`）离线单测。

钉的是**判据方向**，不是实现细节——这些用例里有一条是防「写反」的回归探针：

- 「在册但不在任何成分表」= 3800 名之后 = **微盘**，不是「未覆盖」。
  写反了的话，恰恰最需要判准的微盘基金会全部输出「数据不足」，
  而单测若只覆盖大盘基金，这个错误一路绿到底。
"""

import pytest

from app.services.manager.manager_cap_tier import (
    BASIS_A_SHARE_TOO_LOW,
    BASIS_UNMATCHED_TOO_HIGH,
    LAYER_LARGE,
    LAYER_MICRO2000,
    LAYER_MICRO_OUT,
    LAYER_MID,
    LAYER_SMALL,
    MIN_A_SHARE,
    MIN_MICRO_PURITY,
    MIN_TIER_SHARE,
    TIER_LARGE,
    TIER_MICRO,
    TIER_MID,
    TIER_SMALL,
    build_index_membership,
    classify_cap_tier,
    looks_like_a_share,
    normalize_stock_code,
)

# 名录里的 A 股（形态 6 位纯数字；内容不重要，只需在集合里）
_A_CODES = {f'{600000 + i}' for i in range(100)}
_A_UNIVERSE = set(_A_CODES)


def _hold(codes_weights):
    return list(codes_weights)


def _tier(holdings, membership):
    return classify_cap_tier(holdings, membership, _A_UNIVERSE)


def test_normalize_stock_code():
    assert normalize_stock_code('SZ000002') == '000002'
    assert normalize_stock_code('600000') == '600000'
    assert normalize_stock_code('00941.HK') == '00941'
    assert normalize_stock_code('') == ''
    assert normalize_stock_code(None) == ''


def test_looks_like_a_share_only_checks_shape():
    assert looks_like_a_share('000739') is True
    assert looks_like_a_share('00941') is False  # 港股 5 位
    assert looks_like_a_share('AAPL') is False


def test_large_when_hs300_share_dominates():
    # 300 内占 65%
    codes = list(_A_CODES)[:13]
    membership = {c: LAYER_LARGE for c in codes}
    holdings = _hold([(c, 5.0) for c in codes])
    r = _tier(holdings, membership)
    assert r.tier == TIER_LARGE
    assert r.shares[LAYER_LARGE] == pytest.approx(100.0)


def test_mid_uses_cumulative_share_not_single_layer():
    """沪深300 只占 25% 但加上中证500 到 65%：必须判中盘。

    只看单层（300 占比）会把它判成小盘——所有分散型基金都会被推向小档，
    这是单一层口径最典型的错法。
    """
    big = list(_A_CODES)[:5]  # 5 × 5 = 25%
    mid = list(_A_CODES)[5:13]  # 8 × 5 = 40%
    rest = list(_A_CODES)[13:20]  # 7 × 5 = 35%，在册但不在任何成分表
    membership = {**{c: LAYER_LARGE for c in big}, **{c: LAYER_MID for c in mid}}
    holdings = [(c, 5.0) for c in big + mid + rest]
    r = _tier(holdings, membership)
    assert r.tier == TIER_MID
    assert r.shares[LAYER_LARGE] == pytest.approx(25.0)
    assert r.shares[LAYER_MID] == pytest.approx(40.0)


def test_small_when_500_plus_1000_dominates():
    small = list(_A_CODES)[:14]
    membership = {c: LAYER_SMALL for c in small}
    r = _tier([(c, 5.0) for c in small], membership)
    assert r.tier == TIER_SMALL


def test_micro_when_outside_1000_and_purity_high():
    """1000 外 70%，其中「2000 外」占 45（纯度 64%）→ 真微盘。"""
    in_2000 = list(_A_CODES)[:5]  # 25%（在中证2000 内）
    out_2000 = list(_A_CODES)[5:14]  # 45%（在册但不在任何成分表）
    membership = {c: LAYER_MICRO2000 for c in in_2000}
    holdings = [(c, 5.0) for c in in_2000] + [(c, 5.0) for c in out_2000]
    r = _tier(holdings, membership)
    assert r.tier == TIER_MICRO
    assert r.micro_purity == pytest.approx(45.0 / 70.0 * 100, rel=1e-6)


def test_outside_1000_but_low_purity_falls_back_to_small():
    """1000 外 70% 但全在中证2000 内：容量基准应按小盘算。

    按微盘算会把容量上限估低一倍以上——这条与 `test_micro_when_outside_1000_and_purity_high`
    成对，缺了它「纯度」这个维度就等于没实现。
    """
    in_2000 = list(_A_CODES)[:14]
    membership = {c: LAYER_MICRO2000 for c in in_2000}
    r = _tier([(c, 5.0) for c in in_2000], membership)
    assert r.tier == TIER_SMALL
    assert r.micro_purity == pytest.approx(0.0)


def test_unlisted_but_a_share_shaped_counts_as_micro_not_missing():
    """回归探针：「在册但不在成分表」必须归微盘，不得当成未覆盖。

    把这条判据写反（把「其余」当缺失）时，微盘基金会被判成「未收录超标」→
    输出 None。本用例是全套里唯一能抓住这个方向性错误的。
    """
    out_2000 = list(_A_CODES)[:14]
    r = _tier([(c, 5.0) for c in out_2000], membership={})
    assert r.tier == TIER_MICRO
    assert r.unmatched_pct == pytest.approx(0.0)
    assert r.shares[LAYER_MICRO_OUT] == pytest.approx(100.0)


def test_hk_holdings_excluded_from_denominator():
    """A 股 40% + 港股 60%：分母只取 A 股，非 A 股单列，且不出档位。

    若把港股算进分母，「已覆盖」永远上不去，一只 A 股部分完全可判的基金会
    被判成数据不足——这是分母口径写错才有的现象。
    """
    a_codes = list(_A_CODES)[:4]
    membership = {c: LAYER_LARGE for c in a_codes}
    holdings = [(c, 10.0) for c in a_codes] + [('00941', 60.0)]
    r = classify_cap_tier(holdings, membership, _A_UNIVERSE)
    assert r.tier is None
    assert r.reason == BASIS_A_SHARE_TOO_LOW
    assert r.a_share_pct == pytest.approx(40.0)
    assert r.non_a_pct == pytest.approx(60.0)


def test_unmatched_a_share_over_limit_withholds_tier():
    """A 股形态但不在名录的占比超限 → 不出档位（不拿残缺数据算比例）。

    注意 A 股仓位本身要够 `MIN_A_SHARE`，否则会先被「A 股仓位不足」拦下，
    本用例就测不到目标分支——这两条护栏的先后顺序也是被测行为的一部分。
    """
    known = list(_A_CODES)[:13]  # 13 × 5 = 65%（A 股仓位 72.2%）
    unknown = [f'6889{i:02d}' for i in range(5)]  # 5 × 5 = 25%，形态是 A 股但不在名录
    membership = {c: LAYER_LARGE for c in known}
    holdings = [(c, 5.0) for c in known] + [(c, 5.0) for c in unknown]
    r = classify_cap_tier(holdings, membership, _A_UNIVERSE)
    assert r.tier is None
    assert r.reason == BASIS_UNMATCHED_TOO_HIGH
    assert r.unmatched_pct > 20.0


def test_empty_holdings_returns_none():
    r = _tier([], {})
    assert r.tier is None
    assert r.reason == BASIS_A_SHARE_TOO_LOW


def test_allocation_fund_without_dominant_tier_returns_none():
    """累计 45%、1000 外 55%，两头顶不到 60%：诚实地不判，而不是硬塞最近的档。

    夹具刻意让「1000 外」成为最大单一区块（55%）却仍不足阈值——这条同时钉住了
    `MIN_TIER_SHARE=60` 这个定稿值，改动阈值会立刻转红。
    """
    codes = list(_A_CODES)
    membership = {
        **{c: LAYER_LARGE for c in codes[0:4]},  # 20%
        **{c: LAYER_MID for c in codes[4:7]},  # 15%
        **{c: LAYER_SMALL for c in codes[7:9]},  # 10%（累计 45%）
        **{c: LAYER_MICRO2000 for c in codes[9:10]},  # 5%
    }
    holdings = [(c, 5.0) for c in codes[0:10]] + [(c, 5.0) for c in codes[20:30]]  # 后 10 只 = 50% 在册未归类
    r = _tier(holdings, membership)
    assert r.tier is None
    assert r.reason is not None
    assert r.shares[LAYER_MICRO_OUT] == pytest.approx(50.0)


def test_threshold_constants_are_documented_values():
    """阈值集中在一处、且是定稿值——散落在各处会让口径漂移无人察觉。"""
    assert MIN_TIER_SHARE == 60.0
    assert MIN_MICRO_PURITY == 50.0
    assert MIN_A_SHARE == 60.0


def test_suggests_tier_below_threshold():
    """达不到 60% 判档门槛时仍给出**建议档 + 置信度**（黄飙真实形态）。

    真实数据：large 6.42 / mid 12.57 / small 40.49 / 1000 外 40.52 ⇒ cum_small = 59.48%，
    差 0.52 个点够不到 60%。旧实现只回 None，用户看到的是一个洞；现在给
    「建议小盘，置信度 59.48%，证据偏弱」，他才能点头或摇头。
    """
    codes = list(_A_CODES)
    membership = {
        **{c: LAYER_LARGE for c in codes[0:1]},      # 6.42%
        **{c: LAYER_MID for c in codes[1:3]},        # 12.57%
        **{c: LAYER_SMALL for c in codes[3:7]},      # 40.49%
    }
    # 用权重直接造比例：large 6.42 / mid 12.57 / small 40.49 / 其余 40.52
    holdings = (
        [(codes[0], 6.42)]
        + [(codes[1], 6.285), (codes[2], 6.285)]
        + [(c, 10.1225) for c in codes[3:7]]
        + [(c, 10.13) for c in codes[20:24]]
    )
    r = _tier(holdings, membership)
    assert r.tier is None, '没到 60%，不许判档'
    assert r.threshold_met is False
    assert r.inferred == TIER_SMALL
    assert r.confidence == pytest.approx(59.5, abs=0.3)


def test_suggestion_ignores_purity_for_micro():
    """过半仓位在 1000 外、但主要是中证2000 内 ⇒ 建议小盘（不是微盘）。

    与判档用同一套纯度判据，避免「建议档」和「判档」两套逻辑给出矛盾答案。
    """
    codes = list(_A_CODES)
    membership = {c: LAYER_MICRO2000 for c in codes[:14]}
    r = _tier([(c, 5.0) for c in codes[:14]], membership)
    assert r.inferred == TIER_SMALL


class _FakeQuery:
    def __init__(self, rows):
        self._rows = rows

    def filter(self, *_a, **_kw):
        return self

    def all(self):
        return self._rows


class _FakeSession:
    """只实现 `build_index_membership` 用到的两个查询形态。"""

    def __init__(self, rows):
        self._rows = rows

    def query(self, *_cols):
        return _FakeQuery(self._rows)


def test_build_index_membership_prefers_smallest_index():
    """一只股票同时在沪深300 与中证500 里时，取覆盖它的**最小**指数（大盘优先）。

    成分表是「成分股列表」，大盘股必然也出现在中盘指数的口径讨论之外——
    若不加优先级，写入顺序决定结果，换个查询顺序结论就变。
    """
    db = _FakeSession([('000905', '600000'), ('000300', '600000')])
    membership = build_index_membership(db)
    assert membership['600000'] == LAYER_LARGE
