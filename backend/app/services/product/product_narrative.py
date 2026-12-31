# -*- coding: utf-8 -*-
"""产品页「页内解读」：按需生成、只做本页客观数据的跨区块关联解读（#1356）。

## 定位与分层

详情页正文已是 20+ 个确定性客观区块（净值 / 持仓 / 行业 / 风格 / 追踪指数 / 关联标的），
全部带「客观参考」徽标、不下买卖方向。本服务**不是**把这些指标再念一遍，而是把本页
已有的客观事实做跨区块关联后写成一段【结论】/【明细】/【风险提示】：

- 持仓 ↔ 行业/风格：重仓集中度、风格是否漂移、与同类的偏离
- 基金 ↔ 追踪指数：跟踪的是哪个指数、持仓与成分的重合、跟踪偏离来源
- 产品 ↔ 我的持仓：本页若有 positions，给权重与隐性重叠的客观事实

## 与客观数据、与「问这个」的区分（用户 2026-12-27 拍板）

- **只做页内解读**：取数全部来自本页只读服务，**不出网、不写库、不拉跨页数据**；
  本服务装配的 facts 就是「这一页已经给用户看的客观数据」，模型只做关联与转述。
- **独立分层**：独立端点 + 独立快照（带 ``caliber_version`` / ``as_of``），结果不写回
  任何客观区块的数据表；前端固定带「AI 生成 · 待核对」徽标，与「客观参考」卡分开。
- **按需生成**：由用户点按钮触发，不预生成、不定时跑。
- **追问跳 Agent**：自由追问走「问这个」跳账本精灵页，**共用同一套 ``user_llm_scope``
  大模型额度**（BYOK / 系统试用额度），本服务不另起一套配额。

## 护栏（沿用账本精灵叙事轮）

复用 ``narrative_runner.run_narrative``（三小节输出契约 + 数值格式 + 禁 Emoji/HTML/Markdown）、
``fallback_replies.ensure_narrative``（空文本兜底）、``safety.filter_output``（输出侧免责替换）、
``parse_narrative_blocks``（块结构解析）。system prompt 在 L1 数据真实性铁律之上再钉四条
硬约束：只依据本页 facts、不复述单指标、不预测/归因/买卖方向、数字必须能回溯到 facts。

DB 会话走 market 域（``db_factory.market_session_factory``，模块级晚绑定 #1608）。
"""

from __future__ import annotations

from contextlib import closing
from typing import Any, Callable, Dict

from app.core import db_factory  # 模块级引用（#1608 晚绑定守卫）
from app.core.time_utils import today_shanghai
from app.services.ai_recognizer import (
    fallback_replies,
    narrative_blocks,
    narrative_runner,
    safety,
)
from app.services.relations.related_symbols import build_related_symbols

NARRATIVE_LABEL = 'AI 生成 · 待核对'
CALIBER_VERSION = 1
PAGE_NARRATIVE_TOOL = 'get_product_page_facts'

# 页内解读专用的 L1 铁律：在账本精灵通用铁律之上钉死「只依据本页 facts」。
_PAGE_L1_TRUTH = (
    '数据真实性铁律：\n'
    '- 你只依据本轮给出的「本页客观数据」做解读，不得引入这些数据之外的任何事实、'
    '新闻、政策、市场消息或通用知识。\n'
    '- 每个数字、每条持仓、每个指标都必须能在「本页客观数据」里找到出处，严禁编造、'
    '推测或补全；补不到就少说，绝不臆造。\n'
    '- 只做跨区块关联与客观转述：不复述单个指标的原始数值清单，把已给出的几块数据'
    '放在一起说明「它们共同反映了什么」。\n'
    '- 禁止预测涨跌、禁止因果归因（如「受某政策利好驱动」）、禁止给出买入/卖出/'
    '加仓/减仓/持有等买卖方向或目标价。\n'
    '- 宁可说「这项本页没有」，不可编造；无把握的关联不要下结论。\n'
)

# 用户本轮提问口径（按需点「生成页内解读」，无自由输入）
_USER_INPUT = (
    '请只依据本页已有的客观数据，做一段页内关联解读：'
    '把持仓/行业/风格、追踪指数、以及我的持仓这几块能关联起来的部分串起来说明，'
    '不要逐条罗列原始指标，不要预测、归因或给买卖建议。'
)


def _safe_fact(fn: Callable[[], Any], name: str) -> Dict[str, Any]:
    """单个只读事实块失败不拖垮整页解读，缺口如实暴露（不补 0、不编占位）。"""
    try:
        value = fn()
    except Exception:
        return {'available': False, 'reason': f'{name} 暂不可用'}
    if value is None or value == {} or value == []:
        return {'available': False, 'reason': f'本页没有 {name} 数据'}
    return {'available': True, 'data': value}


def _project_fund(db, symbol: str) -> Dict[str, Any]:
    """基金页的客观事实投影（只保留叙事需要的字段，单次 ≤ 2KB）。"""
    from app.services.fund.fund_holdings_detail import build_fund_holdings_detail
    from app.services.fund.fund_performance import build_fund_performance
    from app.services.fund.fund_profile import build_fund_profile
    from app.services.fund.fund_style_service import get_fund_style_box
    from app.services.product.product_industry_profile import build_industry_profile

    facts: Dict[str, Any] = {}

    def profile():
        p = build_fund_profile(db, symbol, allow_backfill=False)
        if p is None:
            return None
        return {
            k: p.get(k)
            for k in (
                'fund_type',
                'fund_variety',
                'company',
                'unit_nav',
                'nav_date',
                'change_pct',
                'scale',
                'scale_as_of',
                'equity_position',
                'benchmark',
            )
        }

    def performance():
        p = build_fund_performance(db, symbol)
        if not p:
            return None
        return {k: v for k, v in p.items() if k in _PERF_KEYS and v is not None}

    def holdings():
        d = build_fund_holdings_detail(db, symbol)
        if not d or not d.get('applicable'):
            return None
        h = d.get('holdings') or {}
        rows = h.get('rows') or []
        return {
            'basis_label': h.get('basis_label'),
            'report_period': h.get('report_period'),
            'top_holdings': [{'stock_name': r.get('stock_name'), 'ratio': r.get('ratio')} for r in rows[:5]],
            'shown_total_ratio': h.get('shown_total_ratio'),
        }

    def style():
        s = get_fund_style_box(db, symbol)
        if not s:
            return None
        return {k: s.get(k) for k in ('box_label', 'style_label', 'drift_signal') if s.get(k) is not None}

    def industry():
        return build_industry_profile(db, symbol, asset_type='fund')

    facts['档案概况'] = _safe_fact(profile, '基金档案')
    facts['业绩与风险'] = _safe_fact(performance, '业绩与风险')
    facts['持仓穿透'] = _safe_fact(holdings, '持仓明细')
    facts['风格与漂移'] = _safe_fact(style, '风格箱')
    facts['申万行业分布'] = _safe_fact(industry, '申万行业分布')
    facts['关联标的'] = _safe_fact(lambda: build_related_symbols(db, symbol, asset_type='fund'), '关联标的')
    return facts


_PERF_KEYS = (
    'period',
    'range_label',
    'return_pct',
    'max_drawdown_pct',
    'volatility_pct',
    'sharpe',
    'benchmark_return_pct',
    'excess_return_pct',
    'summary',
)


def _project_index(db, symbol: str) -> Dict[str, Any]:
    """指数页的客观事实投影。"""
    from app.services.index.index_profile import build_index_profile
    from app.services.product.product_industry_profile import build_industry_profile

    facts: Dict[str, Any] = {}

    def profile():
        p = build_index_profile(db, symbol)
        if p is None:
            return None
        return {
            k: p.get(k)
            for k in (
                'name',
                'cons_number',
                'weighting_type',
                'pe',
                'pe_percentile',
                'dividend_yield',
                'dividend_yield_percentile',
                'valuation_metric',
                'percentile_metric',
            )
            if p.get(k) is not None
        }

    facts['指数概况与估值'] = _safe_fact(profile, '指数概况')
    facts['申万行业分布'] = _safe_fact(lambda: build_industry_profile(db, symbol, asset_type='index'), '申万行业分布')
    facts['关联标的'] = _safe_fact(lambda: build_related_symbols(db, symbol, asset_type='index'), '关联标的')
    return facts


def _project_stock_or_etf(db, symbol: str, asset_type: str) -> Dict[str, Any]:
    """股票 / ETF 页的客观事实投影。"""
    from app.services.product.product_industry_profile import build_industry_profile
    from app.services.stock.stock_profile import build_stock_profile

    facts: Dict[str, Any] = {}

    def profile():
        p = build_stock_profile(db, symbol)
        if p is None:
            return None
        return {k: v for k, v in p.items() if k in _STOCK_KEYS and v is not None}

    facts['标的概况'] = _safe_fact(profile, '标的概况')
    facts['申万行业背景'] = _safe_fact(
        lambda: build_industry_profile(db, symbol, asset_type=asset_type), '申万行业背景'
    )
    facts['关联标的'] = _safe_fact(lambda: build_related_symbols(db, symbol, asset_type=asset_type), '关联标的')
    return facts


_STOCK_KEYS = (
    'name',
    'sector',
    'industry',
    'market',
    'latest_price',
    'change_pct',
    'pe_ttm',
    'pb',
    'total_mv',
    'circ_mv',
    'summary',
)


def build_page_facts(db, symbol: str, asset_type: str) -> Dict[str, Any]:
    """装配本页客观事实（只读、纯本地库、逐块降级）。"""
    at = (asset_type or '').strip().lower()
    if at == 'fund':
        facts = _project_fund(db, symbol)
    elif at == 'index':
        facts = _project_index(db, symbol)
    elif at in ('stock', 'etf'):
        facts = _project_stock_or_etf(db, symbol, at)
    else:
        facts = {}
    available = [k for k, v in facts.items() if v.get('available')]
    return {
        'symbol': symbol,
        'asset_type': at,
        'blocks': facts,
        'available_sections': available,
        'has_facts': bool(available),
    }


def run_page_narrative(
    llm_call,
    *,
    facts: Dict[str, Any],
    usage: dict,
    cancel_check: Callable[[], bool],
) -> Dict[str, Any]:
    """跑一轮页内解读，返回块结构与免责元数据。

    与账本精灵叙事轮共用 prompt 契约、输出过滤、块解析；只替换 system prompt 的
    L1 铁律与提问口径，强制「只做页内解读」。
    """
    result = {'tool_name': PAGE_NARRATIVE_TOOL, 'data': facts}
    narrative = narrative_runner.run_narrative(
        llm_call,
        user_input=_USER_INPUT,
        tool_name=PAGE_NARRATIVE_TOOL,
        result=result,
        system_prompt=narrative_runner.system_prompt(_PAGE_L1_TRUTH),
        usage=usage,
        cancel_check=cancel_check,
    )
    narrative = fallback_replies.ensure_narrative(narrative)
    filtered = safety.filter_output(narrative, used_tools=True)
    if filtered.blocked:
        narrative = filtered.sanitized
    blocks = narrative_blocks.parse_narrative_blocks(narrative, facts)
    return {
        'label': NARRATIVE_LABEL,
        'caliber_version': CALIBER_VERSION,
        'as_of': today_shanghai(),
        'content': narrative,
        'blocks': blocks,
        'available_sections': facts.get('available_sections', []),
        'has_facts': facts.get('has_facts', False),
    }


def build_page_facts_from_factory(symbol: str, asset_type: str) -> Dict[str, Any]:
    """视图侧只读取数入口：开一个 market 会话拼本页事实，返回后即关。"""
    with closing(db_factory.market_session_factory()()) as db:
        return build_page_facts(db, symbol, asset_type)
