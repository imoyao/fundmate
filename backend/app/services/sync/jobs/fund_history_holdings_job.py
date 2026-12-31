# -*- coding: utf-8 -*-
"""基金历史持仓 / 行业配置「只补缺期」月度低频任务（#4066 后续）。

## 为什么独立于每周 ``fund_position``
- ``fund_position``（每周一 23:00）抓**最新一期**并更新 ``funds.equity_position`` 标量；
- 本 job（每月 1 日 03:00）只补「目标池里缺的历史期次」，**只写两张明细表、绝不写
  ``funds.equity_position``**（旧期覆盖最新期标量会失真）；
- **先查库再请求**：``plan_history_backfill`` 判定哪些基金缺期，补齐后常态零外部请求；
  单次最多 ``MAX_BACKFILL_FUNDS_PER_RUN`` 只（剩余下月继续）；
- 窗口近 3 年（对齐 ``manager_deep_analysis.WINDOW_YEARS``）；成立锚点之后的季度才算「应有」，
  纯债等无股票敞口基金（无任何持仓行）不追。

## 为什么继承 ``FundPositionSyncJob``
复用同一套目标池归一化（前缀 ETF 裸码、``__full__`` / 空池显式跳过、货基剔除、``MAX_TARGETS=500``），
不复制第二份池解析口径（``fund_position_job.py`` 在体量基线内，只读继承、不改它）。
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from app.core.time_utils import now_shanghai
from app.services.common.job_base import JobStatus, SyncJob
from app.services.sync import fund_holdings_history as history
from app.services.sync.jobs.fund_position_job import FundPositionSyncJob

MAX_BACKFILL_FUNDS_PER_RUN = history.MAX_BACKFILL_FUNDS_PER_RUN
REQUEST_SLEEP_SECONDS = history.REQUEST_SLEEP_SECONDS


class FundHistoryHoldingsJob(FundPositionSyncJob):
    """历史持仓 / 行业配置只补缺期（月度低频，只写明细、不写标量）。"""

    def __init__(self, adapter, db, *, sleep_seconds: Optional[float] = None):
        super().__init__(adapter, db)
        self.sleep_seconds = REQUEST_SLEEP_SECONDS if sleep_seconds is None else sleep_seconds
        self._planned_years: Dict[str, List[int]] = {}

    def get_name(self) -> str:
        return 'fund_history_holdings'

    def run(self, full_sync: bool = False, targets: Optional[List[str]] = None) -> Dict[str, Any]:
        """先规划（查库，零请求）再跑批；无缺期则显式跳过（不产生外部请求）。"""
        self._full_sync_flag = full_sync
        self.snapshot_time = now_shanghai()

        pool = self.resolve_pool(targets)
        if not pool:
            self.logger.warning(
                '目标池为空或仅含 __full__：按 data-strategy.md §4.3.3 显式跳过，禁止退化为全库逐只抓取'
            )
            self.status = JobStatus.SUCCESS
            return self._build_result()

        plan = history.plan_history_backfill(self.db, pool, limit=MAX_BACKFILL_FUNDS_PER_RUN)
        self.stats['pool_size'] = plan['pool_size']
        self.stats['planned_funds'] = len(plan['codes'])
        self.stats['deferred_funds'] = plan['deferred']
        self.stats['latest_period'] = plan['latest_period']
        if not plan['codes']:
            self.logger.info(f'目标池 {plan["pool_size"]} 只均无历史缺期，跳过（0 外部请求）')
            self.status = JobStatus.SUCCESS
            return self._build_result()

        self._planned_years = plan['years_by_code']
        self.logger.info(
            f'计划补缺 {len(plan["codes"])}/{plan["pool_size"]} 只'
            f'（deferred={plan["deferred"]}，latest_period={plan["latest_period"]}）'
        )
        return SyncJob.run(self, full_sync=full_sync, targets=list(plan['codes']))

    def _fetch_holdings(self, fund_code: str, year: int) -> List[dict]:
        from app.services.adapters.akshare_adapter.fund_history import fetch_fund_top_holdings_history

        try:
            return fetch_fund_top_holdings_history(fund_code, year) or []
        except Exception as e:  # noqa: BLE001 - 单只失败记 errors，不拖垮整批
            self.logger.warning(f'基金 {fund_code} 历史持仓抓取失败（{year}）: {e}')
            self.stats.setdefault('errors', []).append(
                {'fund_code': fund_code, 'stage': 'history_holdings', 'year': year, 'error': str(e)}
            )
            return []

    def _fetch_industry(self, fund_code: str, year: int) -> List[dict]:
        from app.services.adapters.akshare_adapter.fund_history import fetch_fund_industry_allocation_history

        try:
            return fetch_fund_industry_allocation_history(fund_code, year) or []
        except Exception as e:  # noqa: BLE001
            self.logger.warning(f'基金 {fund_code} 历史行业配置抓取失败（{year}）: {e}')
            self.stats.setdefault('errors', []).append(
                {'fund_code': fund_code, 'stage': 'history_industry', 'year': year, 'error': str(e)}
            )
            return []

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        """只对规划出的基金按缺失年份取数（持仓 + 行业），逐次请求间错峰。"""
        out: List[dict] = []
        for index, code in enumerate(targets):
            years = self._planned_years.get(code) or []
            holding_records: List[dict] = []
            industry_records: List[dict] = []
            for year in years:
                holding_records.extend(self._fetch_holdings(code, year))
                if self.sleep_seconds > 0:
                    time.sleep(self.sleep_seconds)
                industry_records.extend(self._fetch_industry(code, year))
                if self.sleep_seconds > 0 and year != years[-1]:
                    time.sleep(self.sleep_seconds)
            if not holding_records and not industry_records:
                self.logger.info(f'基金 {code} 缺失年份 {years} 上游无数据，跳过写入')
                continue
            out.append(
                {
                    'fund_code': code,
                    'years': years,
                    'holdings_records': holding_records,
                    'industry_records': industry_records,
                }
            )
            if index < len(targets) - 1 and self.sleep_seconds > 0:
                time.sleep(self.sleep_seconds)
        return out

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [
            item
            for item in (raw_data or [])
            if item.get('fund_code') and (item.get('holdings_records') or item.get('industry_records'))
        ]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        return data

    def _save_data(self, new_data: List[dict]) -> None:
        """只写两张明细表（``persist_history`` 只补缺失期），不碰 ``funds.equity_position``。"""
        holding_rows = industry_rows = 0
        for item in new_data:
            stats = history.persist_history(
                self.db,
                item['fund_code'],
                item.get('holdings_records') or [],
                item.get('industry_records') or [],
                overwrite=False,
            )
            holding_rows += stats['holdings_rows']
            industry_rows += stats['industry_rows']
        self.db.commit()
        self.stats['holdings_rows'] = holding_rows
        self.stats['industry_rows'] = industry_rows
        self.logger.info(f'历史补缺写入：{len(new_data)} 只 / 持仓 {holding_rows} 行 / 行业 {industry_rows} 行')
