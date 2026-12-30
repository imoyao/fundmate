# -*- coding: utf-8 -*-
"""基金池优选榜单外部源（fundfof.com 第三方榜单快照，2026-12 产品决策）。

## 数据地基（先读这段，再改代码）

**谁的数据**：两个免鉴权公开端点，实测均 200：

- `GET https://www.fundfof.com/api/fund-rankings/all`（约 24KB）返回
  ``{"success": true, "data": {board_key: {title, description, funds}}}``，13 个 board_key：
  recovery / aggressive / excess / defensive / sentiment / newhigh / rebalance / highfall /
  upi / hk_stock / overseas_qdii / rolling_upi / stepwise_rising。
  实测当期 ``defensive.funds=[]``（空榜合法，不是抓取失败）。
- `GET https://www.fundfof.com/api/fund-rankings/langya`（约 1KB）返回
  ``{"success": true, "data": [行...]}``——**顶层数组**，不是 ``{title, funds}``。
  这是「基金琅琊榜」的多榜交叉计数（count + ranking_names），all 接口**不返回**它；
  视觉稿默认榜就是它，故独立拉一次并合并为 key=``langya``、排在返回列表首位。

两次请求共享 enabled 开关、UA 与超时；任一失败都静默降级且**互不影响**（langya 挂了
主 13 榜照常返回，all 挂了也不丢弃已拿到的 langya）。

**为什么借数据、只存快照**：产品不为探市页抓全市场历史净值（请求量、存储、13 套口径对齐
的成本都过高），只取第三方**已经算好**的榜单结果，每天落一次快照。口径解释权在上游，
我们不重算，也不把别家的数值当自己的派生指标。

**payload 原样语义**：单行字段全集见源端；其中 ``yield_value`` 在不同榜分别是收益、
新高天数、情绪值、UPI……同名不同义。本模块**只做结构解析，不做数值换算、不抽公共数值列**；
跨榜排序/统一染色一律禁止，由前端按 board_key 解释 `payload`。

**降级**：上游不可达 / 结构变化 / 开关关停 ⇒ 返回空列表，job 不写库；读侧按最新 as_of
判 stale，无快照返回空榜，绝不造数。**不重试轰炸**（外部源礼貌约定），不改变旧快照。

**什么时候换源自实现**：①上游加鉴权 / 改结构 / 限流封禁，或合规要求停止使用未授权源；
②我们有足够自有净值覆盖，且产品要自定义榜单口径。切换目标见
:func:`fetch_from_eastmoney_fallback`（东财开放式基金排行，偏收益维度）或自研计算路径；
切换时必须保留 (board_key, fund_code, as_of) 幂等键与「payload 原样、不跨榜混算」契约。

⚠️ 本接口是对方自家服务、未授权使用，对方随时可改结构或限制访问；这里只做低频单次拉取，
不绕过任何鉴权。开关 ``FUND_LEADERBOARD_ENABLED`` 可一键停（照 fund_nav_on_demand 体例）。
"""

from __future__ import annotations

import os
from datetime import date, datetime
from typing import Any, Dict, List, Optional

import requests
from loguru import logger

BASE_URL = 'https://www.fundfof.com/api/fund-rankings/all'
LANGYA_URL = 'https://www.fundfof.com/api/fund-rankings/langya'
TIMEOUT = 20

# 开关取值黑名单：空值 / 乱值不改变默认（默认开），显式 0/false/no/off 才停。
# 与 fund_nav_on_demand._TRUTHY_OFF 体例一致——避免误设空串把整条链路关掉。
_TRUTHY_OFF = {'0', 'false', 'no', 'off'}

# 13 个固定榜 + langya 交叉榜的展示元数据。all 接口的 title/description 原样解析下发；
# 这里作为**兜底**（langya 端点根本不给标题/说明，all 某次没给字段时前端也有稳定文案），
# 同时也是读 service 的展示口径来源——快照表刻意只存行数据，不把榜单标题重复写进每行。
# 除 langya 外文案取自 all 接口实测值；langya 文案按产品口径写死（交叉计数、不构成推荐）。
BOARD_CATALOG: Dict[str, Dict[str, str]] = {
    # 默认榜置首：视觉稿打开「基金池优选」第一眼就是它，多榜交叉计数比单榜名次更直观。
    'langya': {
        'title': '基金琅琊榜',
        'description': '统计基金出现在各榜单中的次数，为多榜单交叉的客观计数，不构成推荐。',
    },
    'recovery': {'title': '回撤修复榜', 'description': '别人恐慌我贪婪，专门捡漏带血的筹码，等风来，飞更远。'},
    'aggressive': {'title': '锐意进取榜', 'description': '风口的猪，抓住最强的那一头！顺势而为，赚钱不排队。'},
    'excess': {
        'title': '稳健超额榜',
        'description': '不比谁跑得快，只比谁跑得久。跑赢大盘才是真本事，时间的朋友在这里。',
    },
    'defensive': {'title': '极致抗跌榜', 'description': '不仅陪你赚钱，更陪你守钱。市场大跌时，你就知道它有多香了。'},
    'sentiment': {'title': '短线情绪榜', 'description': '市场的红绿灯，情绪的测温计。博弈就在一念间，快准狠！'},
    'newhigh': {'title': '持续新高榜', 'description': '悄悄努力惊艳所有人！不用看大盘脸色，每天都在偷偷创新高。'},
    'rebalance': {'title': '疑似调仓榜', 'description': '基金真实收益与理论收益差异较大，可能已经调仓。'},
    'highfall': {'title': '高位坠落榜', 'description': '过去2年表现优异，但最近在深度回撤中的产品。'},
    'upi': {'title': 'UPI榜', 'description': '近三年UPI排名均在前20%的优质基金'},
    'hk_stock': {'title': '港股基金榜', 'description': '业绩基准为恒生指数的基金'},
    'overseas_qdii': {'title': '海外QDII榜', 'description': '投资海外的基金'},
    'rolling_upi': {'title': '滚动UPI榜', 'description': '近3年权益基金UPI排名'},
    'stepwise_rising': {
        'title': '步步高升榜',
        'description': '近三年 > 近两年 > 近一年，穿越周期验证实力，一眼锁定领涨龙头',
    },
}

# 展示顺序：langya（默认榜）在最前，其余与 all 接口一致；未知榜追加在后，不丢数据。
BOARD_KEYS = tuple(BOARD_CATALOG)

_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36'


def enabled() -> bool:
    """榜单外部源开关：默认开启，显式 0/false/no/off 一键关停。"""
    return os.getenv('FUND_LEADERBOARD_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def _get_json(url: str) -> Any:
    """单次 GET JSON；不可达 / 非法响应一律静默返回 None（不重试、不抛给调用方）。

    两个端点共用 UA 与超时，避免一边加了礼貌头另一边没加而被上游区别限流。
    """
    try:
        resp = requests.get(
            url,
            headers={'User-Agent': _UA, 'Accept': 'application/json, */*'},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:  # noqa: BLE001 - 外部源失败必须静默降级
        logger.warning(f'基金榜单接口不可达（{url}，已降级）: {str(exc)[:120]}')
        return None


def parse_nav_date(value: Any) -> Optional[date]:
    """解析源端 ``nav_end``（榜单净值日期）；格式不对就返回 None，绝不猜日期。

    实测仅 ``overseas_qdii`` 逐行带 ``nav_end``（如 `2026-12-15`），其余榜为空。
    这里兼容常见写法；解析不出来时由 job 回退为抓取日（快照日，口径已在 model 注明）。
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    text = value.strip()[:10].replace('/', '-')
    if len(text) != 10:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _board_meta(board_key: str, board: Dict[str, Any]) -> Dict[str, str]:
    """取榜单标题/说明：源端原样优先，缺失时用 13 榜常量兜底。"""
    fallback = BOARD_CATALOG.get(board_key, {})
    return {
        'title': str(board.get('title') or fallback.get('title') or ''),
        'description': str(board.get('description') or fallback.get('description') or ''),
    }


def parse_payload(payload: Any) -> List[Dict[str, Any]]:
    """把接口 JSON 解析为 ``[{board_key, title, description, funds:[原始行]}]``。

    容错边界（实测存在）：``defensive`` 是空榜；不同榜字段子集不同；个别行可能缺
    fund_code。空榜保留（前端要显示「该榜暂无数据」），无代码的行跳过（无法作为快照键），
    其余**原样保留整行**（不重命名、不补默认值、不做任何数值运算）。
    上游返回空 / 结构不对一律返回 []，由调用方按「没拿到」处理，不抛异常。
    """
    if not isinstance(payload, dict) or payload.get('success') is not True:
        logger.warning('基金榜单接口返回结构异常（success 非 true），按无数据处理')
        return []
    data = payload.get('data')
    if not isinstance(data, dict):
        logger.warning('基金榜单接口 data 非对象，按无数据处理')
        return []

    boards: List[Dict[str, Any]] = []
    for board_key, raw_board in data.items():
        if not isinstance(board_key, str) or not board_key or not isinstance(raw_board, dict):
            continue
        meta = _board_meta(board_key, raw_board)
        raw_funds = raw_board.get('funds')
        if not isinstance(raw_funds, list):
            # 没有 funds 键的榜当空榜处理（保留榜单壳，不伪造行）
            raw_funds = []
        funds: List[Dict[str, Any]] = []
        for row in raw_funds:
            if not isinstance(row, dict):
                continue
            code = row.get('fund_code')
            if not isinstance(code, str) or not code.strip():
                continue
            # 原样存整行：yield_value 同名不同义，任何加工都是跨榜口径污染。
            funds.append(dict(row))
        boards.append({**meta, 'board_key': board_key, 'funds': funds})
    return boards


def parse_langya_payload(payload: Any) -> Optional[List[Dict[str, Any]]]:
    """解析琅琊榜独立端点：``{"success": true, "data": [行...]}`` 的**顶层数组**。

    与 all 的 13 榜不同，它没有 board 外壳也没有 title/description；这里只按数组取行，
    整行原样保留（``count`` 是上榜次数、``ranking_names`` 是中文榜名数组，前端按列配置
    解释）——不改名、不运算、不把 count 当收益。**不重命名**、不补默认值。

    Returns:
        ``None`` = 上游结构异常 / 没拿到（调用方不插入 langya 榜）；
        ``[]`` = 拿到了合法空数组（保留空榜壳，与 all 里的 defensive 同语义）。
    """
    if not isinstance(payload, dict) or payload.get('success') is not True:
        logger.warning('琅琊榜接口返回结构异常（success 非 true），按无数据处理')
        return None
    data = payload.get('data')
    if not isinstance(data, list):
        logger.warning('琅琊榜接口 data 非数组，按无数据处理')
        return None
    funds: List[Dict[str, Any]] = []
    for row in data:
        if not isinstance(row, dict):
            continue
        code = row.get('fund_code')
        if not isinstance(code, str) or not code.strip():
            continue
        funds.append(dict(row))
    return funds


def fetch_all_boards() -> List[Dict[str, Any]]:
    """两次 HTTP（all + langya）拿全部榜单，langya 合并到列表首位；失败静默。

    - 关停时一次请求都不发，直接返回 []；
    - all 与 langya **相互独立**：langya 不可达只少一个默认榜，主 13 榜照常返回；
      all 不可达但 langya 拿到时也不丢弃 langya（读侧按真实拿到的行展示 + stale 判新鲜）；
    - 与读 service / job 的返回结构完全一致：``[{board_key,title,description,funds}]``，
      langya 的 title/description 取 BOARD_CATALOG 兜底文案（端点不提供）。

    ``requests.get`` 在模块层引用，测试可直接 patch
    ``fund_leaderboard_provider.requests.get`` 按 URL 分派，不打真实网络。
    """
    if not enabled():
        logger.info('FUND_LEADERBOARD_ENABLED 已关停，跳过榜单拉取')
        return []
    boards = parse_payload(_get_json(BASE_URL))
    langya_funds = parse_langya_payload(_get_json(LANGYA_URL))
    if langya_funds is not None:
        meta = BOARD_CATALOG['langya']
        boards.insert(
            0,
            {
                'board_key': 'langya',
                'title': meta['title'],
                'description': meta['description'],
                'funds': langya_funds,
            },
        )
    return boards


def fetch_from_eastmoney_fallback() -> List[Dict[str, Any]]:
    """TODO: 东财开放式基金排行互备源（**偏收益维度**，当前未接入）。

    换源触发条件与口径边界见模块 docstring。这里预留函数位，明确互备口径：

    - 东财 ``fund.eastmoney.com`` 的开放式基金排行提供**收益维度**（日/周/月/近1年/
      成立以来等）与净值，能覆盖 aggressive / highfall / recovery 这类收益导向榜；
    - ``newhigh``（新高天数）/ ``sentiment``（情绪值）/ ``upi``（UPI）等**不是收益维度**，
      东财不提供同口径字段 ⇒ 换源时必须显式标注这些榜不可得（空榜 + 原因），
      **禁止拿收益率冒充情绪值/UPI**（那正是 `yield_value` 禁止跨榜混算的原因）；
    - 接入时复用本模块的返回结构 ``[{board_key,title,description,funds:[原始行]}]``，
      单榜单次请求、不逐只抓，并按 (board_key, fund_code, as_of) 幂等写同一张表。

    当前实现：未接入，记录一次提醒后返回 []，绝不被主链路误当成可用数据。
    """
    logger.warning('东财榜单互备源尚未实现（仅预留口径说明），本次不取数')
    return []


__all__ = [
    'BASE_URL',
    'BOARD_CATALOG',
    'BOARD_KEYS',
    'LANGYA_URL',
    'enabled',
    'fetch_all_boards',
    'fetch_from_eastmoney_fallback',
    'parse_langya_payload',
    'parse_nav_date',
    'parse_payload',
]
