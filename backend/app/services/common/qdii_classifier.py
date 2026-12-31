# -*- coding: utf-8 -*-
"""QDII 基金判定（#3592）——全仓唯一真相源。

为什么独立成模块：
- 确认日接口（`/api/utils/fund-confirm-dates/`，T+2）与风格箱口径说明
  （`fund_style_service.has_qdii`）需要同一份判定，历史上 `fund_style_service` 自带
  `QDII_NAME_MARKERS = ('QDII', '海外')`，漏掉 118001「易方达亚洲精选股票」这类
  名字不含 QDII/海外但实为 QDII 的基金；两处各写必然漂移。
- 判定口径按 2026-12-12 用户拍板的「按基金代码段/名称」收敛后**只启用名称特征**：
  带交易所前缀的代码段在 #1661 已证明不可靠——场外基金代码由证监会独立分配、
  与交易所代码段无关；QDII-LOF 的 50/51 段同时塞满普通 ETF/LOF。裸 6 位段更不可用
  （实测 `1[01]xxxx` 段 106 个代码里 0 个货币基金）。故宁可漏判也不误判。

判不出来时返回 False（按非 QDII 处理）：上游无结构化 QDII 字段，宁可漏判也不误判
——误判会把一只普通基金按 T+2 算确认日、从风格可覆盖分母里摘掉，比漏判代价大。
"""

from __future__ import annotations

# 名称特征：官方简称里含这些词即判 QDII。按真库 `funds` 表核实：
#   'QDII'/'海外' 命中 533 只；'亚洲'/'标普'/'纳指'/'美国'/'全球' 等海外指向词
#   补上 118001 易方达亚洲精选、161125 易方达标普500、000043 嘉实美国成长等漏检。
# 刻意不收 '港股'：沪港深通基金多在境内交易、T+1 确认，与 QDII 的 T+2 不同。
QDII_NAME_MARKERS = (
    'QDII',
    '海外',
    '亚洲',
    '标普',
    '纳指',
    '纳斯达克',
    '美国',
    '全球',
)


# 代码段兜底刻意不启用（#1661 教训）：场外基金代码由证监会独立分配、与交易所代码段
# 无关；QDII-LOF 的 50/51 段同时塞满普通 ETF/LOF，无可靠段可判。名字里带 QDII 的
# 官方简称已覆盖绝大多数（真库 533 只），其余海外指向词见上。新增段须附真库实证再放开，
# 宁可漏判也不误判（误判会把普通基金按 T+2 算确认日）。
# 带交易所前缀的场内标的（SH51xxxx / SZ15xxxx）走 ETF 路径，本函数只服务场外基金确认日。
def is_qdii_name(name: str | None) -> bool:
    """按基金官方简称判定 QDII（名称特征唯一依据）。"""
    if not name:
        return False
    return any(marker in name for marker in QDII_NAME_MARKERS)


def is_qdii_symbol(name: str | None) -> bool:
    """判定单只基金是否 QDII——唯一依据是 funds 表官方简称。

    名称缺失时不猜（返回 False）；代码段兜底刻意不启用（见模块 docstring）。
    """
    return is_qdii_name(name)


def resolve_qdii_fund_types(symbols, db) -> dict[str, bool]:
    """批量判定：`{归一化代码: 是否 QDII}`。

    查 market 域 `funds` 官方简称（不按用户录入名——「老婆的纳指基金」会漏检）。
    名录不可达 / 代码不存在 → False（不猜）。单次查询，不做 N+1。
    """
    from app.domains.funds.models import Fund
    from app.services.fund.fund_utils import normalize_fund_code

    codes = {normalize_fund_code(s) for s in symbols if s}
    codes.discard('')
    if not codes:
        return {}

    try:
        rows = db.query(Fund.fund_code, Fund.name).filter(Fund.fund_code.in_(sorted(codes))).all()
    except Exception:
        # 名录域不可达 → 一律按非 QDII（宁漏勿误），不抛给调用方
        return {code: False for code in codes}

    names = {row[0]: row[1] for row in rows}
    return {code: is_qdii_symbol(names.get(code)) for code in codes}
