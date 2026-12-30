# -*- coding: utf-8 -*-
"""指数盈利预测入库（华泰 ``etf-earning-forecast``，2026-12-18 第二批）。

实测口径（系统 Key，2026-12-18）：该接口入参是 ``innerCode``（华泰内码，需先
``fund-resolve`` 解析；510300 → 16930），不是 fundCode/指数代码。返回 1456 行 /
15 字段，一只 ETF 对应跟踪指数的多年度预测（实际 + 未来 3 年），按 ``enddate``
逐日滚动。本 job 只取 8 列宽口径，按 (fund_code, forecast_year, enddate) upsert。

调用节奏：华泰无每日配额（2026-12-30 确认），本 job 每只 ETF 一次调用、目标池限量；单只失败记
stats.errors 后继续。``innerCode`` 优先走 ``external_id_mapping`` 缓存 / 华泰
``fund-resolve``（系统 Key），下面的 ``INNER_CODE_BY_FUND`` 仅作策展种子兜底。
"""

from datetime import date, datetime
from typing import Dict, List, Optional

from loguru import logger

from app.domains.indices.models import IndexEarningForecast
from app.services.etf_connectors.external_id import resolve_fund_inner_code
from app.services.etf_connectors.service import invoke_etf
from app.services.job_base import IN_CHUNK_SIZE, SyncJob
from app.services.sync.bulk_ops import bulk_insert_rows, chunked, set_if_changed

#: ETF 代码 → 华泰 innerCode 策展种子（已实测）；解析优先缓存/上游，仅兜底时使用
INNER_CODE_BY_FUND: Dict[str, str] = {
    '510300': '16930',  # 华泰柏瑞沪深300ETF，实测 1456 行 / 15 字段
}

_VALUE_COLUMNS = (
    'index_code',
    'index_name',
    'forecast_year',
    'is_forecast',
    'enddate',
    'eps',
    'eps_yoy',
    'operating_income',
    'operating_income_yoy',
    'net_profit_parent',
    'net_profit_parent_yoy',
)
_UPSTREAM_FIELDS = {
    'index_code': 'indexcode',
    'index_name': 'indexname',
    'forecast_year': 'forecastyear',
    'is_forecast': 'ifforecast',
    'enddate': 'enddate',
    'eps': 'feps',
    'eps_yoy': 'fepsyoy',
    'operating_income': 'foperatingincome',
    'operating_income_yoy': 'foperatingincomeyoy',
    'net_profit_parent': 'fnpparentcomowners',
    'net_profit_parent_yoy': 'fnpparentcomownersyoy',
}
_SOURCE = 'htbr'


def _parse_date(value) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value)[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


class IndexEarningForecastJob(SyncJob):
    """华泰指数盈利预测周频入库。"""

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def get_name(self) -> str:
        return 'index_earning_forecast'

    def _resolve_inner_code(self, code: str) -> Optional[str]:
        """缓存/华泰 fund-resolve 优先，策展种子兜底（迁出硬编码裸用）。"""
        resolved = resolve_fund_inner_code(self.db, code, invoke=invoke_etf, fallback=INNER_CODE_BY_FUND.get(code))
        if resolved:
            return resolved
        self.stats['errors'].append(f'{code}: 无法解析华泰 innerCode')
        logger.warning(f'ETF {code} 无法解析华泰 innerCode，跳过')
        return None

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        codes = [c for c in (targets or INNER_CODE_BY_FUND) if c in INNER_CODE_BY_FUND]
        out: List[dict] = []
        for code in codes:
            inner_code = self._resolve_inner_code(code)
            if not inner_code:
                continue
            try:
                resp = invoke_etf('htbr_earning_forecast', {'innerCode': inner_code})
                rows = resp.get('records') if isinstance(resp, dict) else None
                if not rows:
                    logger.info(f'ETF {code} 无盈利预测，跳过')
                    continue
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    item = {k: row.get(field) for k, field in _UPSTREAM_FIELDS.items()}
                    item['enddate'] = _parse_date(row.get('enddate'))
                    item['fund_code'] = code
                    out.append(item)
                logger.info(f'ETF {code} 盈利预测 {len(rows)} 行')
            except Exception as exc:  # 单只失败不影响其余目标
                self.stats['errors'].append(f'{code}: {type(exc).__name__} {str(exc)[:120]}')
                logger.warning(f'ETF {code} 盈利预测抓取失败：{type(exc).__name__} {exc}')
        return out

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [r for r in raw_data if r.get('fund_code') and r.get('enddate') and r.get('forecast_year')]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        seen = set()
        out = []
        for row in data:
            key = (row['fund_code'], int(row['forecast_year']), row['enddate'])
            if key in seen:
                continue
            seen.add(key)
            row['forecast_year'] = int(row['forecast_year'])
            out.append(row)
        return out

    def _load_existing(self, new_data: List[dict]) -> dict:
        days = sorted({r['enddate'] for r in new_data})
        out: dict = {}
        for part in chunked(days, IN_CHUNK_SIZE):
            for row in self.db.query(IndexEarningForecast).filter(IndexEarningForecast.enddate.in_(part)).all():
                out[(row.fund_code, row.forecast_year, row.enddate)] = row
        return out

    def _save_data(self, new_data: List[dict]) -> None:
        if not new_data:
            return
        existing = self._load_existing(new_data)
        inserts: List[dict] = []
        updated = 0
        for row in new_data:
            key = (row['fund_code'], row['forecast_year'], row['enddate'])
            old = existing.get(key)
            if old is None:
                item = {'fund_code': key[0], 'forecast_year': key[1], 'enddate': key[2], 'source': _SOURCE}
                item.update({k: row.get(k) for k in _VALUE_COLUMNS if k not in ('forecast_year', 'enddate')})
                inserts.append(item)
                continue
            changed = False
            for k in _VALUE_COLUMNS:
                if k in ('forecast_year', 'enddate') or row.get(k) is None:
                    continue
                changed |= set_if_changed(old, k, row[k])
            if changed:
                updated += 1
        if inserts:
            bulk_insert_rows(self.db, IndexEarningForecast, inserts, log_scope='指数盈利预测')
        self.db.commit()
        logger.info(f'写入指数盈利预测 {len(new_data)} 行（新增 {len(inserts)} / 更新 {updated}）')


__all__ = ['INNER_CODE_BY_FUND', 'IndexEarningForecastJob']
