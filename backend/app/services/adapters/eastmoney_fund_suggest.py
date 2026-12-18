# -*- coding: utf-8 -*-
# app/services/adapters/eastmoney_fund_suggest.py
"""东财基金联想接口：**按名称**搜基金代码（补码猜测的第三路兜底）。

## 为什么需要它

本地 `funds` 表是同步产物，覆盖 27k 只，但账单名与库内标准名常有系统性差异；
本地索引（`services/importer/fund_name_match.guess_funds_by_names`）能补掉大部分，
仍有一类补不上：**库内还没有这只基金**（新发 / 同步滞后），或名称差异大到本地
三道闸门都过不去。

东财 `fundsuggest` 是同一个「名称 → 代码」问题的上游权威答案，实测（2026-12-18）：
40 条真实别名里前 10 条候选 **40/40** 含真值，单次 91ms、免 Key、无额度。

## 为什么只做「候选」，不做「决定」

上游返回的是**联想结果**，不是「这条账单名就是这只基金」的判定。直接把
`Datas[0]` 当答案会在 A/C 类、同公司相似产品上错配（与本地索引同一个坑）。
故本模块只负责「把上游候选取回来」，打分与闸门统一由
`services/importer/fund_name_match` 做——两路候选必须过**同一套**判据，
否则会出现「本地严、上游松」的口径分裂。

## 为什么必须模块级 Session

实测首次请求付 TLS 握手 + DNS 1.8~2.8s，连接复用后 43~87ms（约 30 倍）。
补码抽屉是**逐卡片**搜索，不复用连接等于每张卡都付一次握手。
`requests.Session` 不是线程安全的，故请求期间持锁（同
`eastmoney_adapter._get_suggest_session` 的做法）。

## 失败语义：一律返回空，绝不抛出

补码抽屉的猜测是**锦上添花**：上游超时 / 限流 / 改字段时，用户仍能手动搜索与
手填代码。任何异常都被吞掉并记 warning，调用方按「没有候选」处理——
绝不让第三方可用性决定导入流程能否走完（owner 2026-12-18 明确要求）。
"""

import threading
from typing import Dict, List, Optional

import requests
from loguru import logger

#: 东财基金搜索联想（与 `eastmoney_adapter._FUND_SUGGEST_URL` 同一端点，
#: 但那个常量的用途是「按代码反查公司」，语义与超时策略都不同，故各自持有）。
_SUGGEST_URL = 'https://fundsuggest.eastmoney.com/FundSearch/api/FundSearchAPI.ashx'

#: 上游分类位：700 = 基金。其余值（股票 / 债券 / 指数 / 经理）对补码无意义，
#: 混进来只会让闸门去评估一批不可能命中的候选。
_FUND_CATEGORY = 700

#: 单次查询超时（秒）。实测复用连接 43~87ms，6s 是「上游明显异常」的阈值。
DEFAULT_TIMEOUT = 6.0

_session: Optional[requests.Session] = None
_session_lock = threading.Lock()


def _get_session() -> requests.Session:
    """取模块级 Session（惰性建 + 双检锁），复用 TLS 连接。"""
    global _session
    if _session is None:
        with _session_lock:
            if _session is None:
                # requests_patch（应用启动时安装）会给 Session 挂重试适配器与东财头，
                # 此处直接新建即可继承，无需自己配。
                _session = requests.Session()
    return _session


def _parse_items(payload: dict) -> List[Dict[str, str]]:
    """上游响应 → `[{code, name}]`，只留基金分类、只留 6 位数字代码。

    代码必须是 6 位纯数字：东财基金代码即 6 位，带字母的是场内证券或组合，
    不是本链路要找的场外基金。宁可少收，也不把异形码交给闸门。
    """
    out: List[Dict[str, str]] = []
    for item in (payload or {}).get('Datas') or []:
        if not isinstance(item, dict):
            continue
        if item.get('CATEGORY') != _FUND_CATEGORY:
            continue
        code = str(item.get('CODE') or '').strip()
        name = str(item.get('NAME') or '').strip()
        if len(code) != 6 or not code.isdigit() or not name:
            continue
        out.append({'code': code, 'name': name})
    return out


def search_funds_by_name(keyword: str, timeout: float = DEFAULT_TIMEOUT) -> List[Dict[str, str]]:
    """按名称搜东财基金候选，返回 `[{code, name}]`；任何失败返回空列表。

    失败**不区分**超时 / 非 JSON / 字段变更：对调用方而言都是「这一路没有候选」。
    区分只在日志里——排查「为什么补不出来」时要能看出是网络还是上游改了形状。
    """
    text = (keyword or '').strip()
    if not text:
        return []
    try:
        session = _get_session()
        with _session_lock:  # Session 非线程安全，请求期间独占
            resp = session.get(_SUGGEST_URL, params={'m': 1, 'key': text}, timeout=timeout)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:  # noqa: BLE001 - 兜底通道，失败即「无候选」
        logger.warning(f'东财基金联想查询失败（按无候选处理）：{text} / {exc}')
        return []
    try:
        return _parse_items(payload)
    except Exception as exc:  # noqa: BLE001 - 上游改形状时同样退化为无候选
        logger.warning(f'东财基金联想响应解析失败（按无候选处理）：{text} / {exc}')
        return []
