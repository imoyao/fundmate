# -*- coding: utf-8 -*-
"""ETF 申赎成份清单日频入库（华泰 ``etf-pcf-data``，2026-12-18 第一批）。

字段口径来自系统 Key 实测响应（17 字段 + recordCount），不臆造列名：
``records[]`` → ``etf_pcf_daily``，按 (fund_code, trading_day, secu_code) 覆盖式 upsert。

调用节奏：华泰无每日配额（2026-12-30 确认），本 job 每只 ETF 一次调用、目标池由调用方限量，
**不接受 ``__full__`` 全市场退化**；单只失败记入 stats.errors 后继续下一只。
系统级 Key 由 ``invoke_etf(user_id=None)`` 内部走 ``resolve_token`` 取，不在此读 env。
"""

from datetime import date, datetime
from typing import List

from loguru import logger

from app.domains.funds.models import EtfPcfDaily
from app.services.etf_connectors.service import invoke_etf
from app.services.job_base import IN_CHUNK_SIZE, SyncJob
from app.services.sync.bulk_ops import bulk_insert_rows, chunked, set_if_changed

#: 主动 ETF 目标池（策展，约 18 只）。调用方可通过 targets 覆盖；空 targets 用本表。
#: 注意：清单日增约 2000 行，务必限量，绝不改成从 funds 全表扫。
ETF_PCF_TARGETS: List[str] = [
    '581090',  # 已用系统 Key 实测：返回 70 行 / 17 字段
]

_VALUE_COLUMNS = (
    'inner_code',
    'secu_code',
    'secu_abbr',
    'secu_inner_code',
    'stock_amount',
    'cash_substitute_sign',
    'cash_substitute_sign_descrip',
    'cash_substitute_proportion',
    'apply_cash_premium_rate',
    'redeem_cash_discount_rate',
    'fixed_substitute_sum',
    'apply_substitute_sum',
    'redeem_substitute_sum',
    'first_industry_name',
    'close_price',
    'update_time',
)
_SOURCE = 'htbr'

#: 落库列 → 上游 JSON 字段（华泰 camelCase 原样，不臆造）
_UPSTREAM_FIELDS = {
    'inner_code': 'innerCode',
    'secu_code': 'secuCode',
    'secu_abbr': 'secuAbbr',
    'secu_inner_code': 'secuInnerCode',
    'stock_amount': 'stockAmount',
    'cash_substitute_sign': 'cashSubstituteSign',
    'cash_substitute_sign_descrip': 'cashSubstituteSignDescrip',
    'cash_substitute_proportion': 'cashSubstituteProportion',
    'apply_cash_premium_rate': 'applyCashPremiumRate',
    'redeem_cash_discount_rate': 'redeemCashDiscountRate',
    'fixed_substitute_sum': 'fixedSubstituteSum',
    'apply_substitute_sum': 'applySubstituteSum',
    'redeem_substitute_sum': 'redeemSubstituteSum',
    'first_industry_name': 'firstIndustryName',
    'close_price': 'closePrice',
    'update_time': 'updateTime',
}


def _parse_date(value) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value)[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


class EtfPcfDailyJob(SyncJob):
    """华泰 PCF 清单日频入库。"""

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def get_name(self) -> str:
        return 'etf_pcf_daily'

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        codes = [c for c in (targets or ETF_PCF_TARGETS) if c and c != '__full__']
        if not codes:
            return []
        out: List[dict] = []
        for code in codes:
            try:
                resp = invoke_etf('htbr_pcf', {'fundCode': code})
                rows = resp.get('records') if isinstance(resp, dict) else None
                if not rows:
                    logger.info(f'ETF {code} 无 PCF 清单，跳过')
                    continue
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    item = {k: row.get(field) for k, field in _UPSTREAM_FIELDS.items()}
                    item.update(
                        fund_code=code,
                        trading_day=_parse_date(row.get('tradingDay')),
                    )
                    out.append(item)
                logger.info(f'ETF {code} PCF {len(rows)} 行')
            except Exception as exc:  # 单只失败不影响其余目标
                self.stats['errors'].append(f'{code}: {type(exc).__name__} {str(exc)[:120]}')
                logger.warning(f'ETF {code} PCF 抓取失败：{type(exc).__name__} {exc}')
        return out

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [r for r in raw_data if r.get('fund_code') and r.get('trading_day') and r.get('secu_code')]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        seen = set()
        out = []
        for row in data:
            key = (row['fund_code'], row['trading_day'], row['secu_code'])
            if key in seen:
                continue
            seen.add(key)
            out.append(row)
        return out

    def _load_existing(self, new_data: List[dict]) -> dict:
        days = sorted({r['trading_day'] for r in new_data})
        out: dict = {}
        for part in chunked(days, IN_CHUNK_SIZE):
            for row in self.db.query(EtfPcfDaily).filter(EtfPcfDaily.trading_day.in_(part)).all():
                out[(row.fund_code, row.trading_day, row.secu_code)] = row
        return out

    def _save_data(self, new_data: List[dict]) -> None:
        if not new_data:
            return
        existing = self._load_existing(new_data)
        inserts: List[dict] = []
        updated = 0
        for row in new_data:
            key = (row['fund_code'], row['trading_day'], row['secu_code'])
            old = existing.get(key)
            if old is None:
                item = {'fund_code': key[0], 'trading_day': key[1], 'secu_code': key[2], 'source': _SOURCE}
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
            bulk_insert_rows(self.db, EtfPcfDaily, inserts, log_scope='ETF申赎清单')
        self.db.commit()
        logger.info(f'写入 ETF PCF {len(new_data)} 行（新增 {len(inserts)} / 更新 {updated}）')


__all__ = ['ETF_PCF_TARGETS', 'EtfPcfDailyJob']
