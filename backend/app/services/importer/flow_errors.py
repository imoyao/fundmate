# -*- coding: utf-8 -*-
"""流水同步的错误类型（预览/落库入参不合法，视图层转 422）。"""


class FlowPreviewError(ValueError):
    """预览/落库入参不合法（模式 / 区间 / 账本 / 期初建仓回放）。"""
