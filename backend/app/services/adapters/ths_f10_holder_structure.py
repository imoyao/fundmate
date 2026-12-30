# -*- coding: utf-8 -*-
"""同花顺爱基金持有人结构轻通道（#4211 替代源）。

东财公告正文 `np-cnotice-fund.eastmoney.com/api/content/ann` 分页取数慢且遇 IP 级
风控，而同花顺基金持有人结构页一次 HTML 请求即给出报告截止日全史：

    https://fund.10jqka.com.cn/<6位码>/holder.html
      → var ownerconstr = {"2026-06-30": ["9.13", "90.87"], ...};

数组两项依次为「机构持有比例」「个人持有比例」，单位与定期报告正文一致为百分数
（9.13 表示 9.13%），日期键为**报告截止日**（非公告日期），与
`FundPeriodicReportMetrics.report_date` 口径一致。

纪律：**取数与解析分离**、按结构校验不按列序号猜；比例不换算、不填 0、不估算；
上游结构改版或请求失败时返回空列表，由调用方按 `null + reason` 呈现。

覆盖边界：只提供机构 / 个人持有比例，**不提供**基金经理自持区间、盈利投资者
数量占比、本期加权平均净值利润率。这三项仍只能来自定期报告正文。

口径边界（2026-12-30 实证）：F10 / 同花顺给的是**主份额类别**（如 001513 = A 类）
的机构占比，定期报告正文 §8.1 是多份额类别的**合计行**。001513 2026 中报实测
A 类 9.13% vs A+C 合计 17.83%，两者都正确但不可混用；因此本源只用于补空
（`fill_periodic_report_holder_ratio` 不覆盖正文值），并在 `source` 上可回溯。
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

import requests
from loguru import logger

SOURCE = 'ths_f10_holder'
_URL = 'https://fund.10jqka.com.cn/{code}/holder.html'
_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36'
_TIMEOUT = 12
_OWNER_RE = re.compile(r'var\s+ownerconstr\s*=\s*(\{.*?\})\s*;', re.S)
_DATE_RE = re.compile(r'\d{4}-\d{2}-\d{2}')


def _pct(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    text = str(raw).replace('%', '').replace(',', '').strip()
    if not text or text in ('-', '--', '---', '—', 'null'):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_holder_ratio(text: str) -> List[Dict[str, Any]]:
    """同花顺持有人结构页 → 按报告截止日降序的机构/个人比例行；结构不认则空列表。"""
    match = _OWNER_RE.search(text or '')
    if match is None:
        return []
    try:
        raw = json.loads(match.group(1))
    except (ValueError, TypeError):
        logger.warning('同花顺 ownerconstr 非合法 JSON，按无源处理')
        return []
    if not isinstance(raw, dict):
        return []
    out: List[Dict[str, Any]] = []
    for key, values in raw.items():
        day = str(key).strip()
        if not _DATE_RE.fullmatch(day) or not isinstance(values, (list, tuple)) or len(values) < 2:
            continue
        institution = _pct(values[0])
        retail = _pct(values[1])
        if institution is None and retail is None:
            continue
        out.append(
            {
                'report_date': day,
                'institution_share_ratio': institution,
                'retail_share_ratio': retail,
            }
        )
    return sorted(out, key=lambda item: item['report_date'], reverse=True)


def fetch_holder_ratio(code: str, timeout: int = _TIMEOUT) -> List[Dict[str, Any]]:
    """取单只基金持有人结构全史；失败或无数据返回 `[]`（不抛错打断批次）。"""
    try:
        resp = requests.get(
            _URL.format(code=code),
            headers={'User-Agent': _UA, 'Referer': f'https://fund.10jqka.com.cn/{code}/'},
            timeout=timeout,
        )
        resp.raise_for_status()
        resp.encoding = 'utf-8'
        return parse_holder_ratio(resp.text)
    except Exception as e:  # noqa: BLE001 - 单只失败由调用方计数，不打断整批
        logger.warning(f'同花顺持有人结构取数失败 {code}: {e}')
        return []


__all__ = ['SOURCE', 'fetch_holder_ratio', 'parse_holder_ratio']
