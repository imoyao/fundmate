# -*- coding: utf-8 -*-
"""东财基金费率页（jjfl_）解析：运作费用 + 赎回费率阶梯。

纯解析、不发请求，便于单测与复用：
- ``parse_operating_fees(soup)``：管理费率 / 托管费率 / 销售服务费率（百分数）；
- ``parse_redemption_schedule(feeinfo)``：拍平后的两列 → 结构化阶梯；
- ``validate_redemption_schedule(schedule)``：写侧结构校验；
- ``parse_fee_page_html(html)``：一次把上述都解出来。

口径纪律：解析不到的字段保持缺省（不补 0）；百分比保持上游百分数，由写侧除以 100。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

_HOLD_UNIT_DAYS = {'年': 365, '个月': 30, '月': 30, '天': 1, '日': 1}
_NUM_UNIT_RE = re.compile(r'(\d+)\s*(个月|年|月|天|日)')
_PCT_RE = re.compile(r'([0-9]+(?:\.[0-9]+)?)\s*%')
_OPERATING_LABELS = {
    '管理费率': 'management_fee',
    '托管费率': 'custody_fee',
    '销售服务费率': 'sales_service_fee',
}


def parse_percent(value: Any) -> Optional[float]:
    """把 ``'0.50%（每年）'`` / ``'0.50%'`` / ``0.5`` 解析成百分数；解析不了返回 None。"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text or text in {'--', '-', '---', 'N/A'}:
        return None
    match = _PCT_RE.search(text)
    if match:
        return float(match.group(1))
    try:
        return float(text)
    except ValueError:
        return None


def parse_operating_fees(soup: Any) -> Dict[str, float]:
    """解析「运作费用」表 → 管理费 / 托管费 / 销售服务费（百分数）。"""
    heading = None
    for h4 in soup.find_all('h4'):
        if '运作费用' in h4.get_text():
            heading = h4
            break
    if heading is None:
        return {}
    table = heading.find_next('table')
    if table is None:
        return {}
    rates: Dict[str, float] = {}
    for row in table.find_all('tr'):
        cells = row.find_all(['td', 'th'])
        for idx in range(0, len(cells) - 1, 2):
            key = _OPERATING_LABELS.get(cells[idx].get_text(strip=True))
            if key is None:
                continue
            rate = parse_percent(cells[idx + 1].get_text(strip=True))
            if rate is not None:
                rates[key] = rate
    return rates


def parse_holding_range(desc: str) -> Optional[Tuple[int, Optional[int]]]:
    """把费率页的「适用期限」文案解析成半开区间 ``[start_day, end_day)``（单位：天）。

    ## 为什么整段重写（2026-10-18 实测根因）

    页面写法有两种，旧版只认其中一种：

    - 旧写法「大于等于7天，小于30天」→ 命中 ``大于等于`` + ``小于`` 分支，正确；
    - **现写法「大于7天，小于等于30天」** → 含「小于」却不含「大于等于」，落进
      ``elif '小于' in desc`` 分支，起点被抹成 0，写成了 ``(0, 30)``。

    后果有两层，都不是显示层的小毛病：

    1. ``(0, 7, 1.5%)`` 与 ``(0, 7, 0.75%)`` 同时存在 → 费率分布弹窗每档显示两次；
    2. 正确档位被覆盖，而 ``estimate_redeem_fee._calc`` 取**首个匹配**——持有
       200 天的份额匹配不到任何档，赎回费被估成 **0**。本机实测 245 只基金的
       阶梯在结构上已经损坏（12 只同区间多行、7 只「年」被当「天」）。

    ## 上界语义

    本仓 ``end_day`` 是**不含**上界（界面文案「0~7天(不含)」），而页面写「小于等于N」，
    所以 ``小于等于N`` 要落成 ``end_day = N + 1``，``小于N`` 才是 ``N``。
    """
    text = desc.replace(' ', '').replace('（', '(').replace('）', ')')
    start: Optional[int] = None
    end: Optional[int] = None
    for part in re.split(r'[，,、]', text):
        match = _NUM_UNIT_RE.search(part)
        if not match:
            continue
        value = int(match.group(1)) * _HOLD_UNIT_DAYS[match.group(2)]
        # 顺序要紧：「大于等于」必须排在「大于」之前，「小于等于」排在「小于」之前
        if '大于等于' in part:
            start = value
        elif '大于' in part:
            start = value + 1
        elif '小于等于' in part:
            end = value + 1
        elif '小于' in part or '不满' in part or '少于' in part:
            end = value
    if start is None and end is None:
        return None
    return (0 if start is None else start, end)


def parse_redemption_schedule(feeinfo) -> List[dict]:
    """将赎回费率列表解析为结构化阶梯（``rate`` 保持**百分数**，由写入侧除以 100）。

    输入是费率页「适用期限 / 赎回费率」两列拍平后的序列::

        ['小于等于7天', '1.50%', '大于7天，小于等于30天', '0.75%', ...]

    区间与单位的坑见 :func:`parse_holding_range`（2026-10-18 实测根因）。
    """
    schedule: List[dict] = []
    if not isinstance(feeinfo, list) or len(feeinfo) < 2:
        return schedule

    for idx in range(0, len(feeinfo) - 1, 2):
        desc = str(feeinfo[idx])
        try:
            rate = float(str(feeinfo[idx + 1]).rstrip('%').strip())
        except ValueError:
            continue
        parsed = parse_holding_range(desc)
        if parsed is None:
            logger.debug(f'费率页持有期限无法解析，跳过该档: {desc!r}')
            continue
        start_day, end_day = parsed
        schedule.append({'start_day': start_day, 'end_day': end_day, 'rate': rate})

    # 首档下界归一：不少基金的页面首档写「大于等于1天，小于7天」（T+1 确认，最短
    # 持有 1 天，如 001678 / 001741 / 001880）。它的语义就是「不满 7 天的惩罚档」，
    # 若原样按 start_day=1 落库，持有 0 天的份额匹配不到任何档 → 赎回费算成 0。
    # 故把「首档且下界为 1」归一到 0；下界 ≥2（定开型等）不动，那属于产品规则，
    # 由 validate_redemption_schedule 判为不可用并拒写。
    if schedule:
        first = min(range(len(schedule)), key=lambda idx: schedule[idx]['start_day'])
        if schedule[first]['start_day'] == 1:
            schedule[first]['start_day'] = 0

    return schedule


def validate_redemption_schedule(schedule: List[dict]) -> List[str]:
    """赎回阶梯**结构校验**：返回问题清单，空列表表示阶梯可用。

    ## 为什么是模块级函数、不是类方法

    写侧（``apply_redeem_schedule``）需要它，而测试会整体替换 ``XalphaAdapter`` 类符号；
    校验挂在类上时，那次替换会把校验也变成 Mock——返回值 truthy，于是「合法阶梯被拒写」
    这种假失败会伪装成代码 bug。校验是纯函数，跟适配器的网络能力无关，不该挂在会被
    替换的类上。

    ## 判定口径（2026-10-18 实测根因）

    写侧**失败即拒写**（fail closed）：费率缺失最多让用户手填；而一份内部矛盾、
    会把赎回费算成 0 的阶梯一旦落库就成了「权威数据」——界面看起来完全正常，
    错的只有金额（本机 245 只基金正是这么坏的）。

    拒写的情形：
      · 同区间出现两次（旧解析缺陷的直接产物，界面表现为「每档显示两次」）；
      · ``end_day <= start_day``（持有天数永远匹配不上，等于费率 0）；
      · 阶梯没覆盖 0 天起（持有 0 天的份额落到空档）；
      · 区间互相重叠（取哪个档取决于行序，金额不确定）。
    """
    problems: List[str] = []
    if not schedule:
        return problems  # 空阶梯 = 上游没给，调用方直接跳过写入，不算错误

    normalized: List[Tuple[int, Optional[int]]] = []
    for idx, item in enumerate(schedule):
        try:
            start = int(item['start_day'])
            raw_end = item.get('end_day')
            end = None if raw_end is None else int(raw_end)
            rate = float(item['rate'])
        except (KeyError, TypeError, ValueError):
            problems.append(f'第 {idx} 档字段缺失或类型非法: {item!r}')
            continue
        if start < 0:
            problems.append(f'第 {idx} 档起始天数为负: {start}')
        if end is not None and end <= start:
            problems.append(f'第 {idx} 档区间非法（end_day <= start_day）: {item!r}')
        if not (0 <= rate <= 100):
            problems.append(f'第 {idx} 档费率不在 0~100% 内: {rate}')
        normalized.append((start, end))

    if not normalized:
        return problems

    if min(s for s, _ in normalized) != 0:
        problems.append('阶梯未覆盖 0 天起：持有 0 天的份额匹配不到档位，赎回费会被算成 0')

    seen_ranges = set()
    for start, end in normalized:
        if (start, end) in seen_ranges:
            problems.append(f'区间重复: [{start}, {end})')
        seen_ranges.add((start, end))

    ordered = sorted(normalized, key=lambda t: (t[0], t[1] if t[1] is not None else float('inf')))
    prev_end: Optional[float] = None
    for start, end in ordered:
        if prev_end is not None and start < prev_end:
            problems.append(f'区间与上一档重叠（上界 {int(prev_end)} > 本档起点 {start}）')
            break
        prev_end = float('inf') if end is None else float(end)

    return problems


def extract_redemption_feeinfo(soup: Any) -> List[str]:
    """从费率页 HTML 取「适用期限 / 赎回费率」拍平后的两列；结构不符返回 []。"""
    anchor = soup.find('a', {'name': 'shfl'})
    if not anchor:
        return []
    fee_table = anchor.find_next('table')
    if fee_table is None:
        return []
    feeinfo = [
        cell.get_text(strip=True)
        for row in fee_table.find_all('tr')
        for cell in row.find_all('td')
        if cell.get_text(strip=True) != '---'
    ]
    if not feeinfo or len(feeinfo) % 2 != 0:
        return []
    for item in feeinfo:
        if '开放期' in item or '封闭' in item or '开放日期' in item or '运作期' in item:
            return []
    return feeinfo


def parse_fee_page_html(html: str) -> Dict[str, Any]:
    """解析 jjfl_ 费率页 HTML → ``{'operating_fees': {...}, 'redemption_schedule': [...]}``。"""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, 'lxml')
    operating_fees = parse_operating_fees(soup)
    try:
        feeinfo = extract_redemption_feeinfo(soup)
        schedule = parse_redemption_schedule(feeinfo) if feeinfo else []
    except Exception as exc:  # noqa: BLE001 - 费率阶梯解析失败不应拖垮运作费用
        logger.warning(f'费率页赎回阶梯解析失败: {exc}')
        schedule = []
    return {'operating_fees': operating_fees, 'redemption_schedule': schedule}


__all__ = [
    'extract_redemption_feeinfo',
    'parse_fee_page_html',
    'parse_holding_range',
    'parse_operating_fees',
    'parse_percent',
    'parse_redemption_schedule',
    'validate_redemption_schedule',
]
