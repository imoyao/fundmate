# -*- coding: utf-8 -*-
"""手动记账入参归一（``services/position/position_entry_normalize``）回归用例。

这组用例守的是「**预览与提交同口径**」这条最容易被后人破坏的约定：归一是两个端点
共用的（`normalize_money_fund_type`），只要有人给其中一侧单独写一套，货基就会
「预览里是普通基金、落库后按 balance 计价」——界面不报错，数字对不上。
"""

from app.services.position.position_entry_normalize import (
    KNOWN_OP_TYPES,
    normalize_money_fund_type,
)


def _patch_lookup(monkeypatch, result):
    """替换货基判定（函数内是延迟导入，所以打桩点在被导入的那个模块上）。"""
    monkeypatch.setattr('app.services.fund.fund_utils.is_money_fund_symbol', lambda _s: result)


def test_money_fund_symbol_is_rewritten_for_buy(monkeypatch):
    _patch_lookup(monkeypatch, True)
    data = {'asset_type': 'fund', 'symbol': '000009'}

    normalize_money_fund_type(data, 'buy')

    assert data['asset_type'] == 'money_fund'


def test_non_money_fund_symbol_keeps_type(monkeypatch):
    _patch_lookup(monkeypatch, False)
    data = {'asset_type': 'fund', 'symbol': '110011'}

    normalize_money_fund_type(data, 'buy')

    assert data['asset_type'] == 'fund'


def test_only_buy_and_deposit_are_normalized(monkeypatch):
    """卖出 / 分红这类「操作既有持仓」的动作不看代码反查，否则会把持仓品类改掉。"""
    _patch_lookup(monkeypatch, True)
    data = {'asset_type': 'fund', 'symbol': '000009'}

    normalize_money_fund_type(data, 'sell')

    assert data['asset_type'] == 'fund'


def test_lookup_failure_keeps_type_instead_of_blocking_entry(monkeypatch):
    """market 域名录不可达时**不得**阻断记账（否则一次查询异常就记不了账）。"""

    def boom(_symbol):
        raise RuntimeError('market 名录不可达')

    monkeypatch.setattr('app.services.fund.fund_utils.is_money_fund_symbol', boom)
    data = {'asset_type': 'fund', 'symbol': '000009'}

    normalize_money_fund_type(data, 'buy')

    assert data['asset_type'] == 'fund'


def test_explicit_money_fund_is_left_alone(monkeypatch):
    """已经是 money_fund 的入参不应被再次改写（判定只针对 fund）。"""
    _patch_lookup(monkeypatch, True)
    data = {'asset_type': 'money_fund', 'symbol': '000009'}

    normalize_money_fund_type(data, 'buy')

    assert data['asset_type'] == 'money_fund'


def test_known_op_types_covers_every_manual_entry_branch():
    """前端「完整记账」的每个操作类型都必须在这个白名单里，否则会被 abort 成 400。"""
    assert KNOWN_OP_TYPES == {
        'buy',
        'deposit',
        'sell',
        'withdraw',
        'dividend',
        'dividend_reinvest',
        'split',
        'bond_redeem',
        # M29/P3：完整记账页新增操作（配股缴款 / 新股中签缴款 / 红利税补扣）
        'stock_rights',
        'stock_ipo_allot',
        'dividend_tax',
    }
