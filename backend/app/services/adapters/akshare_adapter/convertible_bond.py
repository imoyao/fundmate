# -*- coding: utf-8 -*-
"""akshare 适配器 —— 可转债域：基本条款、赎回与到期信息。"""

import re
from typing import List

import requests

from app.core.exceptions import ErrorCode, SBException
from app.services.adapters.akshare_adapter.core import AkshareCoreMixin


def _fetch_error(source: str, exc: Exception) -> SBException:
    """把上游异常包成统一的数据源异常（#3600：失败不能吞成 []）。"""
    return SBException(
        code=ErrorCode.DATA_SOURCE_ERROR.code,
        message=f'{source} 获取失败: {exc}',
        status_code=503,
    )


def _term_dates(row: dict) -> dict:
    """东财条款行 → 转股期/强赎/摘牌日期原始值（M29/P2）。"""
    return {
        'transfer_start_date': row.get('TRANSFER_START_DATE'),
        'transfer_end_date': row.get('TRANSFER_END_DATE'),
        'cease_date': row.get('CEASE_DATE'),
        'redeem_notice_date': row.get('NOTICE_DATE_HS') or row.get('NOTICE_DATE_SH'),
        'delist_date': row.get('DELIST_DATE'),
    }


class AkshareConvertibleBondMixin:
    """见包 docstring：convertible_bond 域的取数方法。"""

    @staticmethod
    def _parse_redeem_count(value):
        """解析集思录强赎天计数，形如 `3/15 | 3` → (3, 15)：(已达天数, 触发所需天数)。"""
        if value is None:
            return (None, None)
        m = re.search(r'(\d{1,2})\s*/\s*(\d{1,2})', str(value))
        if m:
            return (int(m.group(1)), int(m.group(2)))
        return (AkshareCoreMixin._int(value), None)

    def fetch_convertible_bond_redeem(self) -> List[dict]:
        """集思录可转债强赎数据（ak.bond_cb_redeem_jsl）。

        覆盖静态条款主集：现价、正股、规模 / 剩余规模、转股价、强赎触发价、
        **强赎天计数**、强赎条款。返回键为 canonical 字段名，Job 负责归一 symbol。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        try:
            df = ak.bond_cb_redeem_jsl()
            if df is None or df.empty:
                return []
            out = []
            for _, row in df.iterrows():
                code = str(self._cell(row, '代码', '转债代码') or '').strip()
                if not code:
                    continue
                count, required = self._parse_redeem_count(self._cell(row, '强赎天计数'))
                out.append(
                    {
                        'bond_code': code.zfill(6),
                        'name': str(self._cell(row, '名称', '转债名称') or ''),
                        'price': self._num(self._cell(row, '现价', '转债现价')),
                        'stock_name': str(self._cell(row, '正股名称', '正股简称') or ''),
                        'stock_code_raw': str(self._cell(row, '正股代码') or '').strip(),
                        'issue_size': self._num(self._cell(row, '规模', '发行规模')),
                        'remain_size': self._num(self._cell(row, '剩余规模')),
                        'convert_price': self._num(self._cell(row, '转股价')),
                        'force_redeem_price': self._num(self._cell(row, '强赎触发价')),
                        'redeem_trigger_ratio': self._num(self._cell(row, '强赎触发比')),
                        'redeem_count': count,
                        'redeem_required': required,
                        'redeem_status': str(self._cell(row, '强赎状态') or '') or None,
                        'redeem_clause': str(self._cell(row, '强赎条款') or '') or None,
                        # 集思录强赎接口直接给到期日 → 剩余年限可由前端/服务端现算，无需另找数据源
                        'maturity_date': self._cell(row, '到期日'),
                        'source': 'akshare_jsl',
                    }
                )
            self.logger.info(f'获取到 {len(out)} 条可转债强赎数据')
            return out
        except Exception as e:
            raise _fetch_error('可转债强赎数据', e) from e

    def fetch_convertible_bond_basic(self) -> List[dict]:
        """可转债基本信息（ak.bond_zh_cov）：评级 / 到期日。

        列名可能随 akshare 版本漂移，故宽松取列；缺失项返回 None，由 Job 与强赎
        数据按 bond_code 合并（不强求齐全）。接口不可用时返回空，不影响主链路。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        try:
            df = ak.bond_zh_cov()
            if df is None or df.empty:
                return []
            out = []
            for _, row in df.iterrows():
                code = str(self._cell(row, '债券代码', '转债代码', '代码') or '').strip()
                if not code:
                    continue
                out.append(
                    {
                        'bond_code': code.zfill(6),
                        'name': str(self._cell(row, '债券简称', '转债简称', '名称') or ''),
                        # 东财 RPT_BOND_CB_LIST 列名（akshare 1.18.91 实测）
                        'rating': self._cell(row, '信用评级', '债券评级'),
                        'issue_size': self._num(self._cell(row, '发行规模')),
                        'convert_price': self._num(self._cell(row, '转股价')),
                        'convert_value': self._num(self._cell(row, '转股价值')),
                        'premium_rate': self._num(self._cell(row, '转股溢价率')),
                        'stock_name': str(self._cell(row, '正股简称', '正股名称') or ''),
                        'stock_code_raw': str(self._cell(row, '正股代码') or '').strip(),
                        'source': 'akshare_bond_zh_cov',
                    }
                )
            self.logger.info(f'获取到 {len(out)} 条可转债基本信息')
            return out
        except Exception as e:
            raise _fetch_error('可转债基本信息', e) from e

    def fetch_convertible_bond_terms(self) -> List[dict]:
        """可转债条款增强数据（东财 ``RPT_BOND_CB_LIST`` 批量报表口，#1400 / #2575）。

        **必须带 `quoteColumns`**：正股 PB（``PBV_RATIO``）不带该参数时是 0/1065 全空列
        （实测 2026-10-24），靠 `quoteColumns` 按正股关联带出（f23~01~…~PBV_RATIO /
        f2~01~…~CONVERT_STOCK_PRICE / f235~10~SECURITY_CODE~TRANSFER_PRICE）；带上后
        覆盖 1048/1058（99.1%），一次分页拉完全量（3 次请求），远比逐只接口便宜。
        同时带出 YTM 所需条款原文（INTEREST_RATE_EXPLAIN / REDEEM_CLAUSE / EXPIRE_DATE /
        BOND_START_DATE / PAY_INTEREST_DAY）与转股期/强赎/摘牌日期（TRANSFER_START_DATE /
        TRANSFER_END_DATE / CEASE_DATE / NOTICE_DATE_HS|SH / DELIST_DATE）。

        ⚠️ 不要把 EXECUTE_PRICE_HS/SH 当成「下修触发价」：实测它是按 EXECUTE_REASON 分组的
        历史赎回执行价（REASON 3/4/1=到期赎回价，REASON 5=强赎线 130），EXECUTE_START_DATESH
        是 2009/2010 一类历史日期；该报表没有下修触发价字段（#2575 口径更正）。
        ⚠️ 走 ``datacenter-web`` 域，不走 ``push2``：2026-10-24 实测 push2 系 6 个 host
        全部 RemoteDisconnected，datacenter-web 正常；关键路径不能压在 push2 上。
        """
        url = 'https://datacenter-web.eastmoney.com/api/data/v1/get'
        quote_columns = (
            'f23~01~CONVERT_STOCK_CODE~PBV_RATIO,'
            'f2~01~CONVERT_STOCK_CODE~CONVERT_STOCK_PRICE,'
            'f235~10~SECURITY_CODE~TRANSFER_PRICE'
        )
        out: List[dict] = []
        try:
            page = 1
            while True:
                params = {
                    'reportName': 'RPT_BOND_CB_LIST',
                    'columns': 'ALL',
                    'quoteColumns': quote_columns,
                    'quoteType': '0',
                    'source': 'WEB',
                    'client': 'WEB',
                    'pageSize': 500,
                    'pageNumber': page,
                    'sortColumns': 'SECURITY_CODE',
                    'sortTypes': '1',
                }
                resp = requests.get(url, params=params, timeout=30)
                resp.raise_for_status()
                payload = resp.json()
                result = payload.get('result') or {}
                rows = result.get('data') or []
                for row in rows:
                    code = str(row.get('SECURITY_CODE') or '').strip()
                    if not code:
                        continue
                    out.append(
                        {
                            'bond_code': code.zfill(6),
                            'name': str(row.get('SECURITY_NAME_ABBR') or ''),
                            'stock_pb': self._num(row.get('PBV_RATIO')),
                            'stock_price': self._num(row.get('CONVERT_STOCK_PRICE')),
                            'transfer_price_em': self._num(row.get('TRANSFER_PRICE')),
                            # YTM 自算所需条款原文
                            'coupon_schedule_text': str(row.get('INTEREST_RATE_EXPLAIN') or ''),
                            'redeem_clause': str(row.get('REDEEM_CLAUSE') or ''),
                            'expire_date': row.get('EXPIRE_DATE'),
                            'start_date': row.get('BOND_START_DATE'),
                            **_term_dates(row),
                            'pay_interest_day': str(row.get('PAY_INTEREST_DAY') or ''),
                            'par_value': self._num(row.get('PAR_VALUE')),
                            'source': 'eastmoney_RPT_BOND_CB_LIST',
                        }
                    )
                pages = result.get('pages') or 1
                if page >= pages:
                    break
                page += 1
            self.logger.info(f'获取到 {len(out)} 条可转债条款增强数据（东财批量）')
            return out
        except Exception as e:
            raise _fetch_error('可转债条款增强数据', e) from e
