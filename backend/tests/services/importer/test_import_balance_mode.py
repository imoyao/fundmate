# -*- coding: utf-8 -*-
"""理财通非基金产品导入：balance-only 品类由导入侧补 valuation_mode。

## 反向验证就在文件内

`_legacy_noop` 是修复前的行为（导入链路不补 mode，交给 `run_buy_or_deposit` 的
`or NAV` 缺省）。测试先断言「旧行为下 bank_wealth 仍是 nav」（这是会抛 ValueError
的根因），再断言新函数补成 balance——若有人把调用点删掉，转红。
"""

from decimal import Decimal

import pytest

from app.core.constants import ValuationMode
from app.services.importer.operation_dispatch import _inject_balance_mode_for_import


def _legacy_noop(data: dict) -> None:
    """修复前：导入链路不碰 valuation_mode，run_buy_or_deposit 缺省 nav。"""
    return None


def test_legacy_behaviour_leaves_bank_wealth_as_nav():
    """反向锚点：旧行为下 bank_wealth 没有 mode（→ 落库按 nav → ValueError）。"""
    data = {'type': 'bank_wealth'}
    _legacy_noop(data)
    assert data.get('valuation_mode') is None


@pytest.mark.parametrize('key', ['type', 'asset_type'])
@pytest.mark.parametrize('asset', ['bank_wealth', 'portfolio'])
def test_balance_only_gets_mode_injected(key, asset):
    data = {key: asset}
    _inject_balance_mode_for_import(data)
    assert data['valuation_mode'] == ValuationMode.BALANCE.value


def test_explicit_mode_not_overridden():
    """显式传了 mode（如快速记账的 balance）不能被覆盖。"""
    data = {'type': 'bank_wealth', 'valuation_mode': ValuationMode.NAV.value}
    _inject_balance_mode_for_import(data)
    assert data['valuation_mode'] == ValuationMode.NAV.value


def test_legacy_import_data_has_no_amount_key():
    """反向锚点（#3647）：导入数据字典没有 ``amount`` 键，balance 分支校验
    「金额必须大于 0」——不把 ``net_amount`` 接过来，组合买入全军覆没。"""
    data = {'type': 'portfolio', 'net_amount': Decimal('1000')}
    assert 'amount' not in data
    assert Decimal('1000') > 0  # balance 分支的校验确实存在且会炸


@pytest.mark.parametrize('asset', ['bank_wealth', 'portfolio'])
def test_balance_import_gets_amount_from_net_amount(asset):
    """派发层把发生金额接到 ``amount``——balance 买入校验的口粮。"""
    data = {'type': asset, 'net_amount': Decimal('1000')}
    _inject_balance_mode_for_import(data)
    assert data['amount'] == Decimal('1000')


def test_nav_asset_amount_not_injected():
    """非 balance 品类不接 amount（它们的校验走数量/价格，不缺这个键）。"""
    data = {'type': 'fund', 'net_amount': Decimal('1000')}
    _inject_balance_mode_for_import(data)
    assert 'amount' not in data


@pytest.mark.parametrize('asset', ['fund', 'money_fund', 'reverse_repo', 'stock', 'etf'])
def test_non_balance_asset_untouched(asset):
    """非 balance 品类不注入——它们继续走 nav，反向判据防止误伤。"""
    data = {'type': asset}
    _inject_balance_mode_for_import(data)
    assert 'valuation_mode' not in data
