# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/7/23 20:41
# File : jobs.py
"""
市场温度同步任务（SyncJob）

每日定时拉取所有数据源，写入数据库
调度时间：每日 20:00（见 daily_scheduler.py `DEFAULT_TEMPERATURE_CRON = '0 20 * * *'`）
"""

from datetime import datetime
from typing import List

from loguru import logger

from app.core.time_utils import now_shanghai
from app.services.bias.job import BiasJob
from app.services.job_base import SyncJob
from app.services.thermometer.fetchers import (
    COMPOSITE_FETCHERS,
    SINGLE_FETCHERS,
    JiucaishuoFetcher,
)
from app.services.thermometer.history_store import save_single_series
from app.services.thermometer.service import TemperatureService

# 乖离率数据源已改为直连（腾讯/东财，见 adapters/direct_feeds.py），不再依赖 akshare/东财限流；
# 现已放开（SKIP_BIAS=False）。直连+兜底均失败时，单个品种会标 stale 或整批为空，不阻断主流程。
SKIP_BIAS: bool = False


class TemperatureJob(SyncJob):
    """市场温度同步任务"""

    def __init__(self, adapter, db):
        super().__init__(adapter, db)
        self.service = TemperatureService()

    def get_name(self) -> str:
        return 'temperature'

    @property
    def _allow_empty_data(self) -> bool:
        return True  # 部分数据源失败时仍正常退出

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        """
        逐数据源拉取，返回结构化数据列表。

        每条记录格式：
          单值: {'kind': 'single', 'source': ..., 'value': ..., 'label': ..., 'unit': ..., 'collected_at': ...}
          复合: {'kind': 'composite', 'source': ..., 'data': ..., 'collected_at': ...}
          多维: {'kind': 'multi', 'source': ..., 'items': [...], 'collected_at': ...}

        各数据源按原顺序串行执行；单源失败只记录 error，不中断其余源。
        """
        records: List[dict] = []
        collected_at = now_shanghai()
        errors = []

        self._fetch_single_sources(records, errors, collected_at)
        self._fetch_jiucaishuo(records, errors, collected_at)
        self._fetch_industry_emotion(records, errors, collected_at)
        self._fetch_qiangungun_guide(records, errors, collected_at)
        self._fetch_southern_bonus(records, errors, collected_at)
        self._fetch_composite_sources(records, errors, collected_at)
        self._fetch_bias(records, errors)
        self._fetch_industry_crowding(records, errors)
        self._fetch_track_crowding(records, errors)
        self._fetch_wind_valuation(records, errors, collected_at)

        self.stats['errors'] = errors
        return records

    def _fetch_southern_bonus(self, records: List[dict], errors: List[dict], collected_at=None) -> None:
        """南方基金红利温度计（取数/回填策略见 ``southern_bonus.collect_records``）。"""
        from app.services.thermometer.southern_bonus import collect_records

        collect_records(self.db, records, errors, collected_at)

    def _fetch_single_sources(self, records: List[dict], errors: List[dict], collected_at=None) -> None:
        """单值指标（SINGLE_FETCHERS）：成功/失败/异常都产一条记录，失败进 errors。"""
        # ---- 1. 单值指标 ----
        for source, fetcher in SINGLE_FETCHERS.items():
            try:
                data = fetcher.fetch()
                if data and not data.get('stale'):
                    records.append(
                        {
                            'kind': 'single',
                            'source': source,
                            'name': fetcher.name,
                            'value': data.get('value'),
                            'label': data.get('label'),
                            'unit': data.get('unit', ''),
                            'collected_at': collected_at,
                            'stale': False,
                        }
                    )
                    logger.debug(f'单值 {source} 获取成功: {data.get("value")}')
                else:
                    records.append(
                        {
                            'kind': 'single',
                            'source': source,
                            'name': fetcher.name,
                            'value': None,
                            'label': '获取失败',
                            'unit': '',
                            'collected_at': collected_at,
                            'stale': True,
                        }
                    )
                    errors.append({'source': source, 'error': '获取失败'})
            except Exception as e:
                logger.error(f'单值 {source} 异常: {e}')
                records.append(
                    {
                        'kind': 'single',
                        'source': source,
                        'name': fetcher.name,
                        'value': None,
                        'label': '异常',
                        'unit': '',
                        'collected_at': collected_at,
                        'stale': True,
                    }
                )
                errors.append({'source': source, 'error': str(e)})

    def _fetch_jiucaishuo(self, records: List[dict], errors: List[dict], collected_at=None) -> None:
        """韭圈儿恐贪与中长期温度（API 优先 + Playwright 降级）。"""
        # ---- 2. 韭圈儿（特殊：API 优先 + Playwright 降级） ----
        try:
            jc = JiucaishuoFetcher().fetch()
            if jc:
                fear = jc.get('fear')
                medium = jc.get('medium')
                if fear:
                    records.append(
                        {
                            'kind': 'single',
                            'source': 'jiucaishuo_fear',
                            'name': '恐惧贪婪指数',
                            'value': fear.get('value'),
                            'label': fear.get('label'),
                            'unit': '',
                            'collected_at': collected_at,
                            'stale': False,
                        }
                    )
                if medium:
                    records.append(
                        {
                            'kind': 'single',
                            'source': 'jiucaishuo_medium',
                            'name': '中长期温度(股债性价)',
                            'value': medium.get('value'),
                            'label': medium.get('label'),
                            'unit': '%',
                            'collected_at': collected_at,
                            'stale': False,
                        }
                    )
            else:
                # 整个韭圈儿失败，标记两条记录为 stale
                for source in ['jiucaishuo_fear', 'jiucaishuo_medium']:
                    records.append(
                        {
                            'kind': 'single',
                            'source': source,
                            'name': '恐惧贪婪指数' if source == 'jiucaishuo_fear' else '中长期温度(股债性价)',
                            'value': None,
                            'label': '获取失败',
                            'unit': '',
                            'collected_at': collected_at,
                            'stale': True,
                        }
                    )
                errors.append({'source': 'jiucaishuo', 'error': '所有路径均失败'})
        except Exception as e:
            logger.error(f'韭圈儿异常: {e}')
            errors.append({'source': 'jiucaishuo', 'error': str(e)})

    def _fetch_industry_emotion(self, records: List[dict], errors: List[dict], collected_at=None) -> None:
        """行业恐贪（ins-emotion）：落 single 保历史（cleanup 只清理 composite/multi）。"""
        # ---- 2b. 韭圈儿·行业恐贪 PH/TF（ins-emotion，免登录；落 single 保历史） ----
        # 落 single（每行业一条）而非 multi：cleanup_old_data 只清理 composite/multi 的
        # 超 1 年数据，single 无限保留，后续才能做行业恐贪历史分位（设计文档见
        # temperature_industry_emotion_design.md §3）。
        try:
            from app.services.adapters.jiucaishuo_adapter import JiucaishuoAdapter

            emotion_rows = JiucaishuoAdapter().fetch_industry_emotion()
            emotion_count = 0
            for row in emotion_rows:
                name = row.get('name')
                num = row.get('num')
                if not name or num is None:
                    continue
                try:
                    value = float(num)
                except (TypeError, ValueError):
                    logger.warning(f'行业恐贪数值无法解析: {name}={num!r}，跳过')
                    continue
                records.append(
                    {
                        'kind': 'single',
                        'source': 'jiucaishuo_industry',
                        'name': name,
                        'value': value,
                        'label': '',
                        'unit': '',
                        'collected_at': collected_at,
                        'stale': False,
                    }
                )
                emotion_count += 1
            logger.info(f'行业恐贪获取成功: {emotion_count} 个行业')
        except Exception as e:
            logger.error(f'行业恐贪异常: {e}')
            errors.append({'source': 'jiucaishuo_industry', 'error': str(e)})

    def _fetch_qiangungun_guide(self, records: List[dict], errors: List[dict], collected_at=None) -> None:
        """蛋卷/qiangungun 投资指南：行业投资分逐行业落 single + 周度信号留档。

        语义纪律：``totalScore`` 是「投资价值分」（分高=更值得投），**不是估值温度**。
        落 single 保历史（cleanup 只清 composite/multi），label 用上游七档建议文案，
        ``zone_scheme=NONE`` 不贴通用温度档——避免把「值得投」误读成「温度高」。
        周度信号是当日观点文本，落 composite 一份（读者=本周信号卡，见 #下一步 UI）。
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
                        'source': 'qiangungun_guide',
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

            # 分档规则 + 周度信号落 composite（一次请求一份，读者=信号卡/分档说明）
            param = fetcher.fetch_industry_param()
            signal = fetcher.fetch_latest_signal()
            if param or signal:
                records.append(
                    {
                        'kind': 'composite',
                        'source': 'qiangungun_guide_signal',
                        'data': {'param': param, 'signal': signal},
                        'collected_at': collected_at,
                    }
                )
        except Exception as e:
            logger.error(f'qiangungun guide 异常: {e}')
            errors.append({'source': 'qiangungun_guide', 'error': str(e)})

    def _fetch_composite_sources(self, records: List[dict], errors: List[dict], collected_at=None) -> None:
        """复合指标（COMPOSITE_FETCHERS）：失败与异常都记 composite(stale) 并进 errors。"""
        # ---- 3. 复合指标 ----
        for source, fetcher in COMPOSITE_FETCHERS.items():
            try:
                data = fetcher.fetch()
                if data and not data.get('stale'):
                    records.append(
                        {
                            'kind': 'composite',
                            'source': source,
                            'data': data.get('data'),
                            'collected_at': collected_at,
                            'stale': False,
                        }
                    )
                    logger.debug(f'复合 {source} 获取成功')
                else:
                    records.append(
                        {
                            'kind': 'composite',
                            'source': source,
                            'data': None,
                            'collected_at': collected_at,
                            'stale': True,
                        }
                    )
                    errors.append({'source': source, 'error': '获取失败'})
            except Exception as e:
                logger.error(f'复合 {source} 异常: {e}')
                records.append(
                    {
                        'kind': 'composite',
                        'source': source,
                        'data': None,
                        'collected_at': collected_at,
                        'stale': True,
                    }
                )
                errors.append({'source': source, 'error': str(e)})

    def _fetch_bias(self, records: List[dict], errors: List[dict], collected_at=None) -> None:
        """乖离率（午间/盘后双次）；逐标的失败聚合成一条 summary 进 errors。"""
        # ---- 5. 多维列表（预留，如乖离度、行业拥挤度等） ----
        # 此处可添加 bias、industry_crowding 等
        # ---- 乖离率（午间/盘后双次） ----
        # 历史注释（保留备查）：乖离率一度因运行时报错被整体跳过（SKIP_BIAS=True）。
        # 数据源改为直连后已放开（SKIP_BIAS=False），下方 if/else 的 else 分支就是真实在跑的路径；
        # 下面被注释的原逻辑块仅为「当时长什么样」留档，不要再按它恢复。
        #  try:
        #      bias_job = BiasJob(self.adapter, self.db)
        #      # 判断当前时间，决定上下文（午间 11:00-13:00，其余视为收盘）
        #      now = datetime.now()
        #      context = '午间' if 11 <= now.hour < 13 else '收盘'
        #      bias_data = bias_job.run_with_context(context)
        #      if bias_data:
        #          records.extend(bias_data)
        #          logger.info(f'乖离率数据获取成功 ({context}): {len(bias_data)} 条')
        #      else:
        #          logger.warning('乖离率数据获取失败')
        #  except Exception as e:
        #      logger.error(f'乖离率计算异常: {e}')
        #      errors.append({'source': 'bias', 'error': str(e)})
        if SKIP_BIAS:
            logger.warning(
                '乖离率计算已跳过（SKIP_BIAS=True）：本次同步不含乖离率数据。'
                '该开关当前为 False（数据源已改直连），仅在需要临时摘除乖离率时置 True。'
            )
        else:
            try:
                bias_job = BiasJob(self.adapter, self.db)
                # 判断当前时间，决定上下文（午间 11:00-13:00，其余视为收盘）
                now = datetime.now()
                context = '午间' if 11 <= now.hour < 13 else '收盘'
                bias_run = bias_job.run_with_context(context)
                if bias_run.records:
                    records.extend(bias_run.records)
                    logger.info(f'乖离率数据获取成功 ({context}): {len(bias_run.records)} 条')
                # 逐标的失败必须进 errors：此前这里只有一句 logger.warning，于是
                # 「37 个标的全挂」在 sync_logs 里与「今天没数据」完全同形（本卡）。
                # 只记**一条** summary：温度任务聚合 6 个数据源，逐标的明细留在
                # BiasJob 自己的 sync_logs（stats['errors']）里，这里要的是「有人能看见」。
                if bias_run.failed:
                    summary = f'乖离率 {bias_run.failed}/{bias_run.total} 标的失败'
                    if not bias_run.records:
                        summary += '（全部失败）'
                    logger.warning(summary)
                    errors.append({'source': 'bias', 'error': summary})
            except Exception as e:
                logger.error(f'乖离率计算异常: {e}')
                errors.append({'source': 'bias', 'error': str(e)})

    def _fetch_industry_crowding(self, records: List[dict], errors: List[dict], collected_at=None) -> None:
        """行业拥挤度（外部临时源优先，申万官网兜底；失败进 errors）。"""
        # ---- 行业拥挤度（外部临时源优先，申万官网单源兜底，失败整组标灰） ----
        try:
            from app.services.thermometer.industry_crowding import fetch_industry_crowding

            crowding_records = fetch_industry_crowding()
            if crowding_records:
                records.extend(crowding_records)
                logger.info(f'行业拥挤度获取成功: {len(crowding_records)} 条')
            else:
                logger.warning('行业拥挤度返回为空')
        except Exception as e:
            logger.error(f'行业拥挤度计算异常: {e}')
            errors.append({'source': 'industry_crowding', 'error': str(e)})

    def _fetch_track_crowding(self, records: List[dict], errors: List[dict], collected_at=None) -> None:
        """热门赛道拥挤度（附加维度，失败只记日志、不并入 errors）。"""
        # ---- 热门赛道拥挤度（同一外部源，category=track，18 条；可选维度） ----
        # 失败/关停只记日志、不并入 errors：赛道是附加维度，不应把整个温度任务判为失败；
        # 前端在赛道视图下拿不到数据时显示「暂不可用」提示而非报错。
        try:
            from app.services.thermometer.fundfof_crowding import (
                fetch_fundfof_track_crowding,
            )

            track_records = fetch_fundfof_track_crowding()
            if track_records:
                records.extend(track_records)
                logger.info(f'赛道拥挤度获取成功: {len(track_records)} 条')
            else:
                logger.info('赛道拥挤度返回为空（外部源关停或不可用），本次不落库赛道维度')
        except Exception as e:
            logger.warning(f'赛道拥挤度获取异常（已忽略，不影响其它维度）: {e}')

    def _fetch_wind_valuation(self, records: List[dict], errors: List[dict], collected_at=None) -> None:
        """指数/申万一级行业估值（Wind，按块取数、块级失败隔离）。"""
        # ---- 指数/申万一级行业估值（Wind 指数域，#2749）----
        # Token 未配置 → 静默跳过；分块失败 → 该块记 errors，其余块照常落库。
        # 不像复合指标那样整组标 stale：本维度按块取数、块间独立，
        # 一块挂了不代表其它块的数据过期。
        try:
            from app.services.thermometer.wind_valuation import fetch_wind_valuation_records

            wind_records, wind_errors = fetch_wind_valuation_records(collected_at)
            if wind_records:
                records.extend(wind_records)
                logger.info(f'Wind 指数/行业估值获取成功: {len(wind_records)} 条')
            errors.extend(wind_errors)
        except Exception as e:
            logger.error(f'Wind 指数/行业估值异常: {e}')
            errors.append({'source': 'wind_valuation', 'error': str(e)})

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        """过滤失效数据：single/composite 源 stale=完全失败丢弃；multi(乖离率) stale=滞后但可用，保留。"""
        kept = []
        for r in raw_data:
            if r.get('stale'):
                if r.get('kind') == 'multi':
                    kept.append(r)  # 乖离率滞后数据仍可用，保留落库供前端提示
                else:
                    logger.debug(f'丢弃失效源记录: {r.get("source")}')
            else:
                kept.append(r)
        return kept

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        """去重由 _save_data 内部处理，此处原样返回"""
        return data

    def _save_data(self, new_data: List[dict]) -> None:
        """保存数据到数据库（三表分流）"""
        if not new_data:
            logger.info('无有效数据需要保存')
            return

        singles = []
        composites = []
        multi_items = []
        history_items = []

        buckets = {
            'single': singles,
            'composite': composites,
            'multi': multi_items,
            'single_history': history_items,
        }
        for item in new_data:
            bucket = buckets.get(item.get('kind'))
            if bucket is not None:
                bucket.append(item)

        # 保存单值
        if singles:
            count = self.service.save_singles(singles)
            logger.info(f'保存单值指标: {count} 条')

        # 保存复合指标
        if composites:
            count = self.service.save_composites(composites)
            logger.info(f'保存复合指标: {count} 条')

        # 保存多维列表
        if multi_items:
            count = self.service.save_multi_items(multi_items)
            logger.info(f'保存多维列表: {count} 条')

        # 历史序列回填（带历史日期的单值，按 (source,name,日期) 幂等批量写）
        if history_items:
            count = save_single_series(history_items)
            logger.info(f'保存历史序列: {count} 条')

        # 清理超过 1 年的复合指标和多维列表数据
        self.service.cleanup_old_data()
