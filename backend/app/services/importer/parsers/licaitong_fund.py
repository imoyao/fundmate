# -*- coding: utf-8 -*-
"""腾讯理财通交易明细解析器。

数据来源：理财通 → 交易明细 → 导出 CSV（UTF-8 BOM）。列固定为 6 列：

    时间,交易方式,来源/去处,产品,金额(元),当前状态

与支付宝账单同族：**没有基金代码、没有份额与净值、没有订单号**。故本解析器只做
「行 → 标准交易记录」的映射；代码由 enrich 按名称反查（`_match_fund_by_name`），
净值与份额由 `nav_fill` 按「确认日之前最近一个有净值的交易日」补齐（金额 ÷ 净值）。

口径：
- 状态白名单 `买入成功 / 定投成功 / 取出成功 / 分红到账`：已撤单、买入失败、
  投保/退保、调仓、部分认购等一律丢弃（没发生的交易，或不是投资流水）；
- 交易方式：买入 / 定投 → buy；取出 → sell；分红 → 现金分红 `dividend_cash`、
  红利再投 `dividend_reinvest`（分红行在文件里是负号 + 元或份）；
- **现金管理类整行跳过**（活期+ / 零钱理财 / 零钱通 / 定期+）：它们只是钱包之间的
  搬运，基金侧那行已经完整表达了「卖出到活期+」；本文件实测 1009 行，全记成现金
  流水只会把账本塞满噪声。跳过量写进 `ignored_row_count`，与 `source_row_count`
  保持行数对账恒等式（#2854）；
- 非基金类（养老保障 / 银行理财 / 资管）**不按名字猜品类**：照常产出无代码的
  fund 行，由预览页「代码未匹配」呈现——用户不绑定代码就不导入（默认不勾选），
  避免把理财硬塞进基金流水。

去重指纹为什么自己算
    导出没有订单号，未绑定代码时 `compute_record_hash` 的键会退化成
    ``source|确认日|''|业务类型|0|0``：实测本文件 812 行里有 417 行与同日同类型的
    另一行撞同一个键（预览会误标「疑似重复」）。故这里按整行内容算指纹（含秒级
    时间戳），保证「同一份文件重导幂等、不同行不撞键」。用户绑定代码后前端置
    `hash_stale`，落库时按标准口径重算（`orchestrator_commit`）。
"""

import csv
import hashlib
import io
import re
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional, Tuple

from loguru import logger

from app.core.constants import PositionSource
from app.core.time_utils import today_shanghai
from app.core.trading_calendar import CalendarCoverageError
from app.core.utils import get_confirm_date
from app.core.venues import OTC
from app.services.common.import_records import SBImportError, StandardTransactionRecord
from app.services.importer.base import BaseImportParser
from app.services.importer.utils import parse_date

#: 交易真的发生了的状态。其余状态不是「没成交」就是「非交易事件」。
SUCCESS_STATUSES = frozenset({'买入成功', '定投成功', '取出成功', '分红到账'})

#: 现金管理类产品（钱包搬运）标记：全角/半角加号在导出里都出现过。
CASH_PRODUCT_MARKERS = ('活期+', '活期＋', '零钱理财', '零钱通', '定期+', '定期＋')

#: 买入侧的交易方式（定投是买入的一种来源，业务口径同为 buy）。
_BUY_OPS = frozenset({'买入', '定投'})

#: 「+3,651.50元」「-1800.00份」；符号只用来判断方向，落库一律取绝对值。
_AMOUNT_RE = re.compile(r'^(?P<sign>[+-]?)(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>元|份)?$')

#: 15:00 之后下单顺延一个交易日（与 `get_confirm_date` 的 is_after_15 同口径）。
_AFTER_CLOSE_HOUR = 15


class LicaitongFundParser(BaseImportParser):
    """腾讯理财通交易明细解析器（场外基金；无代码、无份额、无流水号）。"""

    source = PositionSource.BROKER_LICAITONG.value
    venue = OTC

    def __init__(self) -> None:
        # 行数对账（#2854）：预览页据此说明「源文件 N 行 = 可导入 + 有意跳过 + 解析失败」
        self.source_row_count: Optional[int] = None
        self.ignored_row_count: int = 0
        # 跳过原因分桶，只进日志（不进用户可见的解析错误）
        self._skipped: Dict[str, int] = {}

    # ── 解析 ──
    def parse(self, file_bytes: bytes) -> Tuple[List[StandardTransactionRecord], List[SBImportError]]:
        self.source_row_count = None
        self.ignored_row_count = 0
        self._skipped = {}

        records: List[StandardTransactionRecord] = []
        errors: List[SBImportError] = []

        raw_content = self._decode_bytes(file_bytes)
        if raw_content is None:
            errors.append(SBImportError(line_number=0, field_name=None, message='无法识别文件编码'))
            return records, errors
        if raw_content.startswith('\ufeff'):
            raw_content = raw_content[1:]

        reader = csv.DictReader(io.StringIO(raw_content))
        if reader.fieldnames is None:
            errors.append(SBImportError(line_number=0, field_name=None, message='无法读取 CSV 表头'))
            return records, errors

        reader.fieldnames = [name.strip().lstrip('\ufeff') for name in reader.fieldnames]
        missing = [col for col in ('时间', '交易方式', '产品', '金额(元)', '当前状态') if col not in reader.fieldnames]
        if missing:
            errors.append(
                SBImportError(
                    line_number=0,
                    field_name=None,
                    message=f'缺少必填列: {", ".join(missing)}。请上传理财通「交易明细」导出的原始 CSV。',
                )
            )
            return records, errors

        data_rows = 0
        for line_num, raw_row in enumerate(reader, start=2):
            row = {(k or '').strip(): (v.strip() if isinstance(v, str) else '') for k, v in raw_row.items()}
            if not any(row.values()):
                continue
            data_rows += 1

            skip_reason = self._skip_reason(row)
            if skip_reason:
                self._count_skipped(skip_reason)
                continue

            try:
                record = self._parse_row(row, line_num)
            except ValueError as e:
                errors.append(SBImportError(line_num, None, str(e)))
                continue
            records.append(record)

        self.source_row_count = data_rows
        self.ignored_row_count = sum(self._skipped.values())
        if self._skipped:
            detail = '、'.join(f'{reason} {count} 行' for reason, count in self._skipped.items())
            logger.info(f'理财通解析：源文件 {data_rows} 行，跳过 {self.ignored_row_count} 行（{detail}）')
        return records, errors

    def _skip_reason(self, row: Dict[str, str]) -> Optional[str]:
        """整行跳过的判据（返回原因文案，`None` = 要解析）。"""
        if not row.get('时间'):
            return '空行'
        status = row.get('当前状态', '')
        if status not in SUCCESS_STATUSES:
            return '非成功状态（撤单/失败/投保退保等）'
        product = row.get('产品', '')
        if not product:
            return '缺少产品名'
        if any(marker in product for marker in CASH_PRODUCT_MARKERS):
            return '现金管理类（活期+/零钱理财/零钱通等）'
        if row.get('交易方式') == '投顾服务费':
            return '投顾服务费'
        if row.get('交易方式') == '调仓':
            return '调仓事件'
        return None

    def _count_skipped(self, reason: str) -> None:
        self._skipped[reason] = self._skipped.get(reason, 0) + 1

    def _parse_row(self, row: Dict[str, str], line_num: int) -> StandardTransactionRecord:
        trade_time = row.get('时间', '')
        trade_date = parse_date(trade_time)
        if not trade_date:
            raise ValueError(f'交易时间格式错误: {trade_time}')

        op_raw = row.get('交易方式', '')
        source_text = row.get('来源/去处', '')
        op_type = self._map_op_type(op_raw, source_text)
        amount_raw = row.get('金额(元)', '')
        amount, unit = self._parse_amount(amount_raw)
        product = row.get('产品', '')

        shares = Decimal('0')
        if op_type == 'dividend_reinvest':
            if unit != '份':
                raise ValueError(f'红利再投应给出份额（份），实际: {amount_raw}')
            shares, amount = amount, Decimal('0')
        else:
            if unit != '元':
                raise ValueError(f'该业务应给出金额（元），实际: {amount_raw}')

        try:
            confirm_date = get_confirm_date(trade_date, is_after_15=self._is_after_close(trade_time))
        except CalendarCoverageError:
            # 交易日历没覆盖到该年份：宁可少一天精度也不阻断导入（与 include 家族同口径）
            logger.warning(f'确认日推算失败（交易日 {trade_date}），退回交易日')
            confirm_date = trade_date

        return StandardTransactionRecord(
            confirm_date=confirm_date,
            trade_date=trade_date,
            asset_type='fund',
            symbol='',
            name=product,
            business_type=op_type,
            amount=amount,
            shares=shares,
            fee=Decimal('0'),
            account_name='',
            source=self.source,
            venue=self.venue,
            raw_op_type=source_text or op_raw,
            # 见模块 docstring：无订单号 + 未绑定代码时标准键会大面积碰撞，故按整行内容算
            import_hash=self._content_hash(trade_time, op_type, product, amount_raw, row.get('当前状态', '')),
        )

    @staticmethod
    def _map_op_type(op_raw: str, source_text: str) -> str:
        if op_raw in _BUY_OPS:
            return 'buy'
        if op_raw == '取出':
            return 'sell'
        if op_raw == '分红':
            # 文件里分红只有两个去处：现金分红到卡 / 红利再投
            return 'dividend_reinvest' if '再投' in source_text else 'dividend_cash'
        raise ValueError(f'不支持的业务类型: {op_raw}')

    @staticmethod
    def _parse_amount(raw: str) -> Tuple[Decimal, str]:
        """解析 `+3,651.50元` / `-1800.00份`，返回 (绝对值, 单位)。无法解析时抛 ValueError。"""
        text = (raw or '').strip().replace('"', '')
        if not text:
            raise ValueError('金额为空')
        match = _AMOUNT_RE.match(text)
        if not match:
            raise ValueError(f'金额格式错误: {raw}')
        try:
            value = Decimal(match.group('num').replace(',', ''))
        except (InvalidOperation, ValueError) as e:
            raise ValueError(f'金额格式错误: {raw}') from e
        # 符号只表达方向（相对持仓），入账口径一律正数：方向由 business_type 决定
        return abs(value), (match.group('unit') or '元')

    @staticmethod
    def _is_after_close(trade_time: str) -> bool:
        """`2026-12-09 15:34:33` → True（15:00 后下单，确认日顺延一个交易日）。"""
        parts = trade_time.split(' ')
        if len(parts) < 2:
            return False
        try:
            return int(parts[1].split(':')[0]) >= _AFTER_CLOSE_HOUR
        except (IndexError, ValueError):
            return False

    def _content_hash(self, trade_time: str, op_type: str, product: str, amount_raw: str, status: str) -> str:
        raw = f'{self.source}|{trade_time}|{op_type}|{product}|{amount_raw}|{status}'
        return hashlib.md5(raw.encode()).hexdigest()

    # ── 校验 ──
    def validate(
        self, records: List[StandardTransactionRecord]
    ) -> Tuple[List[StandardTransactionRecord], List[SBImportError]]:
        """金额/份额与日期校验。

        刻意**不**校验代码：理财通导出没有代码，代码是预览页人工绑定或 enrich 反查的
        产物；在这里拦「代码为空」等于把整个来源的每一行都判死（与支付宝同口径）。
        """
        valid: List[StandardTransactionRecord] = []
        errors: List[SBImportError] = []
        for i, record in enumerate(records):
            line_num = i + 2
            row_errors = []
            if record.business_type == 'dividend_reinvest':
                if not record.shares or record.shares <= 0:
                    row_errors.append(SBImportError(line_num, 'shares', '红利再投必须提供份额'))
            elif record.amount is None or record.amount <= 0:
                row_errors.append(SBImportError(line_num, 'amount', '确认金额必须大于0'))
            if (record.trade_date or record.confirm_date) > today_shanghai():
                row_errors.append(SBImportError(line_num, 'trade_date', '交易日期不能晚于今天'))
            if row_errors:
                errors.extend(row_errors)
            else:
                valid.append(record)
        return valid, errors
