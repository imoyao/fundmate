# -*- coding: utf-8 -*-
"""个股估值每日落库 job（#4035）：用户触达范围 → Wind 股票域 → stock_valuations。

数据准入（``conventions.md`` §16.2）：目标池**显式来自用户触达范围**——每日调度
``target_kind='stock'`` 注入的 active 持仓 ∪ 自选代码，``requires_targets=True``
保证绝不空池退化成全市场扫描。目标池内再按 ``derive_security_type`` 只留 A 股股票
（剔除 ETF / 可转债 / 逆回购），用 ``stock_valuation_service._to_wind_code`` 归一为
万得代码，调 ``adapters/wind_stock_valuation.fetch_stock_valuations``（#2944 真机验证）。

与 #2944 只读端点的边界：那个端点按需取 + 缓存 + 不落库（详情页实时问 Wind）；本 job
每日落快照，供自选页 stock 品类视图页内批量读（列表页不能逐行打实时上游）。两者口径同源。

写入按 ``(wind_code, trade_date)`` 覆盖式 upsert；仅在新值非空时覆盖，避免用 None 抹掉
上一轮已落库的口径值。上游不可用 / 空池时 ``_allow_empty_data=True`` 静默跳过不阻断调度。
"""

from typing import List

from loguru import logger

from app.core.symbol_utils import derive_security_type, split_symbol
from app.domains.stocks.models import StockValuation
from app.services.adapters import wind_stock_valuation as adapter
from app.services.common.job_base import SyncJob
from app.services.stock.stock_valuation_service import _to_wind_code
from app.services.sync.bulk_ops import bulk_insert_rows, chunked, set_if_changed
from app.services.sync.jobs.index_valuation_job import IN_CHUNK_SIZE

# 可写列（不含业务键 wind_code / trade_date，也不含带默认值的 source / window）
_VALUE_COLUMNS = ('name', 'pe', 'pb', 'pe_percentile', 'pb_percentile')
_DEFAULT_SOURCE = adapter.SOURCE
_DEFAULT_WINDOW = adapter.WINDOW


class StockValuationSyncJob(SyncJob):
    """个股估值每日落库：A 股股票目标池 → Wind 估值分位 → stock_valuations。"""

    requires_targets = True

    def get_name(self) -> str:
        return 'stock_valuation'

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def _wind_codes(self, targets: List[str]) -> List[str]:
        """目标池 → 去重的 Wind 代码（只保留 A 股股票，剔除 ETF / 可转债等）。"""
        out: List[str] = []
        for symbol in targets:
            market, bare = split_symbol(str(symbol or '').strip().upper())
            if not bare or derive_security_type(bare, market) != 'stock':
                continue
            wind_code = _to_wind_code(symbol)
            if wind_code and wind_code not in out:
                out.append(wind_code)
        return out

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        codes = self._wind_codes(targets)
        if not codes:
            return []
        if not adapter.is_available():
            self.stats.setdefault('errors', []).append({'stage': 'wind_stock_valuation', 'reason': '数据源未配置'})
            return []
        try:
            return list(adapter.fetch_stock_valuations(codes))
        except Exception as exc:  # noqa: BLE001 - 上游失败显式记 errors，交给基类终态判定
            logger.warning(f'[#4035] Wind 个股估值取数失败：{type(exc).__name__}')
            self.stats.setdefault('errors', []).append(
                {'stage': 'wind_stock_valuation', 'reason': f'{type(exc).__name__}: {exc}'}
            )
            return []

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [r for r in raw_data if r.get('wind_code') and r.get('date')]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        seen = set()
        out = []
        for r in data:
            key = (r['wind_code'], r['date'])
            if key in seen:
                continue
            seen.add(key)
            out.append(r)
        return out

    def _save_data(self, new_data: List[dict]) -> None:
        if not new_data:
            return
        existing = self._load_existing(new_data)
        inserts: List[dict] = []
        updated = unchanged = 0
        for r in new_data:
            key = (r['wind_code'], r['date'])
            row = existing.get(key)
            if row is None:
                item = {'wind_code': key[0], 'trade_date': key[1]}
                item.update({k: r.get(k) for k in _VALUE_COLUMNS})
                item['window'] = r.get('window') or _DEFAULT_WINDOW
                item['source'] = r.get('source') or _DEFAULT_SOURCE
                inserts.append(item)
                continue
            changed = False
            for k in _VALUE_COLUMNS:
                v = r.get(k)
                if v is not None:
                    changed |= set_if_changed(row, k, v)
            if changed:
                updated += 1
            else:
                unchanged += 1
        if inserts:
            bulk_insert_rows(self.db, StockValuation, inserts, log_scope='个股估值')
        self.db.commit()
        logger.info(f'写入个股估值 {len(new_data)} 条（新增 {len(inserts)} / 更新 {updated} / 未变 {unchanged}）')

    def _load_existing(self, new_data: List[dict]) -> dict:
        """一次查回本批已有行，键 = ``(wind_code, trade_date)``（按较小一维过滤）。"""
        codes = sorted({r['wind_code'] for r in new_data})
        dates = sorted({r['date'] for r in new_data})
        out: dict = {}
        if len(dates) <= len(codes):
            for part in chunked(dates, IN_CHUNK_SIZE):
                for row in self.db.query(StockValuation).filter(StockValuation.trade_date.in_(part)).all():
                    out[(row.wind_code, str(row.trade_date))] = row
        else:
            for part in chunked(codes, IN_CHUNK_SIZE):
                for row in self.db.query(StockValuation).filter(StockValuation.wind_code.in_(part)).all():
                    out[(row.wind_code, str(row.trade_date))] = row
        return out
