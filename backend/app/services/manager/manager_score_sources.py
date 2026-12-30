# -*- coding: utf-8 -*-
"""经理评分 / 画像的上游取数与归一化（华泰经理评分 + 天天基金画像）。

## 两个数据源是什么关系

| provider | 通道 | 底层数据商 | 形态 |
|---|---|---|---|
| ``htbr`` | 华泰柏瑞 ETF Skill 网关 | 恒生聚源（``personalCode`` 内码） | 7 条并列百分位记录（含综合评价） |
| ``ttfund`` | 天天基金 Skill 网关（用户扫码登录态） | 天天基金 | 经理档案 + 业绩概览 + 1/3/5 年风险指标 |

两者**都不是**我们自算的分数：``percent`` 是同类基金池里的百分位（越高越靠前），
各维度同类池大小不同（``num``），不可跨维度比较绝对差距。华泰的「综合评价」是
上游返回的第 7 条独立记录，不是前端加权算出来的总分。

## 为什么归一化收口在这里

上游字段名/单位各不相同（华泰 ``aspect`` 中文 + ``top``/``num``；天天基金
``risk_metrics.max_drawdown.year_1.value`` 等），前端不该理解任何一家的原始形状。
这里统一成稳定的 ``payload`` 结构，落库与出参用的是同一份。

## 凭据红线

- 交互查看带 ``user_id``：走用户自己的 Key / 登录态，**绝不回退平台额度**；
  未连接由编排层（``manager_score``）拦截，本模块不发请求。
- 批量预取带 ``user_id=None``：走系统 Key（公开市场数据；``etf_connectors/service.py``
  的凭据路由），调用次数经 ``usage_ledger`` 记入观测台账（不限额）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

#: 华泰经理评分 7 个维度：(上游 aspect 原文, 稳定 key, 展示用完整中文名)。
#: 顺序即雷达图轴顺序 —— 「综合评分」在上游也是一条独立记录，与其余 6 维并列画进图里。
HTBR_ASPECTS = (
    ('综合评价', 'overall', '综合评分'),
    ('盈利能力', 'profitability', '盈利能力'),
    ('业绩稳定性', 'stability', '业绩稳定性'),
    ('选股', 'stock_selection', '选股能力'),
    ('择时', 'timing', '择时能力'),
    ('风险控制能力', 'risk_control', '风险控制'),
    ('个人能力', 'individual', '个人能力'),
)

HTBR_CHANNEL = '华泰柏瑞ETF'
HTBR_VENDOR = '恒生聚源'

#: 天天基金风险指标的窗口键（保持上游顺序，半年度/1年/3年/5年 + 标准差）
_TTFUND_WINDOWS = ('half_year', 'year_1', 'year_3', 'year_5', 'se')
_TTFUND_METRICS = ('max_drawdown', 'sharpe', 'volatility')


class ManagerScoreSourceError(RuntimeError):
    """上游取数失败 / 无数据（``kind`` 区分「没数据」与「调用失败」）。"""

    def __init__(self, message: str, *, kind: str = 'error'):
        super().__init__(message)
        self.kind = kind


def _num(value: Any) -> Optional[float]:
    """宽松数值转换：只认 int/float（拒 bool/NaN/字符串），避免把脏数据当 0。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    if f != f or f in (float('inf'), float('-inf')):
        return None
    return f


def _int(value: Any) -> Optional[int]:
    f = _num(value)
    return int(round(f)) if f is not None else None


def _text(value: Any) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _date10(value: Any) -> Optional[str]:
    s = _text(value)
    if not s:
        return None
    return s[:10]


# ── 华泰经理评分 ──────────────────────────────────────────────


def _htbr_percent(rec: Dict[str, Any]) -> Optional[float]:
    """百分位 = (1 − top / num) × 100（2026-12-22 实测校验，与上游 percent 一致）。"""
    num = _num(rec.get('num'))
    top = _num(rec.get('top'))
    if num is not None and num > 0 and top is not None:
        pct = (1 - top / num) * 100
    else:
        raw = _num(rec.get('percent'))
        if raw is None:
            return None
        pct = raw
    return round(min(100.0, max(0.0, pct)), 2)


def normalize_htbr(data: Any) -> Optional[Dict[str, Any]]:
    """把 ``fund-manager-image`` 的 ``$.data`` 归一成统一 payload；无有效记录返回 None。"""
    records = data.get('records') if isinstance(data, dict) else None
    if not isinstance(records, list) or not records:
        return None
    by_aspect = {
        str(rec.get('aspect') or '').strip(): rec for rec in records if isinstance(rec, dict) and rec.get('aspect')
    }
    dimensions: List[Dict[str, Any]] = []
    as_of: Optional[str] = None
    type_name: Optional[str] = None
    for aspect, key, label in HTBR_ASPECTS:
        rec = by_aspect.get(aspect)
        if rec is None:
            continue
        percent = _htbr_percent(rec)
        if percent is None:
            continue
        dimensions.append(
            {
                'key': key,
                'label': label,
                'percent': percent,
                'rank': _int(rec.get('top')),
                'peer_count': _int(rec.get('num')),
            }
        )
        as_of = as_of or _date10(rec.get('enddate'))
        type_name = type_name or _text(rec.get('typename'))
    if not dimensions:
        return None
    return {
        'provider': 'htbr',
        'channel': HTBR_CHANNEL,
        'vendor': HTBR_VENDOR,
        'as_of': as_of,
        'type_name': type_name,
        'dimensions': dimensions,
    }


def _invoke_etf(capability: str, params: Dict[str, Any], *, user_id: Any) -> Any:
    """华泰调用 seam（测试 monkeypatch 本函数，不打真实网络）。

    ``user_id=None`` 表示系统 Key（批量预取）；必须原样传 ``None``，不能 ``str(None)``
    （那会变成非空字符串走用户凭据路由而失败）。
    """
    from app.services.etf_connectors.service import invoke_etf

    return invoke_etf(capability, params, user_id=None if user_id is None else str(user_id))


def fetch_htbr(user_id: Any, *, personal_code: str, invoke: Any = None) -> Dict[str, Any]:
    """按已解析的 ``personalCode`` 拉一次华泰经理评分并归一化。

    Raises:
        ManagerScoreSourceError: 上游无有效记录。
    """
    call = invoke or _invoke_etf
    try:
        data = call('htbr_manager_image', {'typeCodes': '999', 'personalCodes': str(personal_code)}, user_id=user_id)
    except Exception as exc:  # noqa: BLE001 - 统一转成带 kind 的源错误
        raise ManagerScoreSourceError(f'华泰经理评分获取失败：{type(exc).__name__}', kind='error') from exc
    payload = normalize_htbr(data)
    if payload is None:
        raise ManagerScoreSourceError('华泰未返回该经理的评分记录', kind='empty')
    payload['personal_code'] = str(personal_code)
    return payload


# ── 天天基金经理画像 ──────────────────────────────────────────


def _ttfund_data(raw: Any) -> Optional[Dict[str, Any]]:
    """取天天基金 skill 的 ``data`` 体（网关返回 ``{success, errorCode, data}``）。"""
    if not isinstance(raw, dict):
        return None
    inner = raw.get('data')
    if isinstance(inner, dict):
        return inner
    if 'manager_profile' in raw or 'performance_overview' in raw:
        return raw
    return None


def _normalize_metric_block(block: Any) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(block, dict):
        return out
    for win in _TTFUND_WINDOWS:
        item = block.get(win)
        if not isinstance(item, dict):
            continue
        value = _num(item.get('value'))
        if value is None:
            continue
        out[win] = {
            'value': round(value, 4),
            'rank': _int(item.get('rank')),
            'rank_total': _int(item.get('rank_total')),
            'end_date': _date10(item.get('end_date')),
        }
    return out


def _normalize_risk_metrics(risk: Any) -> Dict[str, Dict[str, Dict[str, Any]]]:
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    if not isinstance(risk, dict):
        return out
    for metric in _TTFUND_METRICS:
        block = _normalize_metric_block(risk.get(metric))
        if block:
            out[metric] = block
    return out


def _normalize_ttfund_profile(profile: Dict[str, Any]) -> Dict[str, Any]:
    days = _num(profile.get('years_of_experience_days'))
    aum = _num(profile.get('total_aum'))
    return {
        'start_date': _date10(profile.get('start_date')),
        'experience_years': round(days / 365, 2) if days is not None and days >= 0 else None,
        'education': _text(profile.get('education')),
        'profile_summary': _text(profile.get('profile_summary')),
        'current_fund_count': _int(profile.get('current_fund_count')),
        'total_fund_count': _int(profile.get('total_fund_count')),
        # 元 → 亿元（换算收口在后端，前端不写 /1e8）
        'total_aum_yi': round(aum / 1e8, 2) if aum is not None else None,
        'representative_fund_code': _text(profile.get('representative_fund_code')),
        'representative_fund_name': _text(profile.get('representative_fund_name')),
        'representative_fund_type': _text(profile.get('representative_fund_type')),
        'representative_fund_return_1y': _num(profile.get('representative_fund_return_1y')),
        'representative_fund_manage_return': _num(profile.get('representative_fund_manage_return')),
    }


def _normalize_ttfund_performance(perf: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """业绩概览数值档。

    ⚠️ 刻意**不取** ``performance_overview.max_drawdown``：实测张坤返回 0.6234，
    与 ``risk_metrics.max_drawdown.year_5``（47.9，百分数）量纲不一致，无法确认
    是小数分数还是百分比，宁可不展示也不误导；各窗口最大回撤以 risk_metrics 为准。
    """
    keys = (
        'annualized_return',
        'best_return_since_inception',
        'win_rate_vs_benchmark',
        'ytd_return',
        'return_3y',
        'return_5y',
    )
    return {key: _num(perf.get(key)) for key in keys}


def _latest_risk_date(risk: Dict[str, Dict[str, Dict[str, Any]]]) -> Optional[str]:
    dates = [
        item['end_date']
        for block in risk.values()
        for item in block.values()
        if isinstance(item, dict) and item.get('end_date')
    ]
    return max(dates) if dates else None


def normalize_ttfund(raw: Any) -> Optional[Dict[str, Any]]:
    """把 ``TTFUND_MANAGER_INFO`` 归一成统一 payload；无有效内容返回 None。"""
    data = _ttfund_data(raw)
    if data is None:
        return None
    profile_raw = data.get('manager_profile') if isinstance(data.get('manager_profile'), dict) else {}
    perf_raw = data.get('performance_overview') if isinstance(data.get('performance_overview'), dict) else {}
    selected = data.get('resolution_selected') if isinstance(data.get('resolution_selected'), dict) else {}
    risk_raw = perf_raw.get('risk_metrics') or data.get('risk_metrics')
    risk = _normalize_risk_metrics(risk_raw)
    performance = _normalize_ttfund_performance(perf_raw)
    if not profile_raw and not perf_raw and not risk:
        return None
    return {
        'provider': 'ttfund',
        'manager_id': _text(selected.get('code')) or _text(profile_raw.get('manager_id')),
        'manager_name': _text(profile_raw.get('manager_name')) or _text(selected.get('name')),
        'company': _text(profile_raw.get('company')) or _text(selected.get('companyname')),
        'as_of': _latest_risk_date(risk),
        'profile': _normalize_ttfund_profile(profile_raw),
        'performance': performance,
        'risk_metrics': risk,
        'risk_disclaimer': _text(data.get('risk_disclaimer')),
    }


def _invoke_ttfund(user_id: Any, fields: Dict[str, Any]) -> Any:
    """天天基金调用 seam（测试 monkeypatch 本函数，不打真实网络）。"""
    from app.services.connectors.ttfund import TtfundConnector

    return TtfundConnector().invoke_analysis(int(user_id), 'TTFUND_MANAGER_INFO', fields)


def _company_match(got: Any, company: Optional[str]) -> bool:
    """公司名匹配：本地存简称，上游可能给全称（``got.startswith(company)``）。

    ``_company_matches`` 与 ``_pick_company_candidate`` 共用本函数，避免两处口径漂移
    （旧版前者认再按后者只认 ``==``，候选给全称就会漏消歧）。
    """
    if not company:
        return True
    got_text = _text(got) or ''
    if not got_text:
        return False
    return got_text == company or got_text.startswith(company)


def _ttfund_company(raw: Any) -> str:
    """解析结果里的公司名：``resolution_selected.companyname`` 优先，回落画像里的 ``company``。"""
    data = _ttfund_data(raw)
    if data is None:
        return ''
    selected = data.get('resolution_selected') if isinstance(data.get('resolution_selected'), dict) else {}
    profile = data.get('manager_profile') if isinstance(data.get('manager_profile'), dict) else {}
    return _text(selected.get('companyname')) or _text(profile.get('company')) or ''


def _candidate_codes(raw: Any) -> List[str]:
    """上游候选经理 code 去重列表（用于判断是否真的存在同名歧义）。"""
    data = _ttfund_data(raw)
    if data is None:
        return []
    candidates = data.get('disambiguation_candidates')
    if not isinstance(candidates, list):
        return []
    codes: List[str] = []
    for item in candidates:
        code = _text(item.get('code')) if isinstance(item, dict) else ''
        if code and code not in codes:
            codes.append(code)
    return codes


def _pick_company_candidate(raw: Any, company: Optional[str]) -> Optional[str]:
    """从 ``disambiguation_candidates`` 找与本地公司简称匹配的 manager_id（不猜）。"""
    if not company:
        return None
    data = _ttfund_data(raw)
    if data is None:
        return None
    candidates = data.get('disambiguation_candidates')
    if not isinstance(candidates, list):
        return None
    matched = [
        _text(c.get('code'))
        for c in candidates
        if isinstance(c, dict) and _company_match(c.get('companyname'), company) and _text(c.get('code'))
    ]
    return matched[0] if len(matched) == 1 else None


def _company_matches(raw: Any, company: Optional[str]) -> bool:
    """解析结果的公司是否与本地公司简称一致（本地无公司信息时不拦）。"""
    if not company:
        return True
    data = _ttfund_data(raw)
    if data is None:
        return False
    return _company_match(_ttfund_company(raw), company)


def _company_unconfirmed_reason(raw: Any) -> Optional[str]:
    """公司不可确认时的准确文案；不存在同名歧义（如已离任、上游公司字段为空）返回 None 放行。

    实测（2026-12-27）：经理已离任时天天基金返回 ``resolution_selected.companyname=null``、
    ``manager_profile.company=""``、``is_present="0"``，候选仅 1 个。旧版在这里统一报
    「存在同名基金经理」，既失实（无同名）又拦掉完整画像。
    """
    got = _ttfund_company(raw)
    if got:
        return '天天基金同名经理所属公司与本地不一致，无法确认'
    codes = _candidate_codes(raw)
    if len(codes) <= 1:
        return None
    return f'天天基金存在 {len(codes)} 位同名基金经理且未返回所属公司，无法确认'


def fetch_ttfund(
    user_id: Any,
    *,
    name: str,
    company: Optional[str] = None,
    manager_id: Optional[str] = None,
    invoke: Any = None,
) -> Dict[str, Any]:
    """拉一次天天基金经理画像并归一化（重名按公司消歧，消歧不了不猜）。

    Raises:
        ManagerScoreSourceError: 上游无有效数据 / 同名无法消歧 / 调用失败。
    """
    call = invoke or _invoke_ttfund
    fields: Dict[str, Any] = {'manager_id': str(manager_id)} if manager_id else {'manager_name': name}
    try:
        raw = call(user_id, fields)
    except Exception as exc:  # noqa: BLE001
        raise ManagerScoreSourceError(f'天天基金画像获取失败：{type(exc).__name__}', kind='error') from exc
    # 显式 manager_id 已锁定对象（缓存刷新 / 消歧后按 id 复取），不再用公司字段拦截
    if not manager_id and not _company_matches(raw, company):
        alt_id = _pick_company_candidate(raw, company)
        if alt_id:
            try:
                raw = call(user_id, {'manager_id': alt_id})
            except Exception as exc:  # noqa: BLE001
                raise ManagerScoreSourceError(f'天天基金画像获取失败：{type(exc).__name__}', kind='error') from exc
        else:
            reason = _company_unconfirmed_reason(raw)
            if reason:
                raise ManagerScoreSourceError(reason, kind='empty')
    payload = normalize_ttfund(raw)
    if payload is None:
        raise ManagerScoreSourceError('天天基金未返回该经理的画像数据', kind='empty')
    return payload


__all__ = [
    'HTBR_ASPECTS',
    'ManagerScoreSourceError',
    'fetch_htbr',
    'fetch_ttfund',
    'normalize_htbr',
    'normalize_ttfund',
]
