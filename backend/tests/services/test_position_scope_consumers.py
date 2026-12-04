# -*- coding: utf-8 -*-
"""「当前持仓」口径只认 ``active`` —— ``shadow`` 不得进任何消费方（#3434）。

## 这个 bug 怎么来的

`position_scope` 的文档把 ``active_holdings`` 定为「**所有**当前持仓视图的默认口径」，
但口径散落在四个消费方，各自演化了多年，只有持仓列表与 XIRR 换了，另外四处还留着
更宽松的 ``exclude_cleared``（排 cleared、**保留 shadow**）。

真库实测（family=1）：93 条 shadow（E 账户对账镜像行）/ 市值 234,164.89 元被算进
AI 回答 —— ``list_position_pnl`` 报 256 条 / 市值 905,307.93，而 ``active`` 只有
162 条 / 671,143.04。后果不是「数字略偏」：

- 「我哪些持仓在亏钱」把对账镜像行排进了亏损榜，而持仓页压根不显示这些行；
- 「单一标的占比」的分母被镜像行撑大 34.8%，集中度信号整体偏低。

## 为什么合成一个文件测四处

bug 的成因就是「散落」：四处各自有测试、各自绿着，漏掉的那处没人发现。钉在一处，
下次新增「当前持仓」消费方时，这里是唯一需要补的清单。
"""

import pytest

from app.services.ai_recognizer.tools import ToolExecutor
from app.services.analytics.rebalance_reference import build_rebalance_reference
from app.services.analytics.trading_behavior import _position_market_value_cents
from app.services.strategy_engine.allocation_weights import position_weights

SYMBOL = '110011'


@pytest.fixture
def real_plus_mirror(db, make_position):
    """1 条真实持仓（100 元）+ 1 条对账镜像行（900 元，同标的）。

    镜像行的 ``ledger_id`` 恒 NULL、``account_name`` 恒「基金E账户」（对账快照，
    不是用户的账户），故这里刻意不传 ``account_name`` —— 传了会顺手建出一个账户，
    把「按账户查询天然排除 shadow」这条退路也堵掉，测不出家庭级查询的漏洞。
    """
    make_position(
        symbol=SYMBOL,
        name='甲基金',
        asset_type='fund',
        quantity=100,
        avg_price=1.0,
        current_price=1.0,
        account_name='我的账户',
    )
    make_position(
        symbol=SYMBOL,
        name='甲基金',
        asset_type='fund',
        quantity=900,
        avg_price=1.0,
        current_price=1.0,
        ownership_status='shadow',
    )


def test_list_position_pnl_counts_only_active(real_plus_mirror):
    """AI 的「逐持仓盈亏」= 持仓页口径。混入镜像行会让条数与市值同时虚高。"""
    data = ToolExecutor.run('list_position_pnl', {})['data']
    assert data['count'] == 1
    assert sum(i['market_value'] for i in data['items']) == 100


def test_rebalance_coverage_excludes_mirror(real_plus_mirror):
    """集中度分母：镜像行不是用户持仓，撑大分母会把所有占比压低。"""
    data = build_rebalance_reference({'family_id': 1})
    assert data['coverage']['position_count'] == 1
    assert data['coverage']['total_market_value_yuan'] == 100


def test_rebalance_single_position_weight_uses_active_only(real_plus_mirror):
    """同标的两行（真实 + 镜像）时，占比应为 100%，而不是 100/(100+900)=10%。"""
    signals = [
        s for s in build_rebalance_reference({'family_id': 1})['signals'] if s['type'] == 'single_position_weight'
    ]
    assert signals, '仅一条 active 持仓也应留 Top1，不该被当成「没查」'
    assert signals[0]['weight_pct'] == 100.0


def test_trading_behavior_market_value_excludes_mirror(db, real_plus_mirror):
    """行为画像的「单只占比 / 换手」分母。"""
    assert _position_market_value_cents(db, 1, None) == 10000


def test_allocation_weights_excludes_mirror(db, real_plus_mirror):
    """配置权重的分母：同一笔资产被镜像行再算一遍，权重会整体偏高。"""
    total, rows = position_weights(db, 1)
    assert total == 10000
    assert rows[SYMBOL]['market_value_cents'] == 10000
