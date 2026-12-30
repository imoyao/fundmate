# -*- coding: utf-8 -*-
"""份额量级失衡判据的回归网（015916 / 118001 真库形态）。

## 为什么要单独测

域 B 早在 discrepancies#386 就算出了 expected=148881500 / actual=14891，
但当时没有任何判据回答「这两个数差上千倍意味着什么」：
- 写锚点守卫只拦净额 ≤ 0（015916 净额为正 ⇒ 放行，把错误值固化成人工锚点）；
- 前端次选重算只认「账上远大于流水」（015916 反过来 ⇒ 用户没有可用出路）。

本测试把 `share_scale_mismatch` 的判据钉死：**两个方向都认、有锚点不认、
普通漏记不认**。这样 015916 形态在判据层就会被发现，而不是等用户肉眼看出
「账上怎么只有 1.4891 份」。
"""

from types import SimpleNamespace

from app.services.reconciliation.reconciliation_theory import (
    SHARE_SCALE_MISMATCH_RATIO,
    flow_disproves_position,
    share_scale_mismatch,
)


def _position(quantity: int, *, snapshot_quantity=None, snapshot_date=None) -> SimpleNamespace:
    return SimpleNamespace(
        quantity=quantity,
        snapshot_quantity=snapshot_quantity,
        snapshot_date=snapshot_date,
        ownership_status='active',
    )


def _flows(net_units: int):
    """单笔买入，数量 = net_units（`_ADD_TYPES` 含 buy）。"""
    return [SimpleNamespace(txn_type='buy', quantity=net_units, confirm_date=None)]


def test_015916_shape_account_far_smaller_than_flows():
    """真库形态：账上 14891 最小单位（1.4891 份）、流水净额 148,881,500（14888.15 份）。

    「份」被写进最小单位列，差约 10000 倍。必须判为量级错，否则「以此为准」
    会把 1.4891 固化成锚点，之后快照覆盖都会被挡住。
    """
    pos = _position(14891)
    txns = _flows(148881500)
    assert share_scale_mismatch(txns, pos) is True
    # 与 flow_disproves_position 互补：净额为正时不该由后者拦
    assert flow_disproves_position(txns, pos) is False


def test_118001_shape_account_far_larger_than_flows():
    """反向形态：账上 24,362,676、流水净额 2676（真库 118001）。"""
    assert share_scale_mismatch(_flows(2676), _position(24362676)) is True


def test_normal_gap_is_not_scale_mismatch():
    """普通漏记 / 尾差（同量级）不是单位错，不拦。"""
    assert share_scale_mismatch(_flows(100), _position(60)) is False
    assert share_scale_mismatch(_flows(100), _position(150)) is False


def test_threshold_boundary():
    """阈值边界：差 999 倍不认、1000 倍认（与前端同源）。"""
    assert SHARE_SCALE_MISMATCH_RATIO == 1000
    # 1000000 / 1001 ≈ 999 倍 ⇒ 不认；1000000 / 1000 = 1000 倍 ⇒ 认
    assert share_scale_mismatch(_flows(1000 * 1000), _position(1001)) is False
    assert share_scale_mismatch(_flows(1000 * 1000), _position(1000)) is True
    assert share_scale_mismatch(_flows(1000), _position(1)) is True


def test_anchor_position_exempt():
    """有锚点时理论值走快照口径，全量净额本就不同量级 ⇒ 不得误判。"""
    pos = _position(1, snapshot_quantity=1000, snapshot_date='2024-06-12')
    assert share_scale_mismatch(_flows(1000000), pos) is False


def test_nonpositive_sides_exempt():
    """账上为 0（清仓行）或净额 ≤ 0（由 flow_disproves_position 管辖）都不认。"""
    assert share_scale_mismatch(_flows(148881500), _position(0)) is False
    assert share_scale_mismatch(_flows(0), _position(14891)) is False
    assert share_scale_mismatch(_flows(-100), _position(14891)) is False
