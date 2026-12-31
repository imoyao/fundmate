# -*- coding: utf-8 -*-
"""summary 读模型 / 聚合：snapshots（从 summary_service 拆出，M28 步骤3）。"""

# 本文件是「存量服务」，**只减不增**。新增的大函数（如桑基图 get_sankey_data 一族，
# 原 220+ 行 / 圈复杂度 53）必须下沉到子模块（如 sankey_service.py），否则会触发 CI 的回归拦截。
# 后端守卫单测 test_baseline_matches_current_metrics 强制要求基线 == 实测，改动后须同步回写。

from datetime import datetime
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.core.database import Session
from app.core.money import Money
from app.domains.summary.models import AssetSnapshot

# 成员切片的账户集合唯一出口（#1173）
# #863 口径 A：现金等价物（货基/逆回购）持仓聚合分类单点工具
# 🔄 市值口径收口（#1174）：仪表盘市值统一委托唯一口径，override / balance / nav 一并覆盖
from app.services.common.scope import ensure_portfolio
from app.services.common.snapshot_scope import apply_snapshot_scope, portfolio_totals, upsert_snapshot

from .distributions import get_distributions, get_ledger_distributions
from .duplicates import _nearest_before, _net_of
from .pnl import (
    _money_fund_daily_income_cents,
    _money_fund_ledgers_with_holdings,
    _shift_months,
    family_pnl_cents,
    get_ledger_pnl,
)


def write_asset_snapshot(db: Session, family_id: int = 1, snapshot_date: str | None = None) -> dict[str, Any]:
    """记录当日资产快照（幂等 upsert）。

    金额从 get_distributions 聚合而来（元），落库转为整数分（Money 精度）。
    snapshot_date 可选，默认上海时区当日；须为 YYYY-MM-DD。
    #863 P1-5：家庭/账户行同批写入当日货基收益（money_fund_income_cents，展示用）。

    ── 关于 snapshot_date 与「回填」（#2132 裁决）──
    本函数记的是「**落库那一刻**的当前状态」，``snapshot_date`` 是**标签**、不是数据时点：
    取数链没有日期过滤，也没有失效/重算钩子。故：

    - **禁止回填**：``snapshot_date`` 传过去某日 = 把今天的值贴到历史日期，
      造出「看起来有历史、实则不可信」的序列。需要「截至某日」的可回溯时点序列，
      请用 ``pnl_snapshot_store``（``PnlDailySnapshot``，#1926）——它按日物化、
      有三道失效机制，改持仓后历史自动跟着变。
    - 本函数留下的四列（``realized_pnl_cents`` / ``unrealized_pnl_cents`` /
      ``total_pnl_cents`` / ``money_fund_income_cents``）读的是**流水
      ``transactions.realized_pnl``**（存量库该列全 0，与真零盈亏不可区分），
      与前端「已落袋表现」用的 **FIFO 配对自算**口径**并存但不等价**，
      故这四列暂不得直接展示给用户（见 docs/spec/tech-debt.md）。

    并发写同一天会撞唯一索引 ``uq_asset_snapshots_scope``：写入者有三个（CI 每日通道
    ``daily-snapshot.yml``、前端进全景页的兜底补写、用户手动点「记录快照」），后到者
    INSERT 违反唯一约束 ⇒ 旧实现直接抛 500 / job failed（#2132）。修法：**回滚后重试
    一次**——那时先到者多半已提交，upsert 走 UPDATE 覆盖；再失败照旧抛出，不假装成功。
    回滚而非 SAVEPOINT：SQLite 的读事务在回滚前看不到对方已提交的行。
    """
    from app.core.time_utils import now_shanghai

    if snapshot_date is None:
        target = now_shanghai().date()
    else:
        target = datetime.strptime(snapshot_date, '%Y-%m-%d').date()

    dist = get_distributions(db, family_id)
    family_pnl = family_pnl_cents(db, family_id)
    mf_ledgers = _money_fund_ledgers_with_holdings(db, family_id)
    # 每个货基账户当日收益只计算一次（避免账户级循环内 N+1 重复调用 calculate_money_fund_income）
    mf_income_by_ledger: dict[int, int] = {
        lid: _money_fund_daily_income_cents(db, family_id, target, lid) for lid in mf_ledgers
    }
    ledger_pnl = get_ledger_pnl(db, family_id)
    ledger_distributions = get_ledger_distributions(db, family_id)

    def _write_rows() -> AssetSnapshot:
        """写入家庭级 + 账户级快照行（不 commit，由调用方决定事务边界）。"""
        # 家庭级快照（ledger_id 为 NULL）：既有行为，支撑总资产走势 + 盈亏序列
        family_row = upsert_snapshot(db, family_id=family_id, snapshot_date=target)
        family_row.total_assets = Money.yuan_to_cents(dist['total_assets'])
        family_row.total_liabilities = Money.yuan_to_cents(dist['total_liabilities'])
        family_row.net_worth = Money.yuan_to_cents(dist['net_worth'])
        # ⚠️ [DEPRECATED TD-011] 以下四列读 transactions.realized_pnl（移动加权平均口径），
        # 已废弃为不可用；已实现盈亏唯一真值源 = FIFO（cleared_cycles）。此处仅保留存量兼容写盘，
        # 不得作为盈亏展示真值（前端「已落袋表现」走 FIFO）。
        family_row.realized_pnl_cents = family_pnl['realized_pnl_cents']
        family_row.unrealized_pnl_cents = family_pnl['unrealized_pnl_cents']
        # 注意：本行三列**不再自洽**——`total = realized + unrealized − buy_fee`，而快照表
        # 没有 buy_fee 列，差的一项等于当时累计买入费。这三列本就标注「暂不得直接展示」
        # （见上文 #2132），故不为一项费用加列/加迁移；还原用 `pnl_fees.family_buy_fee_cents`。
        family_row.total_pnl_cents = family_pnl['total_pnl_cents']
        family_row.money_fund_income_cents = sum(mf_income_by_ledger.values()) if mf_ledgers else None

        # 账户级快照（#1181）：同一天为每个有数据的账户各落一行，支撑账户维度走势
        for ledger_id, totals in ledger_distributions.items():
            if not ledger_id:
                # 哨兵键 0 = 无账户归属（游离资产/持仓）。0 不是合法账户 id，落行会
                # 污染账户维度序列；这部分金额已计入家庭级快照，故跳过不单独立行。
                continue
            row = upsert_snapshot(db, family_id=family_id, ledger_id=ledger_id, snapshot_date=target)
            row.total_assets = Money.yuan_to_cents(totals['total_assets'])
            row.total_liabilities = Money.yuan_to_cents(totals['total_liabilities'])
            row.net_worth = Money.yuan_to_cents(totals['net_worth'])
            lp = ledger_pnl.get(
                ledger_id,
                {'realized_pnl_cents': 0, 'unrealized_pnl_cents': 0, 'total_pnl_cents': 0},
            )
            row.realized_pnl_cents = lp['realized_pnl_cents']
            row.unrealized_pnl_cents = lp['unrealized_pnl_cents']
            row.total_pnl_cents = lp['total_pnl_cents']
            row.money_fund_income_cents = mf_income_by_ledger.get(ledger_id)

        # 组合级快照（D135）：只含持仓市值——通用资产 / 孤儿流水没有组合归属，
        # 故组合行 total_liabilities 恒 0，且 Σ组合 ≤ Σ账户 ≤ 家庭（差额不是漏算）。
        for portfolio_id, cents in portfolio_totals(db, family_id).items():
            row = upsert_snapshot(db, family_id=family_id, portfolio_id=portfolio_id, snapshot_date=target)
            row.total_assets = row.net_worth = cents
            row.total_liabilities = 0  # 持仓没有负债语义，通用资产也不归组合 ⇒ 恒 0
        return family_row

    for attempt in (1, 2):
        try:
            family_row = _write_rows()
            db.commit()
            return _snapshot_payload(family_row)
        except IntegrityError:
            db.rollback()
            if attempt == 2:
                raise
    raise RuntimeError('unreachable: 重试循环已穷尽')  # pragma: no cover


def _snapshot_payload(s: AssetSnapshot) -> dict[str, Any]:
    """快照单条输出：金额转元，同比百分比由读取侧计算填充。"""
    return {
        'id': s.id,
        'ledger_id': s.ledger_id,
        'portfolio_id': s.portfolio_id,
        'snapshot_date': s.snapshot_date.isoformat(),
        'total_assets': round(Money.cents_to_yuan(s.total_assets), 2),
        'total_liabilities': round(Money.cents_to_yuan(s.total_liabilities), 2),
        'net_worth': round(Money.cents_to_yuan(s.net_worth), 2),
        # [DEPRECATED TD-011] 以下三列读 transactions.realized_pnl（移动加权平均），已废弃；
        # 已实现盈亏唯一真值源 = FIFO（cleared_cycles），前端「已落袋表现」走它，不消费这里。
        'realized_pnl': round(Money.cents_to_yuan(s.realized_pnl_cents), 2),
        'unrealized_pnl': round(Money.cents_to_yuan(s.unrealized_pnl_cents), 2),
        'total_pnl': round(Money.cents_to_yuan(s.total_pnl_cents), 2),
        # #863 P1-5：当日货基收益（元，自动预估展示用）；无货基时为 0.0
        'money_fund_income': round(Money.cents_to_yuan(s.money_fund_income_cents or 0), 2),
    }


def _pct_change(current: float, base: float | None) -> float | None:
    """同比百分比；无基准或基准为 0 时返回 None（前端降级展示）。"""
    if base is None or base == 0:
        return None
    return round((current - base) / abs(base) * 100, 2)


def get_snapshots(
    db: Session,
    family_id: int = 1,
    start_date: str | None = None,
    end_date: str | None = None,
    ledger_id: int | None = None,
    portfolio_id: int | None = None,
) -> list[dict[str, Any]]:
    """查询资产快照列表（按日期升序），并计算每条相对上月同期 / 去年同期的同比。

    档位（`ledger_id` #1181 / `portfolio_id` D135，互斥、同传抛 `ValueError`）：
    - 传 `ledger_id` → 该**账户级**序列；传 `portfolio_id` → 该**组合级**序列
    - 都不传 → **家庭级**序列（两个维度皆 NULL），保持既有行为不变
    - 组合行只含持仓市值（通用资产 / 孤儿流水没有组合归属，见 `services/common/snapshot_scope.py`）

    基准取「对应基准日当天或之前最近一条」快照，找不到则为 None：
    - monthly_change_pct：以上月同日为基准
    - yearly_change_pct：以去年同期为基准

    ── 读这批数据前必读（#2132 裁决）──
    本表记的是「**落库那一刻**的当前状态」，``snapshot_date`` 只是**标签**：
    改持仓后历史**不会**更新，回填还会把今天的值贴到历史日期上。故：

    - 这里的同比/环比是「**两次落库时刻**的账面值之比」，不是「两个时点之间的收益」；
    - 要「截至某日」的可回溯时点序列，改用 ``get_pnl_calendar``（``pnl_snapshot_store``，
      #1926）——前端收益日历走的就是那条链，两者不可混用；
    - 返回体里的 ``realized_pnl`` / ``unrealized_pnl`` / ``total_pnl`` /
      ``money_fund_income`` 读的是**流水 realized_pnl 列**（存量库全 0），
      与前端「已落袋表现」的 FIFO 自算口径**不等价**，故前端至今未消费这四列
      （见 docs/spec/tech-debt.md）。
    """
    if portfolio_id is not None:
        # 非法 / 已删除的组合必须 400（与穿透 / 归因同口径），不能安静返回空序列：
        # 空曲线看起来是「还没记录」，而真因是「这个 id 不存在」。
        ensure_portfolio(db, family_id, portfolio_id)
    # 三级行共存一张表：过滤口径（含「不传时只取家庭级」）收在 snapshot_scope。
    q = apply_snapshot_scope(
        db.query(AssetSnapshot).filter(AssetSnapshot.family_id == family_id), ledger_id, portfolio_id
    )
    if start_date:
        q = q.filter(AssetSnapshot.snapshot_date >= datetime.strptime(start_date, '%Y-%m-%d').date())
    if end_date:
        q = q.filter(AssetSnapshot.snapshot_date <= datetime.strptime(end_date, '%Y-%m-%d').date())
    rows = q.order_by(AssetSnapshot.snapshot_date.asc()).all()

    results: list[dict[str, Any]] = []
    for row in rows:
        month = _shift_months(row.snapshot_date, -1)
        year = _shift_months(row.snapshot_date, -12)
        monthly_base = _nearest_before(db, family_id, month, ledger_id, portfolio_id)
        yearly_base = _nearest_before(db, family_id, year, ledger_id, portfolio_id)
        payload = _snapshot_payload(row)
        payload['monthly_change_pct'] = _pct_change(payload['net_worth'], _net_of(monthly_base))
        payload['yearly_change_pct'] = _pct_change(payload['net_worth'], _net_of(yearly_base))
        results.append(payload)
    return results
