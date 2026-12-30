# -*- coding: utf-8 -*-
"""按当前指数名录重建别名表（#3802）。

名录同步 job（`index_catalog`）成功后会顺带重建；本脚本用于**存量库立即补齐**，
不必等下一轮周频同步。默认 dry-run，只报告规模；加 `--apply` 才写库。

幂等：覆盖式重建（先清空 `index_aliases` 再按名录 + 人工常用叫法写入）。
别名是派生层，可随时重跑；不新增外部请求。

用法（在 backend/ 目录下）：
    pdm run python scripts/rebuild_index_aliases.py            # dry-run
    pdm run python scripts/rebuild_index_aliases.py --apply
"""

import argparse
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

from app.core.database import market_session  # noqa: E402
from app.domains.indices.models import IndexAlias, IndexCatalog  # noqa: E402
from app.services.index.index_alias import CURATED_INDEX_ALIASES, alias_variants, normalize_alias  # noqa: E402


def _expected_count(db) -> int:
    """预估写入行数（与 rebuild_aliases 的 (normalized_alias, index_code) 去重一致）。"""
    seen = set()
    codes = set()
    for index_code, name in db.query(IndexCatalog.index_code, IndexCatalog.name).all():
        codes.add(str(index_code))
        for alias, _kind in alias_variants(name):
            normalized = normalize_alias(alias)
            if normalized:
                seen.add((normalized, str(index_code)))
    for alias, index_code in CURATED_INDEX_ALIASES:
        normalized = normalize_alias(alias)
        if normalized and str(index_code) in codes:
            seen.add((normalized, str(index_code)))
    return len(seen)


def main() -> int:
    parser = argparse.ArgumentParser(description='按 index_catalog 重建指数别名（#3802）')
    parser.add_argument('--apply', action='store_true', help='真正写库（默认只报告）')
    args = parser.parse_args()

    from app.services.index.index_alias import rebuild_aliases

    with market_session() as db:
        catalog = db.query(IndexCatalog).count()
        alias = db.query(IndexAlias).count()
        expected = _expected_count(db)
        print(f'[INFO] 名录 {catalog} 条 / 现有别名 {alias} 条 / 预计重建 {expected} 条')
        if not args.apply:
            print('[DRY-RUN] 未写库；确认后加 --apply')
            return 0
        written = rebuild_aliases(db)
        print(f'[OK] 别名重建完成，写入 {written} 条')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
