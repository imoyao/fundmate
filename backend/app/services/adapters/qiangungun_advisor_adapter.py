# -*- coding: utf-8 -*-
"""蛋卷 / qiangungun（中欧财富等机构上架的投顾组合）数据适配器（#1392 Ports）。

数据源为 ``mobile.qiangungun.com`` 的公开 H5 接口（POST JSON，空参或单 ID，
零鉴权），实测 2026-12-16：

- ``POST /v2/product/detail``                 概览 + 区间收益 + 持仓成分 + 风险指标
  （入参 ``{"productId": "<10位组合ID>"}``；用 ``fofId`` 会报「请求参数无效」，
  因为详情接口认的是产品维度 ID，本适配器的 ``code`` 即该 10 位 ID）
- ``POST /v1/fof/queryFofNav``                净值序列（入参 ``productId``）
- ``POST /v1/product/queryFofRebalanceInfo``  当前调仓目标占比（入参 ``fofId``）
- ``POST /v1/allStar/historyDepart``          历史调仓（入参 ``productId``，返回
  ``totalItem`` + ``vos`` 期次列表；每期 detail 另取，见下）

**字段口径（与天天/好买对齐，避免各平台各写一套）**：

- 区间收益：``dailyRate/latestWeekRate/latestMonthRate/latestQuarterRate/
  latestHalfYearRate/latestYearRate/currentYearRate/latestTwoYearRate/
  latestThreeYearRate/totalRate`` → canonical 的 ``return_1d/1w/1m/1q/6m/1y/ytd/
  2y/3y/since_incep``；单位均为**百分数字符串**（如 ``83.96`` = 83.96%），
  直接 ``to_float``，不除 100。
- 风险指标：``fofRiskIndexList`` 取 ``indexIntervalName == 'total'``（成立以来）
  那一组，与天天 ``MAXRETRA_LN`` / 好买 ``range=CL`` 同口径；``lastYear``
  （近一年）那组只进 ``extra``，避免两个口径混进同一列。
- 业绩基准名称 ``standardDesc`` 落到 canonical 的 ``benchmark``：该列此前
  **无写者**（见 models 注释，天天接口只给基准收益数值不给名称），qiangungun
  正好提供了名称；读者是详情页业绩表现表（``advisor_profile`` / 前端
  ``AdvisorProfileResult.benchmark``），符合「新写者当场指定读者」。
- 成立日 ``fofPublish``（紧凑 ``YYYYMMDD``）与净值日 ``navDate`` 由本文件转 ISO，
  落库层只做 ISO → date（与好买同型）。
- 持仓 ``subProductList[].fundId`` 是**六位基金代码**（如 ``002980``），
  ``productId`` 是平台内部产品号；canonical 的 ``fund_code`` 要前者。
- 调仓：``historyDepart`` 给期次（含 ``beginDate/endDate/summary/marketView``），
  逐期明细需再打 ``departDetail``（入参 ``id``）——但后者**只给市场观点文本，
  不给基金级前后占比**，故本适配器把「基金级调仓」留在
  ``queryFofRebalanceInfo`` 的当前目标快照（落为一条 ``adjust_date = None``
  的记录？否——无日期不能落调仓表）。**结论：本平台无官方历史调仓明细，
  ``fetch_rebalances` 返回 ``[]``，调仓区块降级空态**；历史期次与市场观点
  进 ``extra`` 留痕（用户可见于组合档案的原始字段），不伪造调仓行。

健壮性约定：``requests.Session`` 复用 + 模块级节流 + 指数退避重试，
任一数据面失败返回空集合，由上层记 skipped，不炸整个 job。
"""

import json
import threading
import time
from typing import Any, Dict, List, Optional

import requests
from loguru import logger

from app.core.coerce import to_float_or_none as _to_float
from app.services.adapters.advisor_source import (
    EXTRA_KEY,
    AdvisorPortfolioSource,
    register_advisor_source,
)

BASE_URL = 'https://mobile.qiangungun.com'
API_DETAIL = BASE_URL + '/v2/product/detail'
API_NAV = BASE_URL + '/v1/fof/queryFofNav'
API_REBALANCE = BASE_URL + '/v1/product/queryFofRebalanceInfo'
API_HISTORY = BASE_URL + '/v1/allStar/historyDepart'

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15',
    'Origin': 'https://galaxy.qiangungun.com',
    'Content-Type': 'application/json',
}

REQUEST_INTERVAL = 1.0
MAX_RETRIES = 3
RETRY_BACKOFF = (2, 4, 8)
TIMEOUT = 20

_throttle_lock = threading.Lock()
_last_request_ts = 0.0

#: detail 字段 → canonical 列（百分数字符串，直接 to_float）。
RATE_TO_INTERVAL = {
    'dailyRate': 'return_1d',
    'latestWeekRate': 'return_1w',
    'latestMonthRate': 'return_1m',
    'latestQuarterRate': 'return_1q',
    'latestHalfYearRate': 'return_6m',
    'latestYearRate': 'return_1y',
    'currentYearRate': 'return_ytd',
    'latestTwoYearRate': 'return_2y',
    'latestThreeYearRate': 'return_3y',
    'totalRate': 'return_since_incep',
    'historyYearWaveRate': 'volatility',  # 近一年波动率（与天天/好买 CL 口径不同，见下）
}

#: 风险指标 canonical 列 ← fofRiskIndexList[total].fofRiskIndexInfoVo 字段。
#: 用 total（成立以来）而非 lastYear，口径对齐天天 LN / 好买 CL。
RISK_TO_FIELD = {
    'drawdown': 'max_drawdown',
    'waveRate': 'volatility',
    'sharpeRatio': 'sharpe_ratio',
}


def _to_iso_date(v: Any) -> Optional[str]:
    """``YYYYMMDD`` → ``YYYY-MM-DD``；已是 ISO 则原样返回；解析不了 None（不猜）。"""
    if v in (None, ''):
        return None
    s = str(v).strip()
    if len(s) == 8 and s.isdigit():
        return f'{s[0:4]}-{s[4:6]}-{s[6:8]}'
    return s or None


def _clean_text(v: Any) -> Optional[str]:
    """去掉 H5 文案里的 CRLF / 首尾空白；空串返回 None。"""
    if not v:
        return None
    s = str(v).replace('\r', ' ').replace('\n', ' ').strip()
    return s or None


@register_advisor_source
class QiangungunAdvisorAdapter(AdvisorPortfolioSource):
    """蛋卷 / qiangungun 投顾组合数据源（公开 H5 接口，零鉴权）。"""

    platform = 'QIANGUNGUN'
    #: 历史调仓只有期次级市场观点、无基金级前后占比，不伪造调仓行
    has_official_rebalances = False
    derive_rebalances_from_snapshots = False

    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.logger = logger.bind(adapter='qiangungun_advisor')

    def get_name(self) -> str:
        return 'qiangungun_advisor'

    def get_version(self) -> str:
        return 'v1'

    # ── HTTP ──

    @staticmethod
    def _throttle() -> None:
        global _last_request_ts
        with _throttle_lock:
            wait = REQUEST_INTERVAL - (time.time() - _last_request_ts)
            if wait > 0:
                time.sleep(wait)
            _last_request_ts = time.time()

    def _post(self, url: str, payload: dict) -> Optional[dict]:
        """POST JSON；信封 ``code != '000000'`` 视为失败（返回 None）。"""
        for attempt in range(MAX_RETRIES):
            self._throttle()
            try:
                resp = self.session.post(url, json=payload, timeout=TIMEOUT)
                if resp.status_code == 200:
                    body = resp.json()
                    if str(body.get('code')) == '000000':
                        return body.get('data') if isinstance(body.get('data'), dict) else None
                    self.logger.warning(f'接口失败码 {body.get("code")} {body.get("realMsg")} @ {url}')
                    return None
                self.logger.warning(f'HTTP {resp.status_code} {url}（第 {attempt + 1}/{MAX_RETRIES} 次）')
            except (requests.RequestException, ValueError) as e:
                self.logger.warning(f'请求异常 {url}: {e}（第 {attempt + 1}/{MAX_RETRIES} 次）')
            if attempt < MAX_RETRIES - 1:
                time.sleep(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)])
        return None

    # ── 数据面 ──

    def fetch_overview(self, code: str) -> Dict[str, Any]:
        """概览 + 区间收益 + 风险指标 + 基准名称（canonical）。

        一次 ``/v2/product/detail`` 拿全；净值日 ``navDate`` 从详情取，
        最新净值数值另走 :meth:`fetch_nav_history`（详情不返回 nav 数值）。
        """
        detail = self._post(API_DETAIL, {'productId': code})
        if not detail:
            return {}
        out: Dict[str, Any] = {
            'name': _clean_text(detail.get('fofName')),
            'risk_level': _clean_text(detail.get('riskDesc')),
            'estab_date': _to_iso_date(detail.get('fofPublish')),
            'nav_date': _to_iso_date(detail.get('navDate')),
            'strategy_desc': _clean_text(detail.get('strategyConcept')),
            'strategy_summary': _clean_text(detail.get('recommendDesc')),
            'benchmark': _clean_text(detail.get('standardDesc')),
            'source_url': (
                'https://galaxy.qiangungun.com/galaxy/share-react/build/index.html'
                f'#/product/fof/dynamic/{code}'
            ),
        }
        for src_key, col in RATE_TO_INTERVAL.items():
            value = _to_float(detail.get(src_key))
            if value is not None:
                out[col] = value

        # 风险指标：total（成立以来）组；lastYear 组留 extra 不混列
        extra: Dict[str, Any] = {}
        for group in detail.get('fofRiskIndexList') or []:
            interval = str(group.get('indexIntervalName') or '')
            info = group.get('fofRiskIndexInfoVo') or {}
            if interval == 'total':
                for src_key, col in RISK_TO_FIELD.items():
                    value = _to_float(info.get(src_key))
                    if value is not None:
                        out[col] = value
            else:
                extra[f'risk_{interval}'] = {
                    col: _to_float(info.get(src_key)) for src_key, col in RISK_TO_FIELD.items()
                }
        # 平台特有字段留档（canonical 未覆盖）：机构、费率、年度收益、目标比例等
        extra.update(
            {
                'org_name_raw': _clean_text(detail.get('strategyProvider')),
                'risk_name': detail.get('riskName'),
                'fund_type_desc': detail.get('fundTypeDesc'),
                'year_rates': detail.get('yearRateList') or [],
                'asset_allocation': detail.get('pieChartDataList') or [],
                'rebalance_target': (detail.get('fundRebalanceInfo') or {}).get('fundRebalanceList') or [],
                'suggest_holding_day': detail.get('suggestHoldingDay'),
                'publish_times': detail.get('publishTimes'),
            }
        )
        out[EXTRA_KEY] = extra
        return out

    def fetch_holdings(self, code: str) -> Dict[str, Any]:
        """当前基金级持仓快照（``subProductList``，21 只成分基金）。"""
        detail = self._post(API_DETAIL, {'productId': code})
        if not detail:
            return {'as_of_date': None, 'funds': []}
        funds: List[dict] = []
        for f in detail.get('subProductList') or []:
            fund_code = str(f.get('fundId') or '').strip()
            if not fund_code:
                continue
            funds.append(
                {
                    'fund_code': fund_code,
                    'fund_name': _clean_text(f.get('productName')),
                    'pre_ratio': None,  # 当前快照无调仓前占比
                    'after_ratio': _to_float(f.get('ratio')),
                    'op_code': None,
                    'op_name': None,
                }
            )
        return {'as_of_date': _to_iso_date(detail.get('navDate')), 'funds': funds}

    def fetch_industries(self, code: str) -> List[Dict[str, Any]]:
        """资产类别配置（``pieChartDataList``：股票类 / 现金类）。

        与好买同型：给的是资产大类而非申万行业，Port 的 ``industry_name``
        足以承载；消费侧看 ``source`` 区分口径。
        """
        detail = self._post(API_DETAIL, {'productId': code})
        if not detail:
            return []
        out = []
        for row in detail.get('pieChartDataList') or []:
            name = _clean_text(row.get('assetTypeDesc'))
            if not name:
                continue
            out.append({'industry_name': name, 'ratio': _to_float(row.get('ratio'))})
        return out

    def fetch_rebalances(self, code: str) -> List[Dict[str, Any]]:
        """qiangungun 无基金级历史调仓明细——返回 ``[]``（Port 约定的空数据面）。

        ``historyDepart`` 只给期次与市场观点文本，``departDetail`` 也不给
        基金级前后占比；把观点文本伪造成调仓行会污染调仓表，故不接。
        """
        return []

    def fetch_nav_history(self, code: str) -> List[Dict[str, Any]]:
        """全量净值序列（``queryFofNav``，按日期升序）。

        语义：平台**有**该数据面，调不通时返回 ``[]`` 会被上层读成「无净值」，
        故失败抛错（与 Port 契约一致）。日期 ``YYYYMMDD`` → ISO。
        """
        data = self._post(API_NAV, {'productId': code})
        if data is None:
            raise RuntimeError(f'qiangungun 净值接口调用失败: {code}')
        out = []
        for row in data.get('list') or []:
            nav_date = _to_iso_date(row.get('navDate'))
            nav = _to_float(row.get('nav'))
            if nav_date and nav is not None:
                out.append({'nav_date': nav_date, 'nav': nav})
        out.sort(key=lambda r: r['nav_date'])
        return out
