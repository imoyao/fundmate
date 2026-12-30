# -*- coding: utf-8 -*-
"""自选体检第一期：持仓/自选基金的客观事实卡（#3724）。

只回答「这只基金现在有哪些值得关注的事实」，**不做**卖出/替换/加仓建议，
也不承诺收益。数据全部来自本地快照：user 域取持仓/自选 symbol，market 域读
``funds`` / ``fund_risk_metrics`` / 经理任期；请求路径零外部调用。

口径纪律：
- 风险快照只认 ``caliber_version=CALIBER_VERSION`` 且 ``basis='acc_nav'``，
  缺失或口径不一致 → ``None``，绝不写 0；
- 同类分位走 ``peer_percentiles_for``（样本不足时该指标缺席）；
- 标签只陈述事实：大仓位浮亏、浮亏拖累较大、回撤较大、规模偏低、
  同类排名靠后、经理任期短；数据不足时写「数据不足」，不猜「健康」。
- 持仓权重与浮亏拖累的分母是**投资类总市值**，与自选页「持仓市值」列同源
  （``summary_service.get_distributions`` 的「投资理财」切片），不在这里另算一份。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.money import Money
from app.services.fund.fund_compare import CAVEATS, COMPARE_METRICS, _number, _risk_snapshot
from app.services.fund.fund_risk_ranking import peer_percentiles_for

#: 回撤绝对值超过此值标注「回撤较大」。
#: 单位=百分数：本地 fund_risk_metrics 快照存的是百分数（-22.82 表示 -22.82%，
#: fund_risk_metrics.py 里 max_drawdown 由 `*100` 得出）。注意与黑马健康度的
#: DRAWDOWN_WARN=0.30 **数值相同但单位不同**——那边读 FOF 源端小数（-0.308659），
#: 这里读本地快照百分数，切勿以「同一阈值」为由互相照抄（2026-12-17 单位 bug 根因）。
DRAWDOWN_WARN = 30.0
#: 基金规模低于此值标注「规模偏小」（亿元）。
SCALE_WARN = 2.0
#: 同类分位低于此值标注「同类表现靠后」。
#: 单位=0~100：peer_percentiles.percentile_rank 返回 0~100（fund_peer_rank.py:63-72），
#: 不是 0~1 小数；旧值 0.20 导致只有分位恰好为 0 才触发，标签形同虚设。
PEER_WARN = 20.0
#: 在管任期不足一年标注「经理在任时间短」。
TENURE_WARN_DAYS = 365
#: 单只基金持仓市值占「投资类总市值」≥ 此值（%）视为**大仓位**（#3724 补充）。
#: 5% = 组合的二十分之一，超过它时单只基金的涨跌已能实质影响组合结果；
#: 家庭实测（132 只基金、17.4 万条持仓）最高集中度约 5.4%，阈值再往上就永不触发。
#: 与 ``rebalance_reference_rules.WATCH_WEIGHT_PCT=20`` **不是同一个口径**：
#: 那是「单一标的再平衡观察」，这里是「这只基金在我组合里算不算重仓」，别互相照抄。
HOLDING_HEAVY_PCT = 5.0
#: 单只基金浮亏 ≥ 投资类总市值的此值（%）标注「浮亏拖累较大」（#3724 补充）。
#: 用「占组合的比例」而不是「自身收益率」：分散组合里平均仓位约 1%，0.5% 的拖累
#: 已相当于一只平均仓位腰斩；而 3 元仓位跌 46% 对组合没有影响，不该报警。
HOLDING_LOSS_DRAG_PCT = 0.5
#: 一次最多体检的基金数（用户持仓+自选实测约 500，留余量）。
MAX_ITEMS = 800

#: 「事实异常」标签集：只有这些算异常；「风险指标数据不足」是数据状态，
#: 不是基金的问题，不进异常组（2026-12-17 重构：默认只列异常、其余折叠）。
#: 前两项是**持仓维度**（这只基金在我组合里的位置），其余是**基金维度**；
#: 持仓维度排在前面，因为它回答的是用户最先关心的问题「这只套住我的钱吗」。
ABNORMAL_LABELS = (
    '大仓位浮亏',
    '浮亏拖累较大',
    '近三年最大回撤较大',
    '最新规模偏小',
    '同类表现靠后',
    '在管经理任期较短',
)
DATA_MISSING_LABEL = '风险指标数据不足'


def _bare_fund_code(symbol: str) -> str:
    """只收场外基金形态（裸 6 位 / ``xxxxxx.OF``）；场内股票与 ETF 不进一期。

    ``SH600519`` / ``SZ159915`` 抽数字后也是 6 位，但它们不是场外基金；
    这类 symbol 在体检里应被跳过而不是误标成同名基金。
    """
    text = (symbol or '').strip()
    if len(text) == 6 and text.isdigit():
        return text
    if len(text) == 9 and text.endswith('.OF') and text[:6].isdigit():
        return text[:6]
    return ''


def _fund_symbols(holding: Sequence[str], watchlist: Sequence[str]) -> Tuple[List[str], Dict[str, str]]:
    """合并两个 symbol 集合：只保留场外基金裸码，标注来源；稳定排序。"""
    source: Dict[str, str] = {}
    for symbol in holding:
        code = _bare_fund_code(symbol)
        if code:
            source[code] = 'both' if code in source else 'holding'
    for symbol in watchlist:
        code = _bare_fund_code(symbol)
        if code:
            source[code] = 'both' if code in source else 'watchlist'
    return sorted(source)[:MAX_ITEMS], source


def investment_total_market_value(db: Session, family_id: Optional[int]) -> Optional[float]:
    """投资类总市值（元）——持仓权重与浮亏拖累的分母（#3724 补充）。

    直接复用 ``summary_service.get_distributions`` 的「投资理财」大类切片：持仓市值
    （已按 ``EXCHANGE_RATES`` 折算）剔除货基 / 逆回购等现金等价物，再并入通用资产里
    归一到投资理财的非负债项。**不在这里另算一份**——自选页「持仓市值」列的占比
    （``useInvestmentTotalMv``）与本页同分母，否则同一只基金在两页显示不同权重，
    用户无法判断哪个是真的。

    取不到（无投资类资产、切片缺席）返回 ``None``：调用方据此把比例留空，
    而不是写 0（「没有分母」与「占比 0%」是两件事）。
    """
    if family_id is None:
        return None
    from app.core.constants import CATEGORY_META
    from app.services.summary_service import get_distributions

    label = CATEGORY_META['investment'][0]
    for row in get_distributions(db, family_id).get('category_distribution') or []:
        if row.get('name') != label:
            continue
        value = row.get('value')
        if isinstance(value, (int, float)) and value > 0:
            return float(value)
    return None


def _holding_ratios(
    value_yuan: float, pnl: float, investment_total_mv: Optional[float]
) -> Tuple[Optional[float], Optional[float]]:
    """持仓两列比例（%）：占投资类总市值的权重 / 浮亏拖累；分母未知返回 (None, None)。

    拆成纯函数：这两个比例与分母是否有效是同一件事，放在分支里会顶高
    ``holdings_by_fund`` 的圈复杂度（services 层闸门 ≤ 20）且两处各写一遍判断。
    """
    if not isinstance(investment_total_mv, (int, float)) or investment_total_mv <= 0:
        return None, None
    total = float(investment_total_mv)
    return (
        round(value_yuan / total * 100, 2),
        round(max(0.0, -pnl) / total * 100, 2),
    )


def holdings_by_fund(
    user_db: Session,
    *,
    family_id: Optional[int],
    today: Optional[date] = None,
    investment_total_mv: Optional[float] = None,
) -> Dict[str, Dict[str, Any]]:
    """按基金裸码汇总当前家庭的真实持仓（user 域，只读）。

    「当前持仓」一律走 ``common.position_scope.active_holdings``：E 账户 ``shadow``
    镜像行与已清仓 ``cleared`` 行都不得进统计。市值逐行走唯一口径
    ``position_valuation.market_value_cents``（处理人工覆盖与 balance 模式），
    成本走 ``Money.multiply_price_quantity``（价格 0.0001 元 × 份额 0.0001 份 → 分）。

    没有有效份额且市值为 0 的标的不产出条目（前端拿到 ``None`` 即降级为「—」）。
    只收 ``asset_type='fund'``：6 位股票代码与基金裸码同形，不能混进基金汇总。

    ``investment_total_mv`` 是投资类总市值（``investment_total_market_value`` 的产物）：
    给了才算 ``weight_pct`` / ``loss_drag_pct``，没给就是 ``None``（分母未知，
    不猜、不拿本表合计顶替——那会让「占比」随筛选范围漂移，见 ``useInvestmentTotalMv``）。
    """
    from app.domains.positions.models import Position
    from app.services.common.position_scope import active_holdings
    from app.services.position.position_valuation import market_value_cents

    if family_id is None:
        return {}
    base = today or date.today()
    rows = (
        active_holdings(user_db.query(Position))
        .filter(
            Position.family_id == family_id,
            func.lower(Position.asset_type) == 'fund',
        )
        .all()
    )
    buckets: Dict[str, Dict[str, Any]] = {}
    for pos in rows:
        code = _bare_fund_code(pos.symbol)
        if not code:
            continue
        bucket = buckets.setdefault(
            code,
            {
                'value_cents': 0,
                'cost_cents': 0,
                'quantity_units': 0,
                'accounts': set(),
                'first_date': None,
            },
        )
        bucket['value_cents'] += market_value_cents(pos)
        bucket['cost_cents'] += Money.multiply_price_quantity(pos.avg_price or 0, pos.quantity or 0)
        bucket['quantity_units'] += pos.quantity or 0
        account = (pos.account_name or '').strip()
        if account:
            bucket['accounts'].add(account)
        confirmed = pos.confirm_date
        if isinstance(confirmed, date):
            first = bucket['first_date']
            if first is None or confirmed < first:
                bucket['first_date'] = confirmed

    result: Dict[str, Dict[str, Any]] = {}
    for code, bucket in buckets.items():
        if not bucket['quantity_units'] and not bucket['value_cents']:
            continue
        quantity = Money.min_unit_to_shares(bucket['quantity_units'])
        value_yuan = Money.cents_to_yuan(bucket['value_cents'])
        cost_yuan = Money.cents_to_yuan(bucket['cost_cents'])
        pnl = value_yuan - cost_yuan
        first = bucket['first_date']
        weight_pct, loss_drag_pct = _holding_ratios(value_yuan, pnl, investment_total_mv)
        result[code] = {
            'market_value': round(value_yuan, 2),
            'pnl': round(pnl, 2),
            # 百分数口径：18.40 表示 +18.40%（与 checkupModel.formatRate 同语义）。
            'pnl_percent': round(pnl / cost_yuan * 100, 2) if cost_yuan else None,
            # 占投资类总市值的权重（%）与浮亏拖累（%）：与自选页「持仓市值」列同分母。
            # 两个数分开：仓位大但只亏一点 / 仓位小但亏得狠是两种事实，标签分别陈述。
            'weight_pct': weight_pct,
            'loss_drag_pct': loss_drag_pct,
            'quantity': round(quantity, 4),
            'cost_price': round(cost_yuan / quantity, 4) if quantity else None,
            'accounts': sorted(bucket['accounts']),
            'holding_days': (base - first).days if first else None,
        }
    return result


def _fund_meta(db: Session, codes: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    """market 域批量取基金名/类型/规模；无记录不造占位行。"""
    from app.domains.funds.models import Fund

    if not codes:
        return {}
    result: Dict[str, Dict[str, Any]] = {}
    for start in range(0, len(codes), 500):
        rows = (
            db.query(Fund.fund_code, Fund.name, Fund.fund_type_id, Fund.scale)
            .filter(Fund.fund_code.in_(codes[start : start + 500]))
            .all()
        )
        for code, name, type_id, scale in rows:
            result[code] = {
                'fund_name': name,
                'fund_type_id': type_id,
                'scale': _number(scale),
            }
    return result


def _managers(db: Session, codes: Sequence[str], today: date) -> Dict[str, List[Dict[str, Any]]]:
    """market 域内 join（同域合法）：基金 → 在管经理 → 在任天数。"""
    from app.domains.funds.models import Fund, FundManager, Manager, ManagerTenure

    if not codes:
        return {}
    fund_ids = dict(db.query(Fund.fund_code, Fund.id).filter(Fund.fund_code.in_(codes)).all())
    if not fund_ids:
        return {}
    reverse = {fid: code for code, fid in fund_ids.items()}
    pairs = (
        db.query(FundManager.fund_id, FundManager.mgr_id, Manager.name)
        .join(Manager, FundManager.mgr_id == Manager.id)
        .filter(FundManager.fund_id.in_(list(reverse)))
        .all()
    )
    tenures = {
        (fid, mgr_id): tenure_start
        for fid, mgr_id, tenure_start in db.query(ManagerTenure.fund_id, ManagerTenure.mgr_id, ManagerTenure.start_date)
        .filter(
            ManagerTenure.fund_id.in_(list(reverse)),
            ManagerTenure.current.is_(True),
        )
        .all()
    }
    result: Dict[str, List[Dict[str, Any]]] = {code: [] for code in codes}
    for fid, mgr_id, name in pairs:
        code = reverse[fid]
        start = tenures.get((fid, mgr_id))
        result[code].append(
            {
                'name': name,
                'days_in_office': (today - start).days if isinstance(start, date) else None,
            }
        )
    return result


def _holding_labels(holding: Optional[Mapping[str, Any]]) -> List[str]:
    """持仓维度的事实标签：大仓位浮亏 / 浮亏拖累较大（#3724 补充）。

    只看「这只基金在我组合里的位置」：权重与浮亏都相对**投资类总市值**，
    所以「3 元仓位跌 46%」不报警，而「5% 仓位跌 19%」报警——这正是用户提的
    「关注大仓位持有并且亏损，或者造成我们亏损严重的」两种不同事实。

    分母未知（``weight_pct`` 为 None）时不产出任何标签：没有权重就说「大仓位」
    是编的。盈利（``pnl >= 0``）同样不产出——标签说的是「浮亏」。
    """
    if not holding:
        return []
    pnl = holding.get('pnl')
    if not isinstance(pnl, (int, float)) or pnl >= 0:
        return []
    flags: List[str] = []
    weight = holding.get('weight_pct')
    if isinstance(weight, (int, float)) and weight >= HOLDING_HEAVY_PCT:
        flags.append('大仓位浮亏')
    drag = holding.get('loss_drag_pct')
    if isinstance(drag, (int, float)) and drag >= HOLDING_LOSS_DRAG_PCT:
        flags.append('浮亏拖累较大')
    return flags


def _labels(
    metrics: Dict[str, Any],
    fund: Dict[str, Any],
    percentiles: Dict[str, float],
    tenure_rows: List[Dict[str, Any]],
    has_snapshot: bool,
) -> List[str]:
    """把客观数值翻译成事实标签；没有数值就不下结论。"""
    flags: List[str] = []
    drawdown = metrics.get('max_drawdown')
    if isinstance(drawdown, (int, float)) and abs(float(drawdown)) >= DRAWDOWN_WARN:
        flags.append('近三年最大回撤较大')
    scale = fund.get('scale')
    if isinstance(scale, (int, float)) and 0 < float(scale) < SCALE_WARN:
        flags.append('最新规模偏小')
    if any(
        isinstance(percentiles.get(metric), (int, float)) and percentiles[metric] < PEER_WARN
        for metric in ('sharpe', 'annual_return', 'win_rate')
    ):
        flags.append('同类表现靠后')
    if tenure_rows and all((row['days_in_office'] or 0) < TENURE_WARN_DAYS for row in tenure_rows):
        flags.append('在管经理任期较短')
    if not has_snapshot:
        flags.append('风险指标数据不足')
    return flags


def build_checkup(
    market_db: Session,
    *,
    holding: Sequence[str],
    watchlist: Sequence[str],
    holdings: Optional[Mapping[str, Mapping[str, Any]]] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """组装体检结果；任何维度缺数都用 None/空列表降级，不中断整批。

    ``holdings`` 是 user 域已算好的「裸码 → 持仓摘要」（``holdings_by_fund`` 的产物）：
    市场域与用户域不做跨域 join，持仓汇总由调用方先取、再按码贴到条目上。
    没有对应条目（仅自选 / 无有效持仓 / 显式 symbols 查询）时为 ``None``。
    """
    base = today or date.today()
    codes, source = _fund_symbols(holding, watchlist)
    if not codes:
        return {
            'as_of': base.isoformat(),
            'items': [],
            'coverage': {'requested': 0, 'with_metrics': 0, 'missing': 0, 'abnormal': 0},
            'caveats': list(CAVEATS),
        }

    meta = _fund_meta(market_db, codes)
    managers = _managers(market_db, codes, base)
    percentiles = peer_percentiles_for(market_db, codes)

    items: List[Dict[str, Any]] = []
    with_metrics = 0
    for code in codes:
        snapshot = _risk_snapshot(market_db, code)
        metrics = snapshot['metrics'] if snapshot else {m: None for m in COMPARE_METRICS}
        if snapshot:
            with_metrics += 1
        fund = meta.get(code, {})
        pct = percentiles.get(code, {})
        tenure_rows = managers.get(code, [])
        holding = dict(holdings[code]) if holdings and code in holdings else None
        # 持仓维度标签在前：它回答的是「这只套住我的钱吗」，比基金自身指标更贴近用户。
        flags = _holding_labels(holding) + _labels(metrics, fund, pct, tenure_rows, snapshot is not None)
        abnormal_flags = [flag for flag in flags if flag in ABNORMAL_LABELS]
        items.append(
            {
                'symbol': code,
                'fund_code': code,
                'fund_name': fund.get('fund_name'),
                'managers': tenure_rows,
                'source': source[code],
                'data_status': 'ok' if snapshot else 'missing',
                'metrics': metrics,
                'caliber': {
                    'as_of': snapshot['as_of'] if snapshot else None,
                    'sample_points': snapshot['sample_points'] if snapshot else None,
                    'basis': snapshot['basis'] if snapshot else None,
                    'window_label': snapshot['window_label'] if snapshot else None,
                },
                'peer_percentile': pct,
                'scale': fund.get('scale'),
                'labels': flags,
                # 分组字段：异常优先排序 + 前端默认视图/折叠区派生（2026-12-17）。
                'is_abnormal': bool(abnormal_flags),
                'abnormal_labels': abnormal_flags,
                # 持仓摘要：仅当该码在家庭当前持仓里（source=holding/both）才有值。
                'holding': holding,
            }
        )

    # 异常优先排序：异常在前、标签多的在前、有指标的在前、代码升序兜底。
    # 修掉旧实现「按代码升序 + 前端截前 10」把 120 只有指标基金全埋掉的问题。
    items.sort(
        key=lambda item: (
            -int(item['is_abnormal']),
            -len(item['abnormal_labels']),
            -int(item['data_status'] == 'ok'),
            item['symbol'],
        )
    )
    abnormal_count = sum(1 for item in items if item['is_abnormal'])

    return {
        'as_of': base.isoformat(),
        'items': items,
        'coverage': {
            'requested': len(codes),
            'with_metrics': with_metrics,
            'missing': len(codes) - with_metrics,
            'abnormal': abnormal_count,
        },
        'caveats': list(CAVEATS),
    }


__all__ = ['build_checkup', 'holdings_by_fund', 'investment_total_market_value']
