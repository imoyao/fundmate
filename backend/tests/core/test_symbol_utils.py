# -*- coding: utf-8 -*-
"""code 级 helper 的单一真相源（#1662 同族去重）。

## 这个文件钉什么

两件事，都是「同一个小判据被写了多份」：

1. `bare_code` —— 抽数字给**按裸码存储**的索引表用（`channel_links` /
   `index_valuations` / `daily_worth`）。此前 `related_symbols` 与
   `watchlist_display` 各写一行 `''.join(ch for ch in s if ch.isdigit())`，
   改一处漏一处就是「关联查得到、估值查不到」——两处都静默降级成 `—`，
   不会报错，只会让数据看起来缺失。
2. `EXCHANGE_PREFIXES` —— A 股三所前缀。此前是散落 17 处的字面量元组，
   新增/调整交易所时逐个改漏一处，就等于某条数据源单独把 `BJ` 当裸码处理。
3. `position_identity` —— 持仓行**读侧**的身份键。此前 `analytics.unrealized_losses`
   （去重计数）与 `reconciliation_buckets`（分桶）各写一份，兜底写法还不同；
   收成一份后这里钉住三条分支：库内 `symbol_norm` 优先、缺失现算、归一失败退空串。

⚠️ `bare_code` 与 `strip_exchange_prefix` **不是**可互换的：
前者是「我只要数字」（`000300.SH` → `000300`），后者保证其余字符不变
（`HK00700` 仍是 `HK00700`）。混用会把港股/美股代码毁掉，故两条都用例钉住。
"""

from app.core.symbol_utils import (
    EXCHANGE_PREFIXES,
    bare_code,
    strip_exchange_prefix,
)
from app.domains.positions.identity import position_identity


class TestBareCode:
    def test_extracts_digits_from_prefixed_symbols(self):
        # 自选行 symbol 前缀形态不统一（SH / CSI / SZ / OF…），索引表只认裸码
        assert bare_code('SH000300') == '000300'
        assert bare_code('CSI930950') == '930950'
        assert bare_code('OF000001') == '000001'
        assert bare_code('SZ159915') == '159915'

    def test_suffix_form_and_separators_also_work(self):
        assert bare_code('510300.SH') == '510300'
        assert bare_code('000300.SH') == '000300'
        assert bare_code('SH.600519') == '600519'

    def test_empty_and_none_are_empty_string_not_error(self):
        # 调用方大量写 `if bare_code(s)`，返回 '' 而非抛错是契约的一部分
        assert bare_code('') == ''
        assert bare_code(None) == ''

    def test_letters_are_dropped_purposely(self):
        # 与 strip_exchange_prefix 的分界：这里连开头字母一起丢，因为它只服务裸码索引
        assert bare_code('MGR_001') == '001'
        # 反过来，strip_exchange_prefix 保留不认识的字母前缀（港股/美股）
        assert strip_exchange_prefix('MGR_001') == 'MGR_001'
        assert strip_exchange_prefix('HK00700') == 'HK00700'


class TestExchangePrefixes:
    def test_contains_exactly_the_three_a_share_markets(self):
        # 枚举封闭：多一个会改变「带不带前缀」的判定面，少一个会让 BJ 代码被当裸码
        assert EXCHANGE_PREFIXES == ('SH', 'SZ', 'BJ')

    def test_strip_recognises_every_declared_prefix(self):
        # 常量与实际剥前缀行为必须同步：从常量里删掉一项，这条就转红
        for prefix in EXCHANGE_PREFIXES:
            assert strip_exchange_prefix(f'{prefix}600519') == '600519'


class TestOtcPrefix:
    """场外 `OF.` 前缀也在 `strip_exchange_prefix`（唯一剥离入口）剥（#1864）。

    此前这个函数只认 `SH/SZ/BJ` 与 `.XX` 后缀，`OF.004369` 原样返回 ⇒ 同一个前缀从
    别的入口进来就落库成不合规行（`product_trend` / `trade_timeline_values` /
    前端各自 `startswith('OF.')` 剥一遍，而唯一入口反而不认）。
    """

    def test_strips_of_prefix_and_separator_forms(self):
        assert strip_exchange_prefix('OF.004369') == '004369'
        assert strip_exchange_prefix('OF004369') == '004369'
        assert strip_exchange_prefix('OF:004369') == '004369'
        assert strip_exchange_prefix('of.004369') == '004369'

    def test_bare_code_is_unchanged(self):
        assert strip_exchange_prefix('004369') == '004369'

    def test_malformed_of_prefix_is_left_alone(self):
        # 不是 6 位数字就不剥：留给校验报错，别把畸形入参「修」成看似正常的码
        assert strip_exchange_prefix('OF.0063') == 'OF.0063'
        assert strip_exchange_prefix('OF.ABCDEF') == 'OF.ABCDEF'


class TestPositionIdentity:
    """持仓身份键的三条分支——两条调用点（计数 / 分桶）共用的唯一实现。"""

    def test_prefers_stored_symbol_norm_over_recompute(self):
        # LOF 场内外两栖：库内 `EXCHANGE:SZ160222` 是用户显式选的场内份额，
        # 现算（裸码 + fund）只会得到 `OTC:160222` —— 两者是**同一只基金的两种份额**，
        # 读侧若丢开库内值去现算，就把场内份额并进了场外那只。
        from types import SimpleNamespace

        pos = SimpleNamespace(symbol='160222', asset_type='fund', symbol_norm='EXCHANGE:SZ160222')
        assert position_identity(pos) == 'EXCHANGE:SZ160222'

    def test_recomputes_when_symbol_norm_missing(self):
        # fund 无前缀、也无 venue ⇒ 折回场外（#3506：品种不构成场所证据，
        # LOF/ETF 两栖，裸码默认场外）。不是这里「猜场内」。
        from types import SimpleNamespace

        pos = SimpleNamespace(symbol='159915', asset_type='fund', symbol_norm=None)
        assert position_identity(pos) == 'OTC:159915'

    def test_unresolvable_symbol_returns_empty_string(self):
        # 非字符串 symbol 让 symbol_identity 抛错：此处必须吞掉并退空串
        # （空串 = 不参与身份分组），而不是把异常抛给调用方。
        from types import SimpleNamespace

        pos = SimpleNamespace(symbol=123, asset_type=None, symbol_norm='')
        assert position_identity(pos) == ''

    def test_object_without_attributes_is_tolerated(self):
        # 夹具/鸭子类型对象没有这仨属性时也不能炸（getattr 写法就是为此）
        assert position_identity(object()) == ''
