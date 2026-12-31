# -*- coding: utf-8 -*-
"""fund 包公共出口（R9 跨包只走 public 出口，#4278）。

``ensure_fund_metrics_for``：冷基金风险指标「缺则现算+落快照」的按需回填入口
（#4308）。回填服务未落地时缺省 ``None``（ImportError 兜底），消费方据此停用
按需接线、信封不下发 ``pending_keys``——分支未合并不产生任何行为差异。
"""

try:
    from app.services.fund.fund_metrics_on_demand import ensure_fund_metrics_for
except ImportError:  # noqa: F401 — #4308 未合并时的缺省位，合并后自动点亮
    ensure_fund_metrics_for = None

__all__ = ['ensure_fund_metrics_for']
