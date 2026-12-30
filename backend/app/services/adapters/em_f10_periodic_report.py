# -*- coding: utf-8 -*-
"""基金半年报/年报正文扩展指标取数 + 解析（P6-1 #4194）。

与 `em_f10_holder_profit.py` 同一纪律：**取数与解析分离**，按章节锚点与科目文案匹配，
不按列序号猜；取数不完整时返回空，绝不把半截正文解析成「完整报告」。

    https://api.fund.eastmoney.com/f10/JJGG?fundcode=<6位码>&type=3
      → 定期报告公告列表（ID 形如 AN202608311828748622）
    https://np-cnotice-fund.eastmoney.com/api/content/ann?art_code=<ID>&page_index=<页>
      → 公告正文分页（每页 5000 字，page_size 为总页数）

字段单位与定期报告原文一致：比例 %、区间 万份、份额与金额 元/份。
区间按文档位结构化为上下限，**不折算成点估计**；未披露字段保持 `None`。
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Tuple

import requests
from loguru import logger

_JJGG_URL = 'https://api.fund.eastmoney.com/f10/JJGG'
_ANN_URL = 'https://np-cnotice-fund.eastmoney.com/api/content/ann'
_REFERER = 'https://fundf10.eastmoney.com/'
_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36'
_TIMEOUT = 15
_MAX_PAGES = 40
#: 分页礼貌限速（秒）；批量回填遇上游限流时可由脚本调大
PAGE_INTERVAL = 1.0

PARSE_VERSION = 'em-notice-periodic-v5'

#: 所有可空指标字段统一预置 `None`，缺失显式留空，不靠缺键暗示
_METRIC_FIELDS = (
    'holder_accounts',
    'avg_shares_per_account',
    'institution_shares',
    'retail_shares',
    'institution_share_ratio',
    'retail_share_ratio',
    'employee_shares',
    'employee_share_ratio',
    'executive_holding_range',
    'manager_holding_range',
    'manager_holding_lower_wan',
    'manager_holding_upper_wan',
    'manager_name',
    'profitable_investor_ratio',
    'weighted_avg_nav_profit_rate',
    'nav_growth_rate',
    'begin_shares',
    'subscribe_shares',
    'redeem_shares',
    'end_shares',
    'stock_buy_cost',
    'stock_sell_income',
)

_NUM = r'(-?[\d,]+(?:\.\d+)?)'
_PCT = r'(-?[\d,]+(?:\.\d+)?)%'
_RANGE = r'([0-9]+(?:\.[0-9]+)?(?:\s*[~～\-—]\s*[0-9]+(?:\.[0-9]+)?)?|>\s*[0-9]+(?:\.[0-9]+)?)'

_PERIOD_RE = re.compile(r'(\d{4})\s*年\s*(中期报告|年度报告|中期年度报告|半年度报告|年报|中报)')
_SECTION_RE = re.compile(r'§\s*\d+\s*')
# PDF 分页抽取会在跨页表格中间插入「第 N页 共 M页 <基金名><报告名>」页脚，
# 把 §3.1.1 的标签劈成「本期加权平均净 … 值利润率」。归一化前先整段剔除。
_PAGE_FOOTER_RE = re.compile(r'第\s*\d+\s*页\s*共\s*\d+\s*页\s+.*?(?:年度报告|中期报告|半年度报告)', re.S)

#: v2：公告纯文本里的真实版式变体
# ① §8.1「合计」行先定位户数 + 户均份额；PDF 跨列折行可能把合计份额甩到「合计」之后，
#    因此不在「合计」后硬编码首列，而在户均之后匹配机构/个人列序。
_HOLDER_ACCOUNTS = re.compile(r'(\d{1,3}(?:,\d{3})+)\s+([\d,]+\.\d{2})')
# ② 机构份额 + 机构占比 + 个人份额 + 个人占比；易方达系带 `%`，交银系列头标「（%）」而数值无 `%`。
_HOLDER_TOTAL_PAIRS = re.compile(r'([\d,]+\.\d{2})\s+(\d+\.\d+)(%?)\s+([\d,]+\.\d{2})\s+(\d+\.\d+)(%?)')
# ③ PDF 折行丢失个人份额，或精简版式仅给两个相邻占比：只取占比，份额不估算。
_HOLDER_TOTAL_COMPACT = re.compile(r'(?:[\d,]+\.\d{2}\s+)?(\d+\.\d+)%\s+(\d+\.\d+)%')
# ③ §3.1.1 多列表头被 PDF 转文本拆成「标签前半 + 百分比序列 + 标签后半」，
#    标签可在百分比序列前/后分拆：「本期加权平均 74.41% 净值利润率」或
#    「本期加权 平均净值 37.32% 利润率」。
# v5：PDF/公告文本还会把标签自身在行末折行，如「本期加权平 / 均净值利润 / 率 -6.03%」
# 或「本期加权平均净值利润 / 率 35.38%」，数值直接跟在标签后，须容忍标签内部任意空白。
_WAVG_CONT = re.compile(r'本期加权平\s*均净\s*值利\s*润\s*率\s+' + _PCT)
_NAV_CONT = re.compile(r'本期基金份\s*额净\s*值增\s*长\s*率\s+' + _PCT)
# v5：多列 PDF 表格还会把标签末字「率」甩到百分比序列之后，如
# 「本期加权平 均净值利润 -6.03% -5.85% … 率」/「本期基金份 额净值增长 -5.28% … 率」。
_WAVG_SPLIT = re.compile(
    r'本期加权平均(?:净值|净)?(?:利润)?'
    r'((?:-?[\d,]+\.\d+%)+)'
    r'(?:(?:净值|值)?利润率|率)'
)
_NAV_SPLIT = re.compile(
    r'本期基金份额(?:净值|净)?(?:增长)?'
    r'((?:-?[\d,]+\.\d+%)+)'
    r'(?:(?:净值|值)?增长率|率)'
)
# ④ 盈利投资者占比列头可能带「（%）」而数值无 `%`
_PROFIT_INVESTOR = re.compile(r'盈利投资者数量占比\s*(?:（%）|\(%\)|%)?\s*' + _NUM)
# ⑤ 从业人员持有占比同样可能无 `%`
_EMPLOYEE_TOTAL = re.compile(r'合计\s+([\d,]+\.\d{2})\s+(\d+\.\d+)\s*%?')


def _num(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    cleaned = raw.replace(',', '').strip()
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _norm(text: str) -> str:
    return re.sub(r'\s+', ' ', _PAGE_FOOTER_RE.sub(' ', text or ''))


def _match(pattern: str, text: str) -> Optional[float]:
    m = re.search(pattern, text)
    return _num(m.group(1)) if m else None


def _section(text: str, anchor: str, stop: Any = '', max_len: int = 4500) -> str:
    """取正文中锚点的**最后一次**出现（目录在前、正文在后）到下一节之间的窗口。"""
    idx = text.rfind(anchor)
    if idx < 0:
        return ''
    start = idx + len(anchor)
    tail = text[start : start + max_len]
    stops = (stop,) if isinstance(stop, str) else tuple(stop or ())
    ends = [tail.find(s, 60) for s in stops if s]
    ends = [e for e in ends if e >= 0]
    if ends:
        return tail[: min(ends)]
    nxt = _SECTION_RE.search(tail, 120)
    return tail[: nxt.start()] if nxt else tail


def _sum_row_values(scope: str) -> Optional[float]:
    """把份额变动表某一行中全部份额级别的数值求和（A/C 合计）；无数值返回 `None`。"""
    values = [_num(x) for x in re.findall(r'[\d,]+\.\d{2}', scope)]
    values = [v for v in values if v is not None]
    return round(sum(values), 2) if values else None


def parse_range_bounds(raw: Optional[str]) -> Tuple[Optional[float], Optional[float]]:
    """把定期报告份额区间文本（万份）结构化为下限/上限，开放区间上限为 `None`。"""
    if not raw:
        return None, None
    cleaned = raw.replace('万份', '').replace(' ', '').replace('～', '~').replace('—', '-')
    if cleaned.startswith('>'):
        return _num(cleaned[1:]), None
    if '以上' in cleaned:
        return _num(cleaned.replace('以上', '')), None
    if '~' in cleaned or '-' in cleaned:
        parts = re.split(r'[~-]', cleaned, maxsplit=1)
        return _num(parts[0]), _num(parts[1])
    value = _num(cleaned)
    return (value, value) if value is not None else (None, None)


def _range_from_row(window: str, row_key: str = '合计') -> Optional[str]:
    """在份额区间表中取「合计」行（或首个可识别区间）的原文。

    原文披露为 `-` 时原样保留 `-`（区分「明确披露无区间」与「章节缺失」），
    事实层由 `manager_holder_financial` 把 `-` 转为 `null + reason`，不折算 0。
    """
    idx = window.find(row_key)
    scope = window[idx : idx + 220] if idx >= 0 else window[:400]
    tail = scope[len(row_key) :].lstrip() if idx >= 0 else scope
    if re.match(r'^(?:-|—|－)(?:\s|$)', tail):
        return '-'
    m = re.search(_RANGE, scope)
    return m.group(1).strip() if m else None


def _parse_holder_total(sec_holder: str, row: Dict[str, Any]) -> None:
    """§8.1「合计」行按列序结构化，兼容带 `%`、列头「（%）」无 `%` 与 PDF 跨列折行。

    表下注释也含「对合计数」，故从后往前挑**首个带户数+户均份额**的「合计」数据行，
    不能被注释里的「合计数」抢占。部分基金公司（如易方达）单份额类别表无「合计」行，
    退化为在 §8.1 窗口内取首个「户数 + 户均份额」数据行，不跨节猜测。
    """
    scopes = [sec_holder[m.start() : m.start() + 300] for m in reversed(list(re.finditer('合计', sec_holder)))]
    scopes = [scope for scope in scopes if _HOLDER_ACCOUNTS.search(scope)]
    if not scopes:
        accounts_any = _HOLDER_ACCOUNTS.search(sec_holder)
        if accounts_any is not None:
            scopes = [sec_holder[accounts_any.start() : accounts_any.start() + 300]]
    for scope in scopes:
        accounts = _HOLDER_ACCOUNTS.search(scope)
        if accounts is None:
            continue
        row['holder_accounts'] = int(accounts.group(1).replace(',', ''))
        row['avg_shares_per_account'] = _num(accounts.group(2))
        rest = scope[accounts.end() :]
        full = _HOLDER_TOTAL_PAIRS.search(rest)
        if full and full.group(3) == full.group(6):
            row['institution_shares'] = _num(full.group(1))
            row['institution_share_ratio'] = _num(full.group(2))
            row['retail_shares'] = _num(full.group(4))
            row['retail_share_ratio'] = _num(full.group(5))
            return
        compact = _HOLDER_TOTAL_COMPACT.search(rest)
        if compact:
            row['institution_share_ratio'] = _num(compact.group(1))
            row['retail_share_ratio'] = _num(compact.group(2))
        return


def _split_label_pct(window: str, contiguous: re.Pattern[str], split: re.Pattern[str]) -> Optional[float]:
    """指标数值：先试连续标签，再试 PDF 表格拆字「标签前半 + 百分比序列 + 标签后半」。"""
    m = contiguous.search(window)
    if m:
        return _num(m.group(1))
    compact = re.sub(r'\s+', '', window)
    m = split.search(compact)
    if not m:
        return None
    pct = re.search(_PCT, m.group(1))
    return _num(pct.group(1)) if pct else None


def _profit_investor_ratio(body: str) -> Optional[float]:
    """§8.2 盈利投资者数量占比：优先取带单位（`%` 或列头「（%）」）的正文命中，避开目录与公式。"""
    with_unit: Optional[float] = None
    plain: Optional[float] = None
    for m in re.finditer('盈利投资者数量占比', body):
        scope = body[m.start() : m.start() + 180]
        hit = _PROFIT_INVESTOR.search(scope)
        if hit is None:
            continue
        value = _num(hit.group(1))
        if value is None or not 0 < value <= 100:
            continue
        unit = '%' in scope[len('盈利投资者数量占比') : hit.end()]
        if unit:
            with_unit = value
        elif not re.match(r'\s*\d+\.\d+\s', scope[hit.end() :]):
            plain = value
    return with_unit if with_unit is not None else plain


def _report_date(title: str) -> Optional[str]:
    m = _PERIOD_RE.search(title or '')
    if not m:
        return None
    year, kind = int(m.group(1)), m.group(2)
    month_day = '12-31' if ('年度' in kind or '年报' in kind) else '06-30'
    return f'{year}-{month_day}'


def parse_report_list(text: Any) -> List[Dict[str, Any]]:
    """JJGG 定期报告列表响应 → 半年报/年报公告列表（按公告日期降序，上游已有序）。"""
    import json  # noqa: PLC0415

    try:
        payload = text if isinstance(text, dict) else json.loads(text or '{}')
        data = payload.get('Data') or []
    except (ValueError, TypeError, AttributeError):
        return []
    out: List[Dict[str, Any]] = []
    for item in data:
        title = str(item.get('TITLE') or '')
        if _report_date(title) is None:
            continue
        art_code = str(item.get('ID') or '')
        if not art_code:
            continue
        out.append(
            {
                'art_code': art_code,
                'title': title,
                'publish_date': str(item.get('PUBLISHDATEDesc') or '')[:10],
                'report_date': _report_date(title),
            }
        )
    return out


def parse_periodic_report(text: str, title: str, art_code: str = '') -> Optional[Dict[str, Any]]:
    """完整的定期报告正文 → 一行扩展指标；标题无法识别报告期或正文为空时返回 `None`。"""
    report_date = _report_date(title)
    body = _norm(text)
    if not report_date or len(body) < 2000:
        return None

    row: Dict[str, Any] = {
        'report_date': report_date,
        'art_code': art_code or None,
        'report_title': title or None,
        'parse_version': PARSE_VERSION,
    }
    row.update(dict.fromkeys(_METRIC_FIELDS))

    sec_holder = _section(
        body,
        '期末基金份额持有人户数及持有人结构',
        ('盈利投资者数量占比', '期末基金管理人的从业人员持有本基金的情况'),
    )
    sec_employee = _section(body, '期末基金管理人的从业人员持有本基金的情况', '持有本开放式基金份额总量区间')
    sec_exec = _section(body, '持有本开放式基金份额总量区间', ('开放式基金份额变动', '§9'))
    sec_trade = _section(body, '买入股票的成本总额及卖出股票的收入总额', '§8')
    sec_shares = _section(body, '开放式基金份额变动', '§10')
    sec_fin = _section(body, '3.1.1', '3.1.2', max_len=2500) or body

    # §8.1 合计行按列序结构化；未披露的机构/个人份额保持 None
    if sec_holder:
        _parse_holder_total(sec_holder, row)

    # 盈利投资者数量占比：2026 中报新增；列头可能标「（%）」而数值无 %
    row['profitable_investor_ratio'] = _profit_investor_ratio(body)

    # §3.1.1：连续标签或 PDF 表格拆字标签，取主份额级首个百分比
    row['weighted_avg_nav_profit_rate'] = _split_label_pct(sec_fin, _WAVG_CONT, _WAVG_SPLIT)
    row['nav_growth_rate'] = _split_label_pct(sec_fin, _NAV_CONT, _NAV_SPLIT)

    if sec_employee:
        m = _EMPLOYEE_TOTAL.search(sec_employee)
        if m:
            row['employee_shares'] = _num(m.group(1))
            row['employee_share_ratio'] = _num(m.group(2))

    # §8.4 同一张表含「高管/投研负责人」与「本基金基金经理」两组区间，按分段取各自「合计」行
    if sec_exec:
        mgr_split = sec_exec.find('本基金基金经理')
        if mgr_split < 0:
            mgr_split = sec_exec.find('基金经理持有本开')
        exec_scope = sec_exec[:mgr_split] if mgr_split > 0 else sec_exec
        row['executive_holding_range'] = _range_from_row(exec_scope)
        if mgr_split > 0:
            row['manager_holding_range'] = _range_from_row(sec_exec[mgr_split:])
            lower, upper = parse_range_bounds(row['manager_holding_range'])
            row['manager_holding_lower_wan'] = lower
            row['manager_holding_upper_wan'] = upper

    if sec_trade:
        row['stock_buy_cost'] = _match(r'买入股票成本（成交）总额\s+' + _NUM, sec_trade)
        row['stock_sell_income'] = _match(r'卖出股票收入（成交）总额\s+' + _NUM, sec_trade)
    if sec_shares:
        for key, label in (
            ('begin_shares', '本报告期期初基金份额总额'),
            ('subscribe_shares', '本报告期基金总申购份额'),
            ('redeem_shares', '减：本报告期基金总赎回份额'),
            ('end_shares', '本报告期期末基金份额总额'),
        ):
            idx = sec_shares.find(label)
            if idx >= 0:
                tail = sec_shares[idx + len(label) :]
                nxt = re.search(r'(?:本报告期|基金合同生效日|减：|§)', tail)
                scope = tail[: nxt.start()] if nxt else tail[:180]
                row[key] = _sum_row_values(scope)
    return row


def _get_json(url: str, params: Dict[str, Any], timeout: int, retries: int = 3) -> Optional[Dict[str, Any]]:
    # 每次新建短连接（不复用长连接池）：东财公告接口会主动关闭空闲/复用连接，
    # 且全局 requests_patch 的东财友好重试头对新建请求生效。
    headers = {
        'User-Agent': _UA,
        'Referer': _REFERER,
        'Accept': 'application/json, text/plain, */*',
        'Connection': 'close',
    }
    for attempt in range(retries):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:  # noqa: BLE001 - 单只失败由调用方计数，不打断整批
            if attempt == retries - 1:
                logger.warning(f'东财公告接口取数失败 {params}: {e}')
                return None
            time.sleep(2.0 * (attempt + 1))
    return None


def fetch_report_list(code: str, timeout: int = _TIMEOUT) -> List[Dict[str, Any]]:
    """取单只基金半年报/年报公告列表；失败返回 `[]`。"""
    data = _get_json(_JJGG_URL, {'fundcode': code, 'pageIndex': 1, 'pageSize': 20, 'type': 3}, timeout)
    return parse_report_list(data) if data is not None else []


def fetch_report_content(art_code: str, page_size: int, timeout: int = _TIMEOUT, start_page: int = 1) -> str:
    """分页取整份公告正文；任一页失败返回空串（不把半截正文当完整报告）。"""
    if page_size <= 0 or page_size > _MAX_PAGES or start_page < 1:
        return ''
    parts: List[str] = []
    for page in range(start_page, page_size + 1):
        data = _get_json(_ANN_URL, {'art_code': art_code, 'client_source': 'web', 'page_index': page}, timeout)
        if data is None or not isinstance(data, dict):
            return ''
        content = (data.get('data') or {}).get('notice_content') or ''
        if not content:
            return ''
        parts.append(content)
        if page < page_size:
            # 东财公告接口按 IP 突发限流，分页之间礼貌限速，避免触发冷却
            time.sleep(PAGE_INTERVAL)
    return ''.join(parts)


def fetch_periodic_report(code: str, notice: Dict[str, Any], timeout: int = _TIMEOUT) -> Optional[Dict[str, Any]]:
    """按公告条目抓一份完整定期报告并解析；失败或不完整返回 `None`。"""
    art_code = notice.get('art_code') or ''
    if not art_code:
        return None
    page_size = int(notice.get('page_size') or 0)
    if page_size <= 0:
        head = _get_json(_ANN_URL, {'art_code': art_code, 'client_source': 'web', 'page_index': 1}, timeout)
        if head is None:
            return None
        info = head.get('data') or {}
        page_size = int(info.get('page_size') or 0)
        first = info.get('notice_content') or ''
        rest = fetch_report_content(art_code, page_size, timeout, start_page=2) if page_size > 1 else ''
        if page_size > 1 and not rest:
            return None
        text = first + rest
    else:
        text = fetch_report_content(art_code, page_size, timeout)
    return parse_periodic_report(text, notice.get('title') or '', art_code)


class PeriodicReportAdapter:
    """把定期报告正文取数包成 SyncJob 认的「数据源」形状（同 `HolderProfitAdapter`）。"""

    PAGE_FORMAT = PARSE_VERSION

    def get_name(self) -> str:
        return 'eastmoney_notice'

    def get_version(self) -> str:
        return self.PAGE_FORMAT

    @staticmethod
    def fetch_report_list(code: str) -> List[Dict[str, Any]]:
        return fetch_report_list(code)

    @staticmethod
    def fetch_periodic_report(code: str, notice: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return fetch_periodic_report(code, notice)


__all__ = [
    'PARSE_VERSION',
    'PeriodicReportAdapter',
    'fetch_periodic_report',
    'fetch_report_content',
    'fetch_report_list',
    'parse_periodic_report',
    'parse_report_list',
    'parse_range_bounds',
]
