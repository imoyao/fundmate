# -*- coding: utf-8 -*-
"""策略状态跃迁预警的日跑 job（#2225 P1）：枚举家庭 → 逐家庭跃迁扫描 → 逐家庭提交。

WHY 是一条 `_JOB_TEMPLATES` 里的日跑 job（而不是巡检通道 / 懒生成）
    判据「数据日变化 + 用户直接可见」双满足：净值 21:30 落库后 `signal.as_of` 通常
    已推进一格（`last_as_of` 相同则整轮跳过，不是形式上的日变）；产物是铃铛红点 +
    消息盒里的 P1 消息。先例 `periodic_review` / `asset_snapshot` 同为**纯本地、
    零外部请求**的日跑 job——「零外部请求」是**巡检通道**的准入条件，不是日跑通道的。

为什么不用 PRD 里的「读通知列表时懒生成」
    时点会消失（用户不打开消息盒就永远没有那条消息），且会把「全持仓净值重算」这种
    O(持仓 × 序列长) 的读挂到每次展开消息盒的高频轻端点上（设计 §2.1 三条硬伤）。

四段抽象方法的分工（每一段都有真实语义，不是占位）
    - `_fetch_data`：keyset 分页枚举 `families` 表（`id > last_id`，页长 200）；
      上限 `MAX_FAMILIES_PER_RUN` 命中时置 `truncated` 并 `logger.warning`，**不静默截断**；
    - `_validate_data`：读持仓，空持仓家庭计入 `skipped_no_holding` 后剔除；
    - `_deduplicate`：同一家庭只留一项、同一家庭内同一标的只留一行（多账户持同一标的
      会让 `dedup_key` 一模一样，一起写会撞 `uq_notification_family_dedup`）；
    - `_save_data`：逐家庭独立事务调 `signal_alerts.refresh_signal_alerts`，成功 `commit`、
      失败只 `rollback` 自己——第 3 个家庭失败绝不能回滚掉第 1、2 个家庭的通知。

幂等：`last_as_of >= signal.as_of` 则跳过（省算），`dedup_key` 含运行日（防重）。
本 job **从不外抛**：`run_sync_job` 虽有 `except Exception` 兜底，但外抛会让整轮
`sync_logs` 落不完整；与 `PeriodicReviewJob` 同口径。
"""

from __future__ import annotations

import os
from datetime import date
from typing import Any, Dict, Iterator, List, Optional

from app.core.time_utils import now_shanghai, today_shanghai
from app.domains.families.models import Family
from app.services.adapters.null_adapter import NullAdapter
from app.services.job_base import JobStatus, SyncJob
from app.services.strategy_engine.data_provider import DataProvider
from app.services.strategy_engine.diagnosis import diagnose_holdings
from app.services.strategy_engine.signal_alerts import refresh_signal_alerts

#: keyset 分页页长。不用 offset：家庭数增长时深分页会反复扫，keyset 天然幂等、可中断续跑。
PAGE_SIZE = 200

#: 单轮最多扫多少家庭（env 可覆盖）。超限时**显式**记 `truncated`，绝不静默截断。
MAX_FAMILIES_PER_RUN = 2000
ENV_MAX_FAMILIES = 'SCHEDULER_SIGNAL_ALERT_MAX_FAMILIES'


def _max_families_from_env() -> int:
    """读上限；脏值不抛错（调度器不该因为一个环境变量写错就整轮不跑）。"""
    raw = os.environ.get(ENV_MAX_FAMILIES)
    if raw is None or not str(raw).strip():
        return MAX_FAMILIES_PER_RUN
    try:
        return max(1, int(str(raw).strip()))
    except ValueError:
        return MAX_FAMILIES_PER_RUN


class StrategySignalJob(SyncJob):
    """策略状态跃迁预警（纯本地：读当日已落库净值，写站内提醒 + 状态快照）。"""

    def __init__(self, db, *, page_size: int = PAGE_SIZE, max_families: Optional[int] = None):
        # 零外部请求：净值与持仓都在本地库里，NullAdapter 占位（与 asset_snapshot 同范式）
        super().__init__(NullAdapter(), db)
        self.batch_size = max(1, int(page_size))
        self.max_families = max(1, int(max_families)) if max_families is not None else _max_families_from_env()
        #: 本轮运行日（去重键粒度）；`as_of` 另算，两者不同源是刻意的。
        self.run_day: date = today_shanghai()
        self.truncated: bool = False
        # 领域计数与基类的 total/success/skipped/failed/errors 并存：
        # 三个计数（新建提醒 / 快照写入 / 同一净值跳过）放在同一行 stats 里，
        # 「写了通知没推快照」与「推了快照没写通知」才可直接分辨（设计 §3.2 读路径 3）。
        self.stats.update(
            {
                'families_scanned': 0,
                'signal_created': 0,
                'states_written': 0,
                'skipped_same_asof': 0,
                'skipped_no_holding': 0,
                'truncated': False,
            }
        )

    def get_name(self) -> str:
        return 'strategy_signal'

    # ── 四段抽象方法 ──

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        """枚举待扫描的家庭（keyset 分页，`id > last_id` 升序）。

        返回 `[{'family_id': int}]`。这里**不读持仓**：读数与判定放在 `_validate_data` /
        `_save_data`，让「枚举全集」与「过滤空家庭」两件事各自可单测。
        `targets` 被忽略——目标池是家庭表，不是 fund/stock 代码池（套 `resolve_targets()`
        只会拿到不相干的代码）。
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
        """读每家的持仓；空持仓家庭计入 `skipped_no_holding` 后剔除。

        没有持仓就没有标的需要诊断——空家庭跑一遍是纯浪费，且会让
        `families_scanned` 这个排障计数变得没有意义。
        """
        provider: DataProvider = DataProvider(self.db)
        out: List[dict] = []
        skipped_no_holding = 0
        for item in raw_data:
            family_id = int(item['family_id'])
            holdings = provider.holdings(family_id)
            symbols = [h.symbol for h in holdings if h.symbol]
            if not symbols:
                skipped_no_holding += 1
                continue
            out.append({'family_id': family_id, 'symbols': symbols})
        self.stats['skipped_no_holding'] = skipped_no_holding
        return out

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        """归并到 `(family_id, symbol)` 粒度：一家一项、一家内一个标的一项。

        「一个标的两个策略是两条提醒」这条口径在这里**不受影响**——策略维度由
        `dedup_key` 承载（`strategy_signal:{symbol}:{code}:{day}`），本函数只压掉
        「同一家庭同一标的多行持仓」这种真正的重复（多账户各持一份很常见）。
        不压掉的话，两条一模一样的 `dedup_key` 会一起进 `emit_many` 并撞唯一约束，
        把整批写入连累回滚。
        """
        merged: Dict[int, List[str]] = {}
        for item in data:
            family_id = int(item['family_id'])
            bucket = merged.setdefault(family_id, [])
            for symbol in item.get('symbols') or []:
                text = str(symbol)
                if text and text not in bucket:
                    bucket.append(text)
        return [{'family_id': fid, 'symbols': symbols} for fid, symbols in merged.items()]

    def _save_data(self, new_data: List[dict]) -> None:
        """逐家庭独立事务：诊断 → 跃迁判定 → 写消息 + 推快照 → `commit`。

        只用本家庭 `_deduplicate` 之后的标的集合，原因是 `diagnose_holdings` 按**持仓行**
        出 item（多账户持同一标的就是两条），先按 symbol 收敛再交给
        `refresh_signal_alerts`，重复候选在源头就消失了。
        """
        provider: DataProvider = DataProvider(self.db)
        for item in new_data:
            family_id = int(item['family_id'])
            symbols = list(item.get('symbols') or [])
            try:
                data = diagnose_holdings(provider, family_id)
                data['items'] = self._one_item_per_symbol(data.get('items') or [], symbols)
                result = refresh_signal_alerts(self.db, family_id, data=data, run_day=self.run_day)
                # 逐家庭提交：非请求上下文的会话「只关不提交」，不提交即丢失。
                self.db.commit()
            except Exception as exc:  # noqa: BLE001 —— 一个家庭失败绝不能拖垮整轮
                self.db.rollback()
                self.stats['failed'] += 1
                self.stats['errors'].append(f'family_id={family_id}: {exc}')
                self.logger.exception(f'家庭 {family_id} 跃迁扫描失败，已回滚该家庭: {exc}')
                continue
            self.stats['success'] += 1
            self.stats['signal_created'] += int(result.get('created') or 0)
            self.stats['states_written'] += int(result.get('states_written') or 0)
            self.stats['skipped_same_asof'] += int(result.get('skipped_same_asof') or 0)

    # ── 内部工具 ──

    @staticmethod
    def _one_item_per_symbol(items: List[dict], symbols: List[str]) -> List[dict]:
        """每个标的最多留一条 item（按 `symbols` 的顺序），其余丢弃。

        退化成「保留第一条」而不是合并多账户的份额：本 job 只用 `action` / `as_of` /
        `name`，份额与成本不参与跃迁判定，合并反而会造出一个谁也没算过的中间态。
        """
        allowed = set(symbols)
        seen: set[str] = set()
        out: List[dict] = []
        for entry in items:
            symbol = str(entry.get('symbol') or '')
            if not symbol or symbol in seen or (allowed and symbol not in allowed):
                continue
            seen.add(symbol)
            out.append(entry)
        return out

    def _family_id_pages(self, page_size: int) -> Iterator[List[int]]:
        """keyset 分页产出 family_id 页（升序、无重复、可中断续跑）。"""
        last_id = 0
        size = max(1, int(page_size))
        while True:
            rows = (
                self.db.query(Family.id)
                .filter(Family.id > last_id)
                .order_by(Family.id.asc())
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

    # ── 主流程 ──

    def run(self, full_sync: bool = False, targets: Optional[List[str]] = None) -> Dict[str, Any]:
        self._full_sync_flag = full_sync
        self.snapshot_time = now_shanghai()
        self.run_day = today_shanghai()
        self.truncated = False
        self.logger.info(f'开始策略状态跃迁扫描（运行日 {self.run_day}，家庭上限 {self.max_families}）')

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
            self.logger.exception(f'跃迁扫描在枚举/过滤阶段失败，本轮整体放弃: {exc}')

        self.stats['truncated'] = self.truncated
        self.stats['skipped'] = int(self.stats.get('skipped_no_holding') or 0)
        # 与 PeriodicReviewJob 同口径：有家庭失败即 FAILED（明细已在 errors 里）。
        self.status = JobStatus.SUCCESS if self.stats['failed'] == 0 else JobStatus.FAILED
        self.logger.info(
            f'跃迁扫描完成：扫描 {self.stats["families_scanned"]} 家，'
            f'新建提醒 {self.stats["signal_created"]} 条，'
            f'快照写入 {self.stats["states_written"]} 行，'
            f'同一净值跳过 {self.stats["skipped_same_asof"]} 条，'
            f'空持仓家庭 {self.stats["skipped_no_holding"]} 家，失败 {self.stats["failed"]}'
        )
        return self._build_result()
