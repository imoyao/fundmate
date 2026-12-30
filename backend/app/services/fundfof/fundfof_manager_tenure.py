# -*- coding: utf-8 -*-
"""fundfof 经理任期回报数据源（第三方只读源，#3718，标注「待摘」）。

## 数据契约（2026-12-17 实测，勿再猜端点）

``GET https://www.fundfof.com/api/fund-manager-page/tenure?manager=<姓名>&inst_name=<公司>``
返回 ``{"success": true, "message": "...", "data": [任期行...]}``。任期行实测字段：

- ``FUND_SYMBOL``（如 ``110011J.OF`` / ``005679.OF``，带份额标记与后缀）、``FUND_NAME``
- ``BEGIN_DATE`` / ``END_DATE``（**``END_DATE: null`` 表示在任**）
- ``DAYS_IN_OFFICE``（天）、``RETURN_IN_OFFICE``（**小数**：0.25 = 25%）
- ``BASE_NAV`` / ``END_NAV`` / ``YTD_*``（本模块不消费）

不存在的经理返回 ``data: []`` 且 ``success: true`` —— 这是**合法空数据**，不是错误。

## 口径与纪律

- **年化 = ``(1 + RETURN_IN_OFFICE) ** (365 / DAYS_IN_OFFICE) - 1``**；实测全任期
  中位数排序为于洋 ~11.3% / 张坤 ~4.1%，与本式一致；
- 经理维度的 ``is_current`` 采样全为 0，**在任只用 ``END_DATE IS NULL`` 判断**；
- 不缓存原始 JSON 到磁盘：本模块只在**预计算 job**里低频调用，结果落
  ``blackhorse_candidates`` 快照表；请求路径只读该表，不直连本模块；
- 开关 ``BLACKHORSE_FUNDOF_ENABLED=0`` 可一键停（照 fund_leaderboard 体例）；
  不可达 / 结构变化一律返回 []，不重试轰炸、不造数、不改旧快照。
"""

from __future__ import annotations

import math
import os
import re

import requests
from loguru import logger

TENURE_URL = 'https://www.fundfof.com/api/fund-manager-page/tenure'
TIMEOUT = 15
_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36'

# 默认开（候选池依赖它产出数据），显式 0/false/no/off 一键停；空串/乱值不改变默认。
_TRUTHY_OFF = {'0', 'false', 'no', 'off'}

# 本地公司简称 → fundfof 命名。只收明确缩写规则的项，不做模糊匹配：
# 猜错公司名会拿到**另一个人**的任期数据，比拿不到更危险。实测已可用的
# 「财通资管」「易方达基金」「中欧基金」「景顺长城基金」都走原名，不在表内。
_COMPANY_ALIASES = {
    '前海联合': '前海联合基金',
    '中信建投': '中信建投基金',
    '中加': '中加基金',
    '长信': '长信基金',
    '新华': '新华基金',
    '国寿安保': '国寿安保基金',
}

# 已有这些后缀就原样用，避免把「财通资管」改成「财通资管基金」这种不存在的名字。
_NAME_SUFFIXES = ('基金', '资管', '资产', '证券')

_FUND_CODE_RE = re.compile(r'(\d{6})')


def enabled() -> bool:
    """外部源一键开关：默认开，显式 0/false/no/off 关停。"""
    return os.getenv('BLACKHORSE_FUNDOF_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def normalize_company_name(name: str) -> str:
    """本地公司名 → fundfof 口径：已知别名优先，否则只补缺失的「基金」后缀。

    不改写已经是全称的名字，也不做包含匹配——名字相近的两家机构必须保持独立请求。
    """
    text = (name or '').strip()
    if not text:
        return ''
    if text in _COMPANY_ALIASES:
        return _COMPANY_ALIASES[text]
    if text.endswith(_NAME_SUFFIXES):
        return text
    return text + '基金'


def company_name_candidates(name: str) -> list[str]:
    """请求候选名：原名 + 归一名，去重保序。

    fundfof 对不存在的 inst_name 返回空 data（success=true），故用「空结果」作为换名
    判据；两个名字都空就当这位经理没有可比任期数据，绝不猜第三个名字。
    """
    raw = (name or '').strip()
    normalized = normalize_company_name(raw)
    return list(dict.fromkeys(x for x in (raw, normalized) if x))


def normalize_fund_code(symbol: str) -> str:
    """``110011J.OF`` / ``004901.OF`` → 6 位裸码。无法解析返回空串。"""
    match = _FUND_CODE_RE.match((symbol or '').strip())
    return match.group(1) if match else ''


def annualized_return(return_in_office: object, days_in_office: object) -> float | None:
    """任期累计回报 → 任期年化回报：``(1 + r) ** (365 / days) - 1``。

    纯函数。无效输入（None / 非数 / days<=0 / r<=-1 / 非有限结果）返回 None，
    **不返回 0**——0 是「业绩差」的具体结论，这里只是「算不出来」。
    """
    if isinstance(return_in_office, bool) or isinstance(days_in_office, bool):
        return None
    if not isinstance(return_in_office, (int, float)) or not isinstance(days_in_office, (int, float)):
        return None
    days = float(days_in_office)
    cumulative = float(return_in_office)
    if days <= 0 or cumulative <= -1:
        return None
    try:
        value = (1.0 + cumulative) ** (365.0 / days) - 1.0
    except (OverflowError, ValueError, ZeroDivisionError):
        return None
    return value if math.isfinite(value) else None


def _is_current(end_date: object) -> bool:
    """在任判据 = ``END_DATE`` 为空；不看 is_current（实测经理维度采样全 0）。"""
    return end_date is None or (isinstance(end_date, str) and not end_date.strip())


def parse_tenure_payload(payload: object) -> list[dict]:
    """解析 ``{"success": true, "data": [...]}`` 为规范化任期列表。

    输出行含 ``fund_code / fund_name / begin_date / end_date / days_in_office /
    return_in_office / annualized_return / is_current``。年化算不出的行跳过
    （如 ``RETURN_IN_OFFICE=null`` 的新基金），不写 0。空 data 合法返回 []。
    """
    if not isinstance(payload, dict) or payload.get('success') is not True:
        logger.warning('fundfof 经理任期接口结构异常（success 非 true），按无数据处理')
        return []
    data = payload.get('data')
    if not isinstance(data, list):
        logger.warning('fundfof 经理任期接口 data 非数组，按无数据处理')
        return []
    rows: list[dict] = []
    for raw in data:
        if not isinstance(raw, dict):
            continue
        code = normalize_fund_code(raw.get('FUND_SYMBOL'))
        days = raw.get('DAYS_IN_OFFICE')
        annualized = annualized_return(raw.get('RETURN_IN_OFFICE'), days)
        if not code or annualized is None:
            continue
        end_date = raw.get('END_DATE')
        current = _is_current(end_date)
        rows.append(
            {
                'fund_code': code,
                'fund_name': str(raw.get('FUND_NAME') or ''),
                'begin_date': str(raw.get('BEGIN_DATE') or ''),
                'end_date': None if current else str(end_date),
                'days_in_office': int(days) if isinstance(days, (int, float)) else 0,
                'return_in_office': raw.get('RETURN_IN_OFFICE'),
                'annualized_return': annualized,
                'is_current': current,
            }
        )
    return rows


def fetch_manager_tenures(manager_name: str, company_name: str) -> list[dict]:
    """按候选公司名依次请求，拿到第一行非空结果即停；失败静默返回 []。

    关闭开关时一次请求都不发。``requests.get`` 在模块层引用，测试可直接 patch。
    """
    if not enabled():
        logger.info('BLACKHORSE_FUNDOF_ENABLED 已关停，跳过 fundfof 任期拉取')
        return []
    name = (manager_name or '').strip()
    if not name:
        return []
    for company in company_name_candidates(company_name):
        try:
            resp = requests.get(
                TENURE_URL,
                params={'manager': name, 'inst_name': company},
                headers={'User-Agent': _UA, 'Accept': 'application/json, */*'},
                timeout=TIMEOUT,
            )
            resp.raise_for_status()
            rows = parse_tenure_payload(resp.json())
        except Exception as exc:  # noqa: BLE001 - 外部源失败必须静默降级
            logger.warning(f'fundfof 经理任期不可达（{name}/{company}，已降级）: {str(exc)[:120]}')
            continue
        if rows:
            return rows
    return []


__all__ = [
    'TENURE_URL',
    'annualized_return',
    'company_name_candidates',
    'enabled',
    'fetch_manager_tenures',
    'normalize_company_name',
    'normalize_fund_code',
    'parse_tenure_payload',
]
