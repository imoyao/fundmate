# -*- coding: utf-8 -*-
"""港股证券名录补录任务（纯本地、零外部请求）。

覆盖「用户触达集合」：基金持仓披露过的港股 + 自选里的港股。写 securities 时
market=CN_HK / type=stock / currency=HKD；sector 留空（本地无可靠行业来源），
不拿 FundFOF 的三级行业硬凑——那是另一条按需链路，不是名录 job 的职责。
"""

from typing import List

from app.domains.securities.models import Security
from app.services.adapters.null_adapter import NullAdapter
from app.services.common.job_base import IN_CHUNK_SIZE, SyncJob
from app.services.securities.hk_security_basics import collect_hk_candidates


class HKSecuritySyncJob(SyncJob):
    """港股名录补录：从本地 fund_holdings + watchlist 抽候选，幂等写 securities。"""

    def __init__(self, db):
        # 零外部请求：自扫 fund_holdings + watchlist，不消费 targets。
        # 基类 SyncJob.__init__(adapter, db) 是双参，orchestrator 按单参构造——
        # 这里必须显式收口成单参，否则 _register_jobs 在 import 阶段就 TypeError。
        super().__init__(NullAdapter(), db)

    def get_name(self) -> str:
        return 'hk_security'

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        return collect_hk_candidates(self.db)

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [
            {'symbol': r['symbol'], 'name': r['name'], 'market': 'CN_HK', 'type': 'stock', 'currency': 'HKD'}
            for r in raw_data
            if r.get('symbol') and r.get('name')
        ]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        seen, out = set(), []
        for r in data:
            if r['symbol'] in seen:
                continue
            seen.add(r['symbol'])
            out.append(r)
        return out

    def _save_data(self, new_data: List[dict]) -> None:
        if not new_data:
            return
        symbols = [r['symbol'] for r in new_data]
        existing = {}
        for i in range(0, len(symbols), IN_CHUNK_SIZE):
            for row in self.db.query(Security).filter(Security.symbol.in_(symbols[i : i + IN_CHUNK_SIZE])).all():
                existing[row.symbol] = row

        for r in new_data:
            row = existing.get(r['symbol'])
            if row is None:
                # sector 可空，本地无可靠来源就留空，不硬凑行业
                self.db.add(Security(**r))
                self.stats['success'] += 1
            elif row.name != r['name'] or row.market != 'CN_HK' or (row.currency or '').upper() != 'HKD':
                # 只纠正确定的口径错误（市场/币种）与名称；sector 不动，避免覆盖人工修正
                row.name = r['name']
                row.market = 'CN_HK'
                row.currency = 'HKD'
                self.stats['success'] += 1
        self.db.commit()
