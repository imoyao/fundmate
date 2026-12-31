# -*- coding: utf-8 -*-
"""第三方风险指标入库（华宝 ``INF_FUND_PERF``，2026-12-18 第二批）。

实测口径（系统 Key，2026-12-18）：直调单接口 `INF_FUND_PERF`（不走 360 聚合），
入参 ``FUND_WINDCODE``（Wind 代码，如 510300.SH）+ ``STDATE``/``ENDDATE``
必须是 **yyyyMMdd 紧凑格式**（连字符格式返回 0 行）。101 字段只取 8 个风险列。

**独立表 ``fund_risk_metrics_ext`` 而非扩自有 ``fund_risk_metrics``**：后者唯一键
(fund_code, as_of)、读路径按 caliber_version=2/basis='acc_nav' 过滤自有净值派生值，
华宝这套是第三方算好的另一口径，混写会撞键且污染同类排名榜。

上游**无信息比率字段**（实测 101 字段确认），故本 job 不落 info_ratio，不臆造。
"""

from datetime import date, datetime
from typing import List

from loguru import logger

from app.domains.indices.models import FundRiskMetricsExt
from app.services.common.job_base import IN_CHUNK_SIZE, SyncJob
from app.services.etf_connectors.service import invoke_etf
from app.services.sync.bulk_ops import bulk_insert_rows, chunked, set_if_changed

#: ETF 代码 → 华宝 Wind 代码（策展；新增前必须用系统 Key 实测）
WIND_CODE_BY_FUND = {
    '510300': '510300.SH',  # 实测 INF_FUND_PERF 返回 101 字段
}

_VALUE_COLUMNS = (
    'trade_date',
    'alpha_1y',
    'beta_1y',
    'sharpe_1y',
    'stdev_1y',
    'max_drawdown_1y',
    'annual_return',
    'tracking_error',
)
_UPSTREAM_FIELDS = {
    'trade_date': 'TRADE_DATE',
    'alpha_1y': 'ALPHA_1Y',
    'beta_1y': 'BETA_1Y',
    'sharpe_1y': 'SHARP_RATIO_1Y',
    'stdev_1y': 'STDEV_1Y',
    'max_drawdown_1y': 'MAXDRAWDOWN_1Y',
    'annual_return': 'ANNL_RETURN',
    'tracking_error': 'TK_ERR_D',
}
_SOURCE = 'fsfund'
_LOOKBACK_DAYS = 400  # 足够覆盖近1年窗口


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


class FundRiskExtJob(SyncJob):
    """华宝第三方风险指标入库。"""

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def get_name(self) -> str:
        return 'fund_risk_ext'

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        codes = [c for c in (targets or WIND_CODE_BY_FUND) if c in WIND_CODE_BY_FUND]
        if not codes:
            return []
        today = date.today()
        params = {
            'STDATE': _compact(today.replace(year=today.year - 1)),
            'ENDDATE': _compact(today),
        }
        out: List[dict] = []
        for code in codes:
            try:
                resp = invoke_etf('fsfund_fund360', {**params, 'FUND_WINDCODE': WIND_CODE_BY_FUND[code]})
                # fsfund 360 聚合信封：result 是 {子接口: {code, result, ...}}
                payload = resp.get('result') if isinstance(resp, dict) else None
                rows = None
                if isinstance(payload, dict):
                    perf = payload.get('INF_FUND_PERF') or {}
                    rows = perf.get('result') if isinstance(perf, dict) else None
                elif isinstance(resp, dict):
                    # 直调单接口信封
                    rows = resp.get('result')
                if not rows:
                    logger.info(f'ETF {code} 华宝风险指标无记录，跳过')
                    continue
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    item = {k: row.get(field) for k, field in _UPSTREAM_FIELDS.items()}
                    item['trade_date'] = _parse_compact_date(row.get('TRADE_DATE'))
                    item['fund_code'] = code
                    item['fund_windcode'] = WIND_CODE_BY_FUND[code]
                    out.append(item)
                logger.info(f'ETF {code} 华宝风险指标 {len(rows)} 行')
            except Exception as exc:  # 单只失败不影响其余目标
                self.stats['errors'].append(f'{code}: {type(exc).__name__} {str(exc)[:120]}')
                logger.warning(f'ETF {code} 华宝风险指标抓取失败：{type(exc).__name__} {exc}')
        return out

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [r for r in raw_data if r.get('fund_code') and r.get('trade_date')]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        seen = set()
        out = []
        for row in data:
            key = (row['fund_code'], row['trade_date'])
            if key in seen:
                continue
            seen.add(key)
            out.append(row)
        return out

    def _load_existing(self, new_data: List[dict]) -> dict:
        days = sorted({r['trade_date'] for r in new_data})
        out: dict = {}
        for part in chunked(days, IN_CHUNK_SIZE):
            for row in self.db.query(FundRiskMetricsExt).filter(FundRiskMetricsExt.trade_date.in_(part)).all():
                out[(row.fund_code, row.trade_date)] = row
        return out

    def _save_data(self, new_data: List[dict]) -> None:
        if not new_data:
            return
        existing = self._load_existing(new_data)
        inserts: List[dict] = []
        updated = 0
        for row in new_data:
            key = (row['fund_code'], row['trade_date'])
            old = existing.get(key)
            if old is None:
                item = {
                    'fund_code': key[0],
                    'trade_date': key[1],
                    'fund_windcode': row.get('fund_windcode'),
                    'source': _SOURCE,
                }
                item.update({k: row.get(k) for k in _VALUE_COLUMNS if k != 'trade_date'})
                inserts.append(item)
                continue
            changed = False
            for k in _VALUE_COLUMNS:
                if k == 'trade_date' or row.get(k) is None:
                    continue
                changed |= set_if_changed(old, k, row[k])
            if changed:
                updated += 1
        if inserts:
            bulk_insert_rows(self.db, FundRiskMetricsExt, inserts, log_scope='第三方风险指标')
        self.db.commit()
        logger.info(f'写入第三方风险指标 {len(new_data)} 行（新增 {len(inserts)} / 更新 {updated}）')


__all__ = ['WIND_CODE_BY_FUND', 'FundRiskExtJob']
