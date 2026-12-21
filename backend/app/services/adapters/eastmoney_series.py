# -*- coding: utf-8 -*-
"""东财日线（境外指数 / 中证专属码 / 汇率）：探市缺源补齐（#3817）。

为什么单独一个模块、不复用 `adapters/direct_feeds.fetch_close_eastmoney`：
那个函数只回**收盘序列**（日期只留最后一天），而探市要「日期 + 收盘」两列——
当日涨跌幅取最后两点、分位锚点要带日期落库、详情页曲线按日期画点。两者契约不同，
硬合并会把 direct_feeds 的既有调用方（申万行业兜底等）一起搅浑。

覆盖范围（2026-12-21 实测，`push2his` 日线接口）：
- 境外指数：`100.N225` 日经225 / `100.FTSE` 富时100 / `100.GDAXI` 德国DAX /
  `100.FCHI` 法国CAC40 / `100.DJIA` 道琼斯 / `100.SPX` 标普500 / `100.NDX` 纳指100；
- 中证专属码：`2.932000` 中证2000（交易所不披露，但东财有行情）；
- 汇率：`133.USDCNH` 美元兑离岸人民币 / `100.UDI` 美元指数。

不覆盖：加密货币（`100.BTC` 直接断连），故 BTC 仍按软占位处理。

## 熔断（踩过的坑，2026-12-21）

东财对**突发请求**会直接 `RemoteDisconnected` 掐连接，而且是 **IP 级、分钟级以上**的：
实测连续探测几十次后，同一 secid 从「取到 800 根日线」变成「一律断连」，十几分钟后
仍未恢复。所以这里**不做内层重试**：
- 全局 `requests_patch` 已在 urllib3 层重试 2 次，再叠内层重试等于一个请求打 6~9 次，
  只会把封禁拖长；
- 改成一个请求 + 失败即熔断：`_BLOCK_SECONDS` 内所有调用直接抛，瞬间返回占位，
  不制造第二波请求。

口径：`fqt=0` 不复权（指数与汇率没有复权概念），`klt=101` 日线。
"""

import time
from typing import List, Tuple

import requests
from loguru import logger

_URL = 'https://push2his.eastmoney.com/api/qt/stock/kline/get'
# 东财对裸 requests 有 Referer 校验；UA 一并给全，避免被当成爬虫掐连接。
_HEADERS = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://quote.eastmoney.com/'}

# 默认取近 800 自然日 ≈ 520 交易日：覆盖探市「近 500 日价格分位」窗口（与 A 股宽基
# 的腾讯窗口 `_TENCENT_SERIES_DAYS=750` 同量级，留一点余量给假期密集的年份）。
DEFAULT_DAYS = 800

# 熔断窗口：一次失败后 N 秒内不再打东财，直接抛给调用方降级软占位。
# 探市有 7 个资产走这条通道，不熔断的话一次「全线失败」会瞬间打出 7 个连接。
_BLOCK_SECONDS = 120
_blocked_until = 0.0


def reset_breaker() -> None:
    """清空熔断状态（测试 / 手动 force 刷新时用）。"""
    global _blocked_until
    _blocked_until = 0.0


def fetch_series_eastmoney(secid: str, days: int = DEFAULT_DAYS, timeout: int = 8) -> Tuple[List[str], List[float]]:
    """取 (dates, closes)，按日期升序；失败抛异常由调用方降级软占位。

    单次请求 + 进程级熔断（见模块 docstring「熔断」）：失败后 `_BLOCK_SECONDS` 内
    其它资产不再打东财，避免一条通道挂掉时把 7 个资产逐个重试成请求风暴。
    """
    global _blocked_until
    now = time.monotonic()
    if now < _blocked_until:
        raise ValueError(f'东财通道熔断中（{_blocked_until - now:.0f}s 后重试）：{secid}')

    params = {
        'secid': secid,
        'klt': '101',  # 日线
        'fqt': '0',  # 不复权
        'lmt': str(days),
        'end': '20500101',
        'fields1': 'f1,f2,f3',
        'fields2': 'f51,f53',  # f51=日期 / f53=收盘
    }
    try:
        resp = requests.get(_URL, params=params, headers=_HEADERS, timeout=timeout)
        resp.raise_for_status()
        klines = (resp.json().get('data') or {}).get('klines') or []
        pairs = [(p[0][:10], float(p[1])) for p in (x.split(',') for x in klines) if len(p) >= 2]
        if not pairs:
            raise ValueError(f'东财日线空数据 {secid}')
        return [d for d, _ in pairs], [c for _, c in pairs]
    except Exception as e:  # noqa: BLE001 - 单源失败一律降级，不向上抛原始异常类型
        _blocked_until = time.monotonic() + _BLOCK_SECONDS
        logger.debug(f'东财日线失败 {secid}，熔断 {_BLOCK_SECONDS}s: {e}')
        raise ValueError(f'东财日线取数失败 {secid}: {e}') from e


def is_blocked() -> bool:
    """当前是否处于熔断窗口（诊断 / 排障用）。"""
    return time.monotonic() < _blocked_until
