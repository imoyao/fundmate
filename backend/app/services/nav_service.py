"""
净值服务（NavService）—— 基金净值的唯一获取入口。

#1133 架构决策：收敛此前分散在 5+ 处的净值取数逻辑为单一服务。
所有调用方（聚合页 / 账本汇总 / XIRR / 导入 / API）必须通过本模块，
禁止再各自实现「查 DailyWorth / 调 xalpha / JSONP 直连」等逻辑。

## 设计原则

1. **批量优先**：所有公开方法接受 `List[str]` 符号列表，内部一次查询，
   禁止调用方循环单条请求（消除 N+1）。
2. **库优先、远程兜底**：先查 DailyWorth 表；缺失时按需实时拉取并回写；
   远程失败不阻塞整体（单只基金失败跳过，返回其余结果）。
3. **"最新"语义明确**：`get_latest_navs()` 返回每只基金的**库中最新一条**
   （即 DailyWorth 中 date 最大的记录），而非指定日期。这是持仓市值计算
   的标准口径——与 ledger_service._batch_fund_latest_navs 对齐，
   但增加了远程兜底能力。

## 迁移指引

状态经**代码检索核实**（2026-08-29）。修改本表前请先全局搜索确认，
勿凭计划或印象填写——此前本表曾出现「已委托」但实际未接入的失真记录。

**`allow_remote` 约定**：同步请求路径（聚合页 / 账本统计 / XIRR 计算）
一律传 `allow_remote=False`，禁止在用户请求内触发远程拉取（曾导致 10s 超时）。

| 原位置 | 替代方法 | 状态 |
|--------|----------|------|
| position_aggregation 市值计算 | `get_latest_navs(allow_remote=False)` | ✅ 已迁移 |
| 持仓现价回写 job（#1104，`position_price`） | `get_latest_navs_with_dates(allow_remote=False)` | ✅ 已接入（需净值**日期**做新鲜度闸门，故走带日期变体） |
| LedgerService._batch_fund_latest_navs() | `get_latest_navs(allow_remote=False)` | ✅ 已委托（保留方法名兼容 3 处调用方） |
| calculators._get_fund_latest_nav() | `get_latest_navs(allow_remote=False)` | ✅ 已委托 |
| calculators._batch_get_position_values() | `get_latest_navs(allow_remote=False)` | ✅ 已委托 |
| FundService.get_fund_nav_map() | `get_navs_by_date()` | ⚠️ **未迁移**：仍被 `importer/orchestrator.py`、`funds/views.py` 直接调用；NavService 仅在其上层包装，旧调用方未改 |
| frontend api/fundNav.ts (JSONP) | useNavCache composable | ⏳ 待迁移（composable 已建，调用方未接入） |

**调度说明（原 tech-debt 已闭环）**：
- 净值定时同步 `FundNavSyncJob` 已实现、注册，并**已接入每日调度器触发**
  （`app/tools/scheduler.py` + `.github/workflows/daily-snapshot.yml`，UTC 17:00 跑 `pdm run scheduler`；
  亦可由 SCF cron / 系统 cron 外部触发，详见该 workflow 注释）。
   用户请求路径（聚合页/账本统计/XIRR 等）当前均传 `allow_remote=False` 不触网；
  净值刷新统一由每日调度负责——调度器走 `DataSyncOrchestrator → FundNavSyncJob` 直连 xalpha/akshare
  适配器，不经 `NavService.get_latest_navs` 的 `allow_remote` 闸门，故始终远程拉取最新净值，无需手动执行。

## 与其他模块的关系

- **DailyWorth model** (`domains/funds/models.py`)：净值持久化层
- **XalphaAdapter** (`services/adapters/xalpha_adapter.py`)：远程数据源
- **FundService** (`services/fund/fund_service.py`)：保留其 _fetch_one_nav / _persist_navs
  作为底层原语，NavService 在上层编排
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from loguru import logger
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.domains.funds.models import DailyWorth
from app.services.fund.fund_service import FundService


class NavService:
    """基金净值获取的统一入口（静态方法集合，无需实例化）。

    用法::

        from app.services.nav_service import NavService

        # 最新净值（持仓市值计算的标准口径）
        navs = NavService.get_latest_navs(db, ['005827', '110011'])

        # 指定日期净值（导入对账 / 历史回测）
        navs = NavService.get_navs_by_date(db, ['005827'], date(2026, 8, 28))
    """

    # ──────────────────────────────────────────
    # 公开 API
    # ──────────────────────────────────────────

    @staticmethod
    def get_latest_navs(
        db: Session,
        fund_codes: List[str],
        *,
        allow_remote: bool = True,
        stale_threshold_days: int = 3,
    ) -> Dict[str, float]:
        """批量取最新单位净值 `{code: nav}`；无数据/远程失败的 code 不入结果。
        账户页性能：同步只读路径（allow_remote=False + 默认阈值 + HTTP）按 code 复用同请求
        查询结果，消除账户列表/详情的 DailyWorth N+1；CLI/远程调用走原路径。
        """
        if fund_codes and not allow_remote and stale_threshold_days == 3:
            from flask import has_request_context

            if has_request_context():
                cache = db.info.setdefault('_nav_latest_cache', {})
                missing = [code for code in fund_codes if code not in cache]
                if missing:
                    dated = NavService.get_latest_navs_with_dates(db, missing, allow_remote=False)
                    for code in missing:
                        cache[code] = dated.get(code, (None, None))[0]
                return {code: cache[code] for code in fund_codes if cache.get(code) is not None}

        dated = NavService.get_latest_navs_with_dates(
            db,
            fund_codes,
            allow_remote=allow_remote,
            stale_threshold_days=stale_threshold_days,
        )
        return {code: nav for code, (nav, _nav_date) in dated.items()}

    @staticmethod
    def get_latest_navs_with_dates(
        db: Session,
        fund_codes: List[str],
        *,
        allow_remote: bool = True,
        stale_threshold_days: int = 3,
    ) -> Dict[str, Tuple[float, date]]:
        """批量获取最新单位净值**及其净值日期**（`:meth:`get_latest_navs` 的带日期变体）。

        同源同参，只多返回日期——**唯一区别**是调用方需要按「净值新鲜度」做闸门时用本方法：
        例如持仓现价回写（#1104，`position_price` job）只接受 7 天内的确认净值，
        没有日期就无法判断「这条净值是不是早就该更新了」。

        Returns:
            {fund_code: (unit_nav, nav_date)}；无数据的基金不在其中。
        """
        if not fund_codes:
            return {}

        # 1. 批量查库中每只基金的最新净值（含日期，用于过期判断）
        latest = NavService._query_latest_from_db(db, fund_codes)

        if not allow_remote:
            return latest

        # 2. 检测缺失或过旧的基金
        today = date.today()
        cutoff = today - timedelta(days=stale_threshold_days)
        stale_codes: List[str] = []
        for code in fund_codes:
            entry = latest.get(code)
            if entry is None:
                stale_codes.append(code)  # 库中完全无数据
                continue
            _, nav_date = entry
            if nav_date < cutoff:
                stale_codes.append(code)  # 有数据但过旧

        if not stale_codes:
            return latest

        # 3. 远程拉取缺失/过旧的净值（并发，单只失败不影响整体）
        logger.info(
            'NavService: {} 只基金需远程补全净值: {}',
            len(stale_codes),
            stale_codes[:10],
        )
        fetched = NavService._fetch_remote_batch(stale_codes, today)

        if fetched:
            NavService._persist_fetched(fetched, today)

        # 4. 合并：远程结果优先（更新）；远程结果的净值日期即今日——
        #    _persist_fetched(fetched, today) 正是按今日落库，两处口径必须一致，
        #    否则带日期变体会把「刚拉到的新净值」标成旧日期，调用方的新鲜度闸门会误杀。
        result = dict(latest)
        result.update({code: (nav, today) for code, nav in fetched.items()})
        return result

    @staticmethod
    def get_navs_by_date(
        db: Session,
        fund_codes: List[str],
        target_date: date,
        *,
        allow_remote: bool = True,
    ) -> Dict[str, float]:
        """批量获取多只基金在**指定日期**的单位净值（元）。

        委托给 :meth:`FundService.get_fund_nav_map`（该方法的实时兜底逻辑
        已在生产环境验证），仅做类型转换（Decimal → float）。

        适用场景：导入对账时的精确日期匹配、历史回测等。

        Args:
            db: 数据库会话
            fund_codes: 基金代码列表
            target_date: 目标日期
            allow_remote: 缺失时是否实时拉取（默认 True）

        Returns:
            {fund_code: unit_nav_float}
        """
        if not fund_codes:
            return {}

        raw_map = FundService.get_fund_nav_map(db, fund_codes, target_date)
        return {code: float(val) for code, val in raw_map.items()}

    @staticmethod
    def get_navs_at_or_before(
        db: Session,
        fund_codes: List[str],
        target_date: date,
    ) -> Dict[str, Tuple[float, date]]:
        """批量取每只基金在 ``target_date`` **当日或之前最近一条**净值（#2773）。

        与 :meth:`get_navs_by_date` 的关键差异：后者要求 ``daily_worth.date`` 与
        ``target_date`` **精确相等**，非净值日（周末 / 节假日 / 停牌）一律 miss。
        清仓后涨跌幅的锚点是「卖出日净值」，而卖出日不保证是净值日——精确匹配会把
        周末卖出的周期全打成「查无净值」，指标直接失去意义。故按
        ``date <= target_date`` 取**最近一条**，并把实际命中的日期一并返回，
        让调用方能判断锚点是否离卖出日太远。

        **不做远程兜底**（无 ``allow_remote`` 参数）：这是批量复盘计算，
        不允许在请求路径内触网（与既有 ``allow_remote=False`` 约束同源）；
        且历史锚点本就补不回来——远程只提供近期净值。

        Returns:
            ``{fund_code: (unit_nav, acc_nav, nav_date)}``，未取到的列为 ``None``。
            ``nav_date`` 是**实际命中的净值日**，可能早于 ``target_date``；
            无任何可用净值的基金直接缺席，由调用方降级。

        为什么同时返回 unit_nav 与 acc_nav：区间涨跌幅必须用**同一口径**的前后两点，
        而分红会让单位净值下跳。清仓后涨跌幅要回答「卖掉之后这只基涨了多少」，
        用单位净值会把分红当成下跌。调用方优先取 ``acc_nav``、缺失时回落
        ``unit_nav``（与 `fund_metrics` 的最大回撤口径一致）。
        """
        if not fund_codes:
            return {}

        try:
            max_dates = (
                db.query(
                    DailyWorth.fund_code,
                    func.max(DailyWorth.date).label('max_date'),
                )
                .filter(
                    DailyWorth.fund_code.in_(fund_codes),
                    DailyWorth.date <= target_date,
                )
                .group_by(DailyWorth.fund_code)
                .subquery()
            )
            rows = (
                db.query(
                    DailyWorth.fund_code,
                    DailyWorth.unit_nav,
                    DailyWorth.acc_nav,
                    DailyWorth.date,
                )
                .join(
                    max_dates,
                    (DailyWorth.fund_code == max_dates.c.fund_code) & (DailyWorth.date == max_dates.c.max_date),
                )
                .all()
            )
        except Exception:
            logger.exception('NavService: 查询 daily_worth 历史锚点净值失败')
            return {}

        result: Dict[str, Tuple[Optional[float], Optional[float], date]] = {}
        for code, unit_nav, acc_nav, nav_date in rows:
            if not code or nav_date is None:
                continue
            unit = float(unit_nav) if unit_nav and float(unit_nav) > 0 else None
            acc = float(acc_nav) if acc_nav and float(acc_nav) > 0 else None
            if unit is None and acc is None:
                continue  # 两列都无效 = 这条净值不可用，等于没查到
            result[code] = (unit, acc, nav_date)
        return result

    @staticmethod
    def get_single_latest_nav(db: Session, fund_code: str) -> float:
        """获取单只基金最新净值（便捷封装，内部走批量路径）。

        仅用于确实只有单只的场景（如 XIRR 计算器的降级路径）。
        批量场景请用 :meth:`get_latest_navs`。
        """
        result = NavService.get_latest_navs(db, [fund_code])
        return result.get(fund_code, 0.0)

    @staticmethod
    def get_latest_navs_with_prev(
        db: Session,
        fund_codes: List[str],
        *,
        lookback_days: int = 90,
    ) -> Dict[str, Tuple[float, date, Optional[float]]]:
        """批量获取「最新净值 + 净值日 + **上一根**净值」（#2007 当日盈亏基准）。

        与 :meth:`get_latest_navs_with_dates` 的区别有两点，都是刻意的：

        1. **多返回上一根确认净值**——当日涨跌 = 最新净值 − 上一净值，两个值必须出自
           **同一次查询的相邻两根**；各自去取「最新」再拼，中间可能隔着一次补数，
           差额就不是当日涨跌了；
        2. **纯本地读、不联网**（不提供 ``allow_remote``）——当日盈亏属展示口径，
           不该因为库里少一根就替用户发起抓取。持仓现价回写（#1104）本来也是
           ``allow_remote=False``，故这条对它是等价收紧。

        **只有一根的基金照常返回**（``prev_nav`` 为 ``None``）：调用方仍需拿到最新净值
        去写 ``current_price``，若把这类基金整个排除，会把「没上一根」误伤成「没净值」。
        这也是它没被做成 ``get_latest_navs_with_dates(..., with_prev=True)`` 的原因：
        返回形状不同（三元组 vs 二元组），硬塞进同一签名会让既有调用方拿到结构不一致的结果。

        Args:
            lookback_days: 回看窗口，**只用来给扫描限界**（数据策略 §4.3 禁止无界扫描），
                不承担「新鲜度」判断——那是调用方自己的闸门
                （`position_price_job.MAX_STALENESS_DAYS` = 7 天）。故这里给得宽松（90 天），
                免得把「净值陈旧」这种本该由调用方识别的情况，提前变成「查无净值」。

        Returns:
            ``{fund_code: (unit_nav, nav_date, prev_nav | None)}``；无净值的基金不在其中。
        """
        if not fund_codes:
            return {}

        cutoff = date.today() - timedelta(days=lookback_days)
        try:
            rows = (
                db.query(DailyWorth.fund_code, DailyWorth.date, DailyWorth.unit_nav)
                .filter(
                    DailyWorth.fund_code.in_(fund_codes),
                    DailyWorth.date >= cutoff,
                    DailyWorth.unit_nav.isnot(None),
                )
                .order_by(DailyWorth.fund_code, DailyWorth.date.desc())
                .all()
            )
        except Exception:
            logger.exception('NavService: 查询 daily_worth 相邻两期净值失败')
            return {}

        # 已按 (fund_code, date desc) 排序：每只基金只留前两根
        buckets: Dict[str, List[Tuple[date, float]]] = {}
        for code, nav_date, unit_nav in rows:
            if not code or nav_date is None or not unit_nav or float(unit_nav) <= 0:
                continue
            bucket = buckets.setdefault(code, [])
            if len(bucket) < 2:
                bucket.append((nav_date, float(unit_nav)))

        return {
            code: (bucket[0][1], bucket[0][0], bucket[1][1] if len(bucket) > 1 else None)
            for code, bucket in buckets.items()
        }

    # ──────────────────────────────────────────
    # 内部实现
    # ──────────────────────────────────────────

    @staticmethod
    def _query_latest_from_db(db: Session, fund_codes: List[str]) -> Dict[str, Tuple[float, date]]:
        """从 DailyWorth 表批量查询每只基金的最新单位净值及其日期。

        SQL 语义：``SELECT fund_code, unit_nav, date FROM daily_worth
        WHERE fund_code IN (...) AND date = (SELECT MAX(date) ...)``
        用子查询 + JOIN 实现（SQLite / PostgreSQL 均兼容）。

        Returns:
            {fund_code: (unit_nav, nav_date)}
        """
        try:
            max_dates = (
                db.query(
                    DailyWorth.fund_code,
                    func.max(DailyWorth.date).label('max_date'),
                )
                .filter(DailyWorth.fund_code.in_(fund_codes))
                .group_by(DailyWorth.fund_code)
                .subquery()
            )
            rows = (
                db.query(
                    DailyWorth.fund_code,
                    DailyWorth.unit_nav,
                    DailyWorth.date,
                )
                .join(
                    max_dates,
                    (DailyWorth.fund_code == max_dates.c.fund_code) & (DailyWorth.date == max_dates.c.max_date),
                )
                .all()
            )
            return {row[0]: (float(row[1]), row[2]) for row in rows if row[1] and row[2]}
        except Exception:
            logger.exception('NavService: 查询 DailyWorth 最新净值失败')
            return {}

    @staticmethod
    def _fetch_remote_batch(fund_codes: List[str], target_date: date) -> Dict[str, float]:
        """并发远程拉取多只基金在 target_date 的净值。

        复用 FundService._fetch_one_nav（东财直连），ThreadPoolExecutor 并发，
        单只失败被捕获并记录 warning，不中断整体。
        """
        fetched: Dict[str, float] = {}
        if not fund_codes:
            return fetched

        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(FundService._fetch_one_nav, code, target_date): code for code in fund_codes}
            for future in as_completed(futures):
                code = futures[future]
                try:
                    val = future.result()
                    if val is not None and val > 0:
                        fetched[code] = float(val)
                except Exception as e:
                    logger.warning('NavService: 远程拉取 {} 净值失败: {}', code, e)

        return fetched

    @staticmethod
    def _persist_fetched(nav_map: Dict[str, float], target_date: date) -> None:
        """将远程拉取到的净值回写到 DailyWorth 表（幂等 upsert）。

        注意：FundService._persist_navs 内部会自己开 Session，
        因此此处不传入调用方的 db（避免会话状态冲突）。
        """
        dec_map = {code: Decimal(str(val)) for code, val in nav_map.items()}
        FundService._persist_navs(dec_map, target_date)
