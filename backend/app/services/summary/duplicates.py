# -*- coding: utf-8 -*-
"""summary 读模型 / 聚合：duplicates（从 summary_service 拆出，M28 步骤3）。"""

# 本文件是「存量服务」，**只减不增**。新增的大函数（如桑基图 get_sankey_data 一族，
# 原 220+ 行 / 圈复杂度 53）必须下沉到子模块（如 sankey_service.py），否则会触发 CI 的回归拦截。
# 后端守卫单测 test_baseline_matches_current_metrics 强制要求基线 == 实测，改动后须同步回写。

import hashlib
from collections import defaultdict
from datetime import date
from typing import Any

from app.core.database import Session
from app.core.money import Money
from app.core.symbol_utils import symbol_identity
from app.domains.ledgers.models import Ledger
from app.domains.summary.models import AssetSnapshot
from app.domains.transactions.models import Transaction
from app.services.common.snapshot_scope import apply_snapshot_scope

# 成员切片的账户集合唯一出口（#1173）
# #863 口径 A：现金等价物（货基/逆回购）持仓聚合分类单点工具
from app.services.ghost.ghost_display_name import first_display_name, ghost_display_names

# 🔄 市值口径收口（#1174）：仪表盘市值统一委托唯一口径，override / balance / nav 一并覆盖


def _nearest_before(
    db: Session,
    family_id: int,
    boundary: date,
    ledger_id: int | None = None,
    portfolio_id: int | None = None,
) -> Any | None:
    """取指定日期当天或之前最近的一条快照，作为同比基准。

    同比基准必须与当前序列**同一档位**（家庭 / 账户 / 组合），否则会拿家庭总额
    去比账户走势，同比数字没有意义（#1181）。两个参数皆 None = 家庭级作用域。
    """
    q = db.query(AssetSnapshot).filter(AssetSnapshot.family_id == family_id, AssetSnapshot.snapshot_date <= boundary)
    return apply_snapshot_scope(q, ledger_id, portfolio_id).order_by(AssetSnapshot.snapshot_date.desc()).first()


def _net_of(row: Any | None) -> float | None:
    return None if row is None else round(Money.cents_to_yuan(row.net_worth), 2)


def scan_cross_ledger_duplicates(db: Session, family_id: int) -> list[dict]:
    """#1066 / #1020：family 级「幽灵重复」扫描（非阻断预警）。

    背景：#1065 将导入去重作用域降为 ledger 级后，用户可能无意中对同一份交割单
    在多个账本各导一次，造成交易/收益翻倍。本扫描在 family 级识别「同一笔交易
    疑似出现在多个账本」的组，供前端软提示横幅指名来源账本。

    判定口径（务实近似）：
    - transactions 表未持久化 source，无法反解精确 import_hash，故用内容指纹
      (confirm_date, symbol, txn_type, amount) 作为近似判重键；
    - 同一指纹落在 >=2 个不同 ledger_id 的「成功」交易，视为疑似跨账本重复；
    - 排除 ledger_id 为 NULL 的影子记录与 status != 'success' 的行；
    - 占位历史哈希（legacy|*）天然唯一不会触发，无需特判。
    - 注意：持仓（positions）不做此扫描——同一标的跨账本持有两个持仓可能是
      合法分散持有，误报率高；重复风险主要在交易流水层。

    #2151：返回值扩展 `fingerprint` / `symbol_identity` / `transactions`：
    - `fingerprint`：稳定 id（见 `build_ghost_fingerprint`），供忽略记录定位；
    - `symbol_identity`：**归一身份**，同一个标的的不同写法（`600519` / `SH600519`）从此归为一组，不再因写法差异漏报（此前按字面量 symbol 分组，实测漏报）；
    - `transactions`：组内明细（id / ledger_id / quantity / price / 日期），供对账工作台域 D 直接展示「删掉多余那一份」。

    返回：每组 {fingerprint, symbol, symbol_identity, display_name, confirm_date, txn_type,
              amount_yuan, ledger_ids, ledger_names, count, transactions}；display_name 取 positions.name 优先
    """
    ledger_name_map = {led.id: led.name for led in db.query(Ledger).filter(Ledger.family_id == family_id).all()}

    # #2151：身份归一须在分组前，故从 SQL 聚合退回 Python 分组——`GROUP BY symbol`
    # 按字面量会把 600519 / SH600519 拆成两组、各自不足 2 账本而被静默滤掉。
    # 集合已被 family + 非空 ledger + success 收敛；将来若成瓶颈，正解是持久化身份键
    # （positions.symbol_norm 先例 #1662），而非回到字面量分组。
    rows = (
        db.query(
            Transaction.id,
            Transaction.confirm_date,
            Transaction.symbol,
            Transaction.asset_type,
            Transaction.txn_type,
            Transaction.amount,
            Transaction.quantity,
            Transaction.price,
            Transaction.ledger_id,
            Transaction.position_name,
        )
        .filter(
            Transaction.family_id == family_id,
            Transaction.ledger_id.isnot(None),
            Transaction.status == 'success',
        )
        .all()
    )

    grouped: dict[tuple, list[Any]] = defaultdict(list)
    for row in rows:
        grouped[
            (
                row.confirm_date,
                symbol_identity(row.symbol or '', row.asset_type),
                row.txn_type,
                row.amount,
            )
        ].append(row)

    display_names = ghost_display_names(db, family_id, grouped.values())
    result: list[dict] = []
    for (confirm_date, identity, txn_type, amount), txns in grouped.items():
        ledger_ids = sorted({int(t.ledger_id) for t in txns})
        if len(ledger_ids) < 2:
            continue
        symbol = next((t.symbol for t in txns if t.symbol), None)
        result.append(
            {
                'fingerprint': build_ghost_fingerprint(confirm_date, identity, txn_type, amount, ledger_ids),
                'symbol': symbol,
                'display_name': first_display_name(txns, display_names),
                'symbol_identity': identity,
                'confirm_date': confirm_date.isoformat() if confirm_date else None,
                'txn_type': txn_type,
                'amount_yuan': round(Money.cents_to_yuan(amount), 2),
                'ledger_ids': ledger_ids,
                'ledger_names': [ledger_name_map.get(lid, f'账本{lid}') for lid in ledger_ids],
                'count': len(txns),
                'transactions': [
                    {
                        'id': t.id,
                        'ledger_id': t.ledger_id,
                        'ledger_name': ledger_name_map.get(t.ledger_id, f'账本{t.ledger_id}'),
                        'quantity': round(Money.min_unit_to_shares(t.quantity), 4),
                        'price': round(Money.price_units_to_yuan(t.price), 4),
                        'amount_yuan': round(Money.cents_to_yuan(t.amount), 2),
                    }
                    # 组内按账本、流水 id 升序：展示顺序稳定，便于「留一份、删一份」时对上号
                    for t in sorted(txns, key=lambda t: (t.ledger_id, t.id))
                ],
            }
        )

    # 按涉及账本数、笔数降序，最可疑的排前面
    result.sort(key=lambda x: (len(x['ledger_ids']), x['count']), reverse=True)
    return result


def build_ghost_fingerprint(
    confirm_date: Any, symbol_identity_value: str, txn_type: str, amount: int, ledger_ids: list[int]
) -> str:
    """「幽灵重复」组指纹（#2151）：跨账本重复交易的稳定 id。

    WHY 不含字面量 symbol：同一个标的的写法变体（`600519` / `SH600519`）不应产生两个
    指纹——忽略其一后另一写法又冒出来，正是这次要消灭的形态。
    用调用方传入的**已归一**身份（`core.symbol_utils.symbol_identity`），本函数不自己解析代码。

    WHY 含 ledger_ids：`#2151` 的关键边界——「忽略了 A、B 两家的重复，后来 C 家又导入了一份」
    是一组**新的**问题（三家重复），必须重新露面。若指纹只含内容维度，旧忽略会把新问题
    连同静默吞掉。账本集合升序拼接，保证顺序无关。

    代价（已知假阴性）：同一组「先忽略 → 后来某账本把那份删了」会得到新指纹而重新提示。
    这是**有意的**方向选择——「重新提示一个已解决的组」是可容忍的噪声，
    「静默吞掉一个新的重复」是不可容忍的漏报。
    """
    payload = '|'.join(
        [
            str(confirm_date),
            symbol_identity_value or '',
            txn_type or '',
            str(amount),
            ','.join(str(x) for x in sorted(set(ledger_ids))),
        ]
    )
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()
