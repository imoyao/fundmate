# -*- coding: utf-8 -*-
"""导入协调器·解析/校验/补全 Mixin（#1370 拆分）。

职责：文件解析 → 记录校验 → enrich 补全（账户/名称/净值份额）→ 预览行构建。
与落库（orchestrator_commit.CommitMixin）、持仓对账（orchestrator_holdings.HoldingsMixin）
经 ImportOrchestrator 组合复用；方法体自原 orchestrator.py 逐字搬运，逻辑零改动。
"""

import json
import re
import time
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

from app.core.constants import PositionSource
from app.core.exceptions import ErrorCode, SBException
from app.core.symbol_utils import normalize_by_venue, strip_exchange_prefix
from app.core.time_utils import today_shanghai
from app.core.utils import iso_date_only, show_time
from app.core.venues import resolve_venue
from app.domains.funds.models import Fund, FundVariety
from app.domains.positions.models import Position
from app.domains.securities.models import Security
from app.domains.watchlist.models import WatchlistItem
from app.services.import_records import (
    SBImportError,
    StandardTransactionRecord,
    compute_record_hash,
)
from app.services.importer.asset_type_scope import resolve_fund_asset_type
from app.services.importer.batch_duplicate import mark_batch_duplicates
from app.services.importer.linking import apply_linking_rules
from app.services.importer.mappings import OP_TYPE_LABEL
from app.services.importer.nav_fill import fill_missing_nav_and_shares
from app.services.importer.near_duplicate import mark_duplicates
from app.services.importer.registry import get_parser
from app.services.importer.value_consistency import reconcile_amount_share_nav
from app.services.txn_name_resolver import display_asset_name

# 资金划转 = 钱在银行与证券账户之间搬动，方向由 business_type 的存入/取出表达。
# 它与「资产类型是现金」不是一回事：利息归本（asset_type='cash'、
# business_type='dividend_cash'）同属现金资产，却是投资收益，并没有搬钱。
# 判据必须落在「动作」上，否则前端会要求它先关联现金账户（否则勾不上），
# 勾选后还会在银行侧生成一笔反向流水——凭空多出一笔资金流入（#2840）。
CASH_TRANSFER_BUSINESS_TYPES = frozenset({'deposit', 'withdraw'})


class ParsingMixin:
    """解析与预览：parse → validate → enrich → preview。"""

    def validate_file_type(self, records: List[StandardTransactionRecord], expected_source: str) -> None:
        """
        根据解析后的证券代码特征校验文件类型是否匹配预期模板。
        如果不匹配，直接抛出 SBException。
        """
        if not records:
            return

        symbols = [r.symbol for r in records if r.symbol]
        total = len(symbols)
        if total == 0:
            return

        # 基金代码特征：纯6位数字
        fund_count = sum(1 for s in symbols if re.match(r'^\d{6}$', s))
        # 股票代码特征：SH/SZ/BJ 开头
        stock_count = sum(1 for s in symbols if re.match(r'^(SH|SZ|BJ)\d{6}$', s))

        if expected_source in ('standard_fund',):
            if stock_count > total * 0.5:
                raise SBException(
                    code=ErrorCode.FILE_PARSE_ERROR.code,
                    message='文件内容与所选账户不匹配：多数记录为股票代码，请选择股票账户后重新上传。',
                )
        elif expected_source in ('standard_stock', 'ths_stock', PositionSource.BROKER_CMS.value):
            if fund_count > total * 0.5:
                raise SBException(
                    code=ErrorCode.FILE_PARSE_ERROR.code,
                    message='文件内容与所选账户不匹配：多数记录为基金代码，请选择基金账户后重新上传。',
                )

    def parse_and_preview(
        self, file_bytes: bytes, template_key: str, frontend_account: str = '', ledger_id: int | None = None
    ) -> dict:
        """解析文件并返回预览数据，包含去重信息"""
        parser = get_parser(template_key)
        records, errors = self._parse_internal(template_key, file_bytes)
        if errors and not records:
            raise SBException(ErrorCode.FILE_PARSE_ERROR.code, errors[0].message)

        # 文件类型校验
        self.validate_file_type(records, template_key)
        result = self._rows_from_records(records, parser, frontend_account, ledger_id)
        # #2854：errors 不能只写不读。原实现在「还有别的行能解析」时把 errors 直接
        # 丢掉，于是「把未知操作名改成 append SBImportError」这个最直觉的修法不会
        # 产生任何可见效果。这里把明细、计数与源文件行数一并下发，前端才能对账。
        stats = getattr(self, '_last_parse_stats', {}) or {}
        result['parse_error_count'] = len(errors)
        result['parse_errors'] = [
            {
                'line': e.line_number,
                'field': e.field_name,
                'message': e.message,
                'raw_value': e.raw_value,
            }
            for e in errors
        ]
        result['source_row_count'] = stats.get('source_row_count')
        result['ignored_row_count'] = stats.get('ignored_row_count', 0)
        return result

    def preview_records(
        self,
        records: List[StandardTransactionRecord],
        frontend_account: str = '',
        ledger_id: Optional[int] = None,
        source: str = 'ai_txn',
    ) -> dict:
        """外部候选记录（如 AI 识别）→ 与 parse_and_preview 相同的预览行。

        供 AI 持仓识别导入共用既有管线：enrich（账户/名称/净值份额补全）→
        import_hash（去重哈希，source 默认 ai_txn）→ 行转换 + 数据库去重标记。
        提交仍走 commit_from_preview（/api/importers/confirm），完全复用既有入库链路。
        """
        return self._rows_from_records(records, None, frontend_account, ledger_id, source=source)

    def _rows_from_records(
        self,
        records: List[StandardTransactionRecord],
        parser,
        frontend_account: str,
        ledger_id: Optional[int],
        source: str = PositionSource.AI_TXN.value,
    ) -> dict:
        """记录 → 前端预览行（enrich + 哈希补全 + 行转换 + 去重标记）。

        parse_and_preview（parser 非空，用平台解析器哈希）与 preview_records
        （parser 为空，用 source 哈希；AI 识别默认 ai_txn）共用，保证两条链路去重口径一致。
        """
        # 补全
        self.enrich(records, frontend_account, ledger_id)

        # 生成 import_hash（如果缺失）
        for rec in records:
            if not rec.import_hash:
                rec.import_hash = parser.compute_import_hash(rec) if parser else compute_record_hash(source, rec)

        # 三值自洽校验（金额 ÷ 份额 ⇒ 成交净值），见 importer/value_consistency。
        # **必须排在算 hash 之后**：指纹含 nav，先改 nav 会让同一份 CSV 重导时
        # 算出新指纹、被当成新行重复入库，且与库里历史指纹（按源列 2 位净值算）永久失配。
        reconcile_amount_share_nav(records)

        # 转换为前端格式
        rows = []
        for rec in records:
            rows.append(
                {
                    'symbol': rec.symbol,
                    'name': rec.name,
                    # #2844 展示名称（只读派生，不入库）：券商原文不给标的的收益行
                    # （基金红利拨入 / 红利入账）预览里原本只有「--」，与流水列表共用同一判据
                    'display_name': display_asset_name(
                        position_name=rec.name,
                        asset_type=rec.asset_type,
                        # 大写枚举（`DIVIDEND_CASH`）由 display_asset_name 内部归一小写
                        txn_type=rec.business_type,
                    ),
                    'type': rec.asset_type,
                    # venue（#1662）：预览页「场所」列初值，与落库**同一判据**
                    # （`resolve_venue`）——预览显示什么，落库就是什么。
                    # 前端此行还可由用户改写（LOF 场内外都能买，代码判不出），
                    # 改写值经 confirm 原样回传，是这个链路唯一能表达「场内 LOF」的信号。
                    'venue': resolve_venue(rec.venue, rec.asset_type),
                    'display_type': rec.display_type,
                    'op_type': rec.business_type.lower() if not rec.error else '',
                    'op_type_label': OP_TYPE_LABEL.get(rec.business_type, '') if not rec.error else '',
                    'quantity': float(rec.shares) if rec.shares and not rec.error else 0,
                    'price': float(rec.nav) if rec.nav and not rec.error else 0,
                    'amount': float(rec.amount),
                    'fee': float(rec.fee),
                    # #2137 费用拆分（元）：未拆分为 None，前端原样回传即可
                    'fee_commission': float(rec.fee_commission) if rec.fee_commission is not None else None,
                    'fee_stamp_duty': float(rec.fee_stamp_duty) if rec.fee_stamp_duty is not None else None,
                    'fee_transfer_fee': float(rec.fee_transfer_fee) if rec.fee_transfer_fee is not None else None,
                    'fee_other': float(rec.fee_other) if rec.fee_other is not None else None,
                    # 交易日与确认日是两列不同事实，预览行分列下发（否则「交易日期」显示确认日）
                    'trade_date': iso_date_only(rec.trade_date),
                    'confirm_date': iso_date_only(rec.confirm_date),
                    'account_name': rec.account_name,
                    'ledger_id': rec.ledger_id,  # 回传 confirm 用：缺了它落库不挂账户且去重失效
                    'contract_id': rec.transaction_id or '',
                    'is_cash_transfer': (
                        rec.asset_type == 'cash' and (rec.business_type or '').lower() in CASH_TRANSFER_BUSINESS_TYPES
                    ),
                    'error': rec.error or None,
                    'import_hash': rec.import_hash,
                    'is_duplicate': False,
                    'allocation': 'liquid' if rec.asset_type in ('money_fund', 'reverse_repo', 'cash') else None,
                    'link_group_id': rec.link_group_id,
                    # 配对交叉校验提示（如税率不符）：只提示，不影响入库，前端可作警示展示
                    'link_warning': rec.link_warning or '',
                    # 被配对规则消费（非空 = 不入账：效果已由同组主记录覆盖）
                    'consumed_by': rec.consumed_by or '',
                    # 展示层显式转 float（#1375 阶段二）：Decimal 直传会被 Flask JSON 序列化成字符串
                    'trade_amount': float(rec.trade_amount),
                    'net_amount': float(rec.net_amount),
                    'notes': rec.raw_op_type or '',
                    'source': rec.source,  # 前端回传用
                    'is_calculated': rec.is_calculated,
                    # 净值来源（'implied' = 金额÷份额反推）与三值矛盾提示；
                    # 与 link_warning 分开：配对税额存疑 ≠ 金额份额对不上，前端分档展示
                    'nav_basis': rec.nav_basis,
                    # #3565 溯源：被覆盖前的源列净值（None = 未覆盖），预览行原样回传，
                    # commit 侧经 nav_source 带回 _build_import_data 落 extra
                    'nav_source': float(rec.nav_source) if rec.nav_source is not None else None,
                    'nav_warning': rec.nav_warning,
                }
            )

        # 去重：精确指纹 + 跨来源近似命中（见 near_duplicate.py）；批内同日同标同额只标注不拦
        mark_duplicates(self.db, self.family_id, rows)
        mark_batch_duplicates(rows)

        error_count = sum(1 for r in rows if r.get('error'))
        duplicate_count = sum(1 for r in rows if r.get('is_duplicate'))

        return {
            'rows': rows,
            'total': len(rows),
            'error_count': error_count,
            'duplicate_count': duplicate_count,
        }

    # ── 解析 ──

    def _parse_internal(
        self, source: str, file_bytes: bytes
    ) -> Tuple[List[StandardTransactionRecord], List[SBImportError]]:
        parser = get_parser(source)
        if parser is None:
            raise SBException(ErrorCode.UNSUPPORTED_FILE_FORMAT.code, f'不支持的导入来源: {source}')
        records, errors = parser.parse(file_bytes)
        # #2854：把解析器的行数对账元数据挂到本次 orchestrator 实例（每请求新建，
        # 不落在注册表单例上），供 parse_and_preview 下发到预览响应。
        self._last_parse_stats = {
            'source_row_count': getattr(parser, 'source_row_count', None),
            'ignored_row_count': getattr(parser, 'ignored_row_count', 0),
        }
        # 配对（兑息+代扣税 / 兑付+股份转出）在所有解析器的共同出口统一做：规则按
        # business_type 匹配，与平台无关（#2836，见 importer/linking.py）。放这里是因为
        # 「哪些行描述同一笔现金流」是业务语义，不该每个解析器各写一遍。
        for warning in apply_linking_rules(records):
            logger.warning(f'配对提示: {warning}')
        for record in records:
            record.source = source
            if not record.import_hash:
                record.import_hash = parser.compute_import_hash(record)
        return records, errors

    def parse(self, source: str, file_bytes: bytes) -> Tuple[List[StandardTransactionRecord], List[SBImportError]]:
        """调用对应解析器解析文件，生成哈希和批次ID"""

        records, errors = self._parse_internal(source, file_bytes)
        self.batch_id = str(uuid.uuid4())
        for record in records:
            record.batch_id = self.batch_id
        logger.info(f'解析完成: source={source}, 记录={len(records)}, 错误={len(errors)}')
        return records, errors

    # ── 校验 ──

    def validate(
        self, records: List[StandardTransactionRecord]
    ) -> Tuple[List[StandardTransactionRecord], List[SBImportError]]:
        """校验记录列表，过滤不合法数据"""
        all_valid = []
        all_errors = []

        for idx, record in enumerate(records):
            line_num = idx + 2  # 表头占第1行
            field_errors = self._validate_single_record(record, line_num)
            if field_errors:
                all_errors.extend(field_errors)
            else:
                all_valid.append(record)

        logger.info(f'校验完成: 通过={len(all_valid)}, 错误={len(all_errors)}')
        return all_valid, all_errors

    def _validate_single_record(self, record: StandardTransactionRecord, line_num: int) -> List[SBImportError]:
        errors = []
        if not record.symbol:
            errors.append(SBImportError(line_num, 'symbol', '证券代码不能为空'))
        if record.amount <= 0:
            errors.append(SBImportError(line_num, 'amount', '确认金额必须大于0'))
        # 业务日统一东八区：datetime.now() 在 UTC 16-24 是「昨天」，会把今天的确认日判成未来。
        # 判**交易日**：确认日 T+1 在今天买入时就是明天，拿它把关会拒收当天流水
        if record.trade_date and record.trade_date > today_shanghai():
            errors.append(SBImportError(line_num, 'trade_date', '交易日期不能晚于今天'))
        elif not record.trade_date and record.confirm_date and record.confirm_date > today_shanghai():
            errors.append(SBImportError(line_num, 'confirm_date', '确认日期不能晚于今天'))
        return errors

    def enrich(self, records: List[StandardTransactionRecord], frontend_account: str = '', ledger_id=None) -> None:
        start = time.time()
        self._fill_account_and_match_codes(records, frontend_account, ledger_id)
        logger.info(f'enrich 补全账户+名称匹配耗时: {time.time() - start:.3f}s')

        start2 = time.time()
        fund_map, stock_map = self._batch_query_asset_info(records)
        logger.info(f'enrich 批量查询资产信息耗时: {time.time() - start2:.3f}s')

        start3 = time.time()
        self._fill_names_and_types(records, fund_map, stock_map)
        logger.info(f'enrich 填充名称和类型耗时: {time.time() - start3:.3f}s')

        start4 = time.time()
        self._fill_missing_nav_and_shares(records)
        logger.info(f'enrich 填充净值份额耗时: {time.time() - start4:.3f}s')
        logger.info(f'enrich 总耗时: {time.time() - start:.3f}s')

    def _fill_account_and_match_codes(self, records, frontend_account, ledger_id):
        match_cache = {}
        for r in records:
            r.ledger_id = ledger_id
            if not r.account_name and frontend_account:
                r.account_name = frontend_account
            if r.asset_type == 'fund' and not r.symbol and r.name:
                if r.name in match_cache:
                    r.symbol = match_cache[r.name]
                else:
                    matched = self._match_fund_by_name(r.name)
                    if matched:
                        r.symbol = matched
                        match_cache[r.name] = matched

    def _batch_query_asset_info(self, records):
        """批量查询基金和股票的名称、类型"""
        # 基金查表键一律剥前缀：funds.fund_code 恒为裸码，symbol 可能是场内形态（如 SZ161725）。
        fund_codes = {strip_exchange_prefix(r.symbol) for r in records if r.asset_type == 'fund' and r.symbol}
        stock_codes = {r.symbol for r in records if r.asset_type in ('stock', 'etf', 'bond') and r.symbol}

        fund_name_map = {}
        fund_type_map = {}
        if fund_codes:
            funds = (
                self.db.query(Fund.fund_code, Fund.name, FundVariety.name.label('variety_name'))
                .outerjoin(FundVariety, Fund.fund_variety_id == FundVariety.id)
                .filter(Fund.fund_code.in_(fund_codes))
                .all()
            )
            for fund_code, fund_name, variety_name in funds:
                fund_name_map[fund_code] = fund_name or fund_code
                fund_type_map[fund_code] = variety_name or ''

        stock_map = {}
        if stock_codes:
            stock_map = {
                s.symbol: s.name for s in self.db.query(Security).filter(Security.symbol.in_(stock_codes)).all()
            }

        return (fund_name_map, fund_type_map), stock_map

    def _fill_names_and_types(self, records, fund_map, stock_map):
        """填充名称和显示类型，识别货币基金"""
        fund_name_map, fund_type_map = fund_map
        for r in records:
            # 与 _batch_query_asset_info 同一把查表键（裸码），否则 map 键对不上、名称/类型留空
            fund_code = strip_exchange_prefix(r.symbol or '')
            if not r.name:
                if r.asset_type == 'fund':
                    r.name = fund_name_map.get(fund_code, r.symbol)
                elif r.asset_type in ('stock', 'etf', 'bond'):
                    r.name = stock_map.get(r.symbol, r.symbol)

            # 名录认出这只基金就不按名字改写类型（宝盈系列 133 只名字都含「宝」，
            # 按「宝」判货基会让它们只记流水、不建持仓）——规则与生效范围见
            # `asset_type_scope.resolve_fund_asset_type`（2026-12-11 用户裁定收窄）。
            resolve_fund_asset_type(r, fund_code, fund_name_map, fund_type_map)

    def _fill_missing_nav_and_shares(self, records):
        """三件套补齐（金额 / 份额 / 净值，缺哪个补哪个）——口径与边界见 importer/nav_fill。"""
        fill_missing_nav_and_shares(self.db, records)

    @show_time
    def _match_fund_by_name(self, fund_name: str) -> Optional[str]:
        clean_input = self._clean_fund_name(fund_name)
        search_pattern = f'%{clean_input}%'

        # 跨域约束（#1605）：Fund 属 market 域，Position / WatchlistItem 属 user 域。
        # 双库模式下两域不在同一库，禁止出现在同一条 SQL —— 按表路由会把「含 user 域表」
        # 的 join 整体发往 user 引擎，而 user 库没有 funds 表，直接
        # OperationalError: no such table: funds（单库开发环境结构上测不出）。
        # 故一律走「两步法」：先取 user 域的 symbol 集合，再回 market 域用 in_ 匹配。
        def _first_matching_code(symbols: List[str]) -> Optional[str]:
            """在给定 symbol 集合内按名称模糊匹配，返回首个命中的基金代码。"""
            if not symbols:
                return None
            row = (
                self.db.query(Fund.fund_code)
                .filter(Fund.fund_code.in_(symbols), Fund.name.ilike(search_pattern))
                .first()
            )
            return row[0] if row else None

        # 1. 持仓优先
        holding_symbols = [s for (s,) in self.db.query(Position.symbol).filter(Position.symbol.isnot(None)).all()]
        matched = _first_matching_code(holding_symbols)
        if matched:
            return matched

        # 2. 自选
        watch_symbols = [
            s for (s,) in self.db.query(WatchlistItem.symbol).filter(WatchlistItem.symbol.isnot(None)).all()
        ]
        matched = _first_matching_code(watch_symbols)
        if matched:
            return matched

        # 3. 全库搜索，限制 10 条
        candidates = self.db.query(Fund.fund_code, Fund.name).filter(Fund.name.ilike(search_pattern)).limit(10).all()
        if not candidates:
            return None

        # 相似度选择
        # 相似度算法粗糙（仅长度差），SequenceMatcher 比率会改变既有匹配结果（用户已
        # 习惯的导入行为），2026-08-17 评估后暂缓，保持现状。
        # 注：本函数现已由 tests/services/importer/test_cross_domain_fund_match.py
        # 锁定当前口径，替换算法前须先评估对既有导入行为的影响。
        scored = []
        for code, name in candidates:
            clean_name = self._clean_fund_name(name)
            similarity = abs(len(clean_input) - len(clean_name))
            scored.append((similarity, code))
        scored.sort(key=lambda x: x[0])
        if len(scored) > 1 and scored[0][0] == scored[1][0]:
            return None  # 多个最佳匹配，放弃自动匹配
        return scored[0][1]

    def _clean_fund_name(self, name: str) -> str:
        for word in ['LOF', 'ETF', '联接', '发起', '指数']:
            name = name.replace(word, '')
        name = name.replace('（', '(').replace('）', ')')
        return re.sub(r'\s+', '', name)

    def _build_import_data(self, record: StandardTransactionRecord) -> Dict[str, Any]:
        """将标准记录转换为业务字典，所有值保持原始单位（元/份），不进行分/最小单位转换。"""
        confirm_date = record.confirm_date
        if isinstance(confirm_date, datetime):
            confirm_date = confirm_date.date()

        trade_date = record.trade_date
        if isinstance(trade_date, datetime):
            trade_date = trade_date.date()

        is_dividend = record.business_type in ('dividend_cash', 'dividend_reinvest', 'dividend')
        # 金融口径收口（#1375 阶段二）：record 全部金额字段均为 Decimal，
        # 数据字典全程 Decimal 直传，禁止塌缩到 float 域中转；Money 各入口原生接受 Decimal
        avg_price = record.amount if is_dividend else (record.nav if record.nav else Decimal('0'))
        qty = record.shares if record.shares else Decimal('0')
        fee_val = record.fee
        net_amount_val = record.net_amount if record.net_amount else record.amount

        # venue（#1662）：写侧决议统一走 `core.venues.resolve_venue`（显式 venue 优先、
        # 缺失按 asset_type 缺省），不在此手写 `record.venue or venue_of_asset_type(...)`。
        # WHY：同一句三元曾在持仓导入（`orchestrator_holdings` 已用 resolve_venue）、
        # 交易导入、AI 反查三处各写一遍且缺省值不同 —— 改口径要满仓找，必漏一处。
        # 落库前把 symbol 收敛到该场所的唯一形态（场内带前缀 / 场外裸码）。
        venue = resolve_venue(record.venue, record.asset_type)
        symbol = record.symbol
        if venue and symbol:
            symbol, _, _ = normalize_by_venue(symbol, venue)

        # #3565 净值溯源：容差提精度落库的是反推修正值，把「净值来源 + 被覆盖前的
        # 源列原值」写进 transactions.extra（零迁移）。只对基金类且有溯源信息的行写，
        # 不碰既有消费方；写入层（position_buy/sell_command 的 extra 透传）已支持。
        extra = None
        if record.nav_basis and record.asset_type in ('fund', 'money_fund'):
            extra = json.dumps(
                {
                    'nav_basis': record.nav_basis,
                    # 此刻 record.nav 已是修正值，源值必须经 nav_source 带过来
                    'nav_source': str(record.nav_source) if record.nav_source is not None else None,
                },
                ensure_ascii=False,
            )

        return {
            'symbol': symbol,
            'name': record.name,
            'market': 'CN_A',
            'type': record.asset_type,
            'venue': venue,
            'ledger_id': record.ledger_id,
            'account_name': record.account_name,
            'quantity': qty,  # 原始份额
            'avg_price': avg_price,  # 原始元
            # 净值须单列：is_dividend 时 avg_price 已被改写为分红金额（见上方赋值），
            # 而红利再投资要按净值申购份额，拿不到净值就无法加仓。
            'nav': record.nav if record.nav else Decimal('0'),  # 原始净值元
            'currency': 'CNY',
            'confirm_date': confirm_date,
            'trade_date': trade_date,
            'fee': fee_val,  # 原始元
            # #2137 费用拆分（原始元，None=未拆分）：随数据字典一路带到写入层
            'fee_commission': record.fee_commission,
            'fee_stamp_duty': record.fee_stamp_duty,
            'fee_transfer_fee': record.fee_transfer_fee,
            'fee_other': record.fee_other,
            # raw_text 承载上游说明（自动抓取的分红/配股会把「10派2元 × 持有1000股」写在这里）：
            # 自动记账的流水没有人工输入，notes 空着等于用户看不懂这笔钱从哪来（#541）。
            'notes': record.raw_text or '',
            'import_hash': record.import_hash,
            'allocation': 'liquid' if record.asset_type in ('money_fund', 'reverse_repo') else 'longterm',
            'op_type': record.business_type,
            'link_group_id': record.link_group_id,
            'dividend_amount': record.amount if is_dividend else Decimal('0'),  # 原始元
            # #3565 净值溯源（仅基金类且 nav_basis 非空时非 None）：随数据字典带到写入层
            'extra': extra,
            'net_amount': net_amount_val,  # 原始元
            'family_id': self.family_id,
            # 导入是**回放已成交的历史**，不是下单申报：整手 / 起买单位由券商在成交
            # 那一刻就执行过了，落库再判一次只会把合法的碎股挡在门外。2026-11-30 真机
            # 一次撞到三种——场内 LOF 申购 79 份（份额由「金额 ÷ 净值」决定，本就不受
            # 整手约束）、科创板 590 股（200 起、步长 1）、转托管转入 1591 股（划转无
            # 申报规则），9 行全被「一手起买」拒收。卖出侧早就这么做（
            # `position_sell_import` 恒传 True），买入侧一直没跟上；#541 的「配股缴款
            # 豁免」是同一判断的特例，这里收口成一条。数量 > 0 / 价格 > 0 仍然把关
            # （`ledger_guard.regular_field_error` + `_validate_buy_inputs`），
            # 放弃的只是「是否符合申报单位」。
            'skip_lot_check': True,
        }


def preview_response(result: dict) -> dict:
    """把 `parse_and_preview` 的结果封成 `/parse/` 的响应体（#2854）。

    放在 service 而不是视图，有两个理由：

    1. 字段映射与「哪些字段必须一起出现」是**业务契约**（`total` 与
       `source_row_count` 必须同时下发才能对账），不是 HTTP 细节；
    2. 视图层厚度守卫（`scripts/check_view_thickness.py`）把 `importers/views.py`
       冻结在 247 行 / max_func 52，本卡新增的 4 个对账字段若直接写进视图，
       会让「视图只做编排」这条纪律当场破一个口子。

    `cash_transfer_count` 恒为 0 是历史遗留的占位（转账条数由前端按行类型算），
    保留键名是为了不破坏既有消费方。
    """
    return {
        'data': result['rows'],
        'total': result['total'],
        'error_count': result['error_count'],
        'duplicate_count': result['duplicate_count'],
        'cash_transfer_count': 0,
        'parse_error_count': result.get('parse_error_count', 0),
        'parse_errors': result.get('parse_errors', []),
        'source_row_count': result.get('source_row_count'),
        'ignored_row_count': result.get('ignored_row_count', 0),
        'message': 'ok',
    }
