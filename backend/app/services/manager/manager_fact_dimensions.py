# -*- coding: utf-8 -*-
"""经理事实层 P0 维度扩展聚合（#4165）。

把六个新维度块装配进深度分析事实包（`manager_deep_analysis._assemble`）：

| 块 | 维度 | 数据源 | 本地可得性 |
|---|---|---|---|
| `holdings_detail` | ① 持仓明细与行业集中度 | `fund_holdings` + `fund_industry_allocs` | 可算 |
| `scale_capacity` | ② 规模路径与容量 | `fund_scale_history` | 可算 |
| `holder_structure` | ③ 持有人结构 | `fund_holder_structure` + `fund_periodic_report_metrics`（P5-2 #4181 / P6-1 #4194） | 可算（无源则 unavailable） |
| `profit_fees` | ④ 财务利润与费用 | `fund_profit_statement` + `fee_ratios` + `fund_periodic_report_metrics` | 可算（无源则费率快照 partial） |
| `peer_quantiles` | ⑤ 同类参照系分位 | `fund_risk_metrics` + `fund_scale_history` | 可算（样本门槛 20） |
| `evidence_anchors` | ⑥ 季报原文证据锚点 | `manager_say_do_cache` | 有快照者可算 |

## 为什么指纹要收这些 `marks`

`manager_analysis_cache` 按输入指纹失效（见 `manager_deep_analysis.build_fingerprint`）。
新维度读的是「另一批表」：持仓期次前进、规模出新一期、同类风险快照更新、季报快照刷新、
费率同步——任一变化都必须让旧事实包失效，否则旧结论会冒充新口径。
故 `collect_fact_marks` 把各源最新日期/快照时刻收进 `AnalysisInputs.marks`，
并把 `FACT_CALIBER_VERSION` 单独进指纹（口径一改 bump 它，不必改 ALGO_VERSION）。

## 缺失语义

所有块统一 `coverage`：`available` / `partial` / `unavailable`；缺数据字段显式 `null`，
同时给 `reason`，**不填 0、不估算、不臆造**（验收标准原文）。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Iterable, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.services.manager.manager_evidence_anchors import build_evidence_anchors
from app.services.manager.manager_evidence_deep import build_evidence_deep
from app.services.manager.manager_holder_financial import FEE_TYPES, build_holder_structure, build_profit_fees
from app.services.manager.manager_holdings_detail import build_holdings_detail
from app.services.manager.manager_peer_quantile import build_peer_quantiles
from app.services.manager.manager_scale_capacity import build_scale_capacity

#: 新维度口径版本（进指纹）。改任一维度的计算口径/字段语义时 bump。
#: v3（#4194）：持有人结构补户数/户均/经理自持区间/盈利投资者占比，财务利润补资金加权 vs 时间加权与规模三分解。
#: v4（#4195）：新增产品矩阵 / 基金层面收益口径 / 言行判定 / 持仓分层四块。
#: v5（#4197 PR-2）：新增职业生涯时间轴 / 跨公司稳定性 / 三档窗口三块。
#: v6（2026-12-30）：新增超额形态诊断块与持有人资金加权/净值增长差额。
#: v7（#4215）：profit_fees 新增年化总成本率（费用合计 ÷ 期末净资产 × 年化系数），交易纪律补逐字段原因码。
FACT_CALIBER_VERSION = 'v7'

#: 事实包新增的顶层块名（顺序即文档表顺序）
FACT_DIMENSION_KEYS = (
    'excess_shape',
    'holdings_detail',
    'scale_capacity',
    'holder_structure',
    'profit_fees',
    'peer_quantiles',
    'evidence_anchors',
    'product_matrix',
    'fund_return_caliber',
    'say_do_verdicts',
    'holding_layers',
    'career_timeline',
    'cross_company',
    'career_window',
)


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, 'isoformat') else str(value)[:10]


def _period_mark(db: Session, model, fund_code: str) -> Optional[str]:
    """持仓类表的「最新期次｜截止日」标记。"""
    period, report_date = (
        db.query(func.max(model.report_period), func.max(model.report_date)).filter(model.fund_code == fund_code).one()
    )
    if period is None and report_date is None:
        return None
    return f'{period or ""}|{_iso(report_date) or ""}'


def _date_mark(db: Session, model, fund_code: str) -> Optional[str]:
    """季频单日期表的「最新报告日」标记（`fund_scale_history`）。"""
    value = db.query(func.max(model.report_date)).filter(model.fund_code == fund_code).scalar()
    return _iso(value)


def _periodic_content_mark(db: Session, codes: Iterable[str]) -> str:
    """定期报告正文指标的**内容**指纹（#4211）。

    只取 `max(report_date)` 不够：同花顺轻通道先以 `ths_f10_holder` 写入某期机构占比后，
    东财正文再用 `em_notice_report` 补进经理自持区间 / 盈利投资者占比 / 加权平均净值利润率，
    报告日不变，旧缓存会因指纹没动而继续冒充新口径。故对目标基金全部报告期的业务列做
    确定性摘要（排除 `id` / `created_at` / `updated_at` 这些会随无变化重算漂移的审计列）：
    任一字段值或来源口径变化即失效，重复无变化写入则不误失效。
    """
    from app.domains.funds.models import FundPeriodicReportMetrics  # noqa: PLC0415

    code_list = list(dict.fromkeys(codes))
    if not code_list:
        return ''
    rows = (
        db.query(FundPeriodicReportMetrics)
        .filter(FundPeriodicReportMetrics.fund_code.in_(code_list))
        .order_by(FundPeriodicReportMetrics.fund_code, FundPeriodicReportMetrics.report_date)
        .all()
    )
    if not rows:
        return ''
    columns = [
        col.name
        for col in FundPeriodicReportMetrics.__table__.columns
        if col.name not in ('id', 'created_at', 'updated_at')
    ]
    payload = [[str(getattr(row, name)) for name in columns] for row in rows]
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()[
        :16
    ]
    latest = _iso(max(row.report_date for row in rows)) or ''
    return f'{latest}|n={len(rows)}|{digest}'


def collect_fact_marks(db: Session, mgr_code: str, subject_fund_code: Optional[str]) -> Dict[str, Optional[str]]:
    """把新维度各数据源的最新状态收成指纹原料（键名带源前缀，避免与指数/净值 marks 撞键）。"""
    from app.domains.funds.models import (  # noqa: PLC0415
        FeeRatio,
        FundHolderStructure,
        FundHolding,
        FundIndustryAlloc,
        FundProfitStatement,
        FundRiskMetrics,
        FundScaleHistory,
        ManagerSayDoCache,
    )

    marks: Dict[str, Optional[str]] = {}
    if subject_fund_code:
        marks[f'holdings:{subject_fund_code}'] = _period_mark(db, FundHolding, subject_fund_code)
        marks[f'industry:{subject_fund_code}'] = _period_mark(db, FundIndustryAlloc, subject_fund_code)
        marks[f'scale:{subject_fund_code}'] = _date_mark(db, FundScaleHistory, subject_fund_code)
        fee_max = (
            db.query(func.max(FeeRatio.updated_at))
            .filter(FeeRatio.fund_code == subject_fund_code, FeeRatio.fee_type.in_(FEE_TYPES))
            .scalar()
        )
        marks[f'fees:{subject_fund_code}'] = _iso(fee_max)
        marks[f'holders:{subject_fund_code}'] = _date_mark(db, FundHolderStructure, subject_fund_code)
        marks[f'profit:{subject_fund_code}'] = _date_mark(db, FundProfitStatement, subject_fund_code)
        marks[f'periodic:{subject_fund_code}'] = _periodic_content_mark(db, [subject_fund_code]) or None
    risk_as_of, risk_count = (
        db.query(func.max(FundRiskMetrics.as_of), func.count()).filter(FundRiskMetrics.basis == 'acc_nav').one()
    )
    marks['peer_risk'] = None if risk_as_of is None else f'{_iso(risk_as_of)}|n={risk_count}'
    say_do = db.query(ManagerSayDoCache).filter(ManagerSayDoCache.mgr_code == mgr_code).first()
    marks[f'saydo:{mgr_code}'] = _iso(say_do.fetched_at) if say_do is not None else None
    marks[f'matrix:{mgr_code}'] = _matrix_mark(db, mgr_code)
    marks[f'career:{mgr_code}'] = _career_mark(db, mgr_code)
    return marks


def _career_mark(db: Session, mgr_code: str) -> Optional[str]:
    """P7 职业生涯读任职段 / 历任基金明细，任一更新都要让旧事实包失效。"""
    from app.domains.funds.models import (  # noqa: PLC0415
        Manager,
        ManagerFundHistory,
        ManagerStint,
    )

    mgr = db.query(Manager.id, Manager.person_id).filter(Manager.mgr_code == mgr_code).first()
    if mgr is None:
        return None
    mgr_id, person_id = mgr
    stint_ts = db.query(func.max(ManagerStint.updated_at)).filter(ManagerStint.mgr_id == mgr_id).scalar()
    history_ts = db.query(func.max(ManagerFundHistory.fetched_at)).filter(ManagerFundHistory.mgr_id == mgr_id).scalar()
    return f'{_iso(stint_ts) or ""}|{_iso(history_ts) or ""}|{person_id or ""}'


def _matrix_mark(db: Session, mgr_code: str) -> Optional[str]:
    """P6-2 产品矩阵读的是在管基金集合，任一成员报告期前进都要让缓存失效。"""
    from app.domains.funds.models import (  # noqa: PLC0415
        Fund,
        FundHolderStructure,
        FundManager,
        FundScaleHistory,
        Manager,
    )

    mgr = db.query(Manager.id).filter(Manager.mgr_code == mgr_code).first()
    if mgr is None:
        return None
    # 与 manager_representative._candidates 同源：走 FundManager 关联
    codes = [
        r[0]
        for r in db.query(Fund.fund_code)
        .join(FundManager, FundManager.fund_id == Fund.id)
        .filter(FundManager.mgr_id == mgr[0])
        .all()
    ]
    if not codes:
        return None
    # 在管基金的规模最新报告日：一次 GROUP BY 取齐（旧实现逐只 `_date_mark`，N 条 SQL）
    scale_dates = dict(
        db.query(FundScaleHistory.fund_code, func.max(FundScaleHistory.report_date))
        .filter(FundScaleHistory.fund_code.in_(codes))
        .group_by(FundScaleHistory.fund_code)
        .all()
    )
    dates = [_iso(scale_dates.get(code)) or '' for code in codes]
    holder = (
        db.query(func.max(FundHolderStructure.report_date)).filter(FundHolderStructure.fund_code.in_(codes)).scalar()
    )
    # P6-2 产品矩阵按在管基金集合读定期报告指标；报告日不变但核心字段补齐也要失效
    periodic = _periodic_content_mark(db, codes)
    return '|'.join([_iso(holder) or '', periodic, *dates])


def build_fact_dimensions(
    db: Session,
    mgr_code: str,
    subject_fund_code: Optional[str],
    fact_bundle: Optional[Dict[str, Any]] = None,
    mgr_id: Optional[int] = None,
) -> Dict[str, Any]:
    """组装新维度块。

    `fact_bundle` 传当前已装配的事实包（`holdings` / `scale` / `scale_trend` 已算好），
    维度①的基准偏离与维度②的容量信号**复用**这些块的结果，不重算第二份口径。
    """
    bundle = fact_bundle or {}
    penetration = bundle.get('holdings')
    scale_block = bundle.get('scale')
    scale_trend = bundle.get('scale_trend')
    blocks = {
        # 超额形态由 _assemble 基于同一份日收益/基准序列算好注入，不另算第二份口径
        'excess_shape': bundle.get('excess_shape')
        or {
            'coverage': 'unavailable',
            'available': False,
            'sample_months': 0,
            'monthly': [],
            'reason': '超额形态诊断未注入',
        },
        'holdings_detail': build_holdings_detail(db, subject_fund_code, penetration),
        'scale_capacity': build_scale_capacity(db, subject_fund_code, scale_block, scale_trend),
        'holder_structure': build_holder_structure(db, subject_fund_code),
        'profit_fees': build_profit_fees(db, subject_fund_code),
        'peer_quantiles': build_peer_quantiles(db, subject_fund_code),
        'evidence_anchors': build_evidence_anchors(db, mgr_code),
    }
    if mgr_id is None:
        from app.domains.funds.models import Manager  # noqa: PLC0415

        row = db.query(Manager.id).filter(Manager.mgr_code == mgr_code).first()
        mgr_id = row[0] if row else None
    blocks.update(build_evidence_deep(db, mgr_code, mgr_id, blocks))
    from app.services.manager.manager_career_service import build_career_fact_blocks  # noqa: PLC0415

    blocks.update(build_career_fact_blocks(db, mgr_code))
    return blocks


__all__ = [
    'FACT_CALIBER_VERSION',
    'FACT_DIMENSION_KEYS',
    'build_fact_dimensions',
    'collect_fact_marks',
]
