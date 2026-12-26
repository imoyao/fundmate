# -*- coding: utf-8 -*-
"""XalphaAdapter 的费率组装（从 xalpha_adapter.py 拆出，守冻结体量基线）。

## 申购费率的两个来源，优先级不能反（2026-12-25 实测）

- **费率页「申购费率」表的原费率**＝标准口径（005827：1.50%），首选；
- ``pingzhongdata`` 的 ``fund_Rate`` ＝**折后到手价**（同一只基金：0.15%）。
  它只适合展示渠道折扣，**不能当标准费率**：A/C 平衡天数 = 申购费 ÷
  销售服务费 × 365，用折后价会把 365 天算成 36.5 天，错 10 倍且界面看不出来。

故仅在费率页没给出申购档（结构漂移 / 页面缺失）时才回退 ``fund_Rate``，
并打警告——那是「退化路径」，不是同义路径。解析不到的字段保持缺省，不补 0。
"""

from __future__ import annotations

from typing import Any, Dict

from app.services.adapters.fund_fee_parser import parse_fee_page_html


def assemble_fund_fee(adapter, fund_code: str) -> Dict[str, Any]:
    """组装运作费用 + 赎回/申购阶梯；标准费率优先，折后 fund_Rate 仅退化兜底。"""
    result: Dict[str, Any] = {}
    is_money_fund = False
    page_text = ''
    try:
        page_text = adapter._fetch_pingzhong(fund_code)
        if page_text and 'Data_millionCopiesIncome' in page_text[:800]:
            is_money_fund = True  # 货币基金无申购/赎回阶梯，但仍有运作费用
    except Exception as e:
        adapter.logger.warning(f'xalpha 初始化基金 {fund_code} 失败: {e}')

    html = adapter._fetch_fee_html(fund_code)
    if html:
        parsed = parse_fee_page_html(html)
        result.update(parsed.get('operating_fees') or {})
        if not is_money_fund:
            schedule = parsed.get('redemption_schedule') or []
            if schedule:
                result['redemption_schedule'] = schedule
            standard_rate = parsed.get('purchase_rate')
            if standard_rate is not None:
                result['purchase_rate'] = standard_rate
            purchase_schedule = parsed.get('purchase_schedule') or []
            if purchase_schedule:
                result['purchase_schedule'] = purchase_schedule

    if 'purchase_rate' not in result and not is_money_fund and page_text:
        discounted = adapter._extract_purchase_rate(page_text)
        if discounted is not None:
            adapter.logger.warning(
                f'基金 {fund_code} 费率页未解析出申购档，回退 pingzhongdata fund_Rate={discounted}（折后价，'
                'A/C 平衡天数会偏低），建议核对页面结构'
            )
            result['purchase_rate'] = discounted
    return result


__all__ = ['assemble_fund_fee']
