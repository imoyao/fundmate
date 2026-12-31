# -*- coding: utf-8 -*-
"""指数资金流日频入库（华宝 ``INF_INDX_CAP_DIRECT``，2026-12-18 第二批）。

实测口径（系统 Key，2026-12-18）：直调单接口 `INF_INDX_CAP_DIRECT`，入参
``INDX_WINDCODE``（如 000300.SH）+ ``STDATE``/``ENDDATE``（**yyyyMMdd 紧凑格式**）。
实测 000300.SH 返回 13 行 / 3 字段：``TYPE``（STK）/``TRADE_DT``/``NET_FLOW_IN``，
单位是百万元（华宝 Wind 口径，非元）。

**为何只有指数路、没有南方 ETF 路**：原方案南方 ``etf_list`` 多周期净流入补 ETF 资金流，
但 2026-12-18 实测其接口路径全部 404（PR1 里登记的 4 个路径变体均不通），
未确认真实路径前不臆造。本 job 先落华宝指数主力资金流；南方 ETF 路待路径
实测确认后另加（同一张表按 source 区分，不影响既有数据）。

按 (scope, target_code, trade_date, source) upsert；目标池限量，单只失败继续。
"""

from datetime import date, datetime, timedelta
from typing import List

from loguru import logger

from app.domains.indices.models import CapitalFlowDaily
from app.services.common.job_base import IN_CHUNK_SIZE, SyncJob
from app.services.etf_connectors.service import invoke_etf
from app.services.sync.bulk_ops import bulk_insert_rows, chunked, set_if_changed

#: 指数代码 → 华宝 Wind 代码（策展；新增前必须用系统 Key 实测）
INDX_WINDCODE_BY_CODE = {
    '000300.SH': '000300.SH',  # 沪深300，实测 13 行 / NET_FLOW_IN 百万元
}
_SCOPE = 'index'
_SOURCE = 'fsfund'


def _parse_compact_date(value) -> date | None:
    if not value:
        return None
    text = str(value).replace('-', '')[:8]
    try:
        return datetime.strptime(text, '%Y%m%d').date()
    except ValueError:
        return None


def _compact(value: date) -> str:
    return value.strftime('%Y%m%d')


class CapitalFlowDailyJob(SyncJob):
    """华宝指数主力资金流日频入库。"""

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def get_name(self) -> str:
        return 'capital_flow_daily'

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        codes = [c for c in (targets or INDX_WINDCODE_BY_CODE) if c in INDX_WINDCODE_BY_CODE]
        if not codes:
            return []
        today = date.today()
        params = {
            'STDATE': _compact(today - timedelta(days=30)),
            'ENDDATE': _compact(today),
        }
        out: List[dict] = []
        for code in codes:
            try:
                resp = invoke_etf('fsfund_index360', {**params, 'INDX_WINDCODE': INDX_WINDCODE_BY_CODE[code]})
                # 360 聚合信封：result 是 {子接口: {code, result, ...}}；直调单接口则 result 是 list
                payload = resp.get('result') if isinstance(resp, dict) else None
                rows = None
                if isinstance(payload, dict):
                    flow = payload.get('INF_INDX_CAP_DIRECT') or {}
                    rows = flow.get('result') if isinstance(flow, dict) else None
                elif isinstance(resp, dict):
                    rows = resp.get('result')
                if not rows:
                    logger.info(f'指数 {code} 华宝资金流无记录，跳过')
                    continue
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    out.append(
                        {
                            'scope': _SCOPE,
                            'target_code': code,
                            'trade_date': _parse_compact_date(row.get('TRADE_DT')),
                            'net_inflow': row.get('NET_FLOW_IN'),
                            'flow_type': row.get('TYPE'),
                            'source': _SOURCE,
                        }
                    )
                logger.info(f'指数 {code} 华宝资金流 {len(rows)} 行')
            except Exception as exc:  # 单只失败不影响其余目标
                self.stats['errors'].append(f'{code}: {type(exc).__name__} {str(exc)[:120]}')
                logger.warning(f'指数 {code} 资金流抓取失败：{type(exc).__name__} {exc}')
        return out

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [r for r in raw_data if r.get('target_code') and r.get('trade_date')]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        seen = set()
        out = []
        for row in data:
            key = (row['scope'], row['target_code'], row['trade_date'], row['source'])
            if key in seen:
                continue
            seen.add(key)
            out.append(row)
        return out

    def _load_existing(self, new_data: List[dict]) -> dict:
        days = sorted({r['trade_date'] for r in new_data})
        out: dict = {}
        for part in chunked(days, IN_CHUNK_SIZE):
            for row in self.db.query(CapitalFlowDaily).filter(CapitalFlowDaily.trade_date.in_(part)).all():
                out[(row.scope, row.target_code, row.trade_date, row.source)] = row
        return out

    def _save_data(self, new_data: List[dict]) -> None:
        if not new_data:
            return
        existing = self._load_existing(new_data)
        inserts: List[dict] = []
        updated = 0
        for row in new_data:
            key = (row['scope'], row['target_code'], row['trade_date'], row['source'])
            old = existing.get(key)
            if old is None:
                inserts.append(dict(row))
                continue
            changed = False
            for k in ('net_inflow', 'flow_type'):
                if row.get(k) is not None:
                    changed |= set_if_changed(old, k, row[k])
            if changed:
                updated += 1
        if inserts:
            bulk_insert_rows(self.db, CapitalFlowDaily, inserts, log_scope='指数资金流')
        self.db.commit()
        logger.info(f'写入指数资金流 {len(new_data)} 行（新增 {len(inserts)} / 更新 {updated}）')


__all__ = ['INDX_WINDCODE_BY_CODE', 'CapitalFlowDailyJob']
