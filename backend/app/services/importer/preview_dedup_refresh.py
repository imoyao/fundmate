# -*- coding: utf-8 -*-
"""预览行「补码/改字段后」的就地重判（2026-12-14 导入 0 条事故）。

判据本身只有一份：:func:`app.services.importer.near_duplicate.mark_duplicates`。
本模块只做「重置标记 → 重算 ``hash_stale`` 指纹 → 重跑 → 收集差异」的编排，
从 ``near_duplicate.py`` 拆出是因为 services 层体量守卫只减不增。
"""

from decimal import Decimal
from typing import Any, Dict, List

from app.services.importer.near_duplicate import logger as _near_logger
from app.services.importer.near_duplicate import mark_duplicates


def refresh_preview_duplicates(db, family_id: int, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """预览行「补码/改字段后」的就地重判，返回本次新标记为重复的行。

    ## 为什么必须有（2026-12-14 导入 0 条事故）

    parse 阶段对全量行跑过 :func:`mark_duplicates`，但用户在预览页补码
    （``hash_stale``）或改日期/份额后，重复判定用的 ``symbol`` / 指纹已经变了：
    旧 ``is_duplicate=False`` 的行可能是新的重复，旧 ``is_duplicate=True`` 的行
    也可能因为补码变成干净行。若不在提交前重判，落库前 ``drop_confirmed_duplicates``
    再用新字段判一次就会**静默拦掉**一批 —— 用户点「确认导入」后看到
    「导入完成 0 笔」，而预览里这些行全都是默认勾选的「正常行」。

    把这次重判前移到预览可交互阶段，目的就是让**用户在界面上看到的重复状态
    与最终落库判定一致**：重复行在预览里就标出来、默认不勾、明确告知原因。

    ## 与 mark_duplicates 的关系

    - 判据只有一份：精确指纹 + 近似命中都复用 :func:`mark_duplicates`，本函数
      只是「重置标记 → 重跑 → 收集差异」的编排，不新写任何阈值；
    - ``hash_stale`` 的行先按新字段重算 ``import_hash``（与 commit 侧
      ``_preview_row_to_record`` 同一逻辑），否则指纹段会拿旧 hash 误判；
    - 2026-12-14 用户明确关闭手动勾选逃生门：预览刷新时清掉 ``keep_duplicate``，
      让这类行也老实参与判重（后端 confirm 侧仍保留该字段以兼容历史草稿，但
      前端提交端已不再放行重复行）。``error`` 行本就不参与判重，保持不动。
    """
    from app.domains.transactions.dates import as_day
    from app.services.common.import_records import StandardTransactionRecord, compute_record_hash

    # 先清掉旧的重复标记 + 手动保留标，重判时才有「本次新命中」的差异可比。
    for row in rows:
        row['is_duplicate'] = False
        row.pop('duplicate_reason', None)
        row.pop('duplicate_of', None)
        row.pop('keep_duplicate', None)

    # hash_stale：补码后按新字段重算指纹（与 commit 侧同口径）。
    for row in rows:
        if not row.get('hash_stale') or row.get('error'):
            continue
        try:
            rec = StandardTransactionRecord(
                confirm_date=as_day(row.get('confirm_date')) or as_day(row.get('trade_date')),
                asset_type=row.get('type') or 'fund',
                symbol=row.get('symbol') or '',
                name=row.get('name') or '',
                business_type=(row.get('op_type') or '').upper(),
                amount=Decimal(str(row.get('amount') or 0)),
                shares=Decimal(str(row['quantity'])) if row.get('quantity') else None,
                nav=Decimal(str(row['price'])) if row.get('price') else None,
                transaction_id=row.get('contract_id') or '',
                account_name=row.get('account_name') or '',
            )
            row['import_hash'] = compute_record_hash(row.get('source') or '', rec)
        except Exception:  # noqa: BLE001 — 重算失败不阻断判重，落库侧仍会兜底
            _near_logger.warning('预览重判重算指纹失败，保留原 hash: symbol={}', row.get('symbol'))
        row['hash_stale'] = False

    mark_duplicates(db, family_id, rows)
    return [r for r in rows if r.get('is_duplicate')]
