# -*- coding: utf-8 -*-
"""基金定期报告正文扩展指标同步任务（P6-1 #4194）。

## 目标池与限量（data-strategy.md §4.3 第 3 条）

逐只抓东方财富公告定期报告列表（type=3），取最近 `REPORT_PERIODS` 份半年报/年报正文；
目标池 = 持仓 ∪ 自选（同 `fund_holder_profit_job`），`MAX_TARGETS=500` 硬上限。
`__full__` 与空 targets 都表示「无受限目标池」→ 显式跳过，不退化为全库请求。

## 幂等与失败语义

写入共用 `fund_periodic_report_store.save_periodic_report_metrics` 按
`(fund_code, report_date)` 覆盖式 upsert；单只抓取/写库失败记 `stats['errors']` 并继续。
正文任一页拉取失败即放弃该份报告（不把半截正文解析入库），记 `skipped_targets`。
"""

import time
from typing import List, Optional

from loguru import logger

from app.services.common.job_base import SyncJob
from app.services.fund.fund_periodic_report_store import save_periodic_report_metrics
from app.services.sync.jobs.fund_scale_history_job import FULL_PLACEHOLDER, MAX_TARGETS

#: 每只基金回溯的半年报/年报份数（按公告日期降序，2 份约覆盖最近 1 年）
REPORT_PERIODS = 2


class FundPeriodicReportJob(SyncJob):
    """定期报告正文扩展指标回填 —— 持仓 ∪ 自选池（#4194）。"""

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def get_name(self) -> str:
        return 'fund_periodic_report_metrics'

    def resolve_pool(self, targets: Optional[List[str]]) -> List[str]:
        """6 位场外基金码去重保序，超限截断；`__full__` 与空列表等价。"""
        seen: set = set()
        pool: List[str] = []
        for raw in targets or []:
            code = str(raw or '').strip()
            if not code or code == FULL_PLACEHOLDER:
                continue
            if not (len(code) == 6 and code.isdigit()) or code in seen:
                continue
            seen.add(code)
            pool.append(code)
        if len(pool) > MAX_TARGETS:
            logger.warning(f'fund_periodic_report_metrics 目标池 {len(pool)} 只超上限 {MAX_TARGETS}，已截断')
            self.stats['truncated'] = len(pool) - MAX_TARGETS
            pool = pool[:MAX_TARGETS]
        return pool

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        codes = self.resolve_pool(targets)
        if not codes:
            return []
        out: List[dict] = []
        for code in codes:
            try:
                notices = (self.adapter.fetch_report_list(code) or [])[:REPORT_PERIODS]
                rows = []
                for notice in notices:
                    row = self.adapter.fetch_periodic_report(code, notice)
                    if row is not None:
                        rows.append(row)
                    time.sleep(1.0)
            except Exception as e:  # noqa: BLE001 - 单只失败不拖垮整批
                self.stats.setdefault('errors', []).append(
                    {'target': code, 'stage': 'fund_periodic_report_fetch', 'reason': str(e)}
                )
                continue
            if not rows:
                self.stats.setdefault('skipped_targets', []).append(code)
                continue
            out.append({'fund_code': code, 'rows': rows})
        return out

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [item for item in raw_data if item.get('fund_code') and item.get('rows')]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        seen: set = set()
        out: List[dict] = []
        for item in data:
            if item['fund_code'] in seen:
                continue
            seen.add(item['fund_code'])
            out.append(item)
        return out

    def _save_data(self, new_data: List[dict]) -> None:
        inserted = updated = 0
        for item in new_data:
            code = item['fund_code']
            try:
                ins, upd = save_periodic_report_metrics(self.db, code, item.get('rows') or [], commit=False)
                self.db.commit()
            except Exception as e:  # noqa: BLE001 - 单只写库失败不拖垮整批
                self.db.rollback()
                self.stats.setdefault('errors', []).append(
                    {'target': code, 'stage': 'fund_periodic_report_save', 'reason': str(e)}
                )
                continue
            inserted += ins
            updated += upd
        self.stats['periodic_report'] = {'inserted': inserted, 'updated': updated}
        logger.info(f'定期报告正文扩展指标写入完成：新增 {inserted}，更新 {updated}')


__all__ = ['REPORT_PERIODS', 'FundPeriodicReportJob']
