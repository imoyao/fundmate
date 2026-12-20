# -*- coding: utf-8 -*-
"""中欧财富（qiangungun）股债性价比打分接入的取数/接线策略（TemperatureJob 下游）。

与 ``qiangungun_guide_collection`` 同型：抓取与记录编排下沉到独立文件，
``thermometer/jobs.py`` 只留一行调用，避免冻结文件增厚。

**两条与 guide 不同的关键纪律**：

1. **语义**：``source`` 是「股债性价比投资分」（高=相对更值得配股票），
   不是估值温度。label 用上游档位文案，不贴通用温度档色标，不进综合温度权重。
2. **数据日期**：``collected_at`` 用**上游业务日期** ``latestDate``（周度打分），
   不是采集当天。这样 ``updated_at`` 忠实反映数据真实日期——上游若停更，
   「更新时间」会停住，用户与我们都能看出数据陈旧，而不是被每日采集时刻
   伪装成「今天刚更新」。``save_singles`` 按本条记录自己的日期删旧行，
   重跑幂等（同日期覆盖），日期变化才新增一行。

历史序列（``historicalTrend``）一次性落 single：每个周度数据点一行，
name 固定「股债性价比分」，collected_at 为该点业务日期——历史走势图直接读
single 表即可，不必逐周累积。detail（档位/战略仓位/信号）落 composite。
"""

from typing import List

from loguru import logger

SCORE_SOURCE = 'qiangungun_stockbond'
DETAIL_SOURCE = 'qiangungun_stockbond_detail'
SCORE_NAME = '股债性价比分'

#: 上游历史序列可回溯到 2010 年（400+ 周度点），但展示只需最近半年。
#: 只落最近 N 点，避免每次同步把 400 行重写一遍（按业务日期幂等删插，但无谓开销）。
_MAX_HISTORY_POINTS = 30


def collect_records(records: List[dict], errors: List[dict], collected_at=None, fetcher=None) -> None:
    """周度打分序列逐点落 single + 当前档位详情落 composite。

    任一异常记入 errors 并降级，不阻断温度计主链路（单源隔离）。
    ``fetcher`` 可注入（测试用），生产不传则实例化真实抓取器。
    """
    try:
        if fetcher is None:
            from app.services.adapters.qiangungun_stockbond_fetcher import QiangungunStockBondFetcher

            fetcher = QiangungunStockBondFetcher()
        detail = fetcher.fetch_detail()
        if not detail or detail.get('data_date') is None or detail.get('score') is None:
            logger.warning('qiangungun 股债打分 detail 缺失（无有效分数/日期），本轮跳过')
            return

        # 历史序列：逐点落 single，collected_at = 该点业务日期（非采集当天）。
        # fetch_history 返回全量（可回溯 2010 年），这里只取最近 N 点。
        history = fetcher.fetch_history()[:_MAX_HISTORY_POINTS]
        count = 0
        for point in history:
            if point.get('data_date') is None or point.get('score') is None:
                continue
            records.append(
                {
                    'kind': 'single',
                    'source': SCORE_SOURCE,
                    'name': SCORE_NAME,
                    'value': float(point['score']),
                    'label': '',  # 历史点只存分数，档位文案随当前 detail 展示
                    'unit': '分',
                    'collected_at': point['data_date'],
                    'stale': False,
                }
            )
            count += 1
        # 兜底：若历史序列为空，至少把当前这一点落库，避免首日无数据
        if count == 0:
            records.append(
                {
                    'kind': 'single',
                    'source': SCORE_SOURCE,
                    'name': SCORE_NAME,
                    'value': float(detail['score']),
                    'label': detail.get('level') or '',
                    'unit': '分',
                    'collected_at': detail['data_date'],
                    'stale': False,
                }
            )
            count = 1

        # 当前档位详情 → composite（data 含分数/档位/战略仓位/信号），业务日期
        records.append(
            {
                'kind': 'composite',
                'source': DETAIL_SOURCE,
                'data': {
                    'score': detail['score'],
                    'level': detail.get('level'),
                    'advice': detail.get('advice'),
                    'steady_recommend': detail.get('steady_recommend'),
                    'adv_recommend': detail.get('adv_recommend'),
                    'trend': detail.get('trend'),
                    'week_score': detail.get('week_score'),
                    'month_score': detail.get('month_score'),
                    'quarter_score': detail.get('quarter_score'),
                    'year_score': detail.get('year_score'),
                    'strategy': detail.get('strategy'),
                    'signal_guide': detail.get('signal_guide'),
                    'star_levels': detail.get('star_levels') or [],
                    'strategic_positions': detail.get('strategic_positions') or [],
                },
                'collected_at': detail['data_date'],
            }
        )
        logger.info(f'qiangungun 股债性价比打分获取成功: {count} 个周度点 + 1 条详情')
    except Exception as e:
        logger.error(f'qiangungun 股债打分异常: {e}')
        errors.append({'source': 'qiangungun_stockbond', 'error': str(e)})
