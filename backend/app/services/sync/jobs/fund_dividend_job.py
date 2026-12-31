# -*- coding: utf-8 -*-
"""公开基金分红档案入库（易方达 ``etf/dividends``，2026-12-18 第一批）。

字段口径来自官方 catalog + 系统 Key 实测（6 字段，响应 ``data[]`` 平铺），
不臆造列名。每份分红 ``cashDvdPerShTax`` 是元/份，直接落库不换算。

这是**公告事实**，不是用户到账流水：到账/再投仍只存 transactions（见
domains/dividends.models 模块头）。上游一次最多 10 只基金，job 内分批调用。
"""

from datetime import date, datetime
from typing import List

from loguru import logger

from app.domains.dividends.models import FundDividend
from app.services.common.job_base import IN_CHUNK_SIZE, SyncJob
from app.services.etf_connectors.service import invoke_etf
from app.services.sync.bulk_ops import bulk_insert_rows, chunked, set_if_changed

#: 红利类 ETF + 高股息基金池（策展；一次性回填 + 周增量）。空 targets 用本表。
FUND_DIVIDEND_TARGETS: List[str] = [
    '510880',  # 已实测：19 条分红记录
]
_BATCH = 10  # 上游 fundCodes 每次最多 10 只
_VALUE_COLUMNS = ('benefit_date', 'cash_per_share', 'pay_date', 'offmarket_pay_date')
_SOURCE = 'efund'


def _parse_date(value) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value)[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


class FundDividendJob(SyncJob):
    """公开基金分红档案入库。"""

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def get_name(self) -> str:
        return 'fund_dividend'

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        codes = [c for c in (targets or FUND_DIVIDEND_TARGETS) if c and c != '__full__']
        out: List[dict] = []
        for part in chunked(codes, _BATCH):
            try:
                resp = invoke_etf('efund_etf_dividend', {'fundCodes': list(part)})
                rows = resp.get('data') if isinstance(resp, dict) else None
                if not rows:
                    logger.info(f'分红批次 {list(part)} 无记录，跳过')
                    continue
                for row in rows:
                    if not isinstance(row, dict) or not row.get('trdCode'):
                        continue
                    out.append(
                        {
                            'fund_code': row['trdCode'],
                            'ex_record_date': _parse_date(row.get('eqyRecordDt')),
                            'benefit_date': _parse_date(row.get('dvdBenDt')),
                            'cash_per_share': row.get('cashDvdPerShTax'),
                            'pay_date': _parse_date(row.get('payDt')),
                            'offmarket_pay_date': _parse_date(row.get('divPayDt')),
                        }
                    )
                logger.info(f'分红批次 {list(part)} 返回 {len(rows)} 条')
            except Exception as exc:
                self.stats['errors'].append(f'{list(part)}: {type(exc).__name__} {str(exc)[:120]}')
                logger.warning(f'分红批次 {list(part)} 抓取失败：{type(exc).__name__} {exc}')
        return out

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [r for r in raw_data if r.get('fund_code') and r.get('ex_record_date')]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        seen = set()
        out = []
        for row in data:
            key = (row['fund_code'], row['ex_record_date'])
            if key in seen:
                continue
            seen.add(key)
            out.append(row)
        return out

    def _load_existing(self, new_data: List[dict]) -> dict:
        codes = sorted({r['fund_code'] for r in new_data})
        out: dict = {}
        for part in chunked(codes, IN_CHUNK_SIZE):
            for row in self.db.query(FundDividend).filter(FundDividend.fund_code.in_(part)).all():
                out[(row.fund_code, row.ex_record_date)] = row
        return out

    def _save_data(self, new_data: List[dict]) -> None:
        if not new_data:
            return
        existing = self._load_existing(new_data)
        inserts: List[dict] = []
        updated = 0
        for row in new_data:
            key = (row['fund_code'], row['ex_record_date'])
            old = existing.get(key)
            if old is None:
                item = {'fund_code': key[0], 'ex_record_date': key[1], 'source': _SOURCE}
                item.update({k: row.get(k) for k in _VALUE_COLUMNS})
                inserts.append(item)
                continue
            changed = False
            for k in _VALUE_COLUMNS:
                if row.get(k) is not None:
                    changed |= set_if_changed(old, k, row[k])
            if changed:
                updated += 1
        if inserts:
            bulk_insert_rows(self.db, FundDividend, inserts, log_scope='基金分红档案')
        self.db.commit()
        logger.info(f'写入基金分红 {len(new_data)} 条（新增 {len(inserts)} / 更新 {updated}）')


__all__ = ['FUND_DIVIDEND_TARGETS', 'FundDividendJob']
