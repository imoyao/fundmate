# -*- coding: utf-8 -*-
"""中欧财富 / qiangungun「投资指南」数据抓取器（guide 系列接口）。

三个公开接口（POST JSON，**空参 `{}`** 即可，零鉴权，实测 2026-12-16）：

- ``POST /v1/guide/worthInvesting``    本周值得投行业（5 个，含 ``totalScore`` 0-100）
- ``POST /v1/guide/queryIndustryParam`` 行业/指数分档规则（分 → 建议 + 投入比例）
- ``POST /v1/guide/latestSignal``      本周市场信号（周度观点文本 + 起止交易日）

**语义纪律（重要）**：``totalScore`` 是**投资价值分**（分高=相对更值得投，
``queryIndustryParam`` 明写 85-100=推荐/加倍投入），**不是估值温度**
（温度计是「数值高=贵/热」）。因此本抓取器原样返回分数，不做 ``100 - score``
反转、不贴通用温度档——落库后以「行业投资分」名义展示，配上游七档文案，
避免把「值得投」误读成「温度高」。消费侧若要做温度语义须另立口径并实证。

依赖方向：本模块属 adapters 层叶子，复用 :class:`BaseFetcher`（不反向依赖
thermometer 家族），由 thermometer/jobs.py 组合调用。
"""

from typing import Any, Dict, List, Optional

from loguru import logger

from app.core.coerce import to_float_or_none as _to_float
from app.services.adapters.fetcher_base import BaseFetcher

BASE_URL = 'https://mobile.qiangungun.com'
API_WORTH_INVESTING = BASE_URL + '/v1/guide/worthInvesting'
API_INDUSTRY_PARAM = BASE_URL + '/v1/guide/queryIndustryParam'
API_LATEST_SIGNAL = BASE_URL + '/v1/guide/latestSignal'


def _clean(v: Any) -> Optional[str]:
    """去 CRLF / 首尾空白；空返回 None（不用空串占位）。"""
    if not v:
        return None
    s = str(v).replace('\r', ' ').replace('\n', ' ').strip()
    return s or None


class QiangungunGuideFetcher(BaseFetcher):
    """qiangungun 投资指南接口抓取器（行业投资分 / 分档规则 / 周度信号）。"""

    source = 'qiangungun_guide'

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
            logger.warning(f'qiangungun guide 请求失败 {url}: {e}')
            return None
        if str(payload.get('code')) != '000000':
            logger.warning(f'qiangungun guide 失败码 {payload.get("code")} @ {url}')
            return None
        data = payload.get('data')
        return data if isinstance(data, dict) else None

    def fetch(self) -> Optional[Dict[str, Any]]:
        """BaseFetcher 契约：主载荷=行业投资分列表包装，失败 None。"""
        rows = self.fetch_industry_scores()
        return {'rows': rows} if rows else None

    def fetch_industry_scores(self) -> List[Dict[str, Any]]:
        """本周值得投行业 → ``[{name, score, advice, operation, ...}]``。

        ``thisWeekIndustry`` + ``otherIndustry`` 合起来是完整行业集；每条取
        ``industryViewVo`` 的 ``totalScore``（投资价值分）与七档建议文案。
        ``totalScore`` 无法解析（``'--'`` / 空）的行跳过——不拿 0 冒充。
        """
        data = self._post(API_WORTH_INVESTING)
        if not data:
            return []
        out: List[Dict[str, Any]] = []
        seen = set()
        for key in ('thisWeekIndustry', 'otherIndustry'):
            for item in data.get(key) or []:
                vo = item.get('industryViewVo') or {}
                name = _clean(vo.get('industryName'))
                score = _to_float(vo.get('totalScore'))
                if not name or score is None or name in seen:
                    continue
                seen.add(name)
                out.append(
                    {
                        'name': name,
                        'score': score,
                        'advice': _clean(vo.get('investmentAdvice')),
                        'operation': _clean(vo.get('recommendedOperation')),
                        'valuation_multiple': _to_float(vo.get('valuationMultiple')),
                        'rise_fall_type': vo.get('riseAndFallType'),
                        'tags': list(vo.get('tagList') or []),
                        'product_id': _clean(vo.get('productId')) or _clean(item.get('productId')),
                        'product_name': _clean(vo.get('productName')) or _clean(item.get('productName')),
                        'industry_view': _clean(vo.get('issueIndustryView')),
                    }
                )
        return out

    def fetch_industry_param(self) -> Dict[str, Any]:
        """分档规则：``{'industry': [...], 'index': [...]}``，取不到返回空字典。

        行业七档（0-19 谨慎 … 85-100 推荐）用于把 ``totalScore`` 翻译成建议文案；
        指数五维（政策/基本面/估值/交易热度/涨幅空间）作为解释性留档。
        """
        data = self._post(API_INDUSTRY_PARAM)
        if not data:
            return {}
        return {
            'industry': list(data.get('industryParamVoList') or []),
            'index': list(data.get('indexParamVoList') or []),
        }

    def fetch_latest_signal(self) -> Dict[str, Any]:
        """本周市场信号（周度观点文本），取不到返回空字典。"""
        data = self._post(API_LATEST_SIGNAL)
        if not data:
            return {}
        return {
            'departure_date': _clean(data.get('departureDate')),
            'current_work_day': _clean(data.get('currentWorkDay')),
            'end_date': _clean(data.get('endDate')),
            'title': _clean(data.get('title')),
            'abstract': _clean(data.get('abstractDesc')),
            'synthesize_view': _clean(data.get('issueSynthesizeView')),
        }
