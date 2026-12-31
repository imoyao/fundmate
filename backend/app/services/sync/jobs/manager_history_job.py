# -*- coding: utf-8 -*-
"""基金经理历任基金回填 job（``manager_history``，#4197）。

## 为什么独立成 job（不塞进 ``manager_tenure``）

两者虽然是同一个 F10 页（``jjjl_{code}.html``），但语义与落点不同：
``manager_tenure`` 写本基金 × 现任经理的**任期分段**（表 A），
本 job 写「现任经理管过的**全部基金**」（表 B）+ 派生公司任职段。
合在一起会让「任期同步」这个已稳定（#2082/#2239）的口径被表 B 解析失败带崩。

## 目标池口径（硬约束）

- **显式 ``--targets`` 时只抓这些**（逐只 1 次 HTTP，按目标池限量，同 ``manager_tenure``）；
- **未给 targets 时默认「热基金」**（自选 ∪ 持仓场外基金，同 ``read_hot_fund_codes``，
  2026-12 实测 380 只 ≈ 6–13 分钟）；热集取不到（缺表）时返回空并记 error，
  **不放大到全库**（全量 26470 只 ≈ 7–15 小时且触发东财限流，禁止兜底）；
- 空结果由 ``_allow_empty_data`` 静默跳过；全部目标失败由基类 ``_decide_final_status``
  判 FAILED（#2495）。
"""

from __future__ import annotations

from typing import Any, Dict, List

from loguru import logger

from app.services.adapters.manager_history import ManagerHistoryAdapter
from app.services.common.job_base import SyncJob
from app.services.sync.jobs.manager_history_writer import save_manager_history

_SIX_DIGITS = 6


def _hot_fund_codes() -> List[str]:
    """热基金池（自选 ∪ 持仓的 6 位场外基金码），缺表返回空列表。"""
    from app.core import db_factory  # noqa: PLC0415
    from app.services.manager.manager_cache_prune import read_hot_fund_codes  # noqa: PLC0415

    session = db_factory.user_session_factory()()
    try:
        return sorted(read_hot_fund_codes(session))
    except Exception as e:  # noqa: BLE001 - 热集不可用时不放大全库，交由 stats 记录
        logger.warning(f'manager_history 热基金池不可用: {e}')
        return []
    finally:
        session.close()


class ManagerHistorySyncJob(SyncJob):
    """按目标基金抓 F10 表 B，写 ``manager_fund_history`` 并派生 ``manager_stints``。"""

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def get_name(self) -> str:
        return 'manager_history'

    # ── 数据获取 ──

    def _resolve_codes(self, targets: List[str]) -> List[str]:
        explicit = [str(c).strip() for c in (targets or []) if str(c).strip().isdigit()]
        if explicit:
            return list(dict.fromkeys(explicit))
        return _hot_fund_codes()

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        codes = self._resolve_codes(targets)
        if not codes:
            return []
        out: List[dict] = []
        for code in codes:
            try:
                page = self.adapter.fetch_history(code)
            except Exception as e:  # noqa: BLE001 - 单只失败不拖垮整批（#3600）
                self.stats.setdefault('errors', []).append(
                    {'target': code, 'stage': 'manager_history_fetch', 'reason': str(e)}
                )
                continue
            if not page or not page.get('table_b'):
                self.stats.setdefault('skipped_targets', []).append(code)
                continue
            out.append(page)
        return out

    # ── 数据校验 ──

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [
            item
            for item in raw_data
            if item.get('fund_code') and isinstance(item.get('table_b'), list) and item.get('table_b')
        ]

    # ── 去重 ──

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        """按 ``fund_code`` 去重（同页多份只处理一次）；库内已有值不在去重阶段过滤。"""
        seen: set = set()
        out: List[dict] = []
        for item in data:
            code = item.get('fund_code')
            if code in seen:
                continue
            seen.add(code)
            out.append(item)
        return out

    # ── 写入 ──

    def _save_data(self, new_data: List[dict]) -> None:
        stats: Dict[str, Any] = save_manager_history(self.db, new_data)
        self.db.flush()
        self.db.commit()
        self.stats['history'] = stats
        logger.info(f'经理历任基金写入完成: {stats}')


__all__ = ['ManagerHistorySyncJob', 'ManagerHistoryAdapter']
