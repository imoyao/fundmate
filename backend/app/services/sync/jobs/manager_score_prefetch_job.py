# -*- coding: utf-8 -*-
"""华泰经理评分批量预取 job（系统 Key，月度滚动，无每日调用上限）。

逻辑本体在 ``services/manager/manager_score_prefetch.py``；本文件只做 SyncJob 壳
（注册进编排器 → ``pdm run sync --job manager_score_prefetch`` 与每日调度均可达）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.core.time_utils import now_shanghai
from app.services.job_base import JobStatus, SyncJob
from app.services.manager.manager_score_prefetch import BATCH_DAILY_CAP, run_prefetch


class ManagerScorePrefetchJob(SyncJob):
    """华泰经理评分批量预取（系统 Key，公开市场数据，额度进 ``usage_ledger``）。"""

    @property
    def _allow_empty_data(self) -> bool:
        # 没有到期候选（全员 30 天内已刷新 / 冷却中）是正常状态
        return True

    def get_name(self) -> str:
        return 'manager_score_prefetch'

    # ── 抽象方法：run() 已重写，以下仅满足 ABC，运行期不被调用 ──

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        return []

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return raw_data

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        return data

    def _save_data(self, new_data: List[dict]) -> None:
        pass

    def run(self, full_sync: bool = False, targets: Optional[List[str]] = None) -> Dict[str, Any]:
        self._full_sync_flag = full_sync
        self.snapshot_time = now_shanghai()
        cap_desc = '无每日上限' if BATCH_DAILY_CAP is None else f'每日上限 {BATCH_DAILY_CAP} 次'
        self.logger.info(f'开始经理评分批量预取（{cap_desc}）')
        errors: List[str] = []
        try:
            raw = run_prefetch(self.db, daily_cap=BATCH_DAILY_CAP)
        except Exception as exc:  # noqa: BLE001 - 调度线程必须拿到结构化失败态
            self.db.rollback()
            raw = {'budget': 0, 'attempted': 0, 'ok': 0, 'empty': 0, 'ambiguous': 0, 'error': 0}
            errors.append(f'{type(exc).__name__}: {str(exc)[:120]}')
            self.logger.exception(f'经理评分批量预取异常：{exc}')
            self.status = JobStatus.FAILED
        else:
            all_failed = raw['attempted'] > 0 and raw['error'] == raw['attempted'] and raw['ok'] == 0
            self.status = JobStatus.FAILED if all_failed else JobStatus.SUCCESS
        self.stats.update(
            {
                **raw,
                'total': raw['attempted'],
                'success': raw['ok'],
                'skipped': raw['empty'] + raw['ambiguous'],
                'failed': raw['error'],
                'errors': errors,
            }
        )
        self.logger.info(f'经理评分批量预取完成：{self.stats}')
        self._post_run()
        return {'job_name': self.get_name(), 'status': self.status.value, 'stats': self.stats, 'duration': 0}


__all__ = ['ManagerScorePrefetchJob']
