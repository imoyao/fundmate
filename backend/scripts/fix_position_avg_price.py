# -*- coding: utf-8 -*-
"""把持仓成本均价修正为「移动加权」口径（D81 存量修复）。

## 背景（已实证）

`derive_state_from_txns` 历史实现是 ``(快照成本 + 买入成本) / (快照份额 + 买入份额)``
——分母不扣卖出份额，分子也不结转已卖成本，算出来的是「历史所有买入的平均价」，
与当前持仓无关。而 `compute_anchored_state` 的 docstring 一直写着「卖出不改成本额
（移动加权，与 process_buy_or_deposit 一致）」，注释与实现对不上。

后果是同一个持仓存在两套成本：买入写入路径（`position_buy_command`）用移动加权，
重算路径用「总买入平均」。只要该持仓卖出过又买过，两条路径必然给出不同的价。

SH688223 实测：价格卡在「第 8 笔买入之后」（5.7938），第 9 笔买入只加了份额没更新均价；
若按旧口径重算得 5.6708，按移动加权应为 5.2680。

## 判据（与重算入口同源，不另写一套）

对每条 `quantity > 0` 的持仓，用 `compute_anchored_state`（份额派生的**唯一**入口）
取 (应有份额, 应有利均价)：

- 应有份额 **≠ 当前份额** ⇒ **不在本脚本范围**。那是「数量」问题（缺腿 / 幽灵持仓 /
  重复计数），改均价会掩盖它。本脚本只报数，交持仓页「按流水重算份额」逐条处理。
- 应有份额 **= 当前份额** 且均价不同 ⇒ 本脚本候选，走 `recompute_with_audit`
  （同一重算入口 + 写 `adjustment_logs`）。

## 安全约束

- 默认 **dry-run**，只打印计划改动；`--apply` 才写；
- `--apply` 前整库备份并打印路径；
- 逐条 `commit`，单条失败不影响已修完的，失败条目最后列出；
- 只改均价（份额写入值与现值相同，见上面判据），不会触发清仓；
- **默认只改差异 ≥ 0.001 元的**（`--min-delta` 可调）。真库 502 条持仓里，差异 < 0.001 元
  的有 43 条，全部是「快照均价 vs 重算值」的末位舍入（各差 1~3 个 price_unit）——那是
  正常误差不是 bug，改了只会增加风险、且下次重算又会飘回去。

用法：
    python scripts/fix_position_avg_price.py                 # 全库 dry-run
    python scripts/fix_position_avg_price.py --symbol 688223  # 只看某只
    python scripts/fix_position_avg_price.py --apply         # 真正修
    python scripts/fix_position_avg_price.py --min-delta 0   # 连舍入噪声一起列出来看
"""

import argparse
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

# 让脚本能 import 项目包。**用 append 而不是 insert(0)**：跨 worktree 时
# PYTHONPATH 指的代码必须优先于本文件所在目录，否则永远量的是本地那份。
BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND not in sys.path:
    sys.path.append(BACKEND)

# 本脚本只读 / 一次性写数据，不监听端口，不该与 dev server 抢单实例锁
os.environ.setdefault('APP_INSTANCE_GUARD', '0')

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

_REASON = '存量修复(D81)：持仓成本统一到移动加权口径'


def _backup(url: str) -> Path | None:
    """sqlite 文件库整库备份；非文件库不备份，返回 None 由调用方如实告知。

    相对路径按 **cwd** 解析（引擎就是这么解析 `sqlite:///./invest.db` 的），不能按脚本目录
    ——跨 worktree 跑时脚本在 worktree、库在主仓 cwd，按脚本目录会找不到文件而**静默跳过备份**。
    """
    if not url.startswith('sqlite'):
        return None
    raw = url.split('sqlite:///', 1)[-1]
    src = Path(raw)
    if not src.is_absolute():
        src = Path.cwd() / src
    if not src.exists():
        raise SystemExit(f'备份失败：找不到库文件 {src}（相对路径按 cwd 解析），已中止、未写任何数据')
    dst = src.with_name(f'backup_{src.stem}_{datetime.now():%Y%m%d_%H%M%S}{src.suffix}')
    shutil.copy2(src, dst)
    return dst


def main() -> int:
    parser = argparse.ArgumentParser(description='把持仓成本均价修正为移动加权口径（D81）')
    parser.add_argument('--apply', action='store_true', help='真正写入（默认 dry-run）')
    parser.add_argument('--family', type=int, default=None, help='只处理指定家庭')
    parser.add_argument('--symbol', default=None, help='只处理指定标的（支持裸码/带前缀）')
    parser.add_argument('--limit', type=int, default=30, help='dry-run 时最多打印多少条明细')
    parser.add_argument(
        '--min-delta',
        type=float,
        default=0.001,
        help='只修「旧均价与新均价差 ≥ 该值（元/份）」的；默认 0.001 元，低于此视为舍入噪声',
    )
    args = parser.parse_args()

    from app.core.constants import OwnershipStatus
    from app.core.database import get_db
    from app.core.db_factory import app_database_url
    from app.core.money import Money
    from app.domains.positions.models import Position
    from app.main import create_app
    from app.services.position.position_recompute_entry import recompute_with_audit
    from app.services.position.position_service import compute_anchored_state

    print(f'代码来源: {__import__("app").__file__}')
    print(f'目标库  : {app_database_url()}')
    print(f'模式    : {"APPLY（写库）" if args.apply else "DRY-RUN（只打印）"}\n')

    app = create_app()
    candidates = []
    share_mismatch = []
    shadow_skipped = 0
    untouched = 0
    noise = 0

    with app.app_context(), get_db() as db:
        query = db.query(Position).filter(Position.quantity > 0)
        if args.family is not None:
            query = query.filter(Position.family_id == args.family)
        if args.symbol:
            query = query.filter(Position.symbol.like(f'%{args.symbol.strip()}%'))

        for pos in query.order_by(Position.id).all():
            net_units, avg_units = compute_anchored_state(db, pos)
            if net_units != pos.quantity:
                # 数量问题：改均价会把它掩盖成「成本不对」，实际是份额不对。
                # shadow（E 账户镜像行）**必然**对不上：它只写 position_import_meta、
                # 没有 positions 层锚点，而 compute_anchored_state 对 shadow 刻意不走锚点。
                # 把它们混进清单会让运维误以为要修，故单独计数、不进清单（真库实测
                # 93 条 shadow vs 8 条真差异，混在一起就是那句误导人的「101 条」）。
                if pos.ownership_status == OwnershipStatus.SHADOW.value:
                    shadow_skipped += 1
                    continue
                share_mismatch.append((pos.id, pos.symbol, pos.quantity, net_units))
                continue
            if avg_units == pos.avg_price:
                untouched += 1
                continue
            old_avg = Money.price_units_to_yuan(pos.avg_price)
            new_avg = Money.price_units_to_yuan(avg_units)
            if abs(new_avg - old_avg) < args.min_delta:
                noise += 1
                continue
            candidates.append(
                (
                    pos.id,
                    pos.family_id,
                    pos.symbol,
                    Money.min_unit_to_shares(pos.quantity),
                    old_avg,
                    new_avg,
                )
            )

        print(f'份额自洽、均价已正确 : {untouched} 条（不动）')
        print(f'份额自洽、均价待修正 : {len(candidates)} 条  <-- 本脚本范围')
        print(f'份额自洽、仅舍入噪声 : {noise} 条（差 < {args.min_delta:g} 元，不动）')
        print(f'份额待核（需补流水） : {len(share_mismatch)} 条（不属本脚本，见下方清单）')
        print(f'已跳过 shadow 镜像行 : {shadow_skipped} 条（E 账户镜像，按设计不走流水口径，勿动）\n')

        if share_mismatch:
            print('份额不一致清单（本脚本**不处理**：份额以券商为准，缺口通常是漏记流水）：')
            for pid, symbol, cur, net in share_mismatch[: args.limit]:
                print(
                    f'  ! #{pid} {symbol} 现记 {Money.min_unit_to_shares(cur):g} 份 / '
                    f'流水派生 {Money.min_unit_to_shares(net):g} 份'
                )
            if len(share_mismatch) > args.limit:
                print(f'  ... 另有 {len(share_mismatch) - args.limit} 条未打印（--limit 可调）')
            print('  处置：到持仓页核对券商份额；流水不全的补流水，流水齐全的用「按流水重算份额」。\n')

        if not candidates:
            print('没有需要修正的均价。')
            return 0

        print(f'{"id":>6} {"symbol":14} {"份额":>10} {"旧均价":>10} {"新均价":>10} {"差":>10}')
        for pid, _fid, symbol, shares, old_avg, new_avg in candidates[: args.limit]:
            print(
                f'{pid:>6} {symbol or "":14} {shares:>10g} {old_avg:>10.4f} {new_avg:>10.4f} {new_avg - old_avg:>+10.4f}'
            )
        if len(candidates) > args.limit:
            print(f'  ... 另有 {len(candidates) - args.limit} 条未打印')

        if not args.apply:
            print('\nDRY-RUN 结束，未写任何数据。加 --apply 执行。')
            return 0

        backup = _backup(app_database_url())
        print(f'\n已备份: {backup}' if backup else '\n注意：非文件库，未做整库备份（请自行确认）')

        fixed = 0
        failed = []
        for pid, fid, symbol, _shares, old_avg, new_avg in candidates:
            try:
                result = recompute_with_audit(db, fid, pid, reason=_REASON, operator='script:fix_avg_price')
                db.commit()
                fixed += 1
                print(
                    f'  ok #{pid} {symbol} {result["avg_price_before"]:.4f} -> {result["avg_price_after"]:.4f}'
                    f'  (log #{result["log_id"]})'
                )
            except Exception as exc:  # noqa: BLE001 - 逐条隔离，一条失败不拖累其余
                db.rollback()
                failed.append((pid, symbol, str(exc)))
                print(f'  FAIL #{pid} {symbol}: {exc}')

        print(f'\n完成：修正 {fixed} 条，失败 {len(failed)} 条')
        for pid, symbol, err in failed:
            print(f'  FAIL #{pid} {symbol}: {err}')
        return 0 if not failed else 1


if __name__ == '__main__':
    sys.exit(main())
