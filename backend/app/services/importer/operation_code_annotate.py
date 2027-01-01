# -*- coding: utf-8 -*-
"""导入落库后的 canonical 操作码回写（M29/P2）。

为什么不在每条写入命令里透传 ``operation_code``：导入落库有 6+ 条写入分支
（buy/sell/孤儿/税/兑付/…），逐条改调用签名等于同一字段复制多份；落库成功后
按 ``import_hash`` 回写一次，语义集中，新增分支零成本。

只改「比默认 txn_type 更具体」的码（债券兑息 / 兑息扣税 / 中签入账 / 转股零款 /
股份转入转出 / 配股退款退息 等）；普通 buy/sell 已由 ``stamp_operation_defaults``
写好，不再重复查询。
"""

from typing import Any

from loguru import logger

from app.core.asset_operations import OPERATIONS, validate_operation_fields
from app.domains.transactions.models import Transaction


def annotate_imported_operation(db: Any, record: Any, family_id: int) -> None:
    """把 ``record.operation_code`` 写回本记录刚落的流水（按 import_hash 匹配）。"""
    code = (getattr(record, 'operation_code', '') or '').strip()
    if not code or not record.import_hash:
        return
    default = record.business_type if record.business_type in OPERATIONS else None
    if code == default:
        return
    validate_operation_fields(code=code)
    try:
        rows = db.query(Transaction).filter_by(import_hash=record.import_hash, family_id=family_id).all()
    except Exception:  # noqa: BLE001 - 回写失败不得连累已完成的导入
        logger.exception('操作码回写查询失败（不影响本次导入结果）')
        return
    for txn in rows:
        txn.operation_code = code
    logger.debug(f'操作码标注: import_hash={record.import_hash[:12]} operation_code={code}')
