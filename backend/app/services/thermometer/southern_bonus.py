# -*- coding: utf-8 -*-
"""南方基金「红利温度计」数据源（纯 HTTP，无浏览器、无登录）。

## 逆向结论（2026-12-11 实测，脚本见 docs/features/thermometer-matrix.md）

- 页面：``https://wap.southernfund.com/new/#/micro/bonusThermometer/index``，
  实为独立 mini 应用，接口前缀 ``https://wap.southernfund.com/nffund/nfEStationNewWechat/``。
- ``OC065`` = ``QUERY_HISTORY_TEMP_INFO``：历史每日温度，``type`` 控制跨度
  （1=近1年/2=近3年/3=近5年/4、5=全部，2020-01 起；**页面默认 3，会少两年**）。
- ``NQ078`` = ``QUERY_BONUS_TEMPERATURE_INFO``：当前快照（温度/估值/拥挤度/情绪 +
  各持有期平均收益与胜率 + 区间说明 + 推荐基金）。
- 签名：``reqtoken = AES-128-CBC(reqrandom, key=iv=b"tkeynfjj08282016")``，
  PKCS7 填充后 base64；``reqrandom`` 为 16 位 ``[0-9A-Z]`` 随机串。
  用 ``cryptography`` 实现，无新增依赖（pyproject 已声明 >=46）。

## 口径边界（不写清就会被当成「通用温度接口」误用）

1. 这是**单指数**温度：``SPCLLHCP.SPI``（标普中国 A 股大盘红利低波 50），
   不是全市场温度，不能与「综合市场温度」相加或平均。
2. 上游只给温度结果，不给可复核的原始估值序列——口径不可反向验证，
   只能整体接受或整体不信（详见设计文档的「可比性」一节）。
3. 历史里的 ``index_num`` 是价格指数点位，不是全收益指数（页面文案提到的
   ``SPCLLHCT.SPI`` 是另一个代码），禁止混用。
4. 无鉴权但依赖前端硬编码密钥：上游改版即失效。失败一律抛
   :class:`SouthernBonusError`，**不得**静默返回 0/上次值（那会把「拿不到」
   伪装成「温度=0」）。
"""

from __future__ import annotations

import base64
import random
import string
from datetime import date, datetime
from typing import Any, Dict, List, Optional

import requests
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

API_PREFIX = 'https://wap.southernfund.com/nffund/nfEStationNewWechat/'
SIGN_KEY = b'tkeynfjj08282016'  # 前端硬编码密钥，同时用作 IV
SUCCESS_CODE = 'ETS-5BP0000'
INDEX_CODE = 'SPCLLHCP.SPI'
# 4/5 都是「全部（2020-01 起）」；默认取全量，回测口径才对得上参考文章
DEFAULT_PERIOD_TYPE = '4'
PERIOD_LABELS = {'1': '近1年', '2': '近3年', '3': '近5年', '4': '全部', '5': '全部'}
# 上游 5 档区间（NQ078.configInfoList），档名即 section_name
ZONE_LABELS = ('超低温', '低温', '中温', '高温', '超高温')
ZONE_RANGES = {'超低温': '0-20', '低温': '20-40', '中温': '40-60', '高温': '60-80', '超高温': '80-100'}

HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) '
        'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1'
    ),
    'Referer': 'https://wap.southernfund.com/new/',
    'Origin': 'https://wap.southernfund.com',
}


class SouthernBonusError(RuntimeError):
    """上游返回异常（HTTP 非 200 / 业务码非成功 / 缺关键字段）。"""


def _new_reqrandom() -> str:
    return ''.join(random.choices(string.digits + string.ascii_uppercase, k=16))


def sign(reqrandom: str) -> str:
    """按前端算法生成 reqtoken（AES-128-CBC + PKCS7 + base64）。"""
    raw = reqrandom.encode('utf-8')
    pad_len = 16 - len(raw) % 16
    encryptor = Cipher(algorithms.AES(SIGN_KEY), modes.CBC(SIGN_KEY)).encryptor()
    return base64.b64encode(encryptor.update(raw + bytes([pad_len]) * pad_len) + encryptor.finalize()).decode('ascii')


def _call(function: str, extra: Optional[Dict[str, str]] = None, timeout: int = 30) -> Dict[str, Any]:
    reqrandom = _new_reqrandom()
    payload: Dict[str, str] = {
        'function': function,
        'reqrandom': reqrandom,
        'reqtoken': sign(reqrandom),
        'platform': 'mweb',
        'channel': 'mweb',
        'clientversion': '77210',
        'devicetype': '',
        'udid': '',
        'uuid': '',
        'aid': '9W6YVNWAW5KJDOYR',
        'pn': 'bonusThermometer/Index',
    }
    if extra:
        payload.update(extra)
    try:
        resp = requests.post(API_PREFIX + function, data=payload, headers=HEADERS, timeout=timeout)
        resp.raise_for_status()
        body = resp.json()
    except Exception as exc:  # noqa: BLE001 - 网络/解析异常统一转成领域异常
        raise SouthernBonusError(f'{function} 请求失败: {exc}') from exc

    if body.get('code') != SUCCESS_CODE:
        raise SouthernBonusError(f'{function} 业务码异常: {body.get("code")} {body.get("message")}')
    return body


def parse_trade_date(raw: Any) -> Optional[date]:
    """上游日期形如 ``20261210``（8 位），也见过带横线形态，统一归一。"""
    text = str(raw or '').strip()
    if not text:
        return None
    for fmt in ('%Y%m%d', '%Y-%m-%d'):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def fetch_snapshot(timeout: int = 30) -> Dict[str, Any]:
    """当前温度快照（NQ078.data）。"""
    data = _call('NQ078', timeout=timeout).get('data')
    if not isinstance(data, dict) or data.get('temperature_num') is None:
        raise SouthernBonusError('NQ078 未返回温度快照（接口形态可能已变更）')
    return data


def fetch_history(period_type: str = DEFAULT_PERIOD_TYPE, index_code: str = INDEX_CODE) -> List[Dict[str, Any]]:
    """历史每日温度（OC065.historyTemperature），按日期升序返回。"""
    body = _call('OC065', extra={'type': str(period_type), 'index_code': index_code})
    rows = body.get('historyTemperature') or []
    if not rows:
        raise SouthernBonusError('OC065 未返回历史温度（接口形态可能已变更）')
    normalized = []
    for row in rows:
        trade_date = parse_trade_date(row.get('trade_date'))
        if trade_date is None or row.get('temperature_num') is None:
            continue
        normalized.append(
            {
                'trade_date': trade_date,
                'temperature_num': float(row['temperature_num']),
                'section_name': row.get('section_name') or '',
                'index_num': row.get('index_num'),
            }
        )
    normalized.sort(key=lambda r: r['trade_date'])
    if not normalized:
        raise SouthernBonusError('OC065 无可用温度行（日期或温度字段缺失）')
    return normalized


def snapshot_value(snapshot: Dict[str, Any]) -> Optional[float]:
    """快照温度（float）；取不到就 None，由调用方标 stale。"""
    try:
        return float(snapshot['temperature_num'])
    except (KeyError, TypeError, ValueError):
        return None


def snapshot_zone(snapshot: Dict[str, Any]) -> str:
    """快照档位。优先上游 section_name 同义档名，其次按温度数值映射。"""
    raw = str(snapshot.get('section_name') or '').strip()
    if raw in ZONE_RANGES:
        return raw
    value = snapshot_value(snapshot)
    if value is None:
        return ''
    return zone_of(value)


def zone_of(value: Optional[float]) -> str:
    """0-100 温度 → 五档区间名（与上游 NQ078.configInfoList 同阈值）。"""
    if value is None:
        return ''
    if value < 20:
        return '超低温'
    if value < 40:
        return '低温'
    if value < 60:
        return '中温'
    if value < 80:
        return '高温'
    return '超高温'


def zone_range(label: str) -> str:
    return ZONE_RANGES.get(label, '')


#: 上游持有期代号 → 展示文案（实测：1_year / 2_year / 3_year）
PERIOD_TEXT = {'1_year': '1年', '2_year': '2年', '3_year': '3年'}


def snapshot_backtest(snapshot: Dict[str, Any]) -> List[Dict[str, Any]]:
    """各持有期历史测算：平均收益 / 胜率（上游 periodBackInfoList）。

    这是本温度计**唯一可证伪的部分**：它把「温度」翻译成「历史上同一档位
    买入并持有 N 年的平均结果」。数值字段原样保留（上游已给字符串数字），
    只补一个 ``period_label`` 供展示——上游代号 ``1_year`` 不该出现在界面上。
    """
    rows = snapshot.get('periodBackInfoList') or []
    result = []
    for row in rows:
        if not isinstance(row, dict) or row.get('period') is None:
            continue
        period = str(row.get('period'))
        result.append(
            {
                'period': period,
                'period_label': PERIOD_TEXT.get(period, period),
                'avg_return': row.get('avg_return'),
                'win_rate': row.get('win_rate'),
            }
        )
    return result


#: 三维分解字段（上游是字符串数字，落地前归一为 float，避免前端拿到 '93' 当数字用）
_BREAKDOWN_FIELDS = {'valuation': 'valuation_num', 'crowding': 'crowding_num', 'sentiment': 'sentiment_num'}


def _to_number(raw: Any) -> Optional[float]:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def snapshot_breakdown(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """三维分解（估值 / 拥挤度 / 情绪），温度 = 三者的上游合成结果。"""
    return {key: _to_number(snapshot.get(field)) for key, field in _BREAKDOWN_FIELDS.items()}


def zone_description(snapshot: Dict[str, Any]) -> str:
    """当前档位对应的上游提示文案（configInfoList.temperature_describe）。"""
    ttype = str(snapshot.get('temperature_type') or '')
    for item in snapshot.get('configInfoList') or []:
        if str(item.get('temperature_type')) == ttype:
            return str(item.get('temperature_describe') or '')
    return ''


def build_records(
    snapshot: Dict[str, Any],
    history: Optional[List[Dict[str, Any]]] = None,
    collected_at: Any = None,
) -> List[Dict[str, Any]]:
    """把快照（+可选历史）翻成 job 的统一记录格式（纯函数，便于单测）。

    三类记录：
      - ``single``：当日温度（落 ``MarketSingleValue``，供矩阵卡取值）
      - ``composite``：三维分解 + 区间回测（落 ``MarketComposite``，供详情面板）
      - ``single_history``：历史序列（批量回填，走 history_store 幂等写）

    ``collected_at`` 一律取**上游交易日**：红利数据比采集日晚 1 个交易日，
    用采集日会让「今天的温度」指向昨天的数据，历史序列出现重影。
    """
    trade_date = parse_trade_date(snapshot.get('trade_date')) or collected_at
    value = snapshot_value(snapshot)
    if value is None:
        raise SouthernBonusError('快照温度为空')
    zone = snapshot_zone(snapshot)

    records: List[Dict[str, Any]] = [
        {
            'kind': 'single',
            'source': 'southern_bonus',
            'name': '红利温度',
            'value': value,
            'label': zone,
            'unit': '°',
            'collected_at': trade_date,
            'stale': False,
        },
        {
            'kind': 'composite',
            'source': 'southern_bonus_detail',
            'data': {
                'trade_date': trade_date.isoformat() if hasattr(trade_date, 'isoformat') else str(trade_date),
                'zone': zone,
                'zone_range': zone_range(zone),
                'zone_note': zone_description(snapshot),
                'breakdown': snapshot_breakdown(snapshot),
                'backtest': snapshot_backtest(snapshot),
            },
            'collected_at': trade_date,
            'stale': False,
        },
    ]
    for row in history or []:
        records.append(
            {
                'kind': 'single_history',
                'source': 'southern_bonus',
                'name': '红利温度',
                'value': row['temperature_num'],
                'label': row['section_name'],
                'unit': '°',
                'collected_at': row['trade_date'],
                'stale': False,
            }
        )
    return records


#: 首次回填判据：库里少于这么多天才拉全量历史（之后靠每日快照增量）
BACKFILL_THRESHOLD_DAYS = 200


def collect_records(db, records: List[Dict[str, Any]], errors: List[Dict[str, Any]], collected_at: Any = None) -> None:
    """job 侧的取数编排（快照 + 按需历史 + 统一记录），把「回填策略」留在本源内。

    放在这里而不是 ``jobs.py``：``jobs.py`` 是体量冻结文件（guard_service_size），
    「这个源要不要回填历史」本来就是该源自己的取数策略，不是通用编排。
    """
    from loguru import logger

    from app.services.thermometer import registry

    try:
        snapshot = fetch_snapshot()
    except Exception as exc:  # noqa: BLE001
        logger.error(f'红利温度计异常: {exc}')
        errors.append({'source': 'southern_bonus', 'error': str(exc)})
        return

    existing = registry.count_series(db, 'southern_bonus', '红利温度')
    history: List[Dict[str, Any]] = []
    if existing < BACKFILL_THRESHOLD_DAYS:
        try:
            history = fetch_history()
        except Exception as exc:  # noqa: BLE001
            # 历史回填失败不该拖垮「今天的温度」：快照已到手，先落当日，历史下次再补。
            logger.warning(f'红利温度历史回填失败（当日快照仍会落库）: {exc}')
            errors.append({'source': 'southern_bonus_history', 'error': str(exc)})
    try:
        records.extend(build_records(snapshot, history, collected_at))
    except Exception as exc:  # noqa: BLE001
        logger.error(f'红利温度记录构造失败: {exc}')
        errors.append({'source': 'southern_bonus', 'error': str(exc)})
        return
    if history:
        logger.info(f'红利温度历史回填 {len(history)} 条（原有 {existing} 条）')
