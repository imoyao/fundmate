# -*- coding: utf-8 -*-
"""基金资产类型的解析期判定（名称关键词兜底的生效范围）。

## 为什么单独一个模块

判定只有三条规则，却一直是 `orchestrator_parse._fill_names_and_types` 里最长的一段。
把它摘出来，一是让规则能被单测直接钉住（不需要 DB 与编排器），二是避免那个已经贴着
体量闸门的文件继续变厚。

## 三条规则（2026-12-11 用户裁定）

1. **名录给出类型**（`funds.fund_types.name`）：`货币型` → `money_fund`；其他类型原样
   保留，**不再按名字改写**——「宝盈」系列有 133 只基金、名字里都含「宝」，按名字判
   会把它们整批当成货基（只记流水、不建持仓，且没有任何报错）；
2. **名录认不出**（无基金代码 / 代码不在名录，如理财通、支付宝这类只给名称的导出）：
   才按名称关键词兜底（货币 / 现金 / 宝 / 增利 / 天天益）；
3. **已是货基**时不覆盖细分类型：保留「货币型-普通货币」这类两级类型，别压成笼统的
   「货币型」。
"""

from typing import Mapping

#: 名称关键词兜底（只在名录认不出时生效，见规则 2）
MONEY_FUND_NAME_KEYWORDS = ('货币', '现金', '宝', '增利', '天天益')


def resolve_fund_asset_type(
    record,
    fund_code: str,
    fund_name_map: Mapping[str, str],
    fund_type_map: Mapping[str, str],
) -> None:
    """就地改写 `record.asset_type` / `record.display_type`（其余字段不动）。

    `fund_code` 必须是**剥掉交易所前缀的裸码**（与 `_batch_query_asset_info` 的查表键
    同一形态）；两个 map 的键同为裸码，值为名称与类型名。
    """
    # 名录认得这只基金？认不得才有「按名字猜」的余地
    catalog_known = bool(fund_code) and fund_code in fund_name_map

    if record.asset_type == 'fund' and not record.display_type:
        record.display_type = fund_type_map.get(fund_code, '')
        if '货币' in record.display_type:
            record.asset_type = 'money_fund'

    if record.asset_type not in ('fund', 'money_fund') or not record.name:
        return
    if catalog_known and record.asset_type != 'money_fund':
        return

    name_lower = record.name.lower()
    if any(kw in name_lower for kw in MONEY_FUND_NAME_KEYWORDS):
        record.asset_type = 'money_fund'
        if not record.display_type:
            record.display_type = '货币型'
