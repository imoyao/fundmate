# -*- coding: utf-8 -*-
"""AI 识别域候选行反查实现（catalog.py 的体量下沉模块）。

对外仍由 ``catalog.enrich`` 暴露；本模块只多承担一件事：截图没有 6 位代码、
只有基金名称时，按本地基金表精确反查代码。反查不到也保留候选+告警，
不再把整张截图判成「无法识别」。
"""

import re
import unicodedata
from typing import List

_CODE6_RE = re.compile(r'^\d{6}$')


def name_hits(name: str, table_name: str) -> bool:
    """OCR/正则名称与表名的模糊匹配（用于代码冲突消歧）。

    证券与基金共用同一段 6 位数字空间（如 002910 既是深市股票庄园牧场、
    也是基金易方达供给侧改革混合），仅凭代码无法区分，必须结合名称：
    去掉常见基金后缀词（混合/基金）后比较包含关系或前 4 字，容忍 OCR 漏字
    （如「易方达供给改革混合」漏了「侧」）。
    """
    if not name or not table_name:
        return False

    def _clean(s: str) -> str:
        return s.replace(' ', '').replace('基金', '').replace('混合', '')

    n, t = _clean(name), _clean(table_name)
    if n and t and (n in t or t in n):
        return True
    return len(n) >= 4 and len(t) >= 4 and n[:4] == t[:4]


def is_listed_fund_code(code: str) -> bool:
    """6 位数字代码是否符合「场内基金」模式（无需查表即可判定）。

    - 5 开头：沪市 ETF/LOF/Reits/货币（510xxx-589xxx）
    - 159 开头：深市 ETF
    - 16x 开头：深市 LOF（160xxx-169xxx）

    场外开放式基金（110011、005827、270xxx 等）不落入上述区段。
    """
    return code.startswith('5') or code.startswith('159') or code.startswith('16')


def normalize_code(code: str):
    """号码标准化（symbol_utils.normalizer），失败返回 (None, None, None) 不抛错。"""
    try:
        from app.core.symbol_utils import get_normalizer

        return get_normalizer().normalize(code)
    except Exception:
        return None, None, None


def resolve_code_by_name(db, name: str) -> str:
    """按基金名称精确反查 6 位代码（截图只有名称时的兜底）。

    只做精确匹配、不做模糊猜测：A/C 份额只差一个字，模糊命中会把 C 类认成 A 类。
    OCR 名称有错字时宁可返回空、让用户在预览表补填，也不静默认错标的。
    """
    text = unicodedata.normalize('NFKC', str(name or '')).strip()
    if not text:
        return ''
    from app.domains.funds.models import Fund

    row = db.query(Fund).filter((Fund.name == text) | (Fund.full_name == text)).first()
    code = str(row.fund_code or '').strip() if row else ''
    return code if _CODE6_RE.fullmatch(code) else ''


def enrich_item(db, it: dict) -> dict:
    """单条候选：名称-only 兜底后按代码反查类型/市场/场所。"""
    code = str(it.get('code') or '').strip()
    name = str(it.get('name') or '').strip()
    info = dict(it)
    warnings = list(info.get('warnings') or [])

    if not code and name:
        resolved = resolve_code_by_name(db, name)
        if resolved:
            code = resolved
            info['code'] = code
            warnings.append(f'未识别到代码，已按名称反查为 {code}，请核对')
        else:
            warnings.append('未识别到基金代码，请在预览表补填')
        info['warnings'] = warnings
    if not code:
        info.update(
            {
                'symbol': '',
                'type': info.get('type') or 'fund',
                'market': info.get('market') or 'CN_A',
                'venue': info.get('venue') or 'OTC',
            }
        )
        return info
    return _enrich_with_code(db, info, code, name)


def _enrich_with_code(db, info: dict, code: str, name: str) -> dict:
    """有代码候选：Security / 场内规则 / Fund / 兜底（原 catalog.enrich 逻辑）。"""
    from app.domains.funds.models import Fund
    from app.domains.securities.models import Security

    # 号码标准化统一走 normalizer（symbol_utils），不在此自行判断市场/拼接前缀
    normalized, market, _ = normalize_code(code)
    sec = db.query(Security).filter_by(symbol=normalized).first() if normalized else None
    fund = db.query(Fund).filter_by(fund_code=code).first()

    # 3) 两表同时命中 → 名称消歧（002910 股票庄园牧场 vs 基金易方达供给侧改革混合）
    if fund and sec:
        if name_hits(name, sec.name) and not name_hits(name, fund.name):
            info.update(
                {
                    'symbol': sec.symbol,
                    'name': sec.name or info['name'],
                    'type': sec.type,
                    'market': sec.market,
                    'venue': 'EXCHANGE',
                }
            )
        else:
            # 名称命中基金或都不命中 → 默认基金（用户 OCR 导入以基金为主）
            info.update(
                {
                    'symbol': code,
                    'name': fund.name or info['name'],
                    'type': 'fund',
                    'market': 'CN_A',
                    'venue': 'OTC',
                }
            )
        return info
    # 1) 仅 Securities 命中 → 场内品种
    if sec:
        info.update(
            {
                'symbol': sec.symbol,
                'name': sec.name or info['name'],
                'type': sec.type,
                'market': sec.market,
                'venue': 'EXCHANGE',
            }
        )
        return info
    # 4) 场内基金（ETF/LOF）：场内代码模式优先于 Funds 表——
    #    基金主表会收录 ETF（如 510300 沪深300ETF华泰柏瑞），仅凭 Funds 命中会误判为 OTC
    if is_listed_fund_code(code):
        fund_type = 'etf' if (code.startswith('5') or code.startswith('159')) else 'fund'
        info.update(
            {
                'symbol': normalized or code,
                'name': fund.name if fund else info['name'],
                'type': fund_type,
                'market': market or 'CN_A',
                'venue': 'EXCHANGE',
            }
        )
        return info
    # 2) 仅 Funds 命中 → 场外基金
    if fund:
        info.update(
            {
                'symbol': code,
                'name': fund.name or info['name'],
                'type': 'fund',
                'market': 'CN_A',
                'venue': 'OTC',
            }
        )
        return info
    # 5) 兜底：默认场外基金
    info.update({'symbol': code, 'type': 'fund', 'market': 'CN_A', 'venue': 'OTC'})
    return info


def enrich_items(items: List[dict], db) -> List[dict]:
    """批量入口（会话由调用方持有，事务边界留在 catalog.enrich）。"""
    return [enrich_item(db, it) for it in items]
