# -*- coding: utf-8 -*-
"""基金季频规模与份额（天天基金 F10 `gmbd`）取数 + 解析。

## 为什么不用 akshare 的现成接口

`ak.fund_scale_change_em()` 名字看着对，实际返回的是**全市场合计**（114 期、每期一行
「基金家数 / 期间申购 / 期间赎回 / 期末净资产」），拿不到单只基金——用它算「这只基金
有没有被赎回三成」会得到一个全行业数字，且不会报错。

单只数据在 F10 的 `FundArchivesDatas.aspx?type=gmbd`，返回 JS 里包一段 HTML 表格：

    日期 | 期间申购(亿份) | 期间赎回(亿份) | 期末总份额(亿份) | 期末净资产(亿元) | 净资产变动率

**一次请求给全史**，且同一行里同时有规模与申赎 —— 两条判据共用一个源。

## 为什么把「取」与「解析」分开

`parse_scale_history` 是纯函数：上游返回的是一段 HTML 字符串，解析规则（单元格顺序、
单位、百分号）最容易在改版时静默错位。纯函数才能用固定夹具钉住——抓网络的测试
只能证明"能连通"，证明不了"字段没错位"。
"""

import re
from typing import Any, Dict, List

import requests
from loguru import logger

_GMBD_URL = 'https://fundf10.eastmoney.com/FundArchivesDatas.aspx'
_F10_REFERER = 'https://fundf10.eastmoney.com/gmbd_{code}.html'
_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'
_TIMEOUT = 15

#: 表头文案 → 字段名。**按表头匹配而不是按列序号**：上游加一列（如"净资产变动率"是
#: 后加的）就会让序号整体错位，而按表头匹配时新增列只是被忽略。
_HEADER_MAP = {
    '日期': 'report_date',
    '期间申购（亿份）': 'subscribe_shares',
    '期间赎回（亿份）': 'redeem_shares',
    '期末总份额（亿份）': 'total_shares',
    '期末净资产（亿元）': 'net_assets',
    '净资产变动率': 'nav_change_rate',
}

_ROW_RE = re.compile(r'<tr>(.*?)</tr>', re.S)
_CELL_RE = re.compile(r'<t[dh][^>]*>(.*?)</t[dh]>', re.S)
_TAG_RE = re.compile(r'<[^>]+>')
_ISO_DATE_RE = re.compile(r'\d{4}-\d{2}-\d{2}')


def _text(html: str) -> str:
    return _TAG_RE.sub('', html).replace('&nbsp;', ' ').strip()


def _to_float(raw: str) -> float | None:
    cleaned = raw.replace('%', '').replace(',', '').strip()
    if not cleaned or cleaned in ('--', '-', '—'):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_scale_history(text: str) -> List[Dict[str, Any]]:
    """F10 `gmbd` 响应 → 行列表（按报告期降序，与上游一致）。

    缺表头或表头文案变更时返回 `[]` 并 warn —— **不猜列序**。猜错的后果是
    「申购」被读成「赎回」，方向反了且数值看起来完全正常。
    """
    rows = _ROW_RE.findall(text or '')
    if not rows:
        return []

    header: Dict[int, str] = {}
    out: List[Dict[str, Any]] = []
    for row in rows:
        cells = [_text(c) for c in _CELL_RE.findall(row)]
        if not cells:
            continue
        if not header:
            # 第一行是表头：按文案建列索引
            for idx, name in enumerate(cells):
                key = _HEADER_MAP.get(name)
                if key:
                    header[idx] = key
            if 'report_date' not in header.values():
                logger.warning(f'F10 gmbd 表头无法识别（可能已改版）：{cells}')
                return []
            continue
        item: Dict[str, Any] = {}
        for idx, key in header.items():
            if idx >= len(cells):
                continue
            value = cells[idx]
            item[key] = value if key == 'report_date' else _to_float(value)
        # F10 有些基金的表尾混着「说明：* 表示该日数据为…」这类脚注行，
        # 它的第一列不是日期。按日期格式过滤，而不是把它当一条报告期塞进库。
        raw_date = (item.get('report_date') or '').strip()
        if not _ISO_DATE_RE.fullmatch(raw_date):
            if raw_date:
                logger.debug(f'F10 gmbd 跳过非日期行：{raw_date[:40]}')
            continue
        out.append(item)
    return out


def fetch_scale_history(code: str, timeout: int = _TIMEOUT) -> List[Dict[str, Any]]:
    """取单只基金的季频规模/份额（一次请求给全史）。失败返回 `[]`（不抛，由调用方计数）。"""
    params = {'type': 'gmbd', 'code': code}
    try:
        resp = requests.get(
            _GMBD_URL,
            params=params,
            headers={'User-Agent': _UA, 'Referer': _F10_REFERER.format(code=code)},
            timeout=timeout,
        )
        resp.raise_for_status()
    except Exception as e:  # noqa: BLE001 - 单只失败由调用方计数，不打断整批
        logger.warning(f'F10 gmbd 取数失败 {code}: {e}')
        return []
    rows = parse_scale_history(resp.text)
    if not rows:
        logger.info(f'F10 gmbd 无规模数据 {code}（可能为新基金 / 未披露）')
    return rows


class ScaleHistoryAdapter:
    """把 :func:`fetch_scale_history` 包成 SyncJob 认的「数据源」形状（源 CNB #1941）。

    与 ``ManagerTenureAdapter`` 同一条理由：本 job **确实在抓天天基金 F10**，
    用 ``NullAdapter`` 会把 ``sync_logs.data_source`` 记成 ``'null'``——审计表上
    看不出数据来自哪里，与「抓不到也不编」的口径自相矛盾。
    """

    #: 上游页面结构版本：改动 :func:`parse_scale_history` 的解析假设时必须 +1
    #: （v1 = 2026-12-23 实测的 6 列表头：日期 / 期间申购 / 期间赎回 /
    #:  期末总份额 / 期末净资产 / 净资产变动率）
    PAGE_FORMAT = 'f10-gmbd-v1'

    def get_name(self) -> str:
        return 'tiantian_f10'

    def get_version(self) -> str:
        return self.PAGE_FORMAT

    @staticmethod
    def fetch_scale_history(code: str) -> List[Dict[str, Any]]:
        """取某只基金的季频规模/份额（``fetch_scale_history`` 的实例方法形态）。"""
        return fetch_scale_history(code)


__all__ = ['ScaleHistoryAdapter', 'parse_scale_history', 'fetch_scale_history']
