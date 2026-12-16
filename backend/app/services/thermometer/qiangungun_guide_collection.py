# -*- coding: utf-8 -*-
"""蛋卷/qiangungun 投资指南接入的取数/接线策略（TemperatureJob 下游）。

与 ``southern_bonus.collect_records`` 同型：抓取与记录编排下沉到独立文件，
``thermometer/jobs.py`` 只留一行调用，避免冻结文件增厚。

语义纪律：``totalScore`` 是「投资价值分」（高=相对更值得投），不是估值温度。
落 single 保历史（cleanup 只清 composite/multi），label 用上游七档建议文案，
不贴通用温度档 —— 避免把「值得投」误读成「温度高」；不进综合温度权重。
"""

from typing import Any, List, Optional

from loguru import logger

GUIDE_SOURCE = 'qiangungun_guide'
SIGNAL_SOURCE = 'qiangungun_guide_signal'


def collect_records(records: List[dict], errors: List[dict], collected_at=None) -> None:
    """行业投资分逐行业落 single + 分档规则/周度信号落 composite。

    任一异常记入 errors 并降级，不阻断温度计主链路（单源隔离）。
    """
    try:
        from app.services.adapters.qiangungun_guide_fetcher import QiangungunGuideFetcher

        fetcher = QiangungunGuideFetcher()
        rows = fetcher.fetch_industry_scores()
        count = 0
        for row in rows:
            if not row.get('name') or row.get('score') is None:
                continue
            records.append(
                {
                    'kind': 'single',
                    'source': GUIDE_SOURCE,
                    'name': row['name'],
                    'value': float(row['score']),
                    'label': row.get('advice') or '',
                    'unit': '分',
                    'collected_at': collected_at,
                    'stale': False,
                }
            )
            count += 1
        logger.info(f'qiangungun 行业投资分获取成功: {count} 个行业')

        param = fetcher.fetch_industry_param()
        signal = fetcher.fetch_latest_signal()
        if param or signal:
            records.append(
                {
                    'kind': 'composite',
                    'source': SIGNAL_SOURCE,
                    'data': {'param': param, 'signal': signal},
                    'collected_at': collected_at,
                }
            )
    except Exception as e:
        logger.error(f'qiangungun guide 异常: {e}')
        errors.append({'source': 'qiangungun_guide', 'error': str(e)})
