# -*- coding: utf-8 -*-
"""基金持仓明细 + 行业配置回填任务（#870 / #1286 数据底座 · 逐只抓取，核心池限定）。

链路（每只基金 **2 次 HTTP**，实测各 ≈1–2.6s）：

  `adapter.fetch_fund_top_holdings(code)`        → 持仓明细（季报前十大 / 半年报年报全量）
  `adapter.fetch_fund_industry_allocation(code)` → 行业配置（csrc / gics 双体系）
  → 落 `fund_holdings` / `fund_industry_allocs`，并派生 `funds.equity_position`。

**明细是源、标量是派生**：`equity_position` 取「**行业配置合计**」，不再取「前十大之和」。
后者对分散型基金系统性低估（实测 005827 前十大 38.95% vs 全量 76.43%，偏差 −37.5pp），
且季报期只有前十大、与半年报口径不可比；而证监会要求季报**也**披露行业分类比例，故
行业配置合计在任何报告期都是全量口径，并与持仓全量合计交叉吻合到小数点后两位。
**无源数据时不覆盖原值**——不用 0 掩盖缺失（QDII 实测无行业配置，若写 0 就是假数据）。

目标池红线（`data-strategy.md` §4.3.2 / §4.3.3）：

- 逐只抓取类 job **一律按目标池限量**，并设硬上限 `MAX_TARGETS`；
- `__full__` 与空 targets 都表示「**无受限目标池**」→ 显式跳过，**禁止退化为全库**。

  为什么这条不能松：全库 `funds` 有 26,938 只，逐只抓 ≈ **13.5 小时**，且必撞
  东财限流（这正是 #1403「未引爆的限流炸弹」的原始形态）。核心池实测 133 只
  （占全库 0.5%），2 次 HTTP/只 ≈ **5–8 分钟**。

调度：**不要放进每日调度**。持仓是季报数据，日变更量为 0，每日跑纯属浪费外部请求
并叠加限流风险；按 `daily_scheduler` 的周任务触发。
"""

from datetime import date
from typing import Any, Dict, List, Optional

from app.core.time_utils import now_shanghai
from app.services.adapters import wind_fund
from app.services.common.job_base import JobStatus, SyncJob

# 逐只抓取的硬上限：超过即截断并告警，防止一次同步变成数小时的外部请求风暴
MAX_TARGETS = 500
# 全量占位符：对逐只抓取类 job 不构成有效目标池
FULL_PLACEHOLDER = '__full__'

# 数据来源标记（写入两张表的 source 列，便于日后区分多源/回溯）
HOLDING_SOURCE = 'eastmoney'
INDUSTRY_SOURCE = 'eastmoney'
#: 东财没给持仓明细时的补充源（#2749 场内 ETF 底层持仓）
WIND_HOLDING_SOURCE = wind_fund.SOURCE_WIND
#: 万得补充源最多试几期报告期（每期一次外部请求）
WIND_PERIOD_ATTEMPTS = 3


class FundPositionSyncJob(SyncJob):
    """基金持仓明细 + 行业配置回填 —— 仅核心池（#870）。"""

    def __init__(self, adapter, db):
        """批量调小到 25。

        ⚠️ 必须在**实例**上设：基类 `SyncJob.__init__` 里有
        ``self.batch_size = BATCH_SIZE_DEFAULT``，会把子类的类属性静默覆盖掉
        （写 `batch_size = 25` 当类属性不生效，实测日志仍打「进度: 50/117」）。
        每只 = 2 次外部请求，批量小一点让进度可观测、单批失败面更小。
        """
        super().__init__(adapter, db)
        self.batch_size = 25

    @property
    def _allow_empty_data(self) -> bool:
        return True

    def get_name(self) -> str:
        return 'fund_position'

    def resolve_pool(self, targets: Optional[List[str]]) -> List[str]:
        """解析受限目标池：归一化带前缀 symbol、剔除占位符/空值、去重保序、超限截断、**剔除货基**（#1982）。

        `__full__` 与空列表语义相同 —— 「无受限目标池」，返回空列表由调用方跳过。

        #1983：带交易所前缀的场内 ETF symbol（如 `SZ159857`）在此**归一化为裸
        6 位码**——`fund_holdings.fund_code` 与穿透读侧都以裸码对齐
        （读侧从 `EXCHANGE:SZ159857` 提取裸码 '159857'），归一化放在去重
        **之前**，使 `SZ159857` 与 `159857` 视为同一只。

        带前缀的**股票 / 可转债** symbol（如 `SH600519`、`SH110067`）不归本
        job——它们归 `price_history`（stock 池）等其它 job，按
        `derive_security_type` 只放行 `etf` 类；裸 6 位码来自 fund 池，
        按既有语义全收（基金码与股票码段有交叠，如 000001 既是基金也是
        平安银行，无法只凭代码形态区分，故裸码不做品类过滤）。
        """
        from app.core.symbol_utils import derive_security_type, split_symbol
        from app.services.fund.fund_utils import normalize_fund_code

        seen = set()
        pool: List[str] = []
        for t in targets or []:
            if not t or t == FULL_PLACEHOLDER:
                continue
            if not (t.isdigit() and len(t) == 6):
                # 带前缀 symbol：剥出裸码后按证券细类判定是否归 fund_position
                bare = normalize_fund_code(t)
                if not bare:
                    self.logger.warning(f'目标 {t} 无法归一化为 6 位代码，已丢弃（#1983）')
                    continue
                market, _ = split_symbol(t)
                if derive_security_type(bare, market) != 'etf':
                    # 股票 / 可转债等归其它 job 的目标池，本 job 不抓
                    self.logger.debug(f'目标 {t} 非 ETF 类（归其它 job 目标池），已跳过（#1983）')
                    continue
                t = bare
            if t in seen:
                continue
            seen.add(t)
            pool.append(t)
        if len(pool) > MAX_TARGETS:
            self.logger.warning(
                f'目标池 {len(pool)} 只超过上限 {MAX_TARGETS}，已截断'
                f'（逐只 2 次请求 ≈3s/只；全库 26,938 只 ≈22 小时，见 #1403）'
            )
            pool = pool[:MAX_TARGETS]
        return self._drop_money_funds(pool)

    def _drop_money_funds(self, pool: List[str]) -> List[str]:
        """剔除货币型基金（#1982）：它们没有股票/行业敞口，抓回来只会污染穿透。

        「货币基金被摊出股票行业」的**病灶**是伪数据 + 标记未回填（见 #1982 卡），
        这条守卫堵的是**复发路径**：货基一旦进池，东财返回的「持仓明细 / 行业配置」会被写进
        `fund_holdings` / `fund_industry_allocs`，此后**任何持有该货基的组合**在穿透里都会多出
        一块并不存在的股票行业（#1982 实证：一款示例货基被摊出「制造业 10.61%」）。

        判据用 :func:`app.services.fund.fund_utils.resolve_money_fund_flags_strict`
        （全库唯一真相源，与 `migrations.migrate_positions_money_fund_flag` 同一函数），
        且**只剔除它明确点头的 `True`**：

        - `False`（名录说是别的类型）→ 保留；
        - `None`（名录无此码 / 类型未知 / market 域不可达）→ **保留**。

        这与 #1661 的「宁漏不误」同一条取舍：漏剔除只是少省一次请求，误剔除会让**真实**
        基金的持仓数据再也同步不进来 —— 后者严重得多。
        """
        from app.services.fund.fund_utils import normalize_fund_code, resolve_money_fund_flags_strict

        try:
            flags = resolve_money_fund_flags_strict(pool)
        except Exception as e:  # noqa: BLE001 - 判定失败不得让整批同步挂掉
            self.logger.warning(f'货基判定失败，本批不做剔除（不猜测）：{e}')
            return pool

        kept = [c for c in pool if flags.get(normalize_fund_code(c)) is not True]
        dropped = len(pool) - len(kept)
        if dropped:
            self.logger.info(f'目标池剔除 {dropped} 只货币基金（无股票/行业敞口，写进来会污染穿透，#1982）')
        # 显式记 0 也有意义：它证明这次**判定确实跑过**，而不是没查（#1982 排查时用得上）
        self.stats['money_fund_excluded'] = dropped
        return kept

    def run(self, full_sync: bool = False, targets: Optional[List[str]] = None) -> Dict[str, Any]:
        """覆写 `run()` 时**必须自己打 `snapshot_time`**。

        基类 `SyncJob.run()` 开头是 ``self.snapshot_time = now_shanghai()``，而本方法
        可能早退（目标池为空）根本不进基类。漏赋值的后果不是「跳过」，而是
        `orchestrator.run_job` 的 ``now_shanghai() - job.snapshot_time`` 抛
        ``TypeError: unsupported operand type(s) for -: 'datetime.datetime' and 'NoneType'``
        ——把一次干净的显式跳过变成 CLI 非零退出（2026-10-01 生产实测，
        `pdm run sync --job fund_position` 复现）。

        其余 4 个覆写 `run()` 的 job（position_price / fund_detail_enrich /
        fund_company_backfill / asset_snapshot）同样在开头显式赋值，属既有约定。
        """
        self._full_sync_flag = full_sync
        self.snapshot_time = now_shanghai()

        pool = self.resolve_pool(targets)
        if not pool:
            # 显式跳过：空 targets 的正确语义是「无需处理」，不是「处理全部记录」
            self.logger.warning(
                f'目标池为空或仅含 {FULL_PLACEHOLDER}：按 data-strategy.md §4.3.3 显式跳过，禁止退化为全库逐只抓取'
            )
            self.status = JobStatus.SUCCESS
            return self._build_result()
        return super().run(full_sync=full_sync, targets=pool)

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        """逐只抓取持仓明细与行业配置；两者皆空则跳过该只（不产出记录）。"""
        out: List[dict] = []
        for code in targets:
            holdings, industry = {}, {}
            holdings_source = HOLDING_SOURCE
            try:
                holdings = self.adapter.fetch_fund_top_holdings(code) or {}
            except Exception as e:  # noqa: BLE001
                self.logger.warning(f'基金 {code} 持仓抓取失败: {e}')
                # #1833：记 errors，否则「抓失败」与「本期无披露」同为 0 记录，
                # 页面继续展示上一期数据而无人知道它已停更。
                self.stats.setdefault('errors', []).append(
                    {'fund_code': code, 'stage': 'fetch_holdings', 'error': str(e)}
                )
            # 东财没给持仓明细时补一次万得（#2749：场内 ETF 的底层持仓缺口）。
            # **只在缺口处补**，不改东财优先：东财那条路已长期验证，换了主源会动到存量口径。
            if not (holdings.get('holdings') or []):
                wind_holdings = self._fetch_holdings_from_wind(code)
                if wind_holdings:
                    holdings = wind_holdings
                    holdings_source = WIND_HOLDING_SOURCE
                    self.logger.info(f'基金 {code} 持仓明细由万得补齐（{len(wind_holdings["holdings"])} 条）')
            try:
                industry = self.adapter.fetch_fund_industry_allocation(code) or {}
            except Exception as e:  # noqa: BLE001
                self.logger.warning(f'基金 {code} 行业配置抓取失败: {e}')
                self.stats.setdefault('errors', []).append(
                    {'fund_code': code, 'stage': 'fetch_industry', 'error': str(e)}
                )
            if not holdings and not industry:
                # 无源数据：不产出记录，从而不覆盖该基金已有的标量值
                continue
            out.append(
                {
                    'fund_code': code,
                    'holdings': holdings,
                    'industry': industry,
                    'holdings_source': holdings_source,
                }
            )
        return out

    def _fetch_holdings_from_wind(self, code: str) -> dict:
        """用万得补前十大持仓（形状对齐东财适配器的出参）。

        报告期**不猜**：``fetch_fund_holdings`` 问「最新报告期」时上游不给期次，而
        ``fund_holdings`` 的版本键必须带期次。故按 ``candidate_report_periods``
        给出的确定性候选（披露窗口已开启的顺序）逐个试，取第一个真有数据的。
        最多试 :data:`WIND_PERIOD_ATTEMPTS` 期 —— 每期一次请求，不无限回溯。
        """
        if not wind_fund.is_available():
            return {}
        for period in wind_fund.candidate_report_periods(date.today())[:WIND_PERIOD_ATTEMPTS]:
            try:
                result = wind_fund.fetch_fund_holdings(code, period)
            except Exception as e:  # noqa: BLE001 - 万得是补充源，失败不该拖垮东财那一路
                self.logger.warning(f'基金 {code} 万得持仓取数失败（{period}）: {e}')
                self.stats.setdefault('errors', []).append(
                    {'fund_code': code, 'stage': 'wind_holdings', 'error': str(e)}
                )
                return {}
            if result.get('rows') and result.get('report_period'):
                return {
                    'report_period': result['report_period'],
                    'report_date': None,
                    'holding_basis': result['holding_basis'],
                    'holdings': result['rows'],
                }
        return {}

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [i for i in (raw_data or []) if i.get('fund_code') and (i.get('holdings') or i.get('industry'))]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        # 报告期数据随新披露推进，须覆盖更新而非按唯一键跳过
        return data

    # ── 写入 ──

    def _save_data(self, new_data: List[dict]) -> None:
        from app.domains.funds.models import Fund, FundHolding, FundIndustryAlloc

        holding_rows: List[dict] = []
        industry_rows: List[dict] = []
        derivatives: List[dict] = []

        for item in new_data:
            code = item['fund_code']
            holdings = item.get('holdings') or {}
            industry = item.get('industry') or {}

            for row in holdings.get('holdings') or []:
                holding_rows.append(
                    {
                        'fund_code': code,
                        'report_period': holdings['report_period'],
                        'report_date': holdings.get('report_date'),
                        'holding_basis': holdings.get('holding_basis'),
                        'stock_code': row['stock_code'],
                        'stock_name': row.get('stock_name'),
                        'ratio': row.get('ratio'),
                        'shares': row.get('shares'),
                        'market_value': row.get('market_value'),
                        'rank': row.get('rank'),
                        'source': item.get('holdings_source') or HOLDING_SOURCE,
                    }
                )

            items = industry.get('items') or []
            for row in items:
                industry_rows.append(
                    {
                        'fund_code': code,
                        'report_period': industry['report_period'],
                        'report_date': industry.get('report_date'),
                        'industry_code': row['industry_code'],
                        'industry_name': row.get('industry_name'),
                        'scheme': row.get('scheme'),
                        'ratio': row.get('ratio'),
                        'source': INDUSTRY_SOURCE,
                    }
                )

            if items:
                # 派生标量：行业配置合计（全量口径，任何报告期都不失真）
                derivatives.append(
                    {
                        'fund_code': code,
                        'equity_position': round(sum(r.get('ratio') or 0 for r in items), 2),
                        'report_period': industry['report_period'],
                    }
                )

        saved_holdings = self._upsert(
            FundHolding,
            ('fund_code', 'report_period', 'holding_basis', 'stock_code'),
            holding_rows,
            ('ratio', 'shares', 'market_value', 'rank', 'stock_name', 'report_date', 'source'),
        )
        saved_industry = self._upsert(
            FundIndustryAlloc,
            ('fund_code', 'report_period', 'industry_code'),
            industry_rows,
            ('ratio', 'industry_name', 'scheme', 'report_date', 'source'),
        )
        updated_funds = self._apply_equity_position(Fund, derivatives)
        self.db.commit()

        self.logger.info(
            f'持仓明细 {saved_holdings} 条 / 行业配置 {saved_industry} 条 / 派生仓位 {updated_funds} 只'
            f'（本批命中 {len(new_data)} 只基金）'
        )

    def _upsert(self, model, key_fields: tuple, rows: List[dict], update_fields: tuple) -> int:
        """按业务唯一键批量 upsert（存在则更新指定字段，否则插入）。

        每批只涉及 ≤`batch_size` 只基金、≤2 个报告期，故 `fund_code` / `report_period`
        的 ``in_`` 取值范围很小，不会撞 SQLite 变量上限（对比 `IN_CHUNK_SIZE` 的教训）。
        """
        if not rows:
            return 0

        codes = {r['fund_code'] for r in rows}
        periods = {r['report_period'] for r in rows}
        model_cols = {f: getattr(model, f) for f in key_fields}
        existing = (
            self.db.query(model)
            .filter(model_cols['fund_code'].in_(codes), model_cols['report_period'].in_(periods))
            .all()
        )
        index = {tuple(getattr(obj, f) for f in key_fields): obj for obj in existing}

        for row in rows:
            key = tuple(row[f] for f in key_fields)
            obj = index.get(key)
            if obj is None:
                obj = model(**{f: row[f] for f in key_fields})
                self.db.add(obj)
                index[key] = obj
            for field in update_fields:
                setattr(obj, field, row.get(field))
        return len(rows)

    def _apply_equity_position(self, fund_model, derivatives: List[dict]) -> int:
        """把派生仓位写回 `funds`（口径 = 行业配置合计）。

        **只在有源数据时写**：无行业配置的基金（如部分 QDII）保持原值不动，
        不用 0 或旧值冒充新值。
        """
        if not derivatives:
            return 0
        codes = [d['fund_code'] for d in derivatives]
        existing = {f.fund_code: f for f in self.db.query(fund_model).filter(fund_model.fund_code.in_(codes)).all()}
        updated = 0
        for item in derivatives:
            fund = existing.get(item['fund_code'])
            if fund is None:
                continue
            fund.equity_position = item['equity_position']
            fund.equity_position_period = item['report_period']
            updated += 1
        return updated
