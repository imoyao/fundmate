# -*- coding: utf-8 -*-
"""国家队信号订阅的日跑 job：共享拉一次 dashboard → 逐家庭扫描投递。

WHY 是一条 `_JOB_TEMPLATES` 里的日跑 job（不是懒生成 / 巡检通道）
    判据「数据日变化 + 用户直接可见」双满足：fundfof dashboard T+1 收盘后更新
    （新异动才会出现），产物是消息盒里的客观提醒 + 铃铛红点。站内通知的懒生成范式
    （watchlist alerts）只适合「读接口时当场算」的本地行情；本信号源是外部 T+1 数据，
    用户不打开页面时也要能产出，故用真正的定时 job（与 `strategy_signal` 同族）。

四段抽象的分工（对齐 SyncJob 基类，每段有真实语义）
    - `_fetch_data`：拉一次 dashboard（全家庭共享，绝不逐家庭打上游）+ 枚举订阅家庭 id；
    - `_validate_data`：dashboard 契约已在 source 层校验；过滤出启用订阅的家庭；
    - `_deduplicate`：按 family_id 去重（一家庭一行，防御脏数据）；
    - `_save_data`：逐家庭独立事务调 `service.scan_family`，成功 commit、失败只 rollback
      自己——一个家庭失败绝不能回滚掉别家的通知。

幂等：订阅水印 `last_scan_day` 保证「同一交易日只处理一次」，去重键含交易日保证
    同键一天一条；dashboard 源挂了静默记 skipped（不阻塞调度线程、不外抛）。
"""

from __future__ import annotations

import os
from datetime import date
from typing import Any, Dict, Iterator, List, Optional

from app.core.time_utils import now_shanghai, today_shanghai
from app.domains.national_team.models import NtSignalSubscription
from app.services.adapters.null_adapter import NullAdapter
from app.services.common.job_base import JobStatus, SyncJob
from app.services.nt_signal import service as nt_service
from app.services.nt_signal import source as nt_source

PAGE_SIZE = 200
MAX_FAMILIES_PER_RUN = 2000
ENV_MAX_FAMILIES = 'SCHEDULER_NT_SIGNAL_MAX_FAMILIES'


def _max_families_from_env() -> int:
    raw = os.environ.get(ENV_MAX_FAMILIES)
    if raw is None or not str(raw).strip():
        return MAX_FAMILIES_PER_RUN
    try:
        return max(1, int(str(raw).strip()))
    except ValueError:
        return MAX_FAMILIES_PER_RUN


class NtSignalJob(SyncJob):
    """国家队信号扫描（外部 T+1 源 → 逐家庭投递站内提醒 + 推进水印）。"""

    def __init__(self, db, *, page_size: int = PAGE_SIZE, max_families: Optional[int] = None):
        super().__init__(NullAdapter(), db)
        self.batch_size = max(1, int(page_size))
        self.max_families = max(1, int(max_families)) if max_families is not None else _max_families_from_env()
        self.run_day: date = today_shanghai()
        self.truncated: bool = False
        self.dashboard: Optional[Dict[str, Any]] = None
        self.stats.update(
            {
                'families_scanned': 0,
                'signal_created': 0,
                'skipped_no_new_day': 0,
                'truncated': False,
            }
        )

    def get_name(self) -> str:
        return 'nt_signal'

    @property
    def _allow_empty_data(self) -> bool:
        # 源挂了 / 没有订阅家庭都是合法空跑，不判失败。
        return True

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        """拉一次 dashboard + keyset 分页枚举订阅家庭 id。"""
        del full_sync, targets
        self.dashboard = nt_source.fetch_dashboard()
        if self.dashboard is None:
            self.logger.warning('fundfof dashboard 不可用（已降级），本轮跳过信号扫描')
            return []
        families: List[dict] = []
        for page in self._family_id_pages(self.batch_size):
            for family_id in page:
                if len(families) >= self.max_families:
                    self.truncated = True
                    self.logger.warning(f'订阅家庭数达到上限 {self.max_families}，剩余家庭本轮不扫')
                    return families
                families.append({'family_id': family_id})
        return families

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        """只保留启用订阅的家庭（未启用无需扫描）。"""
        if not raw_data:
            return []
        ids = [item['family_id'] for item in raw_data]
        enabled = {
            row[0]
            for row in self.db.query(NtSignalSubscription.family_id)
            .filter(
                NtSignalSubscription.family_id.in_(ids),
                NtSignalSubscription.is_enabled.is_(True),
            )
            .all()
        }
        return [item for item in raw_data if item['family_id'] in enabled]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        seen: set = set()
        out: List[dict] = []
        for item in data:
            fid = int(item['family_id'])
            if fid in seen:
                continue
            seen.add(fid)
            out.append(item)
        return out

    def _save_data(self, new_data: List[dict]) -> None:
        """逐家庭独立事务扫描投递。"""
        assert self.dashboard is not None
        for item in new_data:
            family_id = int(item['family_id'])
            try:
                result = nt_service.scan_family(self.db, family_id, self.dashboard, self.run_day)
                self.db.commit()
            except Exception as exc:  # noqa: BLE001 —— 一家失败绝不拖垮别家
                self.db.rollback()
                self.stats['failed'] += 1
                self.stats['errors'].append(f'family_id={family_id}: {exc}')
                self.logger.exception(f'家庭 {family_id} 信号扫描失败，已回滚: {exc}')
                continue
            self.stats['success'] += 1
            if result.get('skipped'):
                if result.get('reason') == 'no_new_day':
                    self.stats['skipped_no_new_day'] += 1
            else:
                self.stats['signal_created'] += int(result.get('created') or 0)
        self.stats['families_scanned'] = len(new_data)

    def _family_id_pages(self, page_size: int) -> Iterator[List[int]]:
        last_id = 0
        size = max(1, int(page_size))
        while True:
            rows = (
                self.db.query(NtSignalSubscription.family_id)
                .filter(NtSignalSubscription.family_id > last_id)
                .order_by(NtSignalSubscription.family_id.asc())
                .limit(size)
                .all()
            )
            page = [int(r[0]) for r in rows if r[0] is not None]
            if not page:
                return
            yield page
            if len(page) < size:
                return
            last_id = page[-1]

    def run(self, full_sync: bool = False, targets: Optional[List[str]] = None) -> Dict[str, Any]:
        self._full_sync_flag = full_sync
        self.snapshot_time = now_shanghai()
        self.run_day = today_shanghai()
        self.truncated = False
        self.logger.info(f'开始国家队信号扫描（运行日 {self.run_day}，家庭上限 {self.max_families}）')
        self.status = JobStatus.RUNNING
        try:
            raw = self._fetch_data(full_sync, targets or [])
            validated = self._validate_data(raw)
            new_data = self._deduplicate(validated)
            if new_data:
                self._save_data(new_data)
        except Exception as exc:  # noqa: BLE001 —— job 从不外抛
            self.db.rollback()
            self.stats['failed'] += 1
            self.stats['errors'].append(f'pipeline: {exc}')
            self.logger.exception(f'信号扫描在枚举阶段失败，本轮放弃: {exc}')

        self.stats['truncated'] = self.truncated
        self.status = JobStatus.SUCCESS if self.stats['failed'] == 0 else JobStatus.FAILED
        self.logger.info(
            f'国家队信号扫描完成：扫描 {self.stats["families_scanned"]} 家，'
            f'新建提醒 {self.stats["signal_created"]} 条，'
            f'无新交易日 {self.stats["skipped_no_new_day"]} 家，失败 {self.stats["failed"]}'
        )
        return self._build_result()
