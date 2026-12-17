# -*- coding: utf-8 -*-
"""经理详情页的见基行事 FOF 画像出参装配（按需懒加载 + 诚实降级）。

## 为什么单独成模块

``manager_profile.py`` 在 services 体量基线里是冻结的（369 行 / max_func 104 /
max_cc 16，只减不增）。FOF 装配是新职责，下沉到本模块，主函数只留一次调用——
与项目「超阈值先拆 composable / 子模块，别塞进冻结文件」的纪律一致。
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

#: 无 FOF 数据时的固定出参契约（key 齐全、值空）。前端拿到 key 才知道「该有值、
#  只是没数据」，从而降级为准确空态，而不是把「无此字段」误读成接口 bug。
EMPTY_FOF: Dict[str, Any] = {
    'fof_experience_years': None,
    'fof_scale_yi': None,
    'fof_fund_count': None,
    'fof_bio': None,
    'fof_annual': [],
    'fof_tenure_annualized': None,
    'fof_source': None,
    'fof_updated_at': None,
    'fof_as_of': None,
}


def number(value: Any) -> Optional[float]:
    """数值归一：bool / 非数 / NaN / inf 一律 None（0 是合法值，不当缺失）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def geometric_annualized(years: List[Dict[str, Any]]) -> Optional[float]:
    """任职以来年化 = (∏(1 + annual_yield_i))^(1/n) − 1，分母 n = 收益覆盖年数。

    方案 v4 定案口径（§4.2）：分母用**收益数组年数**（张坤 11 / 董辰 7），不是从业
    年限 ``experience_time``（13.82/5.99）——后者分子分母窗口不匹配、系统性低估。
    n 运行时从数组长度取，写死会导致明年数字错误（变异验证会转红）。任一年收益
    <= -100% 或算不出返回 None，不返回 0（0 是具体结论，这里只是算不出来）。
    """
    values = [number(r.get('annual_yield')) for r in years]
    values = [v for v in values if v is not None]
    if not values or any(v <= -1 for v in values):
        return None
    try:
        product = 1.0
        for v in values:
            product *= 1.0 + v
        result = product ** (1.0 / len(values)) - 1.0
    except (OverflowError, ValueError, ZeroDivisionError):
        return None
    return round(result, 6) if math.isfinite(result) else None


def build_fof_profile(
    db: Session,
    mgr_code: str,
    name: str,
    company_id: Optional[int],
) -> Dict[str, Any]:
    """装配 FOF 画像出参（缺失一律 None / 空，前端按 A 阶段行为降级为「—」）。

    - ``fof_experience_years`` / ``fof_scale_yi`` / ``fof_fund_count``：从业年限 /
      规模(亿) / 实际在管数，来自画像标量；
    - ``fof_bio``：履历原文（``back_ground``），替换设计稿自拟定性判断；
    - ``fof_annual``：分年度 ``[{year, annual_yield, max_drawdown, return_rate}]``；
    - ``fof_tenure_annualized``：任职以来年化（:func:`geometric_annualized`）；
    - ``fof_source`` / ``fof_updated_at`` / ``fof_as_of``：出处与生命周期元数据。

    **请求路径零硬依赖**：``ensure_profile`` 内部已把 MCP 调用收敛到取数 seam，
    缓存命中 / 关停 / 失败都返回 None，这里只读结果、不抛错。
    """
    try:
        from app.domains.funds.models import FundCompany
        from app.services.manager import manager_profile_on_demand as on_demand

        company = ''
        if company_id:
            company = db.query(FundCompany.name).filter(FundCompany.id == company_id).scalar() or ''
        payload = on_demand.ensure_profile(db, mgr_code, name, company)
        if not payload or not isinstance(payload, dict):
            return dict(EMPTY_FOF)
        profile = payload.get('profile')
        profile = profile if isinstance(profile, dict) else {}
        annual = payload.get('annual')
        annual = annual if isinstance(annual, list) else []

        net_value = number(profile.get('net_value'))
        years_list = [
            r
            for r in annual
            if isinstance(r, dict)
            and isinstance(r.get('annual_yield'), (int, float))
            and not isinstance(r.get('annual_yield'), bool)
        ]
        return {
            'fof_experience_years': number(profile.get('experience_time')),
            # 上游 net_value 单位是元（实测董辰 25863980505.25 = 258.64 亿），展示转亿。
            'fof_scale_yi': round(net_value / 1e8, 2) if net_value is not None else None,
            'fof_fund_count': number(profile.get('fund_num_actual')),
            'fof_bio': (str(profile.get('back_ground')).strip() or None) if profile.get('back_ground') else None,
            'fof_annual': [
                {
                    'year': r.get('year'),
                    'annual_yield': r.get('annual_yield'),
                    'max_drawdown': r.get('max_drawdown'),
                    'return_rate': r.get('return_rate'),
                }
                for r in years_list
            ],
            'fof_tenure_annualized': geometric_annualized(years_list),
            'fof_source': payload.get('source'),
            'fof_updated_at': payload.get('upstream_updated_at'),
            'fof_as_of': payload.get('as_of'),
        }
    except Exception:  # noqa: BLE001 - FOF 增强失败绝不影响经理页本地数据
        return dict(EMPTY_FOF)


__all__ = ['EMPTY_FOF', 'build_fof_profile', 'geometric_annualized', 'number']
