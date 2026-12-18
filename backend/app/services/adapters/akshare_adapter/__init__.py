# -*- coding: utf-8 -*-
"""akshare 数据源适配器（按域拆成 Mixin，组合成 ``AkshareAdapter``）。

拆分前是单文件 2024 行、一个 1826 行的大类（52 个方法），任何一次改动都要在
「行情 / 基金 / 指数 / 公司行为 / 可转债」五种互不相干的取数逻辑里定位。
现在按域落文件：

    core.py             身份（get_name/get_version）、东财 K 线熔断器、
                        跨域共用的取值/转换助手，以及报告期 / 行业体系 /
                        评级列 / 规模列这些**契约常量**
    price.py            个股 / ETF 日线与全市场名录
    hk_price.py         港股日线（新浪 stock_hk_daily，代码形态转换独立）
    fund.py             基金档案、经理、评级、持仓与行业配置
    index.py            指数成分股、名录与估值
    corporate_action.py 分红、拆分、配股
    convertible_bond.py 可转债条款与赎回

``AkshareAdapter`` 只做组合，**对调用方导入路径不变**：
``from app.services.adapters.akshare_adapter import AkshareAdapter``。

本文件只再导出仓库里确实被跨模块引用的名字（``_em_kline_breaker`` 供熔断测试、
``FUND_SCALE_*`` 供列契约测试与 ``contract.py``）；其余常量/helper 请从
``.core`` 直接导入，避免 ``__init__`` 变成一张 30 项的清单。
"""

from app.services.adapters.akshare_adapter.convertible_bond import AkshareConvertibleBondMixin
from app.services.adapters.akshare_adapter.core import (
    AkshareCoreMixin,
    _em_kline_breaker,
)
from app.services.adapters.akshare_adapter.corporate_action import AkshareCorporateActionMixin
from app.services.adapters.akshare_adapter.fund import (
    FUND_SCALE_KNOWN_COLUMNS,
    FUND_SCALE_REQUIRED_COLUMNS,
    AkshareFundMixin,
)
from app.services.adapters.akshare_adapter.hk_price import AkshareHKPriceMixin
from app.services.adapters.akshare_adapter.index import AkshareIndexMixin
from app.services.adapters.akshare_adapter.price import AksharePriceMixin
from app.services.adapters.base import DataSourceAdapter

__all__ = [
    'AkshareAdapter',
    'FUND_SCALE_KNOWN_COLUMNS',
    'FUND_SCALE_REQUIRED_COLUMNS',
    '_em_kline_breaker',
]


class AkshareAdapter(
    AkshareHKPriceMixin,
    AksharePriceMixin,
    AkshareFundMixin,
    AkshareIndexMixin,
    AkshareCorporateActionMixin,
    AkshareConvertibleBondMixin,
    AkshareCoreMixin,
    DataSourceAdapter,
):
    """akshare 数据源适配器：按域组合 6 个 Mixin（见包 docstring）。"""
