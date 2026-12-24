# -*- coding: utf-8 -*-
"""中欧财富（qiangungun）「股债性价比打分」抓取器。

公开接口（POST 空 JSON `{}`，零鉴权，实测 2026-12-20）：

- ``POST /v1/stockBondRatio/content``           当前打分 + 档位规则 + 战略仓位
- ``POST /v1/stockBondRatio/historicalTrend``   周度打分序列

**语义纪律（重要）**：``source`` 字段是**股债性价比投资分**（0-100，分高=相对
更值得配置股票资产），**不是估值温度**（温度是「数值高=贵/热」）。档位
``starLevelVoList`` 明写 80-100=高配股票、0-20=低配股票。因此本抓取器原样
返回分数与上游档位文案，不做 ``100 - score`` 反转、不贴通用温度档色标，
落库后以「股债性价比分」名义展示，避免把「值得配股」误读成「温度高」。

**平台归属**：``qiangungun`` 是中欧财富自营投顾平台（qiangungun.com，
「水滴投顾」），与雪球旗下蛋卷（``DANJUAN``，code 形态 CSIxxxx）是两个
不同平台。本模块只接前者。

依赖方向：本模块属 adapters 层叶子，复用 :class:`BaseFetcher`（不反向依赖
thermometer 家族），由 thermometer/jobs.py 组合调用。
"""

from datetime import date
from typing import Any, Dict, List, Optional

from loguru import logger

from app.core.coerce import to_float_or_none as _to_float
from app.services.adapters.fetcher_base import BaseFetcher

BASE_URL = 'https://mobile.qiangungun.com'
API_CONTENT = BASE_URL + '/v1/stockBondRatio/content'
API_HISTORY = BASE_URL + '/v1/stockBondRatio/historicalTrend'


def _clean(v: Any) -> Optional[str]:
    """去 CRLF / 首尾空白；空返回 None（不用空串占位）。"""
    if not v:
        return None
    s = str(v).replace('\r', ' ').replace('\n', ' ').strip()
    return s or None


def _parse_compact_date(v: Any) -> Optional[date]:
    """``YYYYMMDD`` → ``date``；其它形态返回 None（不猜）。"""
    s = str(v or '').strip()
    if len(s) == 8 and s.isdigit():
        try:
            return date(int(s[:4]), int(s[4:6]), int(s[6:8]))
        except ValueError:
            return None
    return None


class QiangungunStockBondFetcher(BaseFetcher):
    """中欧财富股债性价比打分抓取器（当前打分 / 档位规则 / 周度序列）。"""

    source = 'qiangungun_stockbond'

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.session.headers.update(
            {
                'Origin': 'https://galaxy.qiangungun.com',
                'Content-Type': 'application/json',
            }
        )

    def _post(self, url: str) -> Optional[dict]:
        """POST 空 JSON；信封 ``code != '000000'`` 视为失败（返回 None）。"""
        try:
            resp = self.session.post(url, json={}, timeout=self.timeout)
            resp.raise_for_status()
            payload = resp.json()
        except Exception as e:  # noqa: BLE001 - 外部源失败一律降级，不阻断温度计主链路
            logger.warning(f'qiangungun stockbond 请求失败 {url}: {e}')
            return None
        if str(payload.get('code')) != '000000':
            logger.warning(f'qiangungun stockbond 失败码 {payload.get("code")} @ {url}')
            return None
        data = payload.get('data')
        # historicalTrend 的 data 是 dict（含 list），detail 的 data 也是 dict
        return data if isinstance(data, dict) else None

    def fetch(self) -> Optional[Dict[str, Any]]:
        """BaseFetcher 契约：主载荷=当前打分包装，失败 None。"""
        detail = self.fetch_detail()
        return detail or None

    def fetch_detail(self) -> Dict[str, Any]:
        """当前打分 + 档位规则 + 战略仓位 → canonical dict，取不到返回空字典。

        关键字段：
        - ``score``：当前股债性价比投资分（``source`` 字段，0-100）；
        - ``data_date``：上游业务日期（``latestDate``，**周度**，是数据真实日期，
          不是采集当天——新鲜度判断与前端「更新时间」都用它）；
        - ``level``：命中的档位描述（按 score 落 ``starLevelVoList`` 区间）；
        - ``advice`` / ``steady_recommend`` / ``adv_recommend``：档位三档文案；
        - ``strategy`` / ``signal_guide``：上游综合策略与信号提示。
        """
        data = self._post(API_CONTENT)
        if not data:
            return {}
        score = _to_float(data.get('source'))
        if score is None:
            return {}
        data_date = _parse_compact_date(data.get('latestDate'))
        if data_date is None:
            logger.warning(f'qiangungun stockbond 业务日期无法解析：{data.get("latestDate")!r}')
            return {}

        level, advice, steady, adv = self._match_level(score, data.get('starLevelVoList') or [])
        return {
            'score': score,
            'data_date': data_date,
            'trend': _clean(data.get('trend')),
            'week_score': _to_float(data.get('latestWeekScore')),
            'month_score': _to_float(data.get('latestMonthScore')),
            'quarter_score': _to_float(data.get('latestThreeMonthScore')),
            'year_score': _to_float(data.get('latestYearScore')),
            'level': level,
            'advice': advice,
            'steady_recommend': steady,
            'adv_recommend': adv,
            'strategy': _clean(data.get('investmentStrategy')),
            'signal_guide': _clean(data.get('signalGuide')),
            'star_levels': list(data.get('starLevelVoList') or []),
            'strategic_positions': list(data.get('strategicPositions') or []),
        }

    @staticmethod
    def _match_level(score: float, levels: List[dict]) -> tuple:
        """按 score 落在哪个 ``[minScore, maxScore]`` 区间取档位文案。"""
        for lv in levels:
            lo = _to_float(lv.get('minScore'))
            hi = _to_float(lv.get('maxScore'))
            if lo is not None and hi is not None and lo <= score < hi:
                return (
                    _clean(lv.get('desc')),
                    _clean(lv.get('advise')),
                    _clean(lv.get('steadyRecommend')),
                    _clean(lv.get('advRecommend')),
                )
        return None, None, None, None

    def fetch_history(self) -> List[Dict[str, Any]]:
        """周度打分序列 → ``[{data_date: date, score: float}]``，取不到返回空列表。"""
        data = self._post(API_HISTORY)
        if not data:
            return []
        out: List[Dict[str, Any]] = []
        for item in data.get('historicalTrendVoList') or []:
            d = _parse_compact_date(item.get('dataDate'))
            score = _to_float(item.get('score'))
            if d is not None and score is not None:
                out.append({'data_date': d, 'score': score})
        return out
