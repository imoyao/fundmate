# -*- coding: utf-8 -*-
"""基金定期报告持有人结构与利润表同步任务（P5-2 #4181）。

## 目标池与限量（data-strategy.md §4.3 第 3 条）

逐只抓天天基金 F10 `cyrjg`（1 次给全史）+ `lrfpb`（按年份，默认近 2 年），
目标池 = 持仓 ∪ 自选（同 `fund_scale_history`），`MAX_TARGETS=500` 硬上限。
`__full__` 与空 targets 都表示「无受限目标池」→ 显式跳过，不退化为全库 3 万只请求。

## 幂等与失败语义

写入共用 `fund_holder_profit_store` 按 `(fund_code, report_date)` 覆盖式 upsert；
单只抓取/写库失败记录到 `stats['errors']` 并继续，不回滚已成功批次。
上游未披露（新基金）记 `skipped_targets`，不填 0、不估算。
"""

from datetime import date
from typing import List, Optional

from loguru import logger

from app.services.common.job_base import SyncJob
from app.services.fund.fund_holder_profit_store import save_holder_structure, save_profit_statement
from app.services.sync.jobs.fund_scale_history_job import FULL_PLACEHOLDER, MAX_TARGETS

#: 利润表回溯年份数（含当前年），2 年覆盖最近 4 个半年报/年报期
PROFIT_YEARS = 2


class FundHolderProfitJob(SyncJob):
    """持有人结构与利润表回填 —— 持仓 ∪ 自选池（#4181）。"""

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def get_name(self) -> str:
        return 'fund_holder_profit'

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
            logger.warning(f'fund_holder_profit 目标池 {len(pool)} 只超上限 {MAX_TARGETS}，已截断')
            self.stats['truncated'] = len(pool) - MAX_TARGETS
            pool = pool[:MAX_TARGETS]
        return pool

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        codes = self.resolve_pool(targets)
        if not codes:
            return []
        year = date.today().year
        years = [year - offset for offset in range(PROFIT_YEARS)]
        out: List[dict] = []
        for code in codes:
            try:
                holders = self.adapter.fetch_holder_structure(code) or []
                profits: List[dict] = []
                for y in years:
                    profits.extend(self.adapter.fetch_profit_statement(code, y) or [])
            except Exception as e:  # noqa: BLE001 - 单只失败不拖垮整批
                self.stats.setdefault('errors', []).append(
                    {'target': code, 'stage': 'fund_holder_profit_fetch', 'reason': str(e)}
                )
                continue
            if not holders and not profits:
                self.stats.setdefault('skipped_targets', []).append(code)
                continue
            out.append({'fund_code': code, 'holders': holders, 'profits': profits})
        return out

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [item for item in raw_data if item.get('fund_code') and (item.get('holders') or item.get('profits'))]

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
        h_ins = h_upd = p_ins = p_upd = 0
        for item in new_data:
            code = item['fund_code']
            try:
                hi, hu = save_holder_structure(self.db, code, item.get('holders') or [], commit=False)
                pi, pu = save_profit_statement(self.db, code, item.get('profits') or [], commit=False)
                self.db.commit()
            except Exception as e:  # noqa: BLE001 - 单只写库失败不拖垮整批
                self.db.rollback()
                self.stats.setdefault('errors', []).append(
                    {'target': code, 'stage': 'fund_holder_profit_save', 'reason': str(e)}
                )
                continue
            h_ins += hi
            h_upd += hu
            p_ins += pi
            p_upd += pu
        self.stats['holder_profit'] = {
            'holder_inserted': h_ins,
            'holder_updated': h_upd,
            'profit_inserted': p_ins,
            'profit_updated': p_upd,
        }
        logger.info(f'持有人结构/利润表写入完成：持有人 {h_ins}/{h_upd}，利润 {p_ins}/{p_upd}')


__all__ = ['PROFIT_YEARS', 'FundHolderProfitJob']
