# -*- coding: utf-8 -*-
"""akshare 适配器 —— 基金**历史多期**持仓明细与行业配置（#4066 后续）。

## 为什么单独一个模块、而不往 ``fund.py`` 里加方法

``fund.py`` 在 ``scripts/guard_service_size.py`` 的 BASELINE 里（705 行，只减不增）。
历史补齐是「季频补数」的独立能力（走 NEW_FILE_LIMITS），与日常「只取最新一期」的 job
不是同一条消费路径，故单开本模块，**不改**既有 ``fetch_fund_top_holdings`` /
``fetch_fund_industry_allocation`` 的口径。

## 与既有口径的关系（请求/解析逐项对齐，只差一处）

上游本来就按**年份**返回多期：

- 持仓：``ak.fund_portfolio_hold_em(symbol=code, date=str(year))``，``date`` 是**报告年份**
  （上游默认值硬编码成旧年份，必须显式传）；返回的 DataFrame 含该年各季度标签；
- 行业：``GET _EM_HYPZ_URL``（``callback({...})`` 剥壳），``Data.QuarterInfos`` 可含多期。

既有 ``fund.py`` 用 ``max(grouped)`` 只保留最近一期，同年其他季度被丢弃；本模块按报告期
**升序返回全部可解析期次**。其余全部照搬 ``fund.py``：

- 字段映射、``rank`` 编号方式（先按该期行序编号、再跳过空股票代码行）、港股 5 位代码不补零；
- 行业只取 ``占净值比例``（``市值`` 字段单位不统一，不落）、``industry_scheme_of`` 判体系；
- 失败 / 空数据返回 ``[]`` 并 ``logger.warning``，**不抛给调用方**（逐只串行回填，单只失败不中断整批）。

与 ``fund.py`` 一样**不做跨年回退**：``year`` 是显式参数，该年无数据就是空列表，
历史回填由调用方按年份循环。
"""

import json
from datetime import date
from typing import Any, Dict, List, Optional

import requests
from loguru import logger

from app.services.adapters.akshare_adapter.core import (
    _EM_HYPZ_URL,
    _to_float,
    format_report_period,
    holding_basis_of,
    parse_report_period,
    report_period_date,
)
from app.services.adapters.akshare_adapter.fund import AkshareFundMixin

# 持仓列名（与 fund.py::_parse_fund_holdings_df 同口径）：东财返回的多期明细按 `季度` 分组
_HOLDING_QUARTER_COL = '季度'


def _get_akshare():
    """延迟导入 akshare（与 ``fund.py`` 同款：避免应用启动期就加载 akshare）。"""

    from app.core.akshare_lazy import get_akshare

    return get_akshare()


# ── 持仓明细（多期） ─────────────────────────────────────────────────────────


def _parse_holdings_history_df(df, fund_code: str) -> List[Dict[str, Any]]:
    """把 akshare 的多期持仓 DataFrame 拆成按报告期升序的多期结果。

    每期形状与 ``AkshareFundMixin.fetch_fund_top_holdings`` 的返回一致::

        {'fund_code', 'report_period', 'report_date', 'holding_basis',
         'holdings': [{'stock_code', 'stock_name', 'ratio', 'shares', 'market_value', 'rank'}]}

    解析不出 ``季度`` 的行（如「合计」类噪声行）跳过；某期无有效股票行则不出该期。
    """
    if df is None or getattr(df, 'empty', True) or _HOLDING_QUARTER_COL not in df.columns:
        return []

    grouped: Dict[tuple, List[Any]] = {}
    for _, row in df.iterrows():
        period = parse_report_period(row.get(_HOLDING_QUARTER_COL))
        if period is None:
            continue
        grouped.setdefault(period, []).append(row)
    if not grouped:
        return []

    out: List[Dict[str, Any]] = []
    for period in sorted(grouped):  # (year, quarter) 升序
        holdings: List[dict] = []
        # rank 与 fund.py 同口径：先按该期行序从 1 编号，再跳过空股票代码行（两处保持一致）
        for rank, row in enumerate(grouped[period], start=1):
            stock_code = str(row.get('股票代码', '') or '').strip()
            if not stock_code:
                continue
            holdings.append(
                {
                    # 港股代码 5 位（如 '00700'）、A 股 6 位，统一原样保留，不做补零
                    'stock_code': stock_code,
                    'stock_name': str(row.get('股票名称', '') or '').strip(),
                    'ratio': _to_float(row.get('占净值比例')),
                    'shares': _to_float(row.get('持股数')),
                    'market_value': _to_float(row.get('持仓市值')),
                    'rank': rank,
                }
            )
        if not holdings:
            continue
        out.append(
            {
                'fund_code': fund_code,
                'report_period': format_report_period(period),
                'report_date': report_period_date(period),
                # 披露口径由季度决定：Q2/Q4 全量（半年报/年报），Q1/Q3 仅前十大
                'holding_basis': holding_basis_of(period[1]),
                'holdings': holdings,
            }
        )
    return out


def fetch_fund_top_holdings_history(fund_code: str, year: int) -> List[Dict[str, Any]]:
    """单只基金 ``year`` 年**全部可解析报告期**的持仓明细（按报告期升序）。

    出参是列表，每项形状对齐 ``AkshareFundMixin.fetch_fund_top_holdings``（见
    :func:`_parse_holdings_history_df`）。取数失败 / 空数据返回 ``[]``（不抛）。
    """
    try:
        ak = _get_akshare()
        df = ak.fund_portfolio_hold_em(symbol=fund_code, date=str(year))
    except Exception as e:  # noqa: BLE001 - 取数失败按「无源数据」降级，不打断批量回填
        logger.warning(f'基金 {fund_code} 历史持仓抓取失败（{year}）: {e}')
        return []
    return _parse_holdings_history_df(df, fund_code)


# ── 行业配置（多期） ─────────────────────────────────────────────────────────


def _fetch_em_hypz_payload(fund_code: str, year: int) -> Optional[dict]:
    """请求东财行业配置端点（响应是 ``callback({...})``，剥壳后即标准 JSON，同 ``fund.py``）。"""
    try:
        resp = requests.get(
            _EM_HYPZ_URL,
            params={'fundCode': fund_code, 'year': str(year), 'callback': 'callback'},
            # 进程内 core/requests_patch 已全局注入东财浏览器头 + nid cookie + 重试，故只补 Referer
            headers={'Referer': 'https://fundf10.eastmoney.com/'},
            timeout=20,
        )
        resp.raise_for_status()
    except Exception as e:  # noqa: BLE001
        logger.warning(f'基金 {fund_code} 历史行业配置请求失败（{year}）: {e}')
        return None

    text = resp.text or ''
    start, end = text.find('('), text.rfind(')')
    body = text[start + 1 : end] if 0 <= start < end else text
    try:
        return json.loads(body)
    except (TypeError, ValueError) as e:
        logger.warning(f'基金 {fund_code} 历史行业配置 JSON 解析失败（{year}）: {e}')
        return None


def _valid_hypz_quarters(quarters) -> Dict[tuple, dict]:
    """``QuarterInfos`` → ``{(year, quarter): 载荷}``；无效条目一律跳过（判据同 ``fund.py``）。

    有效性 = 是 dict + ``Quarter`` 是 1~4 的整数 + ``JZRQ`` 前 4 位是年份数字；
    同 (年, 季) 出现多次时后者覆盖前者（与 ``fund.py`` 的分组语义一致）。
    """
    grouped: Dict[tuple, dict] = {}
    for quarter in quarters or []:
        if not isinstance(quarter, dict):
            continue
        jzrq = str(quarter.get('JZRQ') or '').strip()
        try:
            quarter_num = int(str(quarter.get('Quarter') or '').strip())
        except (TypeError, ValueError):
            continue
        if len(jzrq) >= 4 and jzrq[:4].isdigit() and 1 <= quarter_num <= 4:
            grouped[(int(jzrq[:4]), quarter_num)] = quarter
    return grouped


def _parse_industry_history_payload(payload, fund_code: str) -> List[Dict[str, Any]]:
    """把 HYPZ 响应拆成按报告期升序的多期行业条目（形状对齐 ``fetch_fund_industry_allocation``）。

    某期无有效行业行（如 QDII 空 ``QuarterInfos`` / 空 ``HYPZInfo``）则不出该期。
    """
    if not isinstance(payload, dict):
        return []
    data = payload.get('Data') or {}
    grouped = _valid_hypz_quarters(data.get('QuarterInfos') or [])

    out: List[Dict[str, Any]] = []
    for period in sorted(grouped):  # (year, quarter) 升序
        quarter = grouped[period]
        # 条目解析复用 fund.py 的**唯一实现**（行业代码→体系判定 / 空行跳过 / 占比口径都在那里），
        # 避免两处各写一份后口径悄悄漂移（fund.py 在基线内不可改，故只读复用其静态方法）。
        items = AkshareFundMixin._hypz_items(quarter)
        if not items:
            continue
        try:
            report_date = date.fromisoformat(str(quarter.get('JZRQ') or '').strip())
        except ValueError:
            # JZRQ 不是 ISO 日期（已通过前 4 位年份校验）时回退到报告期截止日
            report_date = report_period_date(period)
        out.append(
            {
                'fund_code': fund_code,
                'report_period': format_report_period(period),
                'report_date': report_date,
                'items': items,
            }
        )
    return out


def fetch_fund_industry_allocation_history(fund_code: str, year: int) -> List[Dict[str, Any]]:
    """单只基金 ``year`` 年**全部有效期次**的行业配置（按报告期升序）。

    出参是列表，每项形状对齐 ``AkshareFundMixin.fetch_fund_industry_allocation``::

        {'fund_code', 'report_period', 'report_date',
         'items': [{'industry_code', 'industry_name', 'scheme', 'ratio'}]}

    请求失败 / 空数据返回 ``[]``（不抛）。``year`` 是**报告年份**（上游 HYPZ 的 ``year`` 参数）。
    """
    payload = _fetch_em_hypz_payload(fund_code, year)
    return _parse_industry_history_payload(payload, fund_code)
