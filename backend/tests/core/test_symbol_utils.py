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

⚠️ `bare_code` 与 `strip_exchange_prefix` **不是**可互换的：
前者是「我只要数字」（`000300.SH` → `000300`），后者保证其余字符不变
（`HK00700` 仍是 `HK00700`）。混用会把港股/美股代码毁掉，故两条都用例钉住。
"""

from app.core.symbol_utils import (
    EXCHANGE_PREFIXES,
    bare_code,
    strip_exchange_prefix,
)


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
