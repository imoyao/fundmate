# -*- coding: utf-8 -*-
"""#3384 存量修复：把「已挂回但份额没扣」的持仓按流水重算，并清掉残留的 orphan 标记。

## 背景（已实证，2026-12-02 真库）

挂回长期只改 ``transactions.position_id``：份额不重算、``entry_status`` 不清。真库实测
210 条 ``entry_status='orphan' AND position_id IS NOT NULL``（30 个持仓），其中 35 条卖出
分布在 23 个持仓 —— 9 个 active 持仓的份额精确等于 Σ买入（券商不可能给这种数）。

写入路径已在 #3384 修掉（挂回即清标记 + 可选重算），本脚本处理存量。

## 判据（与重算入口同源）

- 只认 ``ownership_status='active'`` 且 ``quantity > 0`` 的持仓：``cleared`` 行该不该归零
  要看账单，不能按流水替你决定；``shadow``（E 账户镜像）按设计不走流水口径。
- 份额以 ``compute_anchored_state`` 为准（份额派生的唯一入口），差 ≥ ``--min-delta`` 份
  才重算；重算走 ``recompute_with_audit``，自带「有份额不得算到 0」闸门，并写审计。
- 派生额 ≤ 0 的持仓**拒绝重算、也保留 orphan 标记**：那是缺买入腿，标记留着让工作台
  继续提示用户补流水；清掉它反而把提醒一起抹了。

## 安全约束

- 默认 **dry-run**，只打印计划；``--apply`` 才写；
- ``--apply`` 前整库备份并打印路径；
- 逐条 ``commit``，单条失败不影响已修完的，失败条目最后列出；
- 重算成功才清该持仓下的 orphan 标记（同一事务）。

用法（**必须在 backend 目录跑**，``sqlite:///./invest.db`` 按 cwd 解析）：

    python scripts/fix_orphan_reattach_recompute.py              # 全库 dry-run
    python scripts/fix_orphan_reattach_recompute.py --position 53
    python scripts/fix_orphan_reattach_recompute.py --apply
"""

import argparse
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND not in sys.path:
    sys.path.append(BACKEND)

# 只读写数据、不监听端口，不该与 dev server 抢单实例锁
os.environ.setdefault('APP_INSTANCE_GUARD', '0')

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

_ORPHAN = 'orphan'
_REASON = '存量修复(#3384)：挂回后按流水重算份额'


def _backup(url: str) -> Path | None:
    """整库备份；相对路径按 cwd 解析（引擎就是这么解析的），找不到就中止而不是静默跳过。"""
    if not url.startswith('sqlite'):
        return None
    src = Path(url.split('sqlite:///', 1)[-1])
    if not src.is_absolute():
        src = Path.cwd() / src
    if not src.exists():
        raise SystemExit(f'备份失败：找不到库文件 {src}（相对路径按 cwd 解析），已中止、未写任何数据')
    dst = src.with_name(f'backup_{src.stem}_{datetime.now():%Y%m%d_%H%M%S}{src.suffix}')
    shutil.copy2(src, dst)
    return dst


def _clear_orphan_marks(db, position_id: int) -> int:
    """清掉该持仓下所有 orphan 标记（指针已归位，标记就是遗痕）。"""
    from app.domains.transactions.models import Transaction  # noqa: PLC0415 沿用本仓函数内 import 范式

    rows = (
        db.query(Transaction).filter(Transaction.position_id == position_id, Transaction.entry_status == _ORPHAN).all()
    )
    for t in rows:
        t.entry_status = None
    return len(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description='挂回后按流水重算份额 + 清 orphan 标记（#3384）')
    parser.add_argument('--apply', action='store_true', help='真正写入（默认 dry-run）')
    parser.add_argument('--position', type=int, default=None, help='只处理指定持仓 id')
    parser.add_argument('--family', type=int, default=None, help='只处理指定家庭')
    parser.add_argument('--limit', type=int, default=40, help='dry-run 时最多打印多少条明细')
    parser.add_argument(
        '--min-delta',
        type=float,
        default=0.01,
        help='份额差 ≥ 该值（份）才重算；低于此视为舍入，只清标记',
    )
    args = parser.parse_args()

    from app.core.database import get_db
    from app.core.db_factory import app_database_url
    from app.core.money import Money
    from app.domains.positions.models import Position
    from app.domains.transactions.models import Transaction
    from app.main import create_app
    from app.services.position.position_recompute_entry import recompute_with_audit
    from app.services.position.position_service import compute_anchored_state

    print(f'代码来源: {__import__("app").__file__}')
    print(f'目标库  : {app_database_url()}')
    print(f'模式    : {"APPLY（写库）" if args.apply else "DRY-RUN（只打印）"}\n')

    backup = None
    if args.apply:
        backup = _backup(app_database_url())
        print(f'已备份  : {backup}' if backup else '已备份  : （非文件库，跳过）\n')

    app = create_app()
    candidates, mark_only, refused, dangling, failed = [], [], [], [], []

    with app.app_context(), get_db() as db:
        marks = (
            db.query(Transaction.position_id)
            .filter(Transaction.entry_status == _ORPHAN, Transaction.position_id.isnot(None))
            .distinct()
            .all()
        )
        pids = sorted({r[0] for r in marks})
        if args.position is not None:
            pids = [p for p in pids if p == args.position]

        for pid in pids:
            pos = db.query(Position).filter(Position.id == pid).first()
            if pos is None:
                dangling.append(pid)  # 指向已删持仓：属悬空指针，走「补上关联」，不归本脚本
                continue
            if args.family is not None and pos.family_id != args.family:
                continue
            mark_count = (
                db.query(Transaction)
                .filter(Transaction.position_id == pid, Transaction.entry_status == _ORPHAN)
                .count()
            )
            if pos.ownership_status != 'active' or (pos.quantity or 0) <= 0:
                mark_only.append((pid, pos.symbol, pos.ownership_status, mark_count))
                continue
            net_units, _ = compute_anchored_state(db, pos)
            cur = Money.min_unit_to_shares(pos.quantity)
            net = Money.min_unit_to_shares(net_units)
            if net <= 0:
                refused.append((pid, pos.symbol, cur, net, mark_count))
                continue
            if abs(net - cur) < args.min_delta:
                mark_only.append((pid, pos.symbol, 'active(已对齐)', mark_count))
                continue
            candidates.append((pid, pos.family_id, pos.symbol, cur, net, mark_count))

        print(f'待重算份额   : {len(candidates)} 个持仓  <-- 本脚本主要范围')
        print(f'只清标记     : {len(mark_only)} 个持仓（份额本来就对 / 已清仓 / shadow）')
        print(f'拒绝重算     : {len(refused)} 个持仓（派生 ≤ 0，多半缺买入腿；保留标记继续提示）')
        print(f'悬空指针     : {len(dangling)} 个（不属本脚本，走「补上关联」）\n')

        if candidates:
            print('计划重算：')
            for pid, _fam, symbol, cur, net, n in candidates[: args.limit]:
                print(f'  #{pid:<5} {symbol:<10} {cur:>12.4f} → {net:>12.4f} 份  （orphan {n} 条）')
            if len(candidates) > args.limit:
                print(f'  ... 另有 {len(candidates) - args.limit} 个未打印（--limit 可调）')
            print()
        if refused:
            print('拒绝重算清单（份额以券商为准，缺的是流水）：')
            for pid, symbol, cur, net, n in refused[: args.limit]:
                print(f'  ! #{pid:<5} {symbol:<10} 现记 {cur:g} / 流水派生 {net:g} 份  （orphan {n} 条）')
            print('  处置：先到交易记录核对是否漏记买入；补全后再跑本脚本。\n')

        if not args.apply:
            print('DRY-RUN 结束，未写任何数据。加 --apply 落库。')
            return 0

        for pid, fam, symbol, cur, net, _n in candidates:
            try:
                recompute_with_audit(db, fam, pid, reason=_REASON, operator='fix_orphan_reattach_recompute')
                cleared = _clear_orphan_marks(db, pid)
                db.commit()
                print(f'  ✓ #{pid} {symbol} {cur:g} → {net:g} 份，清标记 {cleared} 条')
            except Exception as e:  # noqa: BLE001  单条失败不影响整批，最后统一列出
                db.rollback()
                failed.append((pid, symbol, str(e)))
                print(f'  ✗ #{pid} {symbol} 失败：{e}')

        for pid, symbol, status, _n in mark_only:
            try:
                cleared = _clear_orphan_marks(db, pid)
                db.commit()
                print(f'  ✓ #{pid} {symbol} 只清标记 {cleared} 条（{status}）')
            except Exception as e:  # noqa: BLE001
                db.rollback()
                failed.append((pid, symbol, str(e)))
                print(f'  ✗ #{pid} {symbol} 清标记失败：{e}')

    print(f'\n完成：重算 {len(candidates) - len(failed)} / 清标记 {len(mark_only)}，失败 {len(failed)}')
    if failed:
        print('失败清单：')
        for pid, symbol, msg in failed:
            print(f'  #{pid} {symbol}: {msg}')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
