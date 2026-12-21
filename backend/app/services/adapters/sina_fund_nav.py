# -*- coding: utf-8 -*-
r"""新浪财经基金净值（第二源）。

## 为什么需要第二源

`fund_nav_resolve` 原来只有东财 lsjz 一个源。实测（#1133 那次 `fund_code→fundCode`
参数漂移）说明单源的风险不是「慢一点」而是**整链断**：所有取净值的地方一起失效，
而失效形态是「拉不到 → 用户被迫手填 / 记成占位」。本模块提供一条独立于东财的兜底。

## 实测能力（2026-12-22）

```
GET https://hq.sinajs.cn/list=f_006717,f_000001
→ var hq_str_f_006717="平安惠金定开债C,1.3318,1.3818,1.3364,2026-12-18,1.91664";
   var hq_str_f_000001="华夏成长混合A,1.025,3.598,1.031,2026-12-21,23.8905";
```

字段序：`名称, 单位净值, 累计净值, 前一日单位净值, 净值日期, 规模?`。
结论：**无需登录、支持一次多码、GBK 编码**；但**只有最新一条**，没有历史日期查询。
故它只能作「东财取不到时的兜底」，且必须由调用方校验 `nav_date <= target`
（未来的净值不得当作历史值，见 `fund_nav_resolve` 的既有判据）。

同花顺 / 雪球实测不可用（2026-12-22）：同花顺 JSON 接口 404、页面是 HTML、`fund.js` 空；
雪球 `fund/nav.json` 需登录 token（400016）。故第二源只接新浪。

## 边界：货基与未知代码都不编数

- **货基**：新浪给的是「每万份收益」形状（前一日字段为空 / 累计净值缺口），本模块
  直接跳过——货基单位净值恒为 1.0 是**货基专有常识**，拿它当通用兜底就会把
  「这只基金没有单位净值」伪装成一个价格（D184 的 1.0 事故同族）。
- **未知代码**：响应里是 `var hq_str_f_999999="";`，解析成空串即跳过。
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Dict, List, Optional

import requests
from loguru import logger

SINA_URL = 'https://hq.sinajs.cn/list={codes}'
#: 新浪要求 Referer（与东财 fund 域同理，缺了会被拒或返回空串）
SINA_REFERER = 'https://finance.sina.com.cn/'

_LINE_RE = re.compile(r'hq_str_f_(\d{6})="([^"]*)"')


def _to_float(raw: str) -> Optional[float]:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _parse_line(payload: str) -> Optional[dict]:
    """一行字段串 → 净值记录；形状不对（货基 / 缺日期 / 非正数）返回 None。"""
    fields = payload.split(',')
    if len(fields) < 5:
        return None
    unit_nav, acc_nav, prev_nav, raw_day = fields[1], fields[2], fields[3], fields[4].strip()
    nav = _to_float(unit_nav)
    if nav is None:
        return None
    # 货基形状：没有「前一日单位净值」（实测 000198：`名称,0.2064,0.742,,2026-12-21,6451.36`）。
    # 它的第二列是每万份收益，不是单位净值——一律跳过，绝不返回 1.0。
    if not prev_nav.strip():
        return None
    try:
        nav_date = datetime.strptime(raw_day[:10], '%Y-%m-%d').date()
    except ValueError:
        return None
    return {'nav_date': nav_date, 'unit_nav': nav, 'acc_nav': _to_float(acc_nav)}


def fetch_latest_navs(codes: List[str], *, timeout: int = 10) -> Dict[str, dict]:
    """一次请求取多只基金的最新净值。

    返回 ``{code: {'nav_date': date, 'unit_nav': float, 'acc_nav': float | None}}``；
    未知代码 / 货基形状 / 解析失败一律**不入结果**（调用方据此说「没有」，不编数）。
    """
    wanted = [code for code in dict.fromkeys(codes or []) if code]
    if not wanted:
        return {}
    try:
        resp = requests.get(
            SINA_URL.format(codes=','.join(f'f_{code}' for code in wanted)),
            headers={'Referer': SINA_REFERER},
            timeout=timeout,
        )
        resp.raise_for_status()
        # 新浪返回 GBK；requests 的默认猜测会把它当 latin-1，中文名会变乱码（本函数不用名称，
        # 但错编码会让正则里以外的字符变成替换符，故显式指定）
        resp.encoding = 'gbk'
        text = resp.text or ''
    except Exception as e:  # 网络 / 契约漂移都不该冒泡成 500
        logger.warning('新浪净值：请求失败 codes={}: {}', wanted[:5], e)
        return {}

    out: Dict[str, dict] = {}
    for code, payload in _LINE_RE.findall(text):
        if code not in wanted:
            continue
        row = _parse_line(payload)
        if row is not None:
            out[code] = row
    return out


__all__ = ['fetch_latest_navs', 'SINA_URL']
