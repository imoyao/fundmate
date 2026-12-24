#!/usr/bin/env python3
"""给「持仓穿透对照」补个股日线（#4041）。

## 为什么需要这个脚本

`fund_holdings` 每天都有新披露，但 `price_history` 只覆盖「持仓 + 自选」标的
（2026-12-24 实测 305 个 symbol，与基金重仓股交集为 **0**）。故穿透块在缺行情时
只做**如实降级**——它不会自己抓数据（请求链路零外部调用是硬规则）。

本脚本就是那条「补数据」的正路：按基金（或经理的全部在管基金）取最新一期前十大，
逐只拉一次日线写进 `price_history`，之后穿透块即可算出同期涨幅。

## 幂等与口径

- 写入按 `(symbol, trade_date)` **upsert**：重复跑不会产生重复行，也不会删旧行；
- 价格口径沿用 `PriceHistory` 既定契约：`close` 未复权、`adj_close` 前复权；
  穿透块用 `adj_close` 算收益，缺失时才回落 `close` 并在明细里标注；
- **不复权锚点重置**：本脚本只补「库内没有的标的」，对已有标的会跳过（除非 `--force`）。
  原因见 `price_history_job` 的锚点连续性说明——用不同时点抓的前复权价覆盖旧行，
  会在批次边界造出一段不存在的涨跌。所以默认只填空缺。

## 用法

    python scripts/backfill_holdings_stock_prices.py --fund 002863           # 单只基金（干跑看清单）
    python scripts/backfill_holdings_stock_prices.py --fund 002863 --apply   # 真写
    python scripts/backfill_holdings_stock_prices.py --mgr bbf5a097c7f2 --apply
    python scripts/backfill_holdings_stock_prices.py --fund 002863 --apply --force  # 覆盖已有标的

退出码：0 = 完成（含「没有需要补的」）；1 = 参数/依赖错误；2 = 有标的拉取失败。
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))

#: 起始日：报告期前 5 天（覆盖「报告期末是非交易日」的情形，穿透块会自己取首个可得日）
WINDOW_PAD_DAYS = 5
#: 两次抓取之间的间隔（秒）：新浪接口对高频不友好，且这里是离线补数，慢一点没关系
THROTTLE_SECONDS = 1.2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="补持仓个股日线（#4041 持仓穿透）")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--fund", help="基金代码（如 002863）")
    source.add_argument("--mgr", help="经理 mgr_code（取其全部在管基金）")
    parser.add_argument(
        "--apply", action="store_true", help="真写库（默认干跑，只打印清单）"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="已有该标的日线时也重抓覆盖（会重置复权锚点）",
    )
    parser.add_argument(
        "--limit", type=int, default=0, help="最多处理多少只个股（调试用）"
    )
    return parser


def _fund_codes(db, args) -> list[str]:
    from app.domains.funds.models import Fund, FundManager, Manager

    if args.fund:
        return [args.fund]
    from app.services.manager.manager_code import bare_manager_code

    code = bare_manager_code(args.mgr)
    mgr = db.query(Manager).filter(Manager.mgr_code == code).first()
    if mgr is None:
        raise SystemExit(f"找不到经理：{args.mgr}")
    rows = (
        db.query(Fund.fund_code)
        .join(FundManager, FundManager.fund_id == Fund.id)
        .filter(FundManager.mgr_id == mgr.id)
        .all()
    )
    return sorted({code for (code,) in rows})


def _latest_holdings(db, fund_code: str) -> tuple[str | None, list[tuple[str, str]]]:
    """该基金最新一期前十大：`(report_date, [(stock_code, stock_name)])`。"""
    from app.domains.funds.models import FundHolding

    row = (
        db.query(
            FundHolding.report_period,
            FundHolding.holding_basis,
            FundHolding.report_date,
        )
        .filter(FundHolding.fund_code == fund_code)
        .order_by(FundHolding.report_date.desc())
        .first()
    )
    if row is None:
        return None, []
    period, basis, report_date = row
    items = (
        db.query(FundHolding.stock_code, FundHolding.stock_name)
        .filter(
            FundHolding.fund_code == fund_code,
            FundHolding.report_period == period,
            FundHolding.holding_basis == basis,
        )
        .order_by(FundHolding.ratio.desc())
        .limit(10)
        .all()
    )
    return report_date, [(c, n or c) for c, n in items]


def _symbol_of(code: str) -> str | None:
    from app.core.symbol_utils import market_of_cn_a_code

    market = market_of_cn_a_code(code)
    return f"{market}{code}" if market else None


def _has_rows(db, symbol: str) -> bool:
    from app.domains.price_history.models import PriceHistory

    return (
        db.query(PriceHistory.id).filter(PriceHistory.symbol == symbol).first()
        is not None
    )


def _ensure_security(db, symbol: str, name: str) -> int | None:
    """`price_history.security_id` 是外键：名录里没有就得先建（只建 stock 这一种）。"""
    from app.domains.securities.models import Security

    row = db.query(Security).filter(Security.symbol == symbol).first()
    if row is not None:
        return row.id
    market = (
        "SH" if symbol.startswith("SH") else "SZ" if symbol.startswith("SZ") else "BJ"
    )
    sec = Security(
        symbol=symbol, name=name, market=market, type="stock", currency="CNY"
    )
    db.add(sec)
    db.flush()
    return sec.id


def _upsert_prices(db, security_id: int, rows: Sequence[dict]) -> int:
    """按 `(symbol, trade_date)` upsert；只覆盖价格四列，不动其它字段。"""
    from app.domains.price_history.models import PriceHistory

    written = 0
    for row in rows:
        existing = (
            db.query(PriceHistory)
            .filter(
                PriceHistory.symbol == row["symbol"],
                PriceHistory.trade_date == row["trade_date"],
            )
            .first()
        )
        if existing is None:
            db.add(
                PriceHistory(
                    security_id=security_id,
                    symbol=row["symbol"],
                    trade_date=row["trade_date"],
                    open=row.get("open"),
                    high=row.get("high"),
                    low=row.get("low"),
                    close=row["close"],
                    adj_close=row.get("adj_close"),
                    volume=row.get("volume"),
                    source=row.get("source") or "akshare",
                )
            )
        else:
            existing.open = row.get("open")
            existing.high = row.get("high")
            existing.low = row.get("low")
            existing.close = row["close"]
            existing.adj_close = row.get("adj_close")
            existing.volume = row.get("volume")
        written += 1
    db.commit()
    return written


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)

    from app.core.database import get_session
    from app.services.adapters.akshare_adapter import AkshareAdapter

    db = get_session()
    adapter = AkshareAdapter()
    failures: list[str] = []
    try:
        codes = _fund_codes(db, args)
        plan: list[tuple[str, str, date]] = []
        for fund_code in codes:
            report_date, holdings = _latest_holdings(db, fund_code)
            if not holdings:
                print(f"  - {fund_code}: 无持仓披露，跳过")
                continue
            for stock_code, stock_name in holdings:
                symbol = _symbol_of(stock_code)
                if symbol is None:
                    print(f"  - {stock_code} {stock_name}: 非 A 股，本地无日线，跳过")
                    continue
                if not args.force and _has_rows(db, symbol):
                    print(
                        f"  - {symbol} {stock_name}: 已有日线，跳过（--force 可覆盖）"
                    )
                    continue
                plan.append((symbol, stock_name, report_date))

        # 同一只个股可能被多只基金持有：去重后再抓
        dedup: dict[str, tuple[str, date]] = {}
        for symbol, name, report_date in plan:
            dedup.setdefault(symbol, (name, report_date))
        if args.limit:
            dedup = dict(list(dedup.items())[: args.limit])

        print(
            f"待补 {len(dedup)} 只个股" + ("（干跑，不写库）" if not args.apply else "")
        )
        if not args.apply:
            for symbol, (name, report_date) in dedup.items():
                print(f"  · {symbol} {name} 起始 {report_date}")
            return 0

        for symbol, (name, report_date) in dedup.items():
            start = report_date - timedelta(days=WINDOW_PAD_DAYS)
            try:
                rows = adapter.fetch_stock_price(symbol, start_date=start)
            except Exception as e:  # noqa: BLE001 - 单只失败不中断整批
                failures.append(f"{symbol}: {type(e).__name__} {e}")
                print(f"  ✗ {symbol} 抓取失败：{e}")
                continue
            if not rows:
                failures.append(f"{symbol}: 上游无数据")
                print(f"  ✗ {symbol} 上游无数据")
                continue
            security_id = _ensure_security(db, symbol, name)
            written = _upsert_prices(db, security_id, rows)
            print(
                f"  ✓ {symbol} {name} {written} 行（{rows[0]['trade_date']} → {rows[-1]['trade_date']}）"
            )
            time.sleep(THROTTLE_SECONDS)
    finally:
        db.close()

    if failures:
        print(f"\n{len(failures)} 只失败：", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
