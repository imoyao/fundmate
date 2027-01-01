# -*- coding: utf-8 -*-
"""可转债条款同步任务（#1285 消费侧 / #1393；条款增强见 #1400 / #2575）。

可转债决策核心是「条款博弈」：本 job 落静态条款，三源合并（免 cookie）：
- 强赎数据 akshare `bond_cb_redeem_jsl`（强赎天计数 3/15）；基本信息 `bond_zh_cov`（评级/到期日）；
- 条款增强东财 `RPT_BOND_CB_LIST`（带 `quoteColumns`）：正股 PB / YTM 原文 / 转股期与摘牌日期。
按 `symbol` 覆盖式 upsert；动态强赎/下修计数为后期项。
#3600：三源 [] = 合法空、异常 = 真失败；逐源捕获记 errors，继续合并其余源。
"""

from datetime import date, datetime
from typing import Dict, List, Optional

from loguru import logger

from app.core.symbol_utils import get_normalizer
from app.domains.securities.models import ConvertibleBondTerm
from app.services.bond.convertible_bond_ytm import (
    compute_ytm,
    count_remaining_coupons,
    parse_coupon_schedule,
    parse_redeem_price,
)
from app.services.common.job_base import SyncJob


def _parse_date(value) -> Optional[date]:
    """宽松解析到期日（akshare 可能返回 str / date / datetime）。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    if not s or s in ('nan', 'None', '--'):
        return None
    for fmt in ('%Y-%m-%d', '%Y/%m/%d', '%Y%m%d'):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _term_dates(r: dict) -> dict:
    keys = ('transfer_start_date', 'transfer_end_date', 'cease_date', 'redeem_notice_date', 'delist_date')
    return {k: _parse_date(r.get(k)) for k in keys}


def _bond_symbol(code: str) -> Optional[str]:
    """可转债代码 → 标准化 symbol（沪 11xxxx → SH，深 12xxxx → SZ）。

    不用 `normalizer.normalize`：它按 A 股股票前缀推断市场，会把 113050（沪市转债）
    误判为 SZ；可转债代码空间（11x / 12x）有确定性惯例，直接映射更可靠。
    """
    c = code.strip()
    if len(c) == 6 and c.isdigit():
        if c.startswith('11'):
            return f'SH{c}'
        if c.startswith('12'):
            return f'SZ{c}'
    return None


class ConvertibleBondSyncJob(SyncJob):
    """可转债静态条款回填（全量，无需 targets）。"""

    #: 「本期确定算不出来」的字段：``None`` 表示**结论**（该值本期无意义），
    #: 不是「这轮没取到」，故落库时必须显式清空旧值（见 `_save_data`）。
    _CLEARABLE_FIELDS = ('ytm',)

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def get_name(self) -> str:
        return 'convertible_bond'

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        # 三源按 bond_code 合并：基本信息（东财 bond_zh_cov：评级/发行规模/转股价值/溢价率/
        # 正股）打底，强赎数据（集思录 bond_cb_redeem_jsl：现价/强赎触发价·比/天计数/
        # 强赎状态/到期日/剩余规模）以非空值覆盖；条款增强（东财 RPT_BOND_CB_LIST：
        # 正股 PB/条款原文）再覆盖一层。仅有单侧来源的也落库，保证名录完整。
        def safe_fetch(method: str) -> List[dict]:
            try:
                return list(getattr(self.adapter, method)())
            except Exception as e:  # noqa: BLE001 - 单源失败不拖垮其余两源（#3600）
                self.stats.setdefault('errors', []).append(
                    {'target': method, 'stage': 'convertible_bond_fetch', 'reason': str(e)}
                )
                return []

        basic = {b['bond_code']: dict(b) for b in safe_fetch('fetch_convertible_bond_basic') if b.get('bond_code')}
        redeem = safe_fetch('fetch_convertible_bond_redeem')
        enhanced = safe_fetch('fetch_convertible_bond_terms')
        # 三源都空且没有任何异常才是「合法空」；真失败已记 errors，不能同时记 skipped。
        if not basic and not redeem and not enhanced and not self.stats.get('errors'):
            self.stats.setdefault('skipped_targets', []).append('convertible_bond_sources')

        merged: Dict[str, dict] = dict(basic)
        for group in (redeem, enhanced):
            for r in group:
                code = r.get('bond_code')
                if not code:
                    continue
                target = merged.setdefault(code, {})
                for k, v in r.items():
                    # 空串等同缺失（#1491 评审）：下游 _validate_data 用 `or None` 把空串视为缺失，
                    # 若此处让空串覆盖 basic 的有效值，名称/评级等字段会被清空。
                    if v is not None and v != '':
                        target[k] = v
        logger.info(
            f'可转债条款原始记录 {len(merged)} 条'
            f'（基本信息 {len(basic)} + 强赎 {len(redeem)} + 条款增强 {len(enhanced)}）'
        )
        return list(merged.values())

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        out = []
        normalizer = get_normalizer()
        today = date.today()
        for r in raw_data:
            code = str(r.get('bond_code') or '').strip()
            if not code:
                continue
            symbol = _bond_symbol(code)
            if not symbol:
                symbol, _mkt, _type = normalizer.normalize(code)
            if not symbol:
                # 无法归一（非标准转债码）则跳过，避免污染唯一键
                continue
            stock_symbol = None
            raw_stock = str(r.get('stock_code_raw') or '').strip()
            if raw_stock:
                stock_symbol, _sm, _st = normalizer.normalize(raw_stock)
            out.append(
                {
                    'symbol': symbol,
                    'bond_code': code,
                    'name': r.get('name') or None,
                    'stock_symbol': stock_symbol,
                    'stock_name': r.get('stock_name') or None,
                    'price': r.get('price'),
                    'convert_price': r.get('convert_price'),
                    'convert_value': r.get('convert_value'),
                    'premium_rate': r.get('premium_rate'),
                    'force_redeem_price': r.get('force_redeem_price'),
                    'redeem_count': r.get('redeem_count'),
                    'redeem_required': r.get('redeem_required'),
                    'redeem_trigger_ratio': r.get('redeem_trigger_ratio'),
                    'redeem_status': r.get('redeem_status') or None,
                    'redeem_clause': r.get('redeem_clause') or None,
                    'rating': r.get('rating') or None,
                    'maturity_date': _parse_date(r.get('maturity_date')),
                    **_term_dates(r),
                    'issue_size': r.get('issue_size'),
                    'remain_size': r.get('remain_size'),
                    'stock_pb': r.get('stock_pb'),
                    'ytm': self._compute_ytm(r, today),
                    'source': r.get('source') or 'akshare',
                }
            )
        return out

    @staticmethod
    def _compute_ytm(r: dict, today: date) -> Optional[float]:
        """自算 YTM（单利年化持有到期总回报，口径同集思录）。

        任何一环缺输入 / 触发护栏 → 返回 None（**不用 0 兜底**：0 会被读成
        「收益率为零」，那是编造）。口径与三道护栏见
        `app/services/bond/convertible_bond_ytm.py` 的模块 docstring。
        """
        price = r.get('price')
        coupons = parse_coupon_schedule(r.get('coupon_schedule_text'))
        redeem_pct, incl_last = parse_redeem_price(r.get('redeem_clause'))
        expire = _parse_date(r.get('expire_date'))
        start = _parse_date(r.get('start_date'))
        if expire is None or price is None:
            return None
        remaining_years = (expire - today).days / 365.0
        k = count_remaining_coupons(
            start_date=start,
            expire_date=expire,
            pay_month_day=r.get('pay_interest_day'),
            today=today,
        )
        ytm, _reason = compute_ytm(
            price=float(price),
            coupons=coupons,
            redeem_pct=redeem_pct,
            redeem_includes_last_coupon=incl_last,
            remaining_coupon_count=k,
            remaining_years=remaining_years,
        )
        return ytm

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        seen = set()
        out = []
        for r in data:
            if r['symbol'] in seen:
                continue
            seen.add(r['symbol'])
            out.append(r)
        return out

    def _save_data(self, new_data: List[dict]) -> None:
        symbols = [r['symbol'] for r in new_data]
        existing = {
            row.symbol: row
            for row in self.db.query(ConvertibleBondTerm).filter(ConvertibleBondTerm.symbol.in_(symbols)).all()
        }
        for r in new_data:
            row = existing.get(r['symbol'])
            if row is None:
                row = ConvertibleBondTerm(symbol=r['symbol'])
                self.db.add(row)
            for k, v in r.items():
                if k == 'symbol':
                    continue
                # 仅在拿到新值时覆盖（避免用 None 抹掉上一轮已落库的字段）
                if v is not None:
                    setattr(row, k, v)
                elif k in self._CLEARABLE_FIELDS:
                    # 例外：**本期确定算不出来**的字段必须显式清空，否则上一轮的值
                    # 会残留成脏数据。ytm 正是这种字段——深度价内豁免 / 条款解析失败
                    # 都是「本期这个数没有意义」的**结论**，不是「这轮没取到」，
                    # 留着旧值等于让用户看到一只早已不该有 YTM 的债的过期收益率。
                    setattr(row, k, None)
        self.db.commit()
        logger.info(f'写入可转债条款 {len(new_data)} 条')
