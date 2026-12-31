# -*- coding: utf-8 -*-
"""导入协调器·E 账户影子记录对账 Mixin（#1370；2026-12-10 自 holdings 再拆）。

职责：影子记录三分支对账（自动归因 / 已核对 / 冲突）、冲突覆盖、批量归因与
对账结果查询。被 ``HoldingsMixin`` 继承，经 ``ImportOrchestrator`` 组合复用；
方法体逐字搬运，逻辑零改动。
"""

import json
from datetime import datetime
from typing import Optional

from loguru import logger
from sqlalchemy import func

from app.core.money import Money
from app.core.time_utils import today_shanghai
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import (
    Position,
    PositionImportMeta,
)
from app.services.common.import_records import (
    compute_position_hash,
)


class HoldingsReconcileMixin:
    """E 账户影子记录对账 / 覆盖 / 归因（影子与渠道辅助由 HoldingsMixin 提供）。"""

    def _build_conflict_item(self, shadow_pos: Position, shadow_meta: PositionImportMeta, ledger, channel_pos) -> dict:
        """构造冲突列表项（§5.2 conflict_list 格式）。"""
        item = {
            'record_id': shadow_pos.id,
            'symbol': shadow_pos.symbol,
            'name': shadow_pos.name,
            'source_broker': shadow_meta.source_broker,
            'fund_manager': shadow_meta.fund_manager,
            'target_ledger_id': ledger.id if ledger else None,
            'target_ledger_name': ledger.name if ledger else None,
            'eaccount_quantity': Money.min_unit_to_shares(shadow_pos.quantity),
            'eaccount_cost': Money.price_units_to_yuan(shadow_pos.avg_price) if shadow_pos.avg_price else None,
        }
        if channel_pos is not None:
            item['current_quantity'] = Money.min_unit_to_shares(channel_pos.quantity)
            item['current_cost'] = Money.price_units_to_yuan(channel_pos.avg_price) if channel_pos.avg_price else None
            item['diff_quantity'] = round(item['eaccount_quantity'] - item['current_quantity'], 4)
        else:
            item['current_quantity'] = 0
            item['current_cost'] = None
            item['diff_quantity'] = item['eaccount_quantity']
        return item

    def reconcile_holdings(self, rows: list) -> dict:
        """E账户对账并落库（§4.1 + §12 v1.1.1 修正）：逐条处理 parse 端点输出的 holding 行。

        流程：
        1. 防复活检查：按三元组查影子 meta，is_attributed/is_ignored → 跳过并计数；
        2. 影子记录专用 upsert（ledger_id=NULL, ownership_status='shadow'）；
        3. 渠道匹配：source_broker → SalesInstitution（判据见 app/services/common/institution_resolver.py：
           原文精确 → 别名精确 → 手工别名 → 归一化名 + 业务族唯一命中）→
           按 sales_institution_id 查/建 Ledger(fund)（name=display_name or org_name，自动关联机构）；
           名录未命中回退按 name=source_broker 查/建（不关联机构，记 warning）；
           **账户粒度是一个渠道一个账户**，交易账号不参与匹配（见 _get_or_create_channel_ledger）；
        4. 三分支判定（§4.2 只看份额，min_unit 整数比较，0.001 份 = 10 min_unit）：
           - 渠道无该 symbol → 自动归因（渠道新建 active + 影子 is_attributed=True）；
           - 有且份额差 ≤10 min_unit → 已核对（渠道不动 + 影子 is_attributed=True）；
           - 有且份额差 >10 min_unit → 冲突（渠道不动 + 影子 is_attributed=False）；
        5. 返回摘要（§5.2）。
        """
        summary = {
            'auto_attributed': 0,
            'verified': 0,
            'conflicts': 0,
            'ignored_skipped': 0,
            'attributed_skipped': 0,
            'failed_rows': [],
            'conflict_list': [],
        }

        # 观察值先落（先于逐行对账）：即使后续某行失败/被忽略，观察值仍是有效证据
        self.record_fund_company_observations(rows)

        for idx, row in enumerate(rows):
            line = idx + 2  # 表头占第 1 行（与 parse 端点行号口径一致）
            symbol = row.get('symbol', '')
            source_broker = row.get('source_broker')
            fund_manager = row.get('fund_manager')
            try:
                if not symbol:
                    summary['failed_rows'].append({'line': line, 'symbol': symbol, 'reason': '基金代码为空'})
                    continue

                # E6 修复：单行处理包在 SAVEPOINT 内，失败回滚该行已 flush 的中间写入，
                # 避免半截数据残留到最终 commit、污染后续行（与 §7.1 cover 单条事务同口径）。
                with self.db.begin_nested():
                    # 1. 防复活检查
                    meta = self._find_shadow_meta(symbol, source_broker, fund_manager)
                    if meta:
                        if meta.is_attributed:
                            summary['attributed_skipped'] += 1
                            continue
                        if meta.is_ignored:
                            summary['ignored_skipped'] += 1
                            continue

                    # 2. 影子记录专用 upsert（先落影子，保证 E账户侧数据永不缺失，P6）
                    #    E5 修复：返回 (position, meta)，不再二次查询 meta
                    shadow_pos, shadow_meta = self._upsert_shadow_holding(row)
                    if shadow_meta.import_error:
                        # E4 修复：无净值/成本行照常落库（avg_price=0 + import_error 标记），
                        # 仅计数提示，不中断后续渠道匹配
                        summary['failed_rows'].append(
                            {'line': line, 'symbol': symbol, 'reason': '成本均价与当前净值均缺失，无法确定价格'}
                        )

                    # 3. 渠道匹配（无销售机构 → 无法匹配渠道，落影子记录待处理）
                    if not source_broker:
                        summary['conflicts'] += 1
                        summary['conflict_list'].append(self._build_conflict_item(shadow_pos, shadow_meta, None, None))
                        continue
                    ledger = self._get_or_create_channel_ledger(
                        source_broker,
                        external_account_code=shadow_meta.trade_account or shadow_meta.fund_account or 'MAIN',
                    )

                    # 4. 三分支判定（只看份额，min_unit 整数比较）
                    channel_pos = (
                        self.db.query(Position)
                        .filter_by(symbol=symbol, ledger_id=ledger.id, family_id=self.family_id)
                        .first()
                    )
                    channel_ledger = ledger
                    if channel_pos is None:
                        # 同机构另有一个账本已持有该 symbol（如手工建的 bank 账本）⇒ 认它是落点，
                        # 不再新建，否则同一笔持仓记两遍（#2706）
                        sibling = self._find_same_institution_position(symbol, ledger)
                        if sibling is not None:
                            channel_pos, channel_ledger = sibling
                    if channel_pos is None:
                        # 自动归因：渠道新建 active Position（E账户快照数据）
                        self._auto_attribute(shadow_pos, shadow_meta, ledger, row)
                        summary['auto_attributed'] += 1
                    else:
                        diff = abs(channel_pos.quantity - shadow_pos.quantity)
                        if diff <= 10:  # 0.001 份 = 10 min_unit（§4.2）
                            shadow_meta.is_attributed = True
                            shadow_meta.attributed_at = datetime.now()
                            summary['verified'] += 1
                        else:
                            shadow_meta.is_attributed = False
                            summary['conflicts'] += 1
                            summary['conflict_list'].append(
                                self._build_conflict_item(shadow_pos, shadow_meta, channel_ledger, channel_pos)
                            )
            except Exception as e:
                logger.exception(f'E账户对账单条失败: symbol={symbol}')
                # 行级意外异常不回传原始详情：str(e) 含 SQL/表结构，会泄露数据库细节给前端。
                # 原始异常已由 logger.exception 记入服务端日志，前端只展示友好文案。
                summary['failed_rows'].append({'line': line, 'symbol': symbol, 'reason': '该行处理失败，详见系统日志'})

        try:
            self.db.commit()
        except Exception as e:
            self.db.rollback()
            logger.error(f'E账户对账提交失败: {e}')
            raise
        logger.info(
            f'E账户对账完成: 自动归因={summary["auto_attributed"]}, 已核对={summary["verified"]}, '
            f'冲突={summary["conflicts"]}, 忽略跳过={summary["ignored_skipped"]}, '
            f'归因跳过={summary["attributed_skipped"]}'
        )
        return summary

    def _execute_cover(self, meta: PositionImportMeta) -> Position:
        """归因覆盖（单条事务内执行，§4.3 + §12.3）：
        1. 定位影子记录与渠道 Ledger；
        2. 删除目标 Ledger 下该 symbol 旧 Position（连带 meta）；
        3. 新建 active Position（E账户快照数据）；
        4. 影子记录 is_attributed=True + attributed_at + attributed_to_ledger_id；
        5. 渠道新 meta 记 attributed_from_eaccount（source_broker/fund_manager 为 NULL）。
        """
        shadow_pos = self.db.query(Position).filter_by(id=meta.position_id, family_id=self.family_id).first()
        if shadow_pos is None:
            raise ValueError('影子记录对应的持仓不存在')

        # 目标渠道 Ledger：优先用影子记录已归因目标；否则按 source_broker 匹配
        ledger = None
        if meta.attributed_to_ledger_id:
            ledger = self.db.query(Ledger).filter_by(id=meta.attributed_to_ledger_id, family_id=self.family_id).first()
        if ledger is None and meta.source_broker:
            ledger = self._get_or_create_channel_ledger(
                meta.source_broker,
                external_account_code=meta.trade_account or meta.fund_account or 'MAIN',
            )
        if ledger is None:
            raise ValueError('目标账户不存在，请重新选择')

        # 删除目标 Ledger 下同 symbol 旧 Position（连带 meta）
        old_pos = (
            self.db.query(Position)
            .filter_by(symbol=shadow_pos.symbol, ledger_id=ledger.id, family_id=self.family_id)
            .first()
        )
        if old_pos:
            old_meta = self.db.query(PositionImportMeta).filter_by(position_id=old_pos.id).first()
            if old_meta:
                self.db.delete(old_meta)
            self.db.delete(old_pos)
            self.db.flush()

        # 新建 active Position（E账户快照数据）；哈希用渠道维度（不含 source_broker），
        # 与影子记录哈希区分，避免撞 uq_positions_import_hash
        snapshot_date = shadow_pos.confirm_date or today_shanghai()
        channel_hash = compute_position_hash(shadow_pos.source, ledger.id, shadow_pos.symbol, snapshot_date)
        new_pos = Position(
            symbol=shadow_pos.symbol,
            name=shadow_pos.name,
            market=shadow_pos.market or 'CN_A',
            asset_type=shadow_pos.asset_type or 'fund',
            ledger_id=ledger.id,
            account_name=ledger.name,
            quantity=shadow_pos.quantity,
            avg_price=shadow_pos.avg_price,
            current_price=shadow_pos.current_price,
            currency=shadow_pos.currency or 'CNY',
            confirm_date=snapshot_date,
            allocation=shadow_pos.allocation or 'longterm',
            import_hash=channel_hash,
            source=shadow_pos.source,
            source_broker=None,
            ownership_status='active',
            family_id=self.family_id,
        )
        self.db.add(new_pos)
        self.db.flush()

        # 渠道新 meta：source_broker/fund_manager 必须为 NULL（§3.2 防唯一索引冲突）
        new_meta = PositionImportMeta(
            position_id=new_pos.id,
            symbol=new_pos.symbol,
            ledger_id=ledger.id,
            snapshot_date=snapshot_date,
            source=new_pos.source,
            source_broker=None,
            sales_institution_id=ledger.sales_institution_id,
            fund_manager=None,
            share_class=meta.share_class,
            fund_account=meta.fund_account,
            trade_account=meta.trade_account,
            dividend_preference=meta.dividend_preference,
            market_value=meta.market_value,
            raw_extra=json.dumps(
                {'attributed_from_eaccount': True, 'attributed_at': datetime.now().isoformat()},
                ensure_ascii=False,
            ),
            family_id=self.family_id,
        )
        self.db.add(new_meta)

        # 影子记录标记归因（防复活 + 追溯）
        meta.is_attributed = True
        meta.attributed_at = datetime.now()
        meta.attributed_to_ledger_id = ledger.id
        self.db.flush()
        return new_pos

    def _find_channel_position_id(self, meta: PositionImportMeta) -> Optional[int]:
        """幂等 cover 查询：已归因时返回目标 Ledger 下该 symbol 的 active Position id。"""
        if not meta.attributed_to_ledger_id:
            return None
        pos = (
            self.db.query(Position)
            .filter_by(
                symbol=meta.symbol,
                ledger_id=meta.attributed_to_ledger_id,
                family_id=self.family_id,
                ownership_status='active',
            )
            .first()
        )
        return pos.id if pos else None

    def attribute_holdings(self, decisions: list) -> dict:
        """处理对账冲突（§5.3）：cover 归因覆盖 / ignore 忽略，幂等。

        decisions: [{symbol, source_broker, fund_manager, action}]，action ∈ cover/ignore。
        - cover：单条事务——删除目标 Ledger 旧 Position（连带 meta）→ 新建 active Position
          （E账户快照数据）→ 影子记录 is_attributed=True + attributed_at + attributed_to_ledger_id；
        - ignore：影子记录 is_ignored=True；
        - 幂等：重复 cover/ignore 返回当前状态（HTTP 200），不报错、不重复执行（P4）。
        """
        results = []
        success = 0
        failed = 0

        for decision in decisions:
            symbol = decision.get('symbol', '')
            source_broker = decision.get('source_broker')
            fund_manager = decision.get('fund_manager')
            action = decision.get('action', '')
            try:
                meta = self._find_shadow_meta(symbol, source_broker, fund_manager)
                if meta is None:
                    raise ValueError('影子记录不存在，请重新对账')

                if action == 'ignore':
                    meta.is_ignored = True
                    # E1 修复：ignore 立即 commit，避免后续 cover 失败 rollback 把忽略标记一起回滚
                    try:
                        self.db.commit()
                    except Exception as e:
                        self.db.rollback()
                        logger.exception(f'忽略标记提交失败: symbol={symbol}')
                        failed += 1
                        results.append(
                            {
                                'symbol': symbol,
                                'source_broker': source_broker,
                                'fund_manager': fund_manager,
                                'action': 'ignore',
                                'status': 'failed',
                                'error': str(e),
                            }
                        )
                    else:
                        results.append(
                            {
                                'symbol': symbol,
                                'source_broker': source_broker,
                                'fund_manager': fund_manager,
                                'action': 'ignore',
                                'status': 'ignored',
                            }
                        )
                        success += 1
                elif action == 'cover':
                    # 幂等：已归因直接返回当前状态，不重复建（P4）
                    if meta.is_attributed:
                        results.append(
                            {
                                'symbol': symbol,
                                'source_broker': source_broker,
                                'fund_manager': fund_manager,
                                'action': 'cover',
                                'status': 'covered',
                                'new_position_id': self._find_channel_position_id(meta),
                            }
                        )
                        success += 1
                        continue
                    # 单条事务：失败回滚该条，不影响其他决策（§7.1）
                    try:
                        new_pos = self._execute_cover(meta)
                        self.db.commit()
                        results.append(
                            {
                                'symbol': symbol,
                                'source_broker': source_broker,
                                'fund_manager': fund_manager,
                                'action': 'cover',
                                'status': 'covered',
                                'new_position_id': new_pos.id,
                            }
                        )
                        success += 1
                    except Exception as e:
                        self.db.rollback()
                        logger.exception(f'归因覆盖失败: symbol={symbol}')
                        failed += 1
                        results.append(
                            {
                                'symbol': symbol,
                                'source_broker': source_broker,
                                'fund_manager': fund_manager,
                                'action': 'cover',
                                'status': 'failed',
                                'error': str(e),
                            }
                        )
                else:
                    raise ValueError(f'不支持的 action: {action}')
            except Exception as e:
                failed += 1
                results.append(
                    {
                        'symbol': symbol,
                        'source_broker': source_broker,
                        'fund_manager': fund_manager,
                        'action': action,
                        'status': 'failed',
                        'error': str(e),
                    }
                )

        try:
            self.db.commit()
        except Exception as e:
            self.db.rollback()
            logger.error(f'E账户归因提交失败: {e}')
            raise

        return {'success': success, 'failed': failed, 'details': results}

    def get_reconciliation(self) -> dict:
        """对账中心（§5.4）：查询所有影子记录（ownership_status='shadow'），推导状态。

        status 推导（P1 锁定）：
        - is_attributed=True + attributed_to_ledger_id 非空 → attributed（用户/自动归因）
        - is_attributed=True + attributed_to_ledger_id 为空 → verified（自动核对一致）
        - is_ignored=True → ignored
        - 其余 → pending（未归因冲突）
        同时返回系统侧 active Position 按 symbol 汇总份额（min_unit 转份）。
        data_date = 影子记录 max(updated_at) 的日期（P2 数据新鲜度标注）。
        """
        shadow_positions, system_quantity, eaccount_total = self._query_reconciliation_totals()

        items = []
        data_date = None
        for pos in shadow_positions:
            meta = self.db.query(PositionImportMeta).filter_by(position_id=pos.id).first()
            items.append(self._reconciliation_item(pos, meta, system_quantity, eaccount_total))
            if pos.updated_at and (data_date is None or pos.updated_at.date() > data_date):
                data_date = pos.updated_at.date()

        summary = {
            'pending_count': sum(1 for i in items if i['status'] == 'pending'),
            'attributed_count': sum(1 for i in items if i['status'] == 'attributed'),
            'ignored_count': sum(1 for i in items if i['status'] == 'ignored'),
            'verified_count': sum(1 for i in items if i['status'] == 'verified'),
        }

        return {
            'data_date': data_date.isoformat() if data_date else None,
            'items': items,
            'summary': summary,
        }

    def _query_reconciliation_totals(self):
        """取影子记录（最近更新在前）与系统侧 / E 账户侧 symbol 级份额汇总。"""
        shadow_positions = (
            self.db.query(Position)
            .filter(Position.family_id == self.family_id, Position.ownership_status == 'shadow')
            .order_by(Position.updated_at.desc())
            .all()
        )

        # 系统侧：active Position 按 symbol 汇总份额（min_unit 整数求和后转份）
        active_rows = (
            self.db.query(Position.symbol, func.sum(Position.quantity))
            .filter(Position.family_id == self.family_id, Position.ownership_status == 'active')
            .group_by(Position.symbol)
            .all()
        )
        system_quantity = {symbol: Money.min_unit_to_shares(qty) for symbol, qty in active_rows}

        # E账户侧：shadow 记录按 symbol 汇总份额（E2 修复——多渠道同 symbol 各自成记录，
        # 单条记录只代表自身渠道，diff 必须用 symbol 级汇总对比系统侧，否则多渠道路径恒为偏差）
        shadow_rows = (
            self.db.query(Position.symbol, func.sum(Position.quantity))
            .filter(Position.family_id == self.family_id, Position.ownership_status == 'shadow')
            .group_by(Position.symbol)
            .all()
        )
        eaccount_total = {symbol: Money.min_unit_to_shares(qty) for symbol, qty in shadow_rows}
        return shadow_positions, system_quantity, eaccount_total

    def _reconciliation_item(
        self, pos: Position, meta: Optional[PositionImportMeta], system_quantity, eaccount_total
    ) -> dict:
        """单条影子记录的对账列表项（份额、差额、状态与归因目标）。"""
        eaccount_qty = Money.min_unit_to_shares(pos.quantity)
        total_qty = eaccount_total.get(pos.symbol, eaccount_qty)
        system_qty = system_quantity.get(pos.symbol, 0.0)
        return {
            'record_id': pos.id,
            'symbol': pos.symbol,
            'name': pos.name,
            'source_broker': meta.source_broker if meta else None,
            'fund_manager': meta.fund_manager if meta else None,
            'eaccount_quantity': eaccount_qty,
            'eaccount_total': round(total_qty, 4),
            'system_quantity': system_qty,
            'diff': round(total_qty - system_qty, 4),
            'status': self._shadow_status(meta),
            'attributed_to': self._attributed_ledger_name(meta),
            'is_ignored': bool(meta and meta.is_ignored),
        }

    @staticmethod
    def _shadow_status(meta: Optional[PositionImportMeta]) -> str:
        """状态推导（P1 锁定）：attributed / verified / ignored / pending。"""
        is_attributed = bool(meta and meta.is_attributed)
        if is_attributed and meta.attributed_to_ledger_id:
            return 'attributed'
        if is_attributed:
            return 'verified'
        if meta and meta.is_ignored:
            return 'ignored'
        return 'pending'

    def _attributed_ledger_name(self, meta: Optional[PositionImportMeta]) -> Optional[str]:
        """归因目标账本名（未归因或账本已删时为 None）。"""
        if not (meta and meta.attributed_to_ledger_id):
            return None
        ledger = self.db.query(Ledger).filter_by(id=meta.attributed_to_ledger_id).first()
        return ledger.name if ledger else None
