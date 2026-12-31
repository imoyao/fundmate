# -*- coding: utf-8 -*-
"""指数估值增强入库（华泰 ``index-value-analysis``，2026-12-18 第一批）。

实测响应 ``records[]`` 23 字段；本 job 只取我们缺的十列（PS/PCF/PE-PB 历史分位、
股息率、股债风险溢价、PEG），中证官方已有的 pe_1/pe_2 等列一律不碰。

**同日同指数只存一行**：``index_valuations`` 唯一键是 (index_code, trade_date)，
读侧按指数+日期取单行。华泰行命中已有行时原地补列并把 source 标为
``'csindex+htbr'``；中证 job 重跑不会抹掉这些增强列（它只写自己的 _VALUE_COLUMNS）。

目标池是**上游内码映射**（沪深300=3145 已实测）；只登记已验证的码，未验证的
指数宁可不入库也不猜——扩充映射需先用系统 Key 实测再改本表。
"""

from datetime import date, datetime
from typing import Dict, List

from loguru import logger

from app.domains.indices.models import IndexValuation
from app.services.common.job_base import IN_CHUNK_SIZE, SyncJob
from app.services.etf_connectors.service import invoke_etf
from app.services.sync.bulk_ops import bulk_insert_rows, chunked, set_if_changed

#: 指数代码 → 华泰 indexObject 内码（策展；新增前必须用系统 Key 实测）
INDEX_OBJECT_BY_CODE: Dict[str, str] = {
    '000300': '3145',  # 沪深300，实测 5273 行 / 23 字段
}

_ENRICH_COLUMNS = (
    'pe_ttm',
    'pb_lf',
    'ps_ttm',
    'pcf_ttm',
    'pe_ttm_percentile',
    'pb_lf_percentile',
    'dividend_ratio',
    'dividend_ratio_lyr',
    'risk_premium',
    'peg',
)
_UPSTREAM_FIELDS = {
    'pe_ttm': 'peTtm',
    'pb_lf': 'pbLf',
    'ps_ttm': 'psTtm',
    'pcf_ttm': 'pcfTtm',
    'pe_ttm_percentile': 'peTtmPercentile',
    'pb_lf_percentile': 'pbLfPercentile',
    'dividend_ratio': 'dividendRatio',
    'dividend_ratio_lyr': 'dividendRatioLyr',
    'risk_premium': 'riskPremium',
    'peg': 'peg',
}
_ENRICHED_SOURCE = 'csindex+htbr'


def _parse_date(value) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value)[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


class EtfIndexValuationJob(SyncJob):
    """华泰指数估值增强：同日同指数原地补列。"""

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def get_name(self) -> str:
        return 'etf_index_valuation'

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        codes = [c for c in (targets or INDEX_OBJECT_BY_CODE) if c in INDEX_OBJECT_BY_CODE]
        out: List[dict] = []
        for code in codes:
            try:
                resp = invoke_etf(
                    'htbr_index_valuation',
                    {'indexObject': INDEX_OBJECT_BY_CODE[code]},
                )
                rows = resp.get('records') if isinstance(resp, dict) else None
                if not rows:
                    logger.info(f'指数 {code} 华泰估值无记录，跳过')
                    continue
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    item = {
                        'index_code': row.get('indexCode') or code,
                        'index_name': row.get('indexName'),
                        'trade_date': _parse_date(row.get('endDate')),
                    }
                    for col, field in _UPSTREAM_FIELDS.items():
                        item[col] = row.get(field)
                    out.append(item)
                logger.info(f'指数 {code} 华泰估值 {len(rows)} 行')
            except Exception as exc:
                self.stats['errors'].append(f'{code}: {type(exc).__name__} {str(exc)[:120]}')
                logger.warning(f'指数 {code} 华泰估值抓取失败：{type(exc).__name__} {exc}')
        return out

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [r for r in raw_data if r.get('index_code') and r.get('trade_date')]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        seen = set()
        out = []
        for row in data:
            key = (row['index_code'], row['trade_date'])
            if key in seen:
                continue
            seen.add(key)
            out.append(row)
        return out

    def _load_existing(self, new_data: List[dict]) -> dict:
        dates = sorted({r['trade_date'] for r in new_data})
        out: dict = {}
        for part in chunked(dates, IN_CHUNK_SIZE):
            for row in self.db.query(IndexValuation).filter(IndexValuation.trade_date.in_(part)).all():
                out[(row.index_code, row.trade_date)] = row
        return out

    def _save_data(self, new_data: List[dict]) -> None:
        if not new_data:
            return
        existing = self._load_existing(new_data)
        inserts: List[dict] = []
        updated = 0
        for row in new_data:
            key = (row['index_code'], row['trade_date'])
            old = existing.get(key)
            if old is None:
                item = {'index_code': key[0], 'trade_date': key[1], 'source': 'htbr'}
                item.update({k: row.get(k) for k in _ENRICH_COLUMNS})
                item['index_name'] = row.get('index_name')
                inserts.append(item)
                continue
            changed = False
            for col in _ENRICH_COLUMNS:
                if row.get(col) is not None:
                    changed |= set_if_changed(old, col, row[col])
            if row.get('index_name') and old.index_name != row['index_name']:
                changed |= set_if_changed(old, 'index_name', row['index_name'])
            if changed:
                # 只标记已增强，不把中证口径的 pe_1/pe_2/dividend_yield_* 抹掉
                if old.source != _ENRICHED_SOURCE:
                    set_if_changed(old, 'source', _ENRICHED_SOURCE)
                updated += 1
        if inserts:
            bulk_insert_rows(self.db, IndexValuation, inserts, log_scope='指数估值增强')
        self.db.commit()
        logger.info(f'写入指数估值增强 {len(new_data)} 行（新增 {len(inserts)} / 更新 {updated}）')


__all__ = ['INDEX_OBJECT_BY_CODE', 'EtfIndexValuationJob']
