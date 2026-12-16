# app/services/sync/jobs/fund_leaderboard_job.py
"""基金池优选榜单快照任务（探市页，2026-12 产品决策）。

口径（一句话）
--------------
**单次整体拉取**第三方已算好的 13 个策略榜 + 1 个琅琊交叉榜（`fund_leaderboard_provider`），
按 ``(board_key, fund_code, as_of)`` 幂等覆盖 ``fund_leaderboard_snapshots``。
不抓全市场历史净值、不重算任何指标、不逐标的发请求——产品只要「今天第三方怎么看」
的结果快照，成本与口径解释权都在上游。

为什么这样落库
--------------
- 一次 HTTP 换回全部榜单（约 24KB），天然是「整体拉取」而非逐标的回填：
  故**不进** ``SYMBOL_BACKFILL_JOBS``，裸 ``--full-sync`` 不受 require_full_sync_scope 拦；
- 空榜（实测 defensive 当期为空）合法保留，上游失败 / 开关关停则**不写库、不删旧快照**；
- 每行 ``payload`` 原样存源端整行，``yield_value`` 同名不同义，禁止跨榜混算与统一染色。

`as_of` 口径
------------
优先取行内 ``nav_end``（实测仅海外 QDII 榜带）；缺失时取本次抓取日（东八区）——那是
**快照日**而非净值日，读侧如实按 as_of 呈现，不把它冒充净值日期。

失败语义
--------
外部源不可达时 provider 静默返回 []，本 job 记 0 行并以 SUCCESS 收尾：旧快照仍在，
读侧用 ``stale`` 告诉前端数据几岁了。静默是刻意的（不做重试轰炸、不把上游抖动变成红灯），
但「0 行」与「抓到但全空榜」在 stats 里可区分（total=0 vs total>0、written=0）。
"""

from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.time_utils import now_shanghai
from app.domains.funds.models import FundLeaderboardSnapshot
from app.services.adapters.null_adapter import NullAdapter
from app.services.fund_leaderboard_provider import fetch_all_boards, parse_nav_date
from app.services.job_base import JobStatus, SyncJob

# 分批提交：单次全量约百行，chunk 主要是防御性（上游某天扩到上千行时也不持有长事务）
SAVE_CHUNK = 500


class FundLeaderboardSyncJob(SyncJob):
    """第三方榜单整体拉取 → 按 (board_key, fund_code, as_of) 幂等 upsert 快照。"""

    def __init__(self, db):
        # 直连 fundfof HTTP（非 akshare/xalpha 数据源），NullAdapter 占位审计槽位
        super().__init__(NullAdapter(), db)

    def get_name(self) -> str:
        return 'fund_leaderboard'

    @property
    def _allow_empty_data(self) -> bool:
        # 空榜合法（defensive 当期为空），上游失败也静默跳过；「没拿到」由 stale 表达
        return True

    # ── 抽象方法：本 job 重写 run()，以下仅满足 ABC ──

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        return []

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return raw_data

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        return data

    def _save_data(self, new_data: List[dict]) -> None:
        self._upsert(new_data)

    # ── 主流程 ──

    def run(self, full_sync: bool = False, targets: Optional[List[str]] = None) -> Dict[str, Any]:
        self._full_sync_flag = full_sync
        fetched_at = now_shanghai()
        self.snapshot_time = fetched_at
        self.logger.info('开始拉取基金池优选榜单（第三方 13 策略榜 + 琅琊榜整体快照）')

        boards = fetch_all_boards()
        if not boards:
            # 关停 / 上游失败 / 结构变更：一律不写库，旧快照留给读侧继续展示 + 标 stale
            self.status = JobStatus.SUCCESS
            self.stats = {'total': 0, 'success': 0, 'skipped': 0, 'failed': 0, 'errors': []}
            self.logger.info('本次没有拉到榜单（已降级），保留库内旧快照')
            return self._build_result()

        records, skipped = self._to_records(boards, fetched_at)
        self._save_data(records)
        self.status = JobStatus.SUCCESS
        self.stats = {
            'total': sum(len(b.get('funds') or []) for b in boards),
            'success': len(records),
            'skipped': skipped,
            'failed': 0,
            'errors': [],
        }
        self.logger.info(f'榜单快照完成：{len(boards)} 榜，写入 {len(records)} 行，跳过 {skipped} 行')
        return self._build_result()

    def _to_records(
        self, boards: List[Dict[str, Any]], fetched_at
    ) -> Tuple[List[Dict[str, Any]], int]:
        """把解析结果摊成快照行；同批同键重复时后写覆盖（与 upsert 语义一致）。"""
        records: List[Dict[str, Any]] = []
        seen: Set[Tuple[str, str, Any]] = set()
        skipped = 0
        for board in boards:
            board_key = board.get('board_key')
            if not isinstance(board_key, str) or not board_key:
                continue
            funds = board.get('funds')
            if not isinstance(funds, list):
                continue
            for row in funds:
                if not isinstance(row, dict):
                    skipped += 1
                    continue
                code = row.get('fund_code')
                if not isinstance(code, str) or not code.strip():
                    skipped += 1
                    continue
                code = code.strip()
                as_of = parse_nav_date(row.get('nav_end')) or fetched_at.date()
                key = (board_key, code, as_of)
                if key in seen:
                    skipped += 1
                seen.add(key)
                name = row.get('fund_name')
                rank = row.get('rank')
                records.append(
                    {
                        'board_key': board_key,
                        'fund_code': code,
                        'fund_name': name if isinstance(name, str) else '',
                        'rank': rank if isinstance(rank, int) and not isinstance(rank, bool) else None,
                        'as_of': as_of,
                        'payload': dict(row),  # 整行原样，禁止加工 yield_value
                        'fetched_at': fetched_at,
                    }
                )
        return records, skipped

    def _upsert(self, records: List[Dict[str, Any]]) -> int:
        """按唯一键覆盖式 upsert，分批提交。

        覆盖而非忽略：上游当天重算后同一 (board_key, fund_code, as_of) 的 payload 可能变化，
        后写覆盖保证读到的永远是最近一次抓取的口径；旧 as_of 的行保留（历史快照可回溯）。
        """
        if not records:
            return 0
        written = 0
        for start in range(0, len(records), SAVE_CHUNK):
            for rec in records[start : start + SAVE_CHUNK]:
                existing = (
                    self.db.query(FundLeaderboardSnapshot)
                    .filter(
                        FundLeaderboardSnapshot.board_key == rec['board_key'],
                        FundLeaderboardSnapshot.fund_code == rec['fund_code'],
                        FundLeaderboardSnapshot.as_of == rec['as_of'],
                    )
                    .first()
                )
                if existing is None:
                    self.db.add(FundLeaderboardSnapshot(**rec))
                else:
                    for key, value in rec.items():
                        setattr(existing, key, value)
                written += 1
            self.db.commit()
        return written


__all__ = ['FundLeaderboardSyncJob']
