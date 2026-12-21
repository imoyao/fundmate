# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/6/10 20:04
# File : schemas.py
# backend/app/domains/funds/schemas.py

from datetime import date
from typing import Optional

from pydantic import BaseModel, Field


class FundNavRequest(BaseModel):
    model_config = {'populate_by_name': True}

    symbols: list[str] = Field(..., min_length=1, description='基金代码列表，非空数组')
    target_date: date = Field(..., alias='date', description='净值日期，格式 YYYY-MM-DD')


class FundNavResolveRequest(BaseModel):
    """批量净值解析请求（`POST /api/funds/nav/resolve/`）。

    `mode`：`exact` 只认当天（导入按交割单日期对账）；`at_or_before` 取当日或之前
    最近一条（记账占位 / 净值排查）。`window_days` 控制远程回看窗口——补录很早的
    历史交易时可以放大，上限 400（约 13 个月），避免无界抓取。
    """

    model_config = {'populate_by_name': True}

    symbols: list[str] = Field(..., min_length=1, max_length=50, description='基金代码列表（单次 ≤50 只）')
    target_date: Optional[date] = Field(None, alias='date', description='目标日期 YYYY-MM-DD，缺省今天')
    mode: str = Field('at_or_before', description='exact | at_or_before')
    window_days: int = Field(10, ge=0, le=400, description='远程回看窗口（天），0 表示只看当天')
