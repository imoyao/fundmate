# -*- coding: utf-8 -*-
"""单文件 HTML 的超额形态诊断卡（只读展示事实层 excess_shape，不做二次计算）。"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.services.manager.manager_report_copy import build_report_copy
from app.services.manager.manager_report_html_components import _e, _pct, render_mini_box
from app.services.manager.manager_report_html_evidence import _as_dict, _kv_table


def render_excess_shape_block(fact: Dict[str, Any], mini: Optional[str] = None) -> str:
    shape = _as_dict(fact.get('excess_shape'))
    src = '本地库日频净值与基准；本报告计算'
    if not shape.get('available'):
        return render_mini_box(
            '超额形态：超额集中在哪几个月',
            '月度超额按共同交易日复利后相减',
            src,
            '样本不足时不给集中度结论。',
            '<p class="cap">' + _e(shape.get('reason') or '月度样本不足，暂无超额形态诊断。') + '</p>',
        )
    top_n = shape.get('top_months') or 5
    rows = [
        [f'最好 {top_n} 个月贡献占比', _pct(shape.get('top5_share_pct'), 2)],
        ['月度超额标准差', _pct(shape.get('monthly_excess_std_pct'), 2)],
        ['超额最大回撤', _pct(shape.get('excess_max_drawdown_pct'), 2)],
        ['上行捕获 / 下行捕获', f'{_pct(shape.get("up_capture_pct"), 2)} / {_pct(shape.get("down_capture_pct"), 2)}'],
        ['超额为正 / 为负月数', f'{_e(shape.get("positive_months"))} / {_e(shape.get("negative_months"))}'],
    ]
    mini = mini or build_report_copy(fact, {})['readers']['excess_shape']
    return render_mini_box(
        '超额形态：超额集中在哪几个月',
        '月度超额按共同交易日复利后相减；与 α/t 值互补，看超额是否靠少数月份爆发',
        src,
        mini,
        _kv_table(['指标', '数值'], rows),
    )


__all__ = ['render_excess_shape_block']
