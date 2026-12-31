# -*- coding: utf-8 -*-
"""产品名称别名表读写收口（#3643 补码记忆层）。

三级记忆链的唯一实现处（链序 ①→②→③）：

1. **持久别名表**（本模块，解析期 ``fill_symbols_from_memory`` 先查）——
   历史导入 commit 或补码抽屉确认（alias_confirm）落下的确认映射，
   不可再推导、永不过期（owner 2026-12-14 裁定，见 #3643）；
2. 账本名称反查（``fund_name_match.match_funds_by_names``，#3641 修好 UNKNOWN 口径）；
3. 预览页人工补码（commit 时经第 1 步写回，劳动不白费）。

纪律：
- 其余文件只 import 本模块，不散装 SQL（判据：grep 引用只剩 import 行）；
- 服务层不 ``commit()``（conventions §2.13 方案 A，事务边界在请求 teardown）；
  写回失败走嵌套 SAVEPOINT 回滚自吞，**绝不影响导入主流程**（best-effort）。
"""

import unicodedata
from typing import Dict, Iterable, List

from loguru import logger
from sqlalchemy.orm import Session

from app.domains.importers.models import ProductNameAlias
from app.services.common.import_records import StandardTransactionRecord
from app.services.importer.missing_symbols import is_missing_symbol

#: 可入别名表的品类（名称型导入：基金/货基/银行理财/投顾组合；自带代码的股票/债券不记）
ALIASABLE_ASSET_TYPES = frozenset({'fund', 'portfolio', 'money_fund', 'bank_wealth'})
#: 归一化口径：NFKC 全半角归一 + 去除全部空白 + 大写（空白不承载身份；空格全去掉，
#: 故「工银瑞信 双利债券B」与「工银瑞信双利债券B」命中同一条）
#: A/C 类尾巴不剥——A1/C2 差一个字就是不同份额，混同会把用户引到错的份额上（#3625 同款教训）


def normalize_product_name(name: str) -> str:
    """产品名归一化：NFKC + 去除全部空白 + 大写；空输入返回空串."""
    return ''.join(unicodedata.normalize('NFKC', str(name or '')).split()).upper()


def lookup_aliases(db: Session, names: Iterable[str]) -> Dict[str, ProductNameAlias]:
    """批量查别名表：入参原始名集合，返回 ``{归一化名: 行}``（固定 1 条 SQL）。"""
    keys = {normalize_product_name(n) for n in names if n}
    if not keys:
        return {}
    rows = db.query(ProductNameAlias).filter(ProductNameAlias.normalized_name.in_(keys)).all()
    return {r.normalized_name: r for r in rows}


def fill_symbols_from_memory(db: Session, records: List[StandardTransactionRecord]) -> int:
    """记忆链①：别名表命中 → 写回缺码行（先于②账本反查调用）。

    命中行置 ``r.alias_matched = True``，预览行据此标「自动匹配」成功态 tag、汇总条
    报「已自动匹配 N 行」。返回命中行数。

    #3647 起接纳投顾组合行；#3643 后续 补 money_fund / bank_wealth（名称型导入的
    全部品类，此前只记 fund/portfolio，导致匹配过的理财/货基下次仍缺码）：
    命中时把别名行品类一起回放（如 fund → bank_wealth / portfolio）。
    """
    pending = [r for r in records if r.asset_type in ALIASABLE_ASSET_TYPES and is_missing_symbol(r.symbol) and r.name]
    hits = lookup_aliases(db, (r.name for r in pending))
    if not hits:
        return 0
    filled = 0
    for r in pending:
        hit = hits.get(normalize_product_name(r.name))
        if hit:
            r.symbol = hit.symbol
            if hit.asset_type and hit.asset_type != r.asset_type:
                r.asset_type = hit.asset_type
            r.alias_matched = True
            filled += 1
    return filled


def record_import_aliases(db: Session, records: Iterable[StandardTransactionRecord]) -> int:
    """记忆链③写回：导入 commit 成功后，把本批 (名称 → 代码) 落别名表。

    - 记 ``fund`` / ``portfolio`` / ``money_fund`` / ``bank_wealth`` 且名称 / 代码齐全的行（#3647：组合行一并入表，
      ``asset_type`` 落列——自建组合与名录组合靠它区分，命中时连品类一起回放）；
    - upsert 撞 ``uq_product_name_aliases_norm`` 回查（防「先查后插」并发窗口）；
    - 同名改码 = 替换旧确认，旧码留 ``prev_symbol``，不静默删（#3448 口径）；
    - 全程 SAVEPOINT 包裹、异常自吞：别名是加速器，写不进去只损失下次的自动命中。
    """
    seen: Dict[str, tuple] = {}
    for r in records:
        if r.asset_type not in ALIASABLE_ASSET_TYPES or r.error or not r.name or is_missing_symbol(r.symbol):
            continue
        seen[normalize_product_name(r.name)] = (r.name, r.symbol, getattr(r, 'source', '') or '', r.asset_type)
    if not seen:
        return 0
    written = 0
    try:
        with db.begin_nested():
            existing = {
                e.normalized_name: e
                for e in db.query(ProductNameAlias).filter(ProductNameAlias.normalized_name.in_(seen.keys())).all()
            }
            for norm, (raw_name, symbol, source, asset_type) in seen.items():
                row = existing.get(norm)
                if row is None:
                    db.add(
                        ProductNameAlias(
                            normalized_name=norm,
                            name=raw_name,
                            symbol=symbol,
                            asset_type=asset_type,
                            source_hint=source[:30],
                        )
                    )
                    written += 1
                elif row.symbol != symbol or row.asset_type != asset_type:
                    # 同名不同码（或品类变了）：以最新确认为准，旧码留痕（prev_symbol）
                    row.prev_symbol = row.symbol
                    row.symbol = symbol
                    row.name = raw_name
                    row.asset_type = asset_type
                    row.source_hint = source[:30]
                    written += 1
        db.flush()
    except Exception as e:  # noqa: BLE001 — 别名是 best-effort，见 docstring
        logger.warning(f'别名表写回失败（不影响导入）: {e}')
        return 0
    return written


def search_alias_provider(db: Session, q: str) -> List[Dict]:
    """聚合搜索 provider（#1286 注册表模式）：别名表命中 → 「历史匹配」候选。

    精确归一化命中优先，其次前缀；``extra.alias`` 供前端画「曾自动匹配」chip。
    """
    norm = normalize_product_name(q)
    if not norm:
        return []
    rows = (
        db.query(ProductNameAlias)
        .filter((ProductNameAlias.normalized_name == norm) | (ProductNameAlias.normalized_name.like(f'{norm}%')))
        .order_by(ProductNameAlias.normalized_name)
        .limit(5)
        .all()
    )
    return [
        {
            'code': r.symbol,
            'name': r.name,
            'asset_type': r.asset_type,
            'market': 'CN_A',
            'venue': 'OTC',
            'extra': {'alias': True},
        }
        for r in rows
    ]
