# -*- coding: utf-8 -*-
# File : blackhorse_candidate_job.py
"""黑马基金经理候选池预计算 job（#3718，季度刷新，请求时只读缓存）。

## 为什么不实时拉

全市场合格经理逐个打 fundfof 要约半小时；探市页面每次请求都拉一遍更不可能。
本 job 对本地经理表**全市场**粗筛（入行满 3 年 + 规模 ≤100 亿，2026-12-30 起
取消 400 人分层抽样），逐人取任期回报、过真实业绩门槛，
按 ``(mgr_id, as_of)`` 幂等落到 ``blackhorse_candidates``；读侧只读 ``MAX(as_of)``。

## 安全边界

- 外部源开关 ``BLACKHORSE_FUNDOF_ENABLED=0`` ⇒ 一次请求都不发，保留库内旧快照；
- 本地粗筛空池 ⇒ 直接跳过，**绝不取全库兜底**（数据策略硬约束 §3）；
- 单人请求失败 / 结构异常 ⇒ 记 stats 继续下一位，不中断整批；
- 任一位经理都没过门槛 ⇒ 本轮不写库，旧快照留给读侧继续展示并标 stale。

## 幂等、分批写库与断点续跑（2026-12-31）

全市场一轮约半小时：候选**每处理 ``BATCH_MANAGERS`` 位就往库提交一次**
（连同 ``blackhorse_candidate_runs`` 的游标 ``last_mgr_id``），中途重启不丢进度、续跑从游标后面继续。
读侧只认 ``blackhorse_candidate_runs.status='complete'`` 的最新 ``as_of``，
故中断留下的半批行不会被当成完整榜单展示；本轮成功收尾才置 complete。
同一天重跑（上一轮已 complete）会先清掉该日旧行再从头跑，防上轮入选、本轮落选者残留。
不同日快照并存便于回溯。逐人之间留 ``FETCH_INTERVAL_SECONDS`` 间隔，避免高频连打。
"""

from __future__ import annotations

import json
import time
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from app.core.time_utils import now_shanghai
from app.domains.funds.models import BlackhorseCandidate, BlackhorseCandidateRun
from app.services.adapters.null_adapter import NullAdapter
from app.services.blackhorse.candidate_service import build_candidate, select_local_pool
from app.services.common.job_base import JobStatus, SyncJob
from app.services.fundfof.fundfof_fund_health import fetch_fund_health
from app.services.fundfof.fundfof_manager_tenure import enabled, fetch_manager_tenures

#: 两次经理请求之间的礼貌间隔（秒）。测试可 patch 本模块的 time.sleep 跳过等待。
FETCH_INTERVAL_SECONDS = 0.2
#: 每处理多少个经理提交一批（候选行 + 续跑游标一起 commit）。
BATCH_MANAGERS = 100


class BlackhorseCandidateSyncJob(SyncJob):
    """预计算黑马候选：本地粗筛 → fundfof 任期回报 → 门槛 → 快照 upsert。"""

    def __init__(self, db):
        # 直连 fundfof HTTP（非 akshare/xalpha 数据源），NullAdapter 占位审计槽位
        super().__init__(NullAdapter(), db)

    def get_name(self) -> str:
        return 'blackhorse_candidate'

    @property
    def _allow_empty_data(self) -> bool:
        # 外部源关停 / 全池无合格候选都合法：保留旧快照，由读侧 stale / 空态表达
        return True

    # ── 抽象方法：本 job 重写 run()，以下仅满足 ABC ──

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        return []

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return raw_data

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        return data

    def _save_data(self, new_data: List[dict]) -> None:
        # run() 自己按批写入（见 _flush），不经基类保存路径
        return None

    # ── 主流程 ──

    def run(self, full_sync: bool = False, targets: Optional[List[str]] = None) -> Dict[str, Any]:
        self._full_sync_flag = full_sync
        fetched_at = now_shanghai()
        self.snapshot_time = fetched_at
        self.logger.info('开始预计算黑马基金经理候选池（全市场粗筛 → fundfof 任期回报）')

        if not enabled():
            self.status = JobStatus.SUCCESS
            self.stats = self._empty_stats('源已关停，本轮不发任何请求')
            return self._build_result()

        pool = select_local_pool(self.db, today=fetched_at.date())
        if not pool:
            self.status = JobStatus.SUCCESS
            self.stats = self._empty_stats('粗筛为空，跳过（不取全库）')
            return self._build_result()

        as_of = fetched_at.date()
        run, cursor, processed, candidates_total = self._open_run(as_of)
        pending = [manager for manager in pool if manager['mgr_id'] > cursor]
        if cursor:
            self.logger.info(f'续跑：快照日 {as_of} 已有 {candidates_total} 位候选（游标 mgr_id={cursor}）')
        else:
            self.logger.info(f'新轮次：快照日 {as_of}，待处理 {len(pending)} / {len(pool)} 位经理')

        skipped_targets: List[str] = []
        errors: List[Dict[str, str]] = []
        buffered: List[Dict[str, Any]] = []
        since_flush = 0
        for index, manager in enumerate(pending):
            if index:
                time.sleep(FETCH_INTERVAL_SECONDS)
            name = manager['manager_name']
            processed += 1
            since_flush += 1
            try:
                # 公司名兼容（原名 + 归一名）由 provider 内部按顺序尝试
                rows = fetch_manager_tenures(name, manager['company_name'])
            except Exception as e:  # noqa: BLE001 - 单只失败不拖垮整批（#4051 / #3600 同口径）
                errors.append({'target': name, 'stage': 'blackhorse_tenure_fetch', 'reason': str(e)})
                rows = None
            if rows is not None and not rows:
                # 上游明确无可比任期（合法空），记 skipped_targets 供审计，不进 errors
                skipped_targets.append(name)
            elif rows:
                candidate = build_candidate(manager, rows)
                if candidate is not None:
                    # 健康度只查最终入围的代表作，避免为整个粗筛池多发几百次请求。
                    health = fetch_fund_health(candidate['representative_fund_code'])
                    candidate['representative_max_drawdown_1y'] = health['max_drawdown_1y']
                    candidate['representative_latest_scale'] = health['latest_scale']
                    candidate['representative_scale_change'] = health['scale_change_ratio']
                    candidate['representative_health_flags'] = json.dumps(health['health_flags'], ensure_ascii=False)
                    candidate['as_of'] = as_of
                    candidate['fetched_at'] = fetched_at
                    buffered.append(candidate)
            if since_flush >= BATCH_MANAGERS:
                candidates_total = self._flush(run, buffered, manager['mgr_id'], processed, candidates_total)
                buffered = []
                since_flush = 0
        candidates_total = self._flush(
            run, buffered, pending[-1]['mgr_id'] if pending else cursor, processed, candidates_total
        )

        if candidates_total == 0:
            # 本轮无候选：不发布空快照（删掉本轮 running 行，旧快照留给读侧继续展示并标 stale）
            self.db.delete(run)
            self.db.commit()
        else:
            run.status = 'complete'
            run.finished_at = now_shanghai()
            self.db.commit()

        self.status = JobStatus.SUCCESS
        self.stats = {
            'total': len(pool),
            'success': candidates_total,
            'skipped': len(pool) - candidates_total,
            'failed': len(errors),
            'errors': errors,
            'skipped_targets': skipped_targets[:20],  # 审计样本，不把数百姓名全塞进 sync_logs
            'skipped_targets_count': len(skipped_targets),
        }
        self.logger.info(
            f'黑马候选池完成：全市场池 {len(pool)} 位，候选 {candidates_total} 位，'
            f'无可比任期 {len(skipped_targets)} 位，抓取失败 {len(errors)} 位'
        )
        return self._build_result()

    def _open_run(self, as_of: date) -> Tuple[BlackhorseCandidateRun, int, int, int]:
        """准备本轮运行：未完成的同日轮次续跑；否则清当日旧行后开新轮。

        返回 ``(run, 游标 last_mgr_id, 已处理数, 已落库候选数)``。
        """
        run = self.db.query(BlackhorseCandidateRun).filter(BlackhorseCandidateRun.as_of == as_of).first()
        if run is not None and run.status == 'running':
            return run, run.last_mgr_id or 0, run.processed or 0, run.candidates or 0
        if run is None:
            run = BlackhorseCandidateRun(as_of=as_of, status='running', started_at=now_shanghai())
            self.db.add(run)
        else:
            # 同日重跑：重置游标 / 计数，清掉旧行（防上轮入选、本轮落选者残留）
            run.status = 'running'
            run.last_mgr_id = None
            run.processed = 0
            run.candidates = 0
            run.started_at = now_shanghai()
            run.finished_at = None
        self.db.query(BlackhorseCandidate).filter(BlackhorseCandidate.as_of == as_of).delete(
            synchronize_session='fetch'
        )
        self.db.commit()
        return run, 0, 0, 0

    def _flush(
        self,
        run: BlackhorseCandidateRun,
        buffered: List[Dict[str, Any]],
        last_mgr_id: int,
        processed: int,
        candidates_total: int,
    ) -> int:
        """提交一批候选行 + 续跑游标（同一事务），中断最多丢最后未满一批的进度。"""
        if buffered:
            self.db.add_all([BlackhorseCandidate(**rec) for rec in buffered])
            candidates_total += len(buffered)
        run.last_mgr_id = last_mgr_id
        run.processed = processed
        run.candidates = candidates_total
        self.db.commit()
        return candidates_total

    def _empty_stats(self, reason: str) -> Dict[str, Any]:
        """没跑数据时的审计口径：明确写原因，不用 0 冒充「跑过且无候选」。"""
        return {
            'total': 0,
            'success': 0,
            'skipped': 0,
            'failed': 0,
            'errors': [],
            'reason': reason,
        }


__all__ = ['BlackhorseCandidateSyncJob']
