# -*- coding: utf-8 -*-
"""自选提醒的日跑 job（源 CNB #1684）：枚举家庭 → 逐家庭跑一次提醒扫描并写站内通知。

WHY 要有这条 job（不修就「配了也不会响」）
    提醒规则与判据早就齐了（`services/alerts/{rules,quotes,service}.py`），但扫描此前
    **只挂在 `GET /api/watchlist/alerts/`** 里——而该端点全仓没有前端调用方，
    `daily_scheduler` 里也没有对应 job。规则存得进去，但永远不触发，自然没有消息可弹
    （与 CNB #564「写好了不等于会跑」同族：只有单测直调，生产静默）。

四段抽象方法的分工（与 `StrategySignalJob` 同范式）
    - `_fetch_data`：keyset 分页枚举 `families` 表（`id > last_id`，页长 200）；
      命中 `MAX_FAMILIES_PER_RUN` 时置 `truncated` 并 `logger.warning`，**不静默截断**；
    - `_validate_data`：原样透传（空自选家庭由 `refresh_alerts` 内部短路，
      它只看本家庭有没有自选/规则，在这里再筛一遍是重复判据）；
    - `_deduplicate`：同一家庭只留一项（防御脏枚举）；
    - `_save_data`：逐家庭独立事务，先按保留期清理过期提醒（
      `notification_retention.purge_old`，待办不动），再调
      `alerts.service.refresh_alerts`，成功 `commit`、失败只 `rollback` 自己——
      第 3 个家庭失败绝不能回滚掉第 1、2 个家庭的通知。

幂等与去重全在 `refresh_alerts` 里：到价一次性（触发即停用）、跌幅按**行情日期**去重、
回撤按**周**去重（`_candidate` 的 `dedup_key` 由 `(family_id, dedup_key)` 唯一约束兜底）。
同一份行情重跑不会重复写通知，故本 job 每天多跑一次无害。

本 job **从不外抛**：`run_sync_job` 虽有 `except Exception` 兜底，但外抛会让整轮
`sync_logs` 落不完整；与 `PeriodicReviewJob` / `StrategySignalJob` 同口径。
"""

from __future__ import annotations

import os
from datetime import date
from typing import Any, Dict, Iterator, List, Optional

from app.core.time_utils import now_shanghai, today_shanghai
from app.domains.families.models import Family
from app.services.adapters.null_adapter import NullAdapter
from app.services.alerts import service as alert_service
from app.services.common.job_base import JobStatus, SyncJob
from app.services.notification import notification_retention

#: keyset 分页页长。不用 offset：家庭数增长时深分页会反复扫，keyset 天然幂等、可中断续跑。
PAGE_SIZE = 200

#: 单轮最多扫多少家庭（env 可覆盖）。超限时**显式**记 `truncated`，绝不静默截断。
MAX_FAMILIES_PER_RUN = 2000
ENV_MAX_FAMILIES = 'SCHEDULER_WATCHLIST_ALERT_MAX_FAMILIES'


def _max_families_from_env() -> int:
    """读上限；脏值不抛错（调度器不该因为一个环境变量写错就整轮不跑）。"""
    raw = os.environ.get(ENV_MAX_FAMILIES)
    if raw is None or not str(raw).strip():
        return MAX_FAMILIES_PER_RUN
    try:
        return max(1, int(str(raw).strip()))
    except ValueError:
        return MAX_FAMILIES_PER_RUN


class WatchlistAlertJob(SyncJob):
    """自选提醒扫描投递（纯本地：读库内行情，写站内通知）。"""

    def __init__(self, db, *, page_size: int = PAGE_SIZE, max_families: Optional[int] = None):
        # 零外部请求：行情与规则都在本地库里，NullAdapter 占位（与 asset_snapshot 同范式）
        super().__init__(NullAdapter(), db)
        self.batch_size = max(1, int(page_size))
        self.max_families = max(1, int(max_families)) if max_families is not None else _max_families_from_env()
        #: 本轮运行日（仅日志用；去重锚点在 `refresh_alerts` 里取行情日期 / 周锚点）
        self.run_day: date = today_shanghai()
        self.truncated: bool = False
        self.stats.update(
            {
                'families_scanned': 0,
                'families_with_alerts': 0,
                'alerts_created': 0,
                'notifications_purged': 0,
                'rules_triggered': 0,
                'truncated': False,
            }
        )

    def get_name(self) -> str:
        return 'watchlist_alert'

    @property
    def _allow_empty_data(self) -> bool:
        # 没有任何家庭 / 家庭里没有自选，都是合法空跑，不判失败。
        return True

    # ── 四段抽象方法 ──

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        """枚举待扫描的家庭（keyset 分页，`id > last_id` 升序）。

        `targets` 被忽略——目标池是家庭表，不是 fund/stock 代码池。
        """
        del full_sync, targets
        families: List[dict] = []
        for page in self._family_id_pages(self.batch_size):
            for family_id in page:
                if len(families) >= self.max_families:
                    self.truncated = True
                    self.logger.warning(
                        f'本轮家庭数达到上限 {self.max_families}，剩余家庭本轮不扫'
                        f'（truncated=True，下轮从 id>{families[-1]["family_id"]} 继续）'
                    )
                    return families
                families.append({'family_id': family_id})
        return families

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        """原样透传：『没有自选 / 没有规则』的短路在 `refresh_alerts` 里（一次自选查询即返回）。"""
        return [item for item in raw_data if item.get('family_id') is not None]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        """同一家庭只留一项（枚举本身已去重，这里是防御脏输入）。"""
        seen: set[int] = set()
        out: List[dict] = []
        for item in data:
            family_id = int(item['family_id'])
            if family_id in seen:
                continue
            seen.add(family_id)
            out.append({'family_id': family_id})
        return out

    def _save_data(self, new_data: List[dict]) -> None:
        """逐家庭独立事务：扫一次提醒 → 写通知 → `commit`；失败只回滚该家庭。"""
        for item in new_data:
            family_id = int(item['family_id'])
            try:
                purged = notification_retention.purge_old(self.db, family_id)
                result = alert_service.refresh_alerts(self.db, family_id)
                # 逐家庭提交：非请求上下文的会话「只关不提交」，不提交即丢失。
                self.db.commit()
            except Exception as exc:  # noqa: BLE001 —— 一个家庭失败绝不能拖垮整轮
                self.db.rollback()
                self.stats['failed'] += 1
                self.stats['errors'].append(f'family_id={family_id}: {exc}')
                self.logger.exception(f'家庭 {family_id} 自选提醒扫描失败，已回滚该家庭: {exc}')
                continue
            self.stats['success'] += 1
            created = int(result.get('created') or 0)
            evaluated = int(result.get('evaluated') or 0)
            self.stats['alerts_created'] += created
            self.stats['notifications_purged'] += int(purged or 0)
            self.stats['rules_triggered'] += len(result.get('triggered') or [])
            if evaluated:
                self.stats['families_with_alerts'] += 1

    # ── 内部工具 ──

    def _family_id_pages(self, page_size: int) -> Iterator[List[int]]:
        """keyset 分页产出 family_id 页（升序、无重复、可中断续跑）。"""
        last_id = 0
        size = max(1, int(page_size))
        while True:
            rows = self.db.query(Family.id).filter(Family.id > last_id).order_by(Family.id.asc()).limit(size).all()
            page = [int(r[0]) for r in rows if r[0] is not None]
            if not page:
                return
            yield page
            if len(page) < size:
                return
            last_id = page[-1]

    # ── 主流程 ──

    def run(self, full_sync: bool = False, targets: Optional[List[str]] = None) -> Dict[str, Any]:
        self._full_sync_flag = full_sync
        self.snapshot_time = now_shanghai()
        self.run_day = today_shanghai()
        self.truncated = False
        self.logger.info(f'开始自选提醒扫描（运行日 {self.run_day}，家庭上限 {self.max_families}）')

        self.status = JobStatus.RUNNING
        try:
            raw = self._fetch_data(full_sync, targets or [])
            self.stats['total'] = len(raw)
            validated = self._validate_data(raw)
            new_data = self._deduplicate(validated)
            self.stats['families_scanned'] = len(new_data)
            if new_data:
                self._save_data(new_data)
        except Exception as exc:  # noqa: BLE001 —— job 从不外抛（调度线程不得因它断开）
            self.db.rollback()
            self.stats['failed'] += 1
            self.stats['errors'].append(f'pipeline: {exc}')
            self.logger.exception(f'自选提醒扫描在枚举/过滤阶段失败，本轮整体放弃: {exc}')

        self.stats['truncated'] = self.truncated
        self.status = JobStatus.SUCCESS if self.stats['failed'] == 0 else JobStatus.FAILED
        self.logger.info(
            f'自选提醒扫描完成：扫描 {self.stats["families_scanned"]} 家，'
            f'有配置 {self.stats["families_with_alerts"]} 家，'
            f'新建提醒 {self.stats["alerts_created"]} 条，'
            f'清理过期 {self.stats["notifications_purged"]} 条，'
            f'触发规则 {self.stats["rules_triggered"]} 条，失败 {self.stats["failed"]}'
        )
        return self._build_result()
