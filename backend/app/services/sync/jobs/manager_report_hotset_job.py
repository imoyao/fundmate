# -*- coding: utf-8 -*-
"""经理深度报告热集周重算 + 离线预生成 job（#4150）。

逻辑本体在 ``services/manager/manager_report_hotset.py``；本文件只做 SyncJob 壳
（注册进编排器 → ``pdm run sync --job manager_report_hotset`` 与每日调度均可达）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.core.time_utils import now_shanghai
from app.services.adapters.null_adapter import NullAdapter
from app.services.common.job_base import JobStatus, SyncJob
from app.services.manager import manager_report_hotset

WEEKLY_RECOMPUTE_DAYS = 7


class ManagerReportHotsetJob(SyncJob):
    """动态重算热集并离线预生成叙事缓存（系统 Key 预算受限、不扣用户配额）。"""

    def __init__(self, db):
        super().__init__(NullAdapter(), db)

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def get_name(self) -> str:
        return 'manager_report_hotset'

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
        errors: List[str] = []
        try:
            hotset = manager_report_hotset.compute_hotset(self.db)
            stats = manager_report_hotset.pregenerate_hotset(self.db)
        except Exception as exc:  # noqa: BLE001 - 调度线程必须拿到结构化失败态
            self.db.rollback()
            hotset, stats = [], {'hotset': 0, 'cached': 0, 'generated': 0, 'degraded': 0, 'error': 0}
            errors.append(f'{type(exc).__name__}: {str(exc)[:120]}')
            self.logger.exception(f'经理报告热集预生成异常：{exc}')
            self.status = JobStatus.FAILED
        else:
            self.status = (
                JobStatus.FAILED if stats['error'] == stats['hotset'] and stats['hotset'] > 0 else JobStatus.SUCCESS
            )
        self.stats.update({**stats, 'recomputed': len(hotset), 'errors': errors})
        self.logger.info(f'经理报告热集预生成完成：{self.stats}')
        self._post_run()
        return {'job_name': self.get_name(), 'status': self.status.value, 'stats': self.stats, 'duration': 0}


__all__ = ['ManagerReportHotsetJob']
