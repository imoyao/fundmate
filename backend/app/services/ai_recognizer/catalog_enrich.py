# -*- coding: utf-8 -*-
"""AI 识别域候选行反查实现（catalog.py 的体量下沉模块）。

对外仍由 ``catalog.enrich`` 暴露；本模块只多承担一件事：截图没有 6 位代码、
只有基金名称时，按本地基金表精确反查代码。反查不到也保留候选+告警，
不再把整张截图判成「无法识别」。
"""

import re
import unicodedata
from typing import List

from app.core.venues import EXCHANGE, OTC, is_etf_code, resolve_venue
from app.core.venues import (
    is_exchange_listed_fund_code as is_listed_fund_code,  # noqa: F401  (对外导出名沿用，实现只在 core)
)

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
                'venue': resolve_venue(info.get('venue'), info.get('type') or 'fund'),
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
                    'venue': EXCHANGE,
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
                    'venue': OTC,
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
                'venue': EXCHANGE,
            }
        )
        return info
    # 4) ETF：代码段即场所事实（场外没有同代码标的，ETF 联接基金是另一只基金）。
    #    必须排在 Funds 表之前——基金主表也收录 ETF（510300 沪深300ETF华泰柏瑞），
    #    仅凭 Funds 命中会把它误判成场外。
    if is_etf_code(code):
        info.update(
            {
                'symbol': normalized or code,
                'name': fund.name if fund else info['name'],
                'type': 'etf',
                'market': market or 'CN_A',
                'venue': EXCHANGE,
            }
        )
        return info
    # 4b) LOF（16x / 501 / 502 / 506）：**不判场所**，继续往下走。
    #     同一只 LOF 场内外都能买（场外申赎 / 场内买卖 / 转托管），代码段只说得清
    #     「具备场内能力」，说不清「这笔在哪买」。历史上这里一律盖 EXCHANGE + 前缀，
    #     于是场外申购的 160222 预览显示 SZ160222、落库却是裸码 160222（2026-12-08 实测）。
    #     场所由预览页「场所」列交用户确认；缺省落到下面「仅 Funds 命中 → OTC」，
    #     即默认场外——与基金直销/代销平台是主流来源的现实一致。type 保持 fund
    #     （LOF 是开放式基金，不是 ETF）。
    # 2) 仅 Funds 命中 → 场外基金
    if fund:
        info.update(
            {
                'symbol': code,
                'name': fund.name or info['name'],
                'type': 'fund',
                'market': 'CN_A',
                'venue': OTC,
            }
        )
        return info
    # 5) 兜底：默认场外基金
    info.update({'symbol': code, 'type': 'fund', 'market': 'CN_A', 'venue': OTC})
    return info


def enrich_items(items: List[dict], db) -> List[dict]:
    """批量入口（会话由调用方持有，事务边界留在 catalog.enrich）。"""
    return [enrich_item(db, it) for it in items]
