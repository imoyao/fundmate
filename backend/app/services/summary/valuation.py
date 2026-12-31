# -*- coding: utf-8 -*-
"""summary 读模型 / 聚合：valuation（从 summary_service 拆出，M28 步骤3）。"""

# 本文件是「存量服务」，**只减不增**。新增的大函数（如桑基图 get_sankey_data 一族，
# 原 220+ 行 / 圈复杂度 53）必须下沉到子模块（如 sankey_service.py），否则会触发 CI 的回归拦截。
# 后端守卫单测 test_baseline_matches_current_metrics 强制要求基线 == 实测，改动后须同步回写。

from datetime import date

from app.core.database import Session
from app.domains.funds.models import FundValuationDaily

# 成员切片的账户集合唯一出口（#1173）
# #863 口径 A：现金等价物（货基/逆回购）持仓聚合分类单点工具
# 🔄 市值口径收口（#1174）：仪表盘市值统一委托唯一口径，override / balance / nav 一并覆盖


def list_fund_valuation_rows(db: Session, query_date: date, fund_code: str | None = None) -> list[dict]:
    """#2141/#2142：某日收盘估值定格清单（只读）。

    返回该日定格行（fund_code / estimated_nav / change_pct /
    source / source_time / status / official_nav / deviation / deviation_pct），
    按 fund_code 升序；`fund_code` 非空时只返回该基金。
    estimated_nav / change_pct / official_nav / deviation / deviation_pct
    是 SafeNumeric（Decimal），API 序列化转 float。

    status='confirmed' 时 official_nav/deviation/deviation_pct 有值
    （官方净值副本与偏差，#2142 对照 job 落库）；status='estimated' 时三列均为 null。
    """
    stmt = db.query(
        FundValuationDaily.fund_code,
        FundValuationDaily.estimated_nav,
        FundValuationDaily.change_pct,
        FundValuationDaily.source,
        FundValuationDaily.source_time,
        FundValuationDaily.status,
        FundValuationDaily.official_nav,
        FundValuationDaily.deviation,
        FundValuationDaily.deviation_pct,
    ).filter(FundValuationDaily.est_date == query_date)
    if fund_code:
        stmt = stmt.filter(FundValuationDaily.fund_code == fund_code.strip())
    rows = stmt.order_by(FundValuationDaily.fund_code).all()
    return [
        {
            'fund_code': r[0],
            'estimated_nav': float(r[1]) if r[1] is not None else None,
            'change_pct': float(r[2]) if r[2] is not None else None,
            'source': r[3],
            'source_time': r[4],
            'status': r[5],
            'official_nav': float(r[6]) if r[6] is not None else None,
            'deviation': float(r[7]) if r[7] is not None else None,
            'deviation_pct': float(r[8]) if r[8] is not None else None,
        }
        for r in rows
    ]
