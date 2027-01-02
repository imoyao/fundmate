# -*- coding: utf-8 -*-
"""经理深度分析聚合（S3）：一次返回四块派生结果，带输入指纹缓存。

## 为什么是「一个端点 + 五块数据」而不是五个端点

打开经理页要同时看：市值档 / 超额归因 / 风格象限 / 多基金相关性 / 回撤锚点。
拆成五个端点就是五次往返，而它们**共用同一批输入**（同一只标的的净值 + 同一窗口的
四条指数腿）。共用输入的东西拆开请求，必然出现「五块数据来自五个不同截止日」——
页面上各说各话，且用户看不出哪块先算的。

## 为什么全部读本地库、请求链路里不跨网络

`architecture.md` 硬规则：请求级事务跨网络调用会占满写锁（同请求另一域写同库必 locked）。
本模块只读 `daily_worth` / `index_daily` / `fund_holdings`，任何上游缺数据一律
**诚实降级并给 reason**，不在请求里现拉。需要补数据是采集链路的事（S1 的
`switch_index_daily_source_to_wind.py` / `index_daily_job`）。

## 缓存的唯一键为什么含 fingerprint

见 `ManagerAnalysisCache` 的模型 docstring：本表存的是**算出来的**值，口径一改旧值
就不是「旧」而是「错」。fingerprint = 算法版本 + 标的 + 窗口 + **各数据源最新日期**，
四要素任一变化即 miss。

## 数据可信度优先于「凑满四张图」

每块独立降级：某只基金净值不足 `MIN_REGRESSION_DAYS` 就只出回撤、不出回归；
指数腿缺一条就整块回归不出（少一条腿的回归系数没有解释力）。
`blocks[].reason` 是给人看的，缺块比错块便宜得多。
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.time_utils import now_shanghai
from app.domains.funds.models import Fund, Manager, ManagerAnalysisCache
from app.domains.indices.models import IndexDaily
from app.services.manager import manager_cache_prune, manager_legs
from app.services.manager.manager_attribution import (
    FACTOR_MARKET,
    FACTOR_SIZE,
    FACTOR_STYLE,
    STYLE_DIV_DRIFT_ANNUAL,
    build_factor_legs,
    factor_regression,
    quadrant_matrix,
    shrink_alpha,
)
from app.services.manager.manager_cap_tier import CALIBER_VERSION as CAP_TIER_VERSION
from app.services.manager.manager_cap_tier import build_fund_cap_tier
from app.services.manager.manager_code import bare_manager_code
from app.services.manager.manager_conclusion import build_conclusion
from app.services.manager.manager_correlation import build_correlation_block
from app.services.manager.manager_excess_shape import build_excess_shape
from app.services.manager.manager_fact_dimensions import (
    FACT_CALIBER_VERSION,
    build_fact_dimensions,
    collect_fact_marks,
)
from app.services.manager.manager_funds_fact import attach_fund_names, build_manager_funds_fact
from app.services.manager.manager_holdings_penetration import build_holdings_penetration
from app.services.manager.manager_representative import select_representative_candidate
from app.services.manager.manager_returns import (
    build_return_series,
    deep_drawdown_anchor,
    drawdown_stat,
)
from app.services.manager.manager_review_conditions import build_review_conditions
from app.services.manager.manager_scale import (
    SCALE_HISTORY_MISSING_REASON,
    ScalePercentile,
    load_scale_history,
    pool_assets_for_tier,
    redeem_stat,
    scale_percentile,
)
from app.services.manager.manager_scale_trend import build_scale_trend

#: 算法版本：任何口径变化（窗口、因子构造、阈值）都必须 bump —— 否则旧缓存会冒充新值。
#: v2（2026-12-24）：新增 `holdings` 穿透块（#4041）、α 收缩区间（#4042）、可选腿（#4042）。
#: v3（2026-12-25）：相关性排除同基金 A/C 份额；v4（2026-12-27，#4165）：事实层六维度；
#: v6（2026-12-30）：新增超额形态诊断块与持有人资金加权/净值增长差额。
ALGO_VERSION = 'v6'

#: 回归与象限窗口（自然年）
WINDOW_YEARS = 3
#: 相关矩阵默认窗口（自然日）；另一档「任职以来」由调用方显式要求
CORR_WINDOW_DAYS = 365
#: 深跌锚点阈值（郑希那份报告用的 −35%）
DEEP_DD_THRESHOLD = -0.35

#: 因子腿**默认**指数（2026-12-23 定稿，全部 `price_mode='raw'`）。可选组合见
#: `manager_legs.PRESETS`（#4042）；下面四个常量保留为默认口径的锚点（测试与文档引用）：
#: 市场=偏股混合型基金指数（同类的平均，比合同基准更能说明真实能力）、
#: 小盘=万得微盘股、成长价值=大盘成长−大盘价值（**市值中性**，见 manager_attribution 注释）。
BENCH_MARKET = '885001.WI'
LEG_SMALL = '8841431.WI'
LEG_GROWTH = '399372.SZ'
LEG_VALUE = '399373.SZ'
FACTOR_INDEX_CODES: Tuple[str, ...] = (BENCH_MARKET, LEG_SMALL, LEG_GROWTH, LEG_VALUE)


@dataclass(frozen=True)
class AnalysisInputs:
    """一次分析的全部输入标识，也是 fingerprint 的原料。"""

    mgr_code: str
    subject_fund_code: Optional[str]
    window_start: date
    window_end: date
    #: 各数据源指纹原料（key → 字符串）。行情/净值是纯 ISO 日期；fact 维度是复合指纹串
    #: （如 `|` 拼接的 `matrix` / 带 `|n=` 计数的 `peer_risk`），**不可当日期读**。缺源为 None
    marks: Dict[str, Optional[str]]
    #: 用户对市值档的人工认定 `(tier, updated_at_iso)`；无认定为 None。
    #: **必须进指纹**：档位参与结论层，改了不重算就是拿旧档位冒充新档位。
    tier_override: Optional[Tuple[str, Optional[str]]] = None
    #: 因子腿预设 key（`manager_legs.PRESETS`）。**必须进指纹**：换腿等于换口径，
    #: 两套腿的指数截止日恰好相同就会撞指纹，页面就会拿上一次口径的结论冒充这一次。
    legs: str = manager_legs.DEFAULT_KEY
    #: 经理在管 / 曾管基金事实块（#4157，代表作在线核对的唯一真相源）。**必须进指纹**：
    #: 任期回填或卸任变动会改变在管集合，旧结论不能冒充新口径。
    manager_funds: Optional[Dict[str, Any]] = None
    #: 界面「数据截至」用的纯日期：只取行情/净值两类纯日期 marks 的最大值。
    #: 不能对 `marks` 整体取 max——fact marks 是含 `|` 的复合指纹串，ASCII `|`（124）
    #: 大于数字，任何含 `matrix` / `career` mark 的经理都会把它当日期显示成
    #: `||2026-09-30|…`。
    as_of: Optional[str] = None


def _sha(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode('utf-8')).hexdigest()


def build_fingerprint(inputs: AnalysisInputs) -> str:
    """输入指纹。**四要素缺一不可**；`marks` 逐源写入（只取最小值会漏掉未成为最小值的源前进）。"""
    return _sha(
        {
            'algo': ALGO_VERSION,
            'cap_tier_algo': CAP_TIER_VERSION,
            'fact_caliber': FACT_CALIBER_VERSION,
            'mgr': inputs.mgr_code,
            'subject': inputs.subject_fund_code,
            'window': [inputs.window_start.isoformat(), inputs.window_end.isoformat()],
            'marks': inputs.marks,
            'tier_override': list(inputs.tier_override) if inputs.tier_override else None,
            'legs': inputs.legs,
            'legs_caliber': manager_legs.CALIBER_VERSION,
            'manager_funds': inputs.manager_funds,
        }
    )


def _resolve_manager(db: Session, mgr_code: str) -> Optional[Manager]:
    """入参可能是 `MGR_<code>`（自选/搜索 symbol）或大写裸码，必须走 `bare_manager_code`。

    漏剥前缀 ⇒ `mgr_code == 'mgr_5cce…'` 恒零命中 ⇒ 每个经理详情页都 404
    （2026-12-23 实测：`manager-profile` 走同一归一返回 200，本端点 404）。
    """
    code = bare_manager_code(mgr_code)
    if not code:
        return None
    return db.query(Manager).filter(Manager.mgr_code == code).first()


def _manager_fund_codes(db: Session, manager: Manager) -> List[str]:
    """在管 + 曾管的全部基金代码（走 `managers.funds` 关联，不自己拼表名）。

    为什么含已卸任：相关性那张图要看「同一经理名下几只是不是同一只基金」，
    刚卸任的那只恰恰是最有信息量的一条（用户手上可能还拿着）。
    """
    return sorted({f.fund_code for f in (manager.funds or []) if f and f.fund_code})


def _pick_subject(db: Session, mgr_id: int, fund_codes: Sequence[str], since: date) -> Optional[str]:
    """挑主标的：**优先代表作**，取不到再退「窗口内净值点数最多的基金」。

    为什么允许退：代表作按「在任满 1 年 + 任期年化」选，不代表它在库里有净值序列；
    硬绑代表作会让一批经理整块分析空白。退化时由 `subject.is_representative=False`
    如实告知——「这不是代表作」是用户有权知道的事实。
    """
    candidate = select_representative_candidate(db, mgr_id)
    if candidate and candidate.get('fund_code') in fund_codes:
        return candidate['fund_code']
    # 退化分支：一次 GROUP BY 取齐窗口内净值点数（旧实现逐只 count，N 条 SQL）
    from app.domains.funds.models import DailyWorth  # noqa: PLC0415

    q = db.query(DailyWorth.fund_code, func.count(DailyWorth.id)).filter(
        DailyWorth.fund_code.in_(list(fund_codes)), DailyWorth.date >= since
    )
    counts = dict(q.group_by(DailyWorth.fund_code).all())
    best: Optional[Tuple[int, str]] = None
    for code in fund_codes:
        count = counts.get(code) or 0
        if count and (best is None or count > best[0]):
            best = (count, code)
    return best[1] if best else None


def _load_nav_points(db: Session, fund_code: str, since: date) -> List[Tuple[date, Any]]:
    """`[(date, acc_nav or unit_nav)]` 升序。口径与 `fund_metrics.load_nav_points` 一致：
    **累计净值优先**——单位净值在分红除权日会造出假负收益（见 `manager_returns` 注释）。
    """
    from app.domains.funds.models import DailyWorth  # noqa: PLC0415

    rows = (
        db.query(DailyWorth.date, DailyWorth.acc_nav, DailyWorth.unit_nav)
        .filter(DailyWorth.fund_code == fund_code, DailyWorth.date >= since)
        .order_by(DailyWorth.date)
        .all()
    )
    return [(d, acc if acc is not None else unit) for d, acc, unit in rows]


def _load_index_points(db: Session, index_code: str, since: date) -> List[Tuple[date, Any]]:
    rows = (
        db.query(IndexDaily.trade_date, IndexDaily.close)
        .filter(IndexDaily.index_code == index_code, IndexDaily.trade_date >= since)
        .order_by(IndexDaily.trade_date)
        .all()
    )
    return [(d, close) for d, close in rows if close is not None]


def _latest_mark(db: Session, table: str, code: str, code_column) -> Optional[str]:
    """某数据源该标的的最新日期（ISO）；无数据返回 None。

    `table` 只用白名单二选一（`daily_worth` / `index_daily`）——把表名参数化就要防注入，
    而这里恰好只有两条固定链路，写死比加一层校验干净。
    """
    if table == 'index_daily':
        row = (
            db.query(IndexDaily.trade_date)
            .filter(IndexDaily.index_code == code)
            .order_by(IndexDaily.trade_date.desc())
            .first()
        )
    else:
        from app.domains.funds.models import DailyWorth  # noqa: PLC0415

        row = db.query(DailyWorth.date).filter(DailyWorth.fund_code == code).order_by(DailyWorth.date.desc()).first()
    if not row or row[0] is None:
        return None
    value = row[0]
    return value.isoformat() if hasattr(value, 'isoformat') else str(value)[:10]


def _collect_inputs(
    db: Session,
    manager: Manager,
    tier_override: Optional[Dict[str, Any]] = None,
    preset: Optional[manager_legs.LegPreset] = None,
) -> AnalysisInputs:
    preset = preset or manager_legs.resolve(None)
    fund_codes = _manager_fund_codes(db, manager)
    window_end = date.today()
    window_start = date(window_end.year - WINDOW_YEARS, window_end.month, window_end.day)
    subject = _pick_subject(db, manager.id, fund_codes, window_start)
    marks: Dict[str, Optional[str]] = {}
    # 行情/净值两类 marks 是纯 ISO 日期，也是「数据截至」的唯一候选；
    # fact marks 是复合指纹串（`|` 拼接 / 带计数），不得参与 as_of 取值。
    date_marks: List[str] = []
    # 截止日按**这一套腿用到的指数**取：换腿后 marks 的 key 集合随之变化，
    # 这也是 `legs` 仍要单独进指纹的原因（两套腿恰好同日截止时不能只靠 marks 区分）。
    for code in manager_legs.index_codes(preset):
        mark = _latest_mark(db, 'index_daily', code, None)
        marks[code] = mark
        if mark:
            date_marks.append(mark)
    nav_mark = _latest_mark(db, 'daily_worth', subject, None) if subject else None
    marks[subject or ''] = nav_mark
    if nav_mark:
        date_marks.append(nav_mark)
    # 新维度数据源（#4165）：持仓/行业/规模/同类风险/季报快照/费率的最新状态进指纹
    marks.update(collect_fact_marks(db, manager.mgr_code, subject))
    override_pair = (tier_override['tier'], tier_override.get('updated_at')) if tier_override else None
    return AnalysisInputs(
        mgr_code=manager.mgr_code,
        subject_fund_code=subject,
        window_start=window_start,
        window_end=window_end,
        marks=marks,
        tier_override=override_pair,
        legs=preset.key,
        manager_funds=build_manager_funds_fact(db, manager),
        as_of=max(date_marks) if date_marks else None,
    )


# ── 四块计算 ──


def _cap_tier_block(
    db: Session,
    subject: Optional[str],
    is_representative: bool,
    override: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """市值档：数据推定 + 用户认定，**两者分开呈现、永不合并**。

    `source` 是必填语义：用户看到「小盘」时必须知道这是**算出来的**还是**用户指定的**
    ——否则结论层的档位就变成了一个没有出处的数字（本项目被这条坑过多次）。
    """
    # 无持仓披露时**仍然应用用户认定**：数据缺失恰恰是这个功能存在的理由，
    # 在这里 return 掉等于把用户唯一的补救手段也一起丢了。
    if not subject:
        return {'available': False, 'reason': '无可分析的在管基金'}
    result = build_fund_cap_tier(db, subject)
    if result is None:
        user_tier = override['tier'] if override else None
        return {
            'available': user_tier is not None,
            'tier': None,
            'inferred': None,
            'confidence': None,
            'threshold_met': False,
            'effective': user_tier,
            'source': 'user' if user_tier else 'unspecified',
            'conflict': False,
            'conflict_note': None,
            'user_note': override.get('note') if override else None,
            'override_updated_at': override.get('updated_at') if override else None,
            'reason': '该基金无持仓披露，无法判定市值档' + ('（当前档位由用户指定）' if user_tier else ''),
        }
    inferred = result.inferred
    user_tier = override['tier'] if override else None
    # 冲突判定只看「数据给出了档」的情况：数据判不出来时的改选是**补信息**，不是冲突
    conflict = bool(user_tier and result.tier and user_tier != result.tier)
    effective = user_tier or result.tier
    if user_tier:
        source = 'user'
    elif result.tier:
        source = 'data'
    else:
        source = 'unspecified'
    conflict_note = None
    if conflict:
        conflict_note = (
            f'数据判定为「{result.tier}」（前十大含权累计 {result.confidence:.2f}%），你指定为「{user_tier}」'
        )
    return {
        'available': effective is not None,
        'tier': result.tier,
        'inferred': inferred,
        'confidence': None if result.confidence is None else round(result.confidence, 2),
        'threshold_met': result.threshold_met,
        'effective': effective,
        'source': source,
        'conflict': conflict,
        'conflict_note': conflict_note,
        'user_note': override.get('note') if override else None,
        'override_updated_at': override.get('updated_at') if override else None,
        'shares': {k: round(v, 2) for k, v in result.shares.items()},
        'micro_purity': None if result.micro_purity is None else round(result.micro_purity, 2),
        'a_share_pct': round(result.a_share_pct, 2),
        'non_a_pct': round(result.non_a_pct, 2),
        'unmatched_pct': round(result.unmatched_pct, 2),
        'reason': result.reason,
        'basis': f'{result.basis}（{result.caliber}）',
        'is_representative': is_representative,
    }


def _attribution_block(
    fund_returns: Dict[date, float],
    factor_returns: Dict[str, Dict[date, float]],
    dropped: int,
    legs: Optional[Dict[str, Dict[date, float]]] = None,
) -> Dict[str, Any]:
    if len(fund_returns) < 30:
        return {'available': False, 'reason': f'窗口内净值点不足（{len(fund_returns)} 个）'}
    if legs is None:
        legs = build_factor_legs(
            factor_returns.get(BENCH_MARKET, {}),
            factor_returns.get(LEG_GROWTH, {}),
            factor_returns.get(LEG_VALUE, {}),
            factor_returns.get(LEG_SMALL, {}),
        )
    if not all(legs.get(k) for k in (FACTOR_MARKET, FACTOR_SIZE, FACTOR_STYLE)):
        return {'available': False, 'reason': '风格参照数据不完整（指数序列缺失），无法做回归'}
    reg = factor_regression(fund_returns, legs)
    if reg.alpha_annual is None:
        return {'available': False, 'reason': f'回归样本不足（n={reg.n}，自由度不够）'}
    return {
        'available': True,
        'alpha_annual': round(reg.alpha_annual * 100, 2),
        'alpha_t': None if reg.alpha_t is None else round(reg.alpha_t, 2),
        'significant': reg.significant,
        'betas': {k: round(v, 3) for k, v in reg.betas.items()},
        't_stats': {k: round(v, 2) for k, v in reg.t_stats.items()},
        'r2': None if reg.r2 is None else round(reg.r2, 4),
        'n': reg.n,
        'sample_short': reg.sample_short,
        'dropped_points': dropped,
        'style_div_drift_annual': STYLE_DIV_DRIFT_ANNUAL,
        'basis': reg.basis,
        # 收缩区间（#4042）：只作敏感性展示，**不进 conclusion 的 satisfied 计数**
        'shrinkage': _shrinkage_block(reg),
    }


def _shrinkage_block(reg: Any) -> Dict[str, Any]:
    """α 的贝叶斯收缩区间（#4042）。只序列化，判定全在 `manager_attribution.shrink_alpha`。

    为什么单独一个函数：收缩的每个数字都要能回溯到「先验 + 回归标准误」两件原料，
    在 `_attribution_block` 里内联计算会把这两个原料藏进长表达式。
    """
    result = shrink_alpha(reg.alpha_annual, reg.alpha_t)
    return {
        'available': result.available,
        'prior_mean_annual': round(result.prior_mean_annual * 100, 2),
        'prior_sd_annual': round(result.prior_sd_annual * 100, 2),
        'posterior_mean_annual': None
        if result.posterior_mean_annual is None
        else round(result.posterior_mean_annual * 100, 2),
        'low_annual': None if result.low_annual is None else round(result.low_annual * 100, 2),
        'high_annual': None if result.high_annual is None else round(result.high_annual * 100, 2),
        'se_annual': None if result.se_annual is None else round(result.se_annual * 100, 2),
        # 「区间跨 0」= 这点 α 与运气无法区分——用户最该看到的一句，由后端判定
        'interval_includes_zero': (
            None
            if result.low_annual is None or result.high_annual is None
            else bool(result.low_annual <= 0 <= result.high_annual)
        ),
        'reason': result.reason,
        'basis': result.basis,
    }


def _quadrant_block(
    fund_returns: Dict[date, float],
    factor_returns: Dict[str, Dict[date, float]],
    legs: Optional[Dict[str, Dict[date, float]]] = None,
    market_code: str = BENCH_MARKET,
) -> Dict[str, Any]:
    if legs is None:
        legs = build_factor_legs(
            factor_returns.get(BENCH_MARKET, {}),
            factor_returns.get(LEG_GROWTH, {}),
            factor_returns.get(LEG_VALUE, {}),
            factor_returns.get(LEG_SMALL, {}),
        )
    if not legs.get('style') or not legs.get('size'):
        return {'available': False, 'reason': '风格参照数据不完整（指数序列缺失），无法划分象限'}
    # 象限判定用**市场指数原始收益**（不是市场因子腿：那条是 0，判象限没意义）
    result = quadrant_matrix(fund_returns, factor_returns.get(market_code, {}), legs[FACTOR_STYLE], legs[FACTOR_SIZE])
    if not result.total_months:
        return {'available': False, 'reason': '窗口内无可用自然月'}
    return {
        'available': True,
        'total_months': result.total_months,
        'unclassified_months': result.unclassified_months,
        'current_key': result.current_key,
        'cells': [
            {
                'key': c.key,
                'label': c.label,
                'months': c.months,
                'mean_excess': None if c.mean_excess is None else round(c.mean_excess * 100, 2),
                'win_rate': None if c.win_rate is None else round(c.win_rate * 100, 1),
            }
            for c in result.cells
        ],
        'basis': result.basis,
    }


def _drawdown_block(points: Sequence[Tuple[date, Any]]) -> Dict[str, Any]:
    if len(points) < 2:
        return {'available': False, 'reason': '净值点不足'}
    stat = drawdown_stat(points)
    anchor = deep_drawdown_anchor(points, threshold=DEEP_DD_THRESHOLD)
    return {
        'available': True,
        'max_drawdown': round(stat.max_drawdown * 100, 2),
        'current_drawdown': round(stat.current_drawdown * 100, 2),
        'peak_date': stat.peak_date.isoformat() if stat.peak_date else None,
        'trough_date': stat.trough_date.isoformat() if stat.trough_date else None,
        'recovery_date': stat.recovery_date.isoformat() if stat.recovery_date else None,
        'recover_days': stat.recover_days,
        'anchor': {
            'threshold': DEEP_DD_THRESHOLD,
            'first_date': anchor.first_date.isoformat() if anchor.first_date else None,
            'further_drawdown': round(anchor.further_drawdown * 100, 2),
            'return_1y': None if anchor.return_1y is None else round(anchor.return_1y * 100, 2),
            'return_2y': None if anchor.return_2y is None else round(anchor.return_2y * 100, 2),
            'days_to_recover': anchor.days_to_recover,
            # 样本量必须展示：一个经理一生可能只有 2~3 次，n=1 的外推是叙事不是统计
            'occurrences': anchor.occurrences,
        },
        'basis': '累计净值口径（分红不制造假回撤）；修复天数按自然日',
    }


def _scale_block(db: Session, subject: Optional[str], tier: Optional[str]) -> Dict[str, Any]:
    """规模与份额（P1）：规模分位 + 近两季净赎回。

    两块都独立降级：
    - 规模分位依赖「同市值档池」，池子不足 20 只就**不给分位**（3 只算出的 P80 是噪音）；
    - 净赎回只依赖本基金自己的季频数据，通常可用。

    ⚠️ `pool_assets_for_tier` 会逐只判档（查持仓表），随时间线性变慢。当前只跑在
    分析缓存里（指纹命中就跳过），不会每次打开页面都算。
    """
    if not subject:
        return {'available': False, 'reason': '无可分析的在管基金'}
    points = load_scale_history(db, subject)
    if not points:
        return {
            'available': False,
            'reason': SCALE_HISTORY_MISSING_REASON,
        }

    redeem = redeem_stat(points)
    latest_assets = points[0].net_assets
    # 档位没判出来时**不是**「池子样本不足」，而是「连池子都没法建」——
    # 两种缺口的补救动作不同（前者多采数据，后者要用户认定或补判据证据），不能混说。
    if not tier:
        pct = ScalePercentile(
            available=False,
            self_assets=latest_assets,
            reason='市值档未判定（前十大证据不足且未人工指定），无法建立同市值档池',
        )
    else:
        pct = scale_percentile(pool_assets_for_tier(db, tier), latest_assets)

    return {
        'available': True,
        'net_assets': None if latest_assets is None else round(latest_assets, 4),
        'net_assets_period': points[0].report_date.isoformat(),
        'scale_percentile': {
            'available': pct.available,
            'percentile': None if pct.percentile is None else round(pct.percentile, 2),
            'pool_size': pct.pool_size,
            'reason': pct.reason,
        },
        'redeem': {
            'available': redeem.ratio is not None,
            'ratio': None if redeem.ratio is None else round(redeem.ratio, 2),
            'quarters': redeem.quarters,
            'subscribe': redeem.subscribe,
            'redeem': redeem.redeem,
            'opening_shares': redeem.opening_shares,
            'reason': redeem.reason,
        },
        'basis': '规模取季报期末净资产；分位为该市值档同类基金池内的位置；净赎回以期初份额为分母',
    }


def _conclusion_block(payload: Dict[str, Any]) -> Dict[str, Any]:
    """结论层：四条判据 → 三档跟踪强度（规则表见 `manager_conclusion`）。

    只做序列化，判定全在纯函数模块里——结论的每一条都必须能回溯到具体判据，
    在这里写 if/else 就等于把判据藏进视图层，事后没人能复核。
    """
    result = build_conclusion(payload)
    return {
        'tier': result.tier,
        'label': result.label,
        'summary': result.summary,
        'satisfied': result.satisfied,
        'available_count': result.available_count,
        'total_count': result.total_count,
        'coverage_note': result.coverage_note,
        'rules': result.rules,
    }


#: 相关矩阵最多算多少只（N² 对；20 只 = 190 对，再多图也读不动）
MAX_CORR_FUNDS = 20


def _assemble(
    db: Session,
    manager: Manager,
    inputs: AnalysisInputs,
    representative: bool,
    override: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    window_start = inputs.window_start
    fund_returns: Dict[date, float] = {}
    dropped = 0
    nav_points: List[Tuple[date, Any]] = []
    if inputs.subject_fund_code:
        nav_points = _load_nav_points(db, inputs.subject_fund_code, window_start)
        report = build_return_series(nav_points)
        fund_returns, dropped = report.series, len(report.dropped)

    preset = manager_legs.resolve(inputs.legs)
    market_code, small_code, growth_code, value_code = manager_legs.index_codes(preset)
    factor_returns: Dict[str, Dict[date, float]] = {}
    for code in (market_code, small_code, growth_code, value_code):
        points = _load_index_points(db, code, window_start)
        if points:
            factor_returns[code] = build_return_series(points).series
    legs = build_factor_legs(
        factor_returns.get(market_code, {}),
        factor_returns.get(growth_code, {}),
        factor_returns.get(value_code, {}),
        factor_returns.get(small_code, {}),
    )

    corr_since = date.today() - timedelta(days=CORR_WINDOW_DAYS)
    fund_codes = _manager_fund_codes(db, manager)
    fund_name = None
    if inputs.subject_fund_code:
        row = db.query(Fund.name).filter(Fund.fund_code == inputs.subject_fund_code).first()
        fund_name = row[0] if row else None

    payload: Dict[str, Any] = {
        'mgr_code': manager.mgr_code,
        'name': manager.name,
        'company': getattr(getattr(manager, 'company', None), 'name', None),
        'algo_version': ALGO_VERSION,
        'as_of': inputs.as_of,
        'window': {'start': window_start.isoformat(), 'end': inputs.window_end.isoformat(), 'years': WINDOW_YEARS},
        'subject': {
            'fund_code': inputs.subject_fund_code,
            'fund_name': fund_name,
            'is_representative': representative,
        },
        'cap_tier': _cap_tier_block(db, inputs.subject_fund_code, representative, override),
        'attribution': _attribution_block(fund_returns, factor_returns, dropped, legs),
        'quadrants': _quadrant_block(fund_returns, factor_returns, legs, market_code),
        'correlation': build_correlation_block(
            db,
            fund_codes,
            corr_since,
            load_nav_points=_load_nav_points,
            max_funds=MAX_CORR_FUNDS,
        ),
        'drawdown': _drawdown_block(nav_points),
        # 腿的口径与指数代码都进响应：页面要能说清「现在这套结论按什么算」，
        # 用户切过口径之后更需要这句（否则两个页面的 α 不同却看不出为什么）
        'legs': manager_legs.describe(preset),
        'legs_options': manager_legs.options(),
        # 代表作在线核对真相源（#4157）：只列代码，不做二次计算
        'manager_funds': inputs.manager_funds,
        'factor_codes': {
            'market': market_code,
            'small': small_code,
            'growth': growth_code,
            'value': value_code,
        },
        # 持仓穿透（#4041）：最新报告期前十大 vs 基准同期涨幅 + 集中度趋势
        'holdings': build_holdings_penetration(
            db,
            inputs.subject_fund_code,
            benchmark_returns=factor_returns.get(market_code, {}),
        ),
    }
    # 规模/份额块要在结论层之前：两条规则读它（档位用 effective，含用户认定）
    payload['scale'] = _scale_block(db, inputs.subject_fund_code, payload['cap_tier'].get('effective'))
    # 规模稀释 × 资金流：滚动 α 复用上面的 fund_returns / legs，不另算第二份口径
    payload['scale_trend'] = build_scale_trend(db, inputs.subject_fund_code, fund_returns, legs)
    # 超额形态：复用同一份日收益/基准序列，回答「超额是否靠少数月份爆发」
    payload['excess_shape'] = build_excess_shape(fund_returns, factor_returns.get(market_code, {}))
    # 事实层维度扩展（#4165）：持仓明细/规模容量/持有人/财务/同类分位/证据锚点
    payload.update(build_fact_dimensions(db, manager.mgr_code, inputs.subject_fund_code, payload, mgr_id=manager.id))
    # 结论层**最后**装配：消费上面各块结果，不重算指标（两处口径迟早对不上）
    payload['conclusion'] = _conclusion_block(payload)
    # 改判条件面板消费结论层（同一份规则表），再给「什么条件下改看」的可核验清单
    payload['review_conditions'] = build_review_conditions(payload)
    return attach_fund_names(db, payload)


def build_manager_deep_analysis(
    db: Session,
    mgr_code: str,
    refresh: bool = False,
    tier_override: Optional[Dict[str, Any]] = None,
    on_first_analysis: Optional[Callable[[], None]] = None,
    legs: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """经理深度分析聚合（带指纹缓存）。经理不存在返回 `None`（由视图转 404）。

    `refresh=True` 跳过读缓存但仍写缓存——刷新不该只换来「同样的旧值」。

    `tier_override` 是**视图层从 user 域读出**的用户认定（本服务不碰 user 域，见模块
    docstring）。它进指纹：用户改了档位，那份按旧档位算出的结论必须失效，否则页面
    会继续展示旧档位下的结论，而用户以为自己已经改过了。

    `on_first_analysis` 是**视图层注入的配额钩子**（#4038，扣额在 user 域）：仅在确认
    同 `(mgr_code, fingerprint)` 缓存行不存在、即真正要新算之前调用一次；命中缓存或
    `refresh` 覆盖既有行都不调用，从而「同一经理命中缓存 0 扣额、新经理首次计算 +1」。
    钩子抛 `SBException(USAGE_LIMIT_EXCEEDED)` 时直接中止，不计算也不写缓存。
    """
    manager = _resolve_manager(db, mgr_code)
    if manager is None:
        return None

    preset = manager_legs.resolve(legs)
    inputs = _collect_inputs(db, manager, tier_override, preset)
    fingerprint = build_fingerprint(inputs)

    # 同指纹既有行：既用于命中判定，也用于 refresh 路径判「是否重复扣额」
    existing = (
        db.query(ManagerAnalysisCache)
        .filter(ManagerAnalysisCache.mgr_code == manager.mgr_code, ManagerAnalysisCache.fingerprint == fingerprint)
        .first()
    )
    if not refresh and existing is not None:
        payload = dict(existing.payload_json)
        payload['cached'] = True
        payload['fact_fingerprint'] = fingerprint
        payload['computed_at'] = existing.computed_at.isoformat() if existing.computed_at else None
        # 旧缓存行把复合指纹串（含 `|`）当 as_of 存了进来（见 AnalysisInputs.as_of 注释）：
        # 指纹没变，缓存照命中也该用本次重算出的纯日期覆盖，否则旧污染永远显示在页面上
        payload['as_of'] = inputs.as_of
        # 旧缓存行可能没有 fund_names：读缓存时补一次，不因此重算整份分析
        return attach_fund_names(db, payload)

    # 真正的新分析（无缓存行）才扣「首次分析」配额；超限在开算前中止
    if existing is None and on_first_analysis is not None:
        on_first_analysis()

    candidate = select_representative_candidate(db, manager.id)
    is_representative = bool(candidate and candidate.get('fund_code') == inputs.subject_fund_code)
    payload = _assemble(db, manager, inputs, is_representative, tier_override)
    payload['cached'] = False
    # 判断层缓存键要用本次事实指纹（契约 §2）：旧缓存行可能没有该字段，统一在出口回显。
    payload['fact_fingerprint'] = fingerprint

    # 同指纹重算（`refresh=True` 的路径）必须**更新**既有行，不能 add。
    # 直接 `db.add` 会撞 `uq_manager_analysis_cache_key`，然后被 except 兜底成
    # 「读缓存」——「刷新」变成「原样返回旧值」，而且看起来一切正常。
    row = existing
    if row is None:
        row = ManagerAnalysisCache(
            mgr_code=manager.mgr_code,
            fingerprint=fingerprint,
            algo_version=ALGO_VERSION,
            as_of=payload.get('as_of'),
            payload_json=payload,
        )
        db.add(row)
    else:
        row.payload_json = payload
        row.as_of = payload.get('as_of')
        row.computed_at = now_shanghai()
    try:
        db.commit()
    except Exception:  # noqa: BLE001 - 并发写入同键：撞唯一约束时回滚并复用已有行
        db.rollback()
        cached = (
            db.query(ManagerAnalysisCache)
            .filter(ManagerAnalysisCache.mgr_code == manager.mgr_code, ManagerAnalysisCache.fingerprint == fingerprint)
            .first()
        )
        if cached is not None:
            payload = dict(cached.payload_json)
            payload['cached'] = True
            payload['fact_fingerprint'] = fingerprint
            payload['as_of'] = inputs.as_of
            return attach_fund_names(db, payload)
        raise

    payload['computed_at'] = row.computed_at.isoformat() if row.computed_at else None
    # 写入路径顺手做缓存清理（#4039）：指纹含「窗口起点 + 各源最新日期」，随「今天」变，
    # 所以同一经理每天都会多一行。膨胀发生在这一步，在源头压掉最省事；失败不影响返回值。
    manager_cache_prune.after_write(db, manager.mgr_code)
    return payload


def suggest_tier_for(db: Session, mgr_code: str) -> Optional[str]:
    """取某位经理的**算法建议档**，只用于「用户认定」的留痕（失败返 `None` 不抛）。

    为什么放在服务里而不是视图：视图只做 HTTP 编排（`decisions.md` 2026-09-19 视图层
    职责边界）。留痕数据取不到**不该**让「保存用户判断」失败——用户的操作是主事，
    我们的留痕是附带的，故这里吞掉异常并降级为 `None`（Python 侧只有这一处吞）。
    """
    try:
        payload = build_manager_deep_analysis(db, mgr_code)
    except Exception:  # noqa: BLE001 - 留痕失败不该挡住用户保存
        return None
    if not payload:
        return None
    return payload.get('cap_tier', {}).get('inferred')


__all__ = [
    'ALGO_VERSION',
    'WINDOW_YEARS',
    'CORR_WINDOW_DAYS',
    'DEEP_DD_THRESHOLD',
    'BENCH_MARKET',
    'LEG_SMALL',
    'LEG_GROWTH',
    'LEG_VALUE',
    'FACTOR_INDEX_CODES',
    'MAX_CORR_FUNDS',
    'AnalysisInputs',
    'build_fingerprint',
    'build_manager_deep_analysis',
    'suggest_tier_for',
]
