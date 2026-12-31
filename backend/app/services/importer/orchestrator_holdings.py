# -*- coding: utf-8 -*-
"""导入协调器·持仓快照与 E 账户对账 Mixin（#1370 拆分）。

职责：持仓文件解析预览 → commit_holdings → E 账户影子记录对账/归因/覆盖。
设计依据 e-account-reconciliation-design-2026-08-16（§12 v1.1.1）。
与解析（orchestrator_parse.ParsingMixin）、交易落库（orchestrator_commit.CommitMixin）
经 ImportOrchestrator 组合复用；方法体自原 orchestrator.py 逐字搬运，逻辑零改动。
"""

from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional, Tuple

from loguru import logger
from sqlalchemy import func

from app.core.constants import PositionSource
from app.core.exceptions import ErrorCode, SBException
from app.core.markets import market_currency
from app.core.money import Money
from app.core.symbol_utils import strip_exchange_prefix
from app.core.time_utils import today_shanghai
from app.core.venues import resolve_venue
from app.domains.ledgers.constants import (
    map_channel_category_to_ledger_type,
    map_org_type_to_channel_category,
)
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import (
    FundCompanyObservation,
    Position,
    PositionImportMeta,
)
from app.domains.transactions.models import Transaction
from app.services.common.import_records import (
    SBImportError,
    StandardHoldingRecord,
    compute_position_hash,
)
from app.services.common.institution_resolver import resolve_sales_institution_id
from app.services.importer.orchestrator_commit import refresh_prices_best_effort
from app.services.importer.orchestrator_reconcile import HoldingsReconcileMixin
from app.services.importer.registry import get_holding_parser
from app.services.importer.stale_snapshot_guard import is_stale_cleared_snapshot
from app.services.position.position_service import PositionService


class HoldingsMixin(HoldingsReconcileMixin):
    """持仓快照导入与 E 账户对账归因。"""

    # 分批 in_ 大小：与 sync/jobs/base.IN_CHUNK_SIZE 同口径（SQLite 变量上限 999 防御），
    # 此处独立定义而非跨模块 import——避免 importer 依赖 sync.jobs 包触发 akshare 重依赖链。
    _IN_CHUNK_SIZE = 900

    # ── 持仓分支（#1012，与交易分支完全并行，落 positions 不建流水）──

    E_ACCOUNT_LEDGER_NAME = '基金E账户'

    def get_or_create_e_account_ledger(self) -> Ledger:
        """获取或创建「基金E账户」聚合账户（ledger_type='e_account'）。

        语义：E账户是「全平台公募基金持仓的汇总视图」，不是资金实体，
        因此不映射到用户某个真实基金账户，而是独立聚合账户承载快照。
        """
        ledger = (
            self.db.query(Ledger)
            .filter_by(ledger_type='e_account', family_id=self.family_id)
            .order_by(Ledger.id.asc())
            .first()
        )
        if ledger:
            return ledger
        ledger = Ledger(
            name=self.E_ACCOUNT_LEDGER_NAME,
            ledger_type='e_account',
            default_allocation='longterm',
            family_id=self.family_id,
            is_aggregation=True,
        )
        self.db.add(ledger)
        self.db.flush()
        logger.info(f'已自动创建基金E账户聚合账户: id={ledger.id}')
        return ledger

    def parse_and_preview_holdings(
        self, file_bytes: bytes, source: str, frontend_account: str = '', ledger_id: Optional[int] = None
    ) -> dict:
        """解析持仓文件并返回预览数据（含去重信息）。

        ledger_id 未指定时自动创建/复用「基金E账户」聚合账户并回填。
        与 parse_and_preview（交易）完全并行，互不干扰。
        """
        parser = get_holding_parser(source)
        if parser is None:
            raise SBException(ErrorCode.UNSUPPORTED_FILE_FORMAT.code, f'不支持的持仓导入来源: {source}')

        records, errors = parser.parse(file_bytes)
        if errors and not records:
            raise SBException(ErrorCode.FILE_PARSE_ERROR.code, errors[0].message)

        valid, validation_errors = parser.validate(records)
        all_errors = errors + validation_errors

        # 未指定目标账户 → 自动创建/复用聚合账户（E账户是汇总视图，不映射真实账户）
        if not ledger_id:
            ledger = self.get_or_create_e_account_ledger()
            ledger_id = ledger.id
            if not frontend_account:
                frontend_account = ledger.name

        return self._holding_rows_from_records(valid, parser, frontend_account, ledger_id, all_errors)

    def _holding_rows_from_records(
        self,
        records: List[StandardHoldingRecord],
        parser,
        frontend_account: str,
        ledger_id: Optional[int],
        errors: List[SBImportError],
    ) -> dict:
        """持仓记录 → 前端预览行（回填账户 + 生成 import_hash + 去重标记）。"""
        for rec in records:
            rec.ledger_id = ledger_id
            if not rec.account_name and frontend_account:
                rec.account_name = frontend_account
            if not rec.import_hash:
                rec.import_hash = parser.compute_holding_hash(rec)

        rows = []
        for rec in records:
            rows.append(
                {
                    'symbol': rec.symbol,
                    'name': rec.name,
                    'type': rec.asset_type,
                    'quantity': float(rec.shares) if rec.shares else 0,
                    'price': float(rec.nav) if rec.nav else 0,
                    'amount': float(rec.market_value) if rec.market_value else 0,
                    'snapshot_date': rec.snapshot_date.isoformat() if rec.snapshot_date else '',
                    'currency': rec.currency,
                    'account_name': rec.account_name,
                    'ledger_id': rec.ledger_id,
                    'source_broker': rec.source_broker,
                    'fund_manager': rec.fund_manager,
                    'share_class': rec.share_class,
                    'fund_account': rec.fund_account,
                    'trade_account': rec.trade_account,
                    'dividend_preference': rec.dividend_preference,
                    'error': rec.error or None,
                    'import_hash': rec.import_hash,
                    'is_duplicate': False,
                    'source': rec.source,
                    # venue（#1662）：解析器声明优先于记录自带。前端原样回传即可；
                    # 万一往返丢失也不影响落库（_build_holding_data 会按 asset_type 兜底）。
                    'venue': rec.venue or (getattr(parser, 'venue', '') if parser else ''),
                }
            )

        # 去重检查：与已有 positions.import_hash 比对（幂等拦截，撞 key 标重不写）
        hashes = [r['import_hash'] for r in rows if r.get('import_hash')]
        existing_hashes = set()
        if hashes:
            existing_hashes = set(
                h[0]
                for h in self.db.query(Position.import_hash)
                .filter(Position.import_hash.in_(hashes), Position.family_id == self.family_id)
                .all()
            )
        for row in rows:
            if row.get('import_hash') and row['import_hash'] in existing_hashes:
                row['is_duplicate'] = True

        error_count = sum(1 for r in rows if r.get('error')) + len(errors)
        duplicate_count = sum(1 for r in rows if r.get('is_duplicate'))

        return {
            'rows': rows,
            'total': len(rows),
            'error_count': error_count,
            'duplicate_count': duplicate_count,
            'ledger_id': ledger_id,
            'ledger_name': frontend_account,
        }

    def preview_holding_records(
        self,
        records: List[StandardHoldingRecord],
        frontend_account: str = '',
        ledger_id: Optional[int] = None,
        source: str = PositionSource.AI_HOLDING.value,
    ) -> dict:
        """AI 持仓识别结果（已 enrich 的 StandardHoldingRecord 列表）→ 预览行。

        与 parse_and_preview_holdings（文件通道）完全并行，仅来源是 AI 而非文件解析器。
        ledger_id 未指定时复用「基金E账户」聚合账户（与文件通道口径一致）。
        直接复用 _holding_rows_from_records 的行构建 + 去重逻辑，避免重复实现。
        """
        if not ledger_id:
            ledger = self.get_or_create_e_account_ledger()
            ledger_id = ledger.id
            if not frontend_account:
                frontend_account = ledger.name

        # 回填 ledger_id / account_name，并为缺省 import_hash 的记录补算（无需文件解析器）
        for rec in records:
            rec.ledger_id = ledger_id
            if not rec.account_name and frontend_account:
                rec.account_name = frontend_account
            if not rec.import_hash:
                rec.import_hash = compute_position_hash(source, ledger_id, rec.symbol, rec.snapshot_date)

        return self._holding_rows_from_records(
            records, parser=None, frontend_account=frontend_account, ledger_id=ledger_id, errors=[]
        )

    def commit_holdings(self, raw_rows: list) -> dict:
        """接收前端提交的持仓行，过滤后经 upsert_from_holding 落库（不建流水）。

        与交易分支并行，接口契约冻结。防复活：已归因/已忽略的 E账户记录、以及
        落在已清仓周期内的陈旧快照，都跳过（§1.2 原则 4）。
        """
        valid_rows = [r for r in raw_rows if not r.get('is_duplicate') and not r.get('error')]
        filter_skipped = len(raw_rows) - len(valid_rows)

        if not valid_rows:
            return {'imported': 0, 'skipped': len(raw_rows), 'errors': []}

        # 观察值先落（早于逐行落库）：即使某行落库失败，观察值仍是有效证据
        self.record_fund_company_observations(valid_rows)

        imported = 0
        commit_errors = []
        for row in valid_rows:
            try:
                # 防复活（§12.3）：E账户记录已归因/已忽略 → 跳过，不重建冲突
                if row.get('source') == 'e_account_holding':
                    meta = self._find_shadow_meta(row.get('symbol'), row.get('source_broker'), row.get('fund_manager'))
                    if meta and (meta.is_attributed or meta.is_ignored):
                        filter_skipped += 1
                        continue
                data = self._build_holding_data(row)
                if is_stale_cleared_snapshot(self.db, self.family_id, data):
                    filter_skipped += 1
                    logger.info(f'陈旧持仓快照已跳过: symbol={data["symbol"]}')
                    continue
                PositionService.upsert_from_holding(self.db, data)
                imported += 1
            except Exception as e:
                logger.exception(f'持仓落库单条失败: symbol={row.get("symbol")}')
                commit_errors.append({'symbol': row.get('symbol'), 'name': row.get('name'), 'error': str(e)})

        try:
            self.db.commit()
        except Exception as e:
            self.db.rollback()
            logger.error(f'持仓入库提交失败: {e}')
            raise

        logger.info(f'持仓入库完成: 导入={imported}, 跳过={filter_skipped}, 错误={len(commit_errors)}')
        result = {'imported': imported, 'skipped': filter_skipped, 'errors': commit_errors}
        # 静默回写现价（#2232）：口径与失败边界见 refresh_prices_best_effort。
        refreshed = refresh_prices_best_effort(self.db)
        if refreshed is not None:
            result['price_refresh'] = refreshed
        return result

    def _build_holding_data(self, row: dict) -> dict:
        """前端预览行 → upsert_from_holding 数据字典（含溯源 meta）。"""
        snapshot_date = None
        snap_str = row.get('snapshot_date', '')
        if snap_str:
            try:
                snapshot_date = datetime.strptime(snap_str, '%Y-%m-%d').date()
            except (ValueError, TypeError):
                snapshot_date = today_shanghai()

        # 金融口径收口（#1375）：前端 row 的数值经 Decimal(str(x)) 收口，禁止 float 域中转
        price = Decimal(str(row.get('price', 0) or 0))
        asset_type = row.get('type', 'fund')
        # venue（#1662）：预览行透传的 venue 优先（解析器声明 / 逐行判定），前端往返丢失时按
        # asset_type 兜底 —— E账户 / AI 持仓覆盖的都是场外公募基金，兜底即 OTC。
        venue = resolve_venue(row.get('venue'), asset_type)
        return {
            'symbol': row['symbol'],
            'name': row.get('name', ''),
            'asset_type': asset_type,
            'venue': venue,
            'ledger_id': row.get('ledger_id'),
            'account_name': row.get('account_name', ''),
            'quantity': Decimal(str(row.get('quantity', 0) or 0)),
            # 成本均价：E账户样本无成本字段，用快照日净值近似（用户已确认）
            'avg_price': price,
            'current_price': price,
            'snapshot_date': snapshot_date,
            'currency': row.get('currency', 'CNY'),
            'source': row.get('source', 'e_account_holding'),
            'source_broker': row.get('source_broker'),
            'source_import_id': row.get('source_import_id'),
            'family_id': self.family_id,
            'meta': {
                'fund_manager': row.get('fund_manager'),
                'share_class': row.get('share_class'),
                'fund_account': row.get('fund_account'),
                'trade_account': row.get('trade_account'),
                'dividend_preference': row.get('dividend_preference'),
                'market_value': row.get('amount'),
            },
        }

    # ── 基金公司观察值（导入侧证据，供 market 域 job 回填 funds.company_id）──

    def record_fund_company_observations(self, rows: list) -> int:
        """把导入行里观察到的「基金管理人」幂等落到 user 域观察表，返回涉及基金数。

        导入侧**不得直写 market 域**（双库边界 + 单一写者）：这里只落观察值，由
        `fund_company_backfill` 消费回填 `funds.company_id`（why 见模型 docstring）。
        幂等：按 (family_id, fund_code) upsert，与持仓生命周期解耦。

        ⚠️ `fund_code` 必须**剥交易所前缀**：它对齐 `funds.fund_code`（恒裸 6 位），而
        `catalog_enrich` 把 16x 代码判成 `SZ160222`（实为场外基金），不剥则回填静默零命中。
        """
        observed: dict = {}
        for row in rows or []:
            symbol = strip_exchange_prefix((row.get('symbol') or '').strip())
            company = (row.get('fund_manager') or '').strip()
            if symbol and company:
                observed[symbol] = (company, (row.get('source') or '').strip())
        if not observed:
            return 0

        # 分批 in_：导入行数可达数千，单条 in_ 超 SQLite 变量上限直接 OperationalError
        codes = list(observed)
        existing: dict = {}
        for i in range(0, len(codes), self._IN_CHUNK_SIZE):
            chunk = codes[i : i + self._IN_CHUNK_SIZE]
            for obs in (
                self.db.query(FundCompanyObservation)
                .filter(
                    FundCompanyObservation.family_id == self.family_id,
                    FundCompanyObservation.fund_code.in_(chunk),
                )
                .all()
            ):
                existing[obs.fund_code] = obs

        for code, (company, source) in observed.items():
            obs = existing.get(code)
            if obs is None:
                self.db.add(
                    FundCompanyObservation(
                        family_id=self.family_id,
                        fund_code=code,
                        company_name=company,
                        source=source,
                    )
                )
            else:
                obs.company_name = company
                if source:
                    obs.source = source
        self.db.flush()
        return len(observed)

    # ── E账户对账与归因（设计文档 e-account-reconciliation-design-2026-08-16，§12 v1.1.1 修正）──

    @staticmethod
    def _parse_snapshot_date(snap_str) -> date:
        """解析快照日期；缺失/非法降级为落库当日（与 _build_holding_data 口径一致）。

        E3 修复：解析器可能直接产出 datetime/date 对象（非字符串），
        先判类型再 strptime，避免对 date 对象调用 strptime 抛 TypeError。
        """
        if not snap_str:
            return today_shanghai()
        if isinstance(snap_str, datetime):
            return snap_str.date()
        if isinstance(snap_str, date):
            return snap_str
        try:
            return datetime.strptime(snap_str, '%Y-%m-%d').date()
        except (ValueError, TypeError):
            return date.today()

    def _find_shadow_meta(self, symbol, source_broker, fund_manager) -> Optional[PositionImportMeta]:
        """按 (symbol, source_broker, fund_manager) 三元组查影子记录 meta（§12.2 专用匹配键）。

        影子记录 meta 的 source_broker/fund_manager 非空（渠道 meta 恒为 NULL），
        三元组查询天然只命中影子记录；再叠加 ownership_status='shadow' 双保险，
        防止 source_broker 为 NULL 的异常行误命中渠道 meta。
        """
        return (
            self.db.query(PositionImportMeta)
            .join(Position, Position.id == PositionImportMeta.position_id)
            .filter(
                PositionImportMeta.symbol == symbol,
                PositionImportMeta.source_broker == source_broker,
                PositionImportMeta.fund_manager == fund_manager,
                PositionImportMeta.family_id == self.family_id,
                Position.ownership_status == 'shadow',
            )
            .first()
        )

    def _upsert_shadow_holding(self, row: dict) -> Tuple[Position, PositionImportMeta]:
        """影子记录专用 upsert：按 (symbol, source_broker, fund_manager) 匹配（§12.2）。

        与通用 upsert_from_holding 的 (ledger_id, symbol) 匹配不同——多渠道同 symbol
        会合并，这里必须按三元组匹配，保证同一基金经不同销售机构各自成记录（§12.1 修复）。
        影子记录 ledger_id 恒为 NULL（不挂任何 Ledger，SQLite UNIQUE 对 NULL 宽松）。

        E5 修复：返回 (position, meta) 二元组，调用方不再二次查询 meta；
        E4 修复：价格缺失（净值/成本均为 0）不再抛错拒绝，照常落记录并把
        meta.import_error 置 True（P6 数据不缺失；avg_price 列不可空，用 0 占位）。
        """
        symbol = row['symbol']
        source_broker = row.get('source_broker')
        fund_manager = row.get('fund_manager')
        snapshot_date = self._parse_snapshot_date(row.get('snapshot_date', ''))

        qty = Decimal(str(row.get('quantity', 0) or 0))
        price = Decimal(str(row.get('price', 0) or 0))
        if qty <= 0:
            raise ValueError('数量必须大于 0')
        missing_price = price <= 0
        price_units = Money.yuan_to_price_units(price) if not missing_price else 0

        qty_units = Money.shares_to_min_unit(qty)
        src = row.get('source', 'e_account_holding')
        # 哈希含 source_broker 维度：多渠道同 symbol 同日期 hash 不同（§12.1 修复）
        import_hash = compute_position_hash(src, None, symbol, snapshot_date, source_broker)

        meta = self._find_shadow_meta(symbol, source_broker, fund_manager)
        if meta:
            position = self.db.query(Position).filter_by(id=meta.position_id, family_id=self.family_id).first()
            if position is None:
                raise ValueError('影子记录 meta 存在但 Position 缺失，数据异常')
            # 命中：更新份额/市值/快照日（SET 语义，保留溯源）
            position.quantity = qty_units
            position.avg_price = price_units
            position.current_price = price_units
            position.confirm_date = snapshot_date
            position.name = row.get('name') or position.name
            position.import_hash = import_hash
            meta.snapshot_date = snapshot_date
            meta.market_value = Money.yuan_to_cents(row['amount']) if row.get('amount') else None
            meta.source_import_id = row.get('source_import_id')
        else:
            _mk, _cur = market_currency(symbol)
            position = Position(
                symbol=symbol,
                name=row.get('name') or symbol,
                market=_mk,
                asset_type=row.get('type', 'fund'),
                ledger_id=None,  # §12.2：影子记录不挂任何 Ledger
                account_name=row.get('account_name', ''),
                quantity=qty_units,
                avg_price=price_units,
                current_price=price_units,
                currency=row.get('currency') or _cur,
                confirm_date=snapshot_date,
                allocation='longterm',
                import_hash=import_hash,
                source=src,
                source_broker=source_broker,
                ownership_status='shadow',
                family_id=self.family_id,
            )
            self.db.add(position)
            self.db.flush()
            meta = PositionImportMeta(
                position_id=position.id,
                symbol=symbol,
                ledger_id=None,
                snapshot_date=snapshot_date,
                source=src,
                source_import_id=row.get('source_import_id'),
                source_broker=source_broker,
                sales_institution_id=resolve_sales_institution_id(self.db, source_broker),
                fund_manager=fund_manager,
                share_class=row.get('share_class'),
                fund_account=row.get('fund_account'),
                trade_account=row.get('trade_account'),
                dividend_preference=row.get('dividend_preference'),
                market_value=Money.yuan_to_cents(row['amount']) if row.get('amount') else None,
                family_id=self.family_id,
            )
            self.db.add(meta)
        if missing_price:
            meta.import_error = True
        self.db.flush()
        return position, meta

    def _get_or_create_channel_ledger(self, source_broker: str, external_account_code: str = 'MAIN') -> Ledger:
        """按销售机构匹配渠道 Ledger；找不到则自动创建（§3.3）。

        ## 账户粒度（2026-10-28 修正：一个渠道 = 一个账户）

        查/建键为 **(family_id, sales_institution_id)**（名录未命中时退化为
        (family_id, name)）。`external_account_code` **不再参与匹配**。

        为什么改：导入侧传进来的其实是**交易账号**，而同一渠道下不同基金 / 不同绑定卡各有不同
        交易账号（实测珠海盈米 2 个、招商银行 2 个、蚂蚁 2 个、腾安 2 个、富国 2 个）。按它查/建
        的结果是「每多一个交易账号就多一个同名账户」——2026-10-28 一次测试导入建出 13 个同名
        重复账户（`珠海盈米基金销售` ×2、`富国基金` ×3、`招商银行` ×3 …），用户看到的是同一
        渠道被拆成一堆账户。交易账号 / 基金账号是**持仓级**属性，逐行记在
        `position_import_meta.trade_account / fund_account`，渠道账户这一层不需要它。

        ## 查重不得带 ledger_type（2026-10-28 二次修正，#2710 后续）

        原先的查重条件里含 `ledger_type='fund'`，等于认定「这个渠道的账户一定是我建的 fund 类型」。
        但用户手工建的银行 / 券商账户是 `bank` / `stock` 类型，于是**永远查不到**，每次导入都
        新建一个幽灵账户。实测（本地库）：机构 72（微众）下有 ledger 3「微众银行」(bank，416 条
        流水，用户 2026-05-29 手工建) 与 ledger 18「深圳前海微众银行」(fund，0 流水，2026-08-17
        导入建)；机构 203（银河）下有 ledger 12「同花顺（银河证券）」(stock，1211 条流水) 与
        ledger 14「中国银河证券」(fund，0 流水)，两对幽灵的 `created_at` 精确到同一次导入。

        渠道 ↔ 账户是一对一的：一个销售机构下就该只有一个账户，与它装的是现金还是基金无关
        （`ledger_type` 只是内部计算口径键，见 `constants.py` 文件头的双字段铁律）。所以查重
        只看 `sales_institution_id`，让任何类型的既有账户都能被复用。

        ## 新建时 ledger_type 必须派生，不得硬编码

        原实现写死 `ledger_type='fund'`，而同一处却用 `map_org_type_to_channel_category()` 正确
        推导了 `channel_category` —— 两个字段从建号那一刻就自相矛盾：微众是银行，`channel_category`
        算出 bank（早先因映射表缺「城市商业银行」落成 other），`ledger_type` 却写死 fund，于是
        账户卡在「银行」分组里挂着「基」徽标。现改为与手工建号路径
        （`ledger_write_service`）共用 `map_channel_category_to_ledger_type()`，
        `constants.py` 要求的「唯一映射源」才真正唯一。

        同名账户去重（`_pick_channel_ledger`）是为历史数据兜底：已存在的重复账户不会被自动删除
        （删账户要让用户决定），但新导入一律复用"真正在用"的那一条，不再继续分裂。

        匹配链路（2026-08-17 重构，AMAC 权威名录为唯一基准；判据见
        `app/services/common/institution_resolver.py`，与 `resolve_sales_institution_id` 共用一份）：
        1. source_broker → SalesInstitution（原文精确 → 别名精确 → 手工别名 → 归一化名 + 业务族）；
        2. 命中机构 → 查 Ledger.sales_institution_id == 机构.id：
           - 找到 → 返回该 Ledger（name 为用户创建时的名字，权威名仅存后台不展示）；
           - 未找到 → 自动创建 Ledger（name=可读展示名）+ 自动关联 sales_institution_id；
        3. 名录未命中 → 回退：按 source_broker 原文查/建 Ledger（不关联机构，记 warning）。
           基金公司直销（易方达基金 / 富国基金）本就**不在** AMAC 销售机构公示名录内，属正常回退。

        注意：Ledger.name 永远是用户输入/可读展示名，权威 org_name 不进前台任何字段。
        """
        institution = self._sales_institution_resolver().resolve(source_broker)

        # 名录命中：按机构关联找/建渠道 Ledger（不限 ledger_type —— 见 docstring「查重不得带」）
        if institution is not None:
            candidates = (
                self.db.query(Ledger)
                .filter_by(
                    family_id=self.family_id,
                    sales_institution_id=institution.id,
                )
                .order_by(Ledger.id.asc())
                .all()
            )
            if candidates:
                return self._pick_channel_ledger(candidates, source_broker)

            display_name = institution.display_name or institution.org_name
            # 渠道分类（#1101 重设计，铁律见设计文档 §2.3）：命中销售机构时，
            # channel_category 由 org_type 映射写入（权威），ledger_type 再由它派生——
            # 两个字段同源，不会再出现「银行分组里的基金类型账户」。
            # 例：微众银行 org_type=城市商业银行 → channel_category=bank → ledger_type=bank。
            channel_category = map_org_type_to_channel_category(institution.org_type)
            ledger = Ledger(
                name=display_name,
                ledger_type=map_channel_category_to_ledger_type(channel_category),
                default_allocation='longterm',
                family_id=self.family_id,
                sales_institution_id=institution.id,
                external_account_code='MAIN',  # 渠道主账户；交易账号属持仓级，见 docstring
                channel_category=channel_category,
            )
            self.db.add(ledger)
            self.db.flush()
            logger.info(
                f'对账自动创建渠道账户: name={display_name} (机构={institution.org_name}, '
                f'id={institution.id}, 渠道分类={channel_category}, 资产类={ledger.ledger_type}, '
                f'导入侧交易账号={external_account_code})'
            )
            return ledger

        # 名录未命中：回退原文（历史行为，不关联机构）
        candidates = (
            self.db.query(Ledger)
            .filter_by(
                name=source_broker,
                family_id=self.family_id,
            )
            .order_by(Ledger.id.asc())
            .all()
        )
        if candidates:
            return self._pick_channel_ledger(candidates, source_broker)
        ledger = Ledger(
            name=source_broker,
            ledger_type='fund',
            default_allocation='longterm',
            family_id=self.family_id,
            external_account_code='MAIN',
        )
        self.db.add(ledger)
        self.db.flush()
        logger.warning(
            f'对账自动创建渠道账户（未命中 AMAC 名录）: name={source_broker} (导入侧交易账号={external_account_code})'
        )
        return ledger

    def _sales_institution_resolver(self):
        """本编排器实例复用的机构匹配器（名录索引只建一次，逐行对账时不再全表扫）。"""
        resolver = getattr(self, '_institution_resolver_cache', None)
        if resolver is None:
            from app.services.common.institution_resolver import SalesInstitutionResolver

            resolver = SalesInstitutionResolver(self.db)
            self._institution_resolver_cache = resolver
        return resolver

    def _pick_channel_ledger(self, ledgers: list, label: str) -> Ledger:
        """同一渠道存在多条 Ledger 时择一（历史重复账户的收敛点，不删数据）。

        判据（2026-10-28 二次修正）：**有流水 > 持仓多 > id 小**。

        为什么把「有流水」提到首位：原判据「持仓最多、其次 id 最小」是按「用户手工建了个空壳
        账户」设计的；但重复账户的另一来源是**导入自动建**（旧 `_get_or_create_channel_ledger`
        的 bug），这类幽灵恰好持仓最多、流水恒为 0。实测机构 72：ledger 3「微众银行」416 条
        流水 / 1 条持仓，ledger 18「深圳前海微众银行」0 条流水 / 18 条持仓 —— 只看持仓数会选中
        幽灵，让后续每次导入继续往空壳里灌数据。**流水是「这个账户真的被用过」的铁证**，持仓则
        可能是自动化产物。同分时按 id 小（先建的通常是用户自己建的那本）。

        重复账户本身留给用户决定是否合并（`scripts/dedupe_channel_ledgers.py`）。
        """
        if len(ledgers) == 1:
            return ledgers[0]
        ids = [led.id for led in ledgers]
        pos_counts = dict(
            self.db.query(Position.ledger_id, func.count(Position.id))
            .filter(Position.ledger_id.in_(ids))
            .group_by(Position.ledger_id)
            .all()
        )
        txn_counts = dict(
            self.db.query(Transaction.ledger_id, func.count(Transaction.id))
            .filter(Transaction.ledger_id.in_(ids))
            .group_by(Transaction.ledger_id)
            .all()
        )
        ordered = sorted(
            ledgers,
            key=lambda led: (-txn_counts.get(led.id, 0), -pos_counts.get(led.id, 0), led.id),
        )
        logger.warning(
            f'渠道「{label}」存在 {len(ordered)} 个重复账户'
            f'（ids={[led.id for led in ordered]}, '
            f'流水数={[txn_counts.get(led.id, 0) for led in ordered]}, '
            f'持仓数={[pos_counts.get(led.id, 0) for led in ordered]}），'
            f'本次使用 id={ordered[0].id}；重复账户需人工合并'
        )
        return ordered[0]

    def _find_same_institution_position(self, symbol: str, ledger: Ledger) -> Optional[Tuple[Position, Ledger]]:
        """同机构**其它账本**下是否已有该 symbol 的 active 持仓，返回 (持仓, 账本)。

        WHY：`_get_or_create_channel_ledger` 只按 (sales_institution_id, ledger_type='fund',
        external_account_code) 查/建账本，`_pick_channel_ledger` 的收敛也只在 fund 类型内部生效 ——
        它们的视野里都没有用户自己建的**非 fund 类型**账本。典型场景（#2706 实测）：机构 72（微众）下
          - id=3  「微众银行」        ledger_type=bank（用户手工录，持有 021180）
          - id=18 「深圳前海微众银行」 ledger_type=fund（E账户导入建，18 条持仓）
        E账户行按机构匹配到 18，18 名下没有 021180 ⇒ 走「渠道无持仓 → 自动归因新建」，
        于是同一笔持仓在 3 和 18 各存一份，系统份额 3,421.96 → 6,843.92（**正好翻倍**）。

        所以：同机构任一账本已有该 symbol，就认它是这笔持仓的落点——份额一致走「已核对」，
        不一致落「冲突」交用户裁决。两条分支都不会再新建第二份。
        """
        if ledger.sales_institution_id is None:
            return None
        row = (
            self.db.query(Position, Ledger)
            .join(Ledger, Ledger.id == Position.ledger_id)
            .filter(
                Position.family_id == self.family_id,
                Position.symbol == symbol,
                Position.ownership_status == 'active',
                Ledger.family_id == self.family_id,
                Ledger.sales_institution_id == ledger.sales_institution_id,
                Ledger.id != ledger.id,
            )
            .order_by(Position.id)
            .first()
        )
        if row is None:
            return None
        logger.info(
            f'同机构其它账本已持有 {symbol}（账本={row[1].id}/{row[1].name}）：跳过自动归因新建，避免同一笔持仓重复计数'
        )
        return row

    def _auto_attribute(
        self, shadow_pos: Position, shadow_meta: PositionImportMeta, ledger: Ledger, row: dict
    ) -> Position:
        """自动归因：渠道 Ledger 下无该 symbol 持仓 → 用 E账户快照数据新建 active Position。

        渠道 meta 的 source_broker/fund_manager 必须为 NULL（§3.2 防唯一索引冲突）；
        影子记录标记 is_attributed=True + attributed_to_ledger_id（防复活 + 追溯）。
        """
        data = {
            'symbol': shadow_pos.symbol,
            'name': shadow_pos.name,
            'asset_type': shadow_pos.asset_type or 'fund',
            'ledger_id': ledger.id,
            'account_name': ledger.name,
            'quantity': Money.min_unit_to_shares(shadow_pos.quantity),
            'avg_price': Money.price_units_to_yuan(shadow_pos.avg_price),
            'current_price': Money.price_units_to_yuan(shadow_pos.current_price),
            'snapshot_date': shadow_pos.confirm_date,
            'currency': shadow_pos.currency or 'CNY',
            'source': shadow_pos.source,
            'source_broker': None,  # 渠道 meta 必须为 NULL
            'source_import_id': shadow_meta.source_import_id,
            'family_id': self.family_id,
            'meta': {
                'fund_manager': None,
                'share_class': shadow_meta.share_class,
                'fund_account': shadow_meta.fund_account,
                'trade_account': shadow_meta.trade_account,
                'dividend_preference': shadow_meta.dividend_preference,
                'market_value': Money.cents_to_yuan(shadow_meta.market_value) if shadow_meta.market_value else None,
            },
        }
        channel_pos = PositionService.upsert_from_holding(self.db, data, ownership_status='active')
        shadow_meta.is_attributed = True
        shadow_meta.attributed_at = datetime.now()
        shadow_meta.attributed_to_ledger_id = ledger.id
        self.db.flush()
        return channel_pos
