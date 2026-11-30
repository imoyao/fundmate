# -*- coding: utf-8 -*-
"""流水同步（#3326）：上游成交流水 → 导入预览行 → 用户勾选后复用导入落库。

## 为什么在 ``services/importer/`` 而不是 ``services/mcp/``

``guard_layer_direction.py`` 的 R7 把 ``app.services.mcp`` 钉成**共享件**：家族包与
adapters 依赖它，它不得反过来认识任何一家业务适配器（否则接第二家 MCP 服务时必然
分叉）。本模块要复用 ``BusinessType`` 映射、``commit_import_rows`` 与
``KEEP_HASH_SUFFIX``，本质是**导入适配器** —— 把 MCP 取回来的数据变成导入行 ——
所以归 importer 包：``importer → mcp`` 是合法边，反过来就踩 R7。

## 为什么单独一个模块，而不是塞进 ``sync_flow``

``sync_flow`` 的产物是**只读对账结论**（``wrote=False`` 是契约），它比对的是
「某时点的持仓余额」；本模块的产物是**可落库的流水预览行**，两者失败模式不同：
对账只担心「结论误导」，导入要担心「重复记账 / 方向反 / 金额口径错」。混在一起
会让「对账不写库」这条承诺变得含混，也不符合 ``guard_service_size`` 的单文件职责。

## 上游给什么（2026-11-29 真机采样，非猜测）

- ``queryMoneyHistory``：股票账户成交流水，参数 ``page`` / ``count`` / ``startDate`` /
  ``endDate``（yyyyMMdd）+ 三个账户键（**未用的必须传空串**，不是省略）。返回
  ``{page, count, maxPage, list[]}``，每行 17 个字段：
  ``stockCode / stockName / entryPrice / entryCost / entryCount / entryMoney /
  entryDate / opName / transferFee / commission / feeTotal``。2026 年实测 492 行，
  ``opName`` 只有六种：买入 282 / 卖出 182 / 缴税 14 / 派息 12 / 转入 1 / 转出 1。
  2026-11-30 又见两类缺口：``entryMoney`` 空串（买入，数量与单价在）、
  ``entryCount`` + ``entryPrice`` 空串（卖出，只有金额）——前者按恒等式补成交额，
  后者标「无法导入」而不是记成零份额卖出（见 ``_fill_trade_triplet`` /
  ``_trade_field_problem``）。
- ``queryFundSummaryHistory``：基金账户流水，参数 ``monthList``（yyyy-MM 逗号分隔，
  一次可传 12 个月）+ ``fundId`` / ``custId``。返回**列式**表
  ``{columns: [...], rows: [[...]]}``，七个列：accountName / fundCode / fundName /
  transAmount（金额）/ transCount（份额）/ confirmDate / opName。实测 141 行，六种
  ``opName``：申购 / 赎回 / 现价分红 / 分红再投 / 基金转换出 / 基金转换入。
  基金流水**没有价格与费用列**，价格按 ``transAmount / transCount`` 反算。

## 幂等：上游没有流水号

上游不提供任何交易唯一号（真机 492 行里 ``entryDate+stockCode+opName+数量+金额``
唯一组合只有 489 个 ⇒ 有 3 组完全同形的行，可能是分笔成交）。所以幂等不能靠
「上游 id」，只能靠**内容指纹 + 本地计数对齐**：

1. 指纹 = md5(provider | 账户 | 日期 | 代码 | 方向 | 数量 | 金额 | 费用)；
2. 同一批里**完全同形的行折叠为一条**：2026-11-30 真机在账本 12 里发现
   ``fp`` 与 ``fp#2`` 成对落库（id 5014/5015、4419/4421、4897/4899）。旧版把
   同形行当成「分笔成交」加 ``#2`` 后缀放行，结果同一笔被记了两遍——指纹里
   已经没有任何字段能区分这两行，宁可少记一笔也不能多记一笔（多记会带偏
   持仓与成本）；将来上游补出真正的流水号再按号区分分笔成交。
3. 已存在的 hash 直接标 ``is_duplicate``：重跑同一区间不会多记一笔。

另有一道**近似重复**判断（只在预览里提示、不阻断）：本地手工录过的同标的同方向
同日流水没有 ``import_hash``（NULL），指纹比对看不见它们。这类行按
``(symbol, trade_date, 方向)`` 找本地流水，金额差在 1% 以内即标 ``is_duplicate``，
避免「上游导一遍 + 手工再记一遍」的双计。

## 期初建仓：同一通道的另一种模式

新账本没有任何流水时，用户要的不是「一年的流水」而是「现在这一仓怎么记进来的」。
``MODE_OPENING`` 用上游持仓（数量 + 成本价）生成**一笔** ``deposit`` 行，日期取
对账基准日：份额与成本都等于上游，且不伪造一笔现金流出（``deposit`` 不是 ``buy``）。
它和流水模式共用预览行格式与落库入口，因此「先建仓、再补流水」与「直接导流水」
两条路都落在 ``transactions`` 上，份额不变量（#3135）不被绕过。
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger
from sqlalchemy.orm import Session

from app.core.constants import PositionSource
from app.core.symbol_utils import StockCodeNormalizer
from app.core.time_utils import today_shanghai
from app.core.venues import EXCHANGE
from app.services.importer.mappings import BusinessType
from app.services.mcp.sync_flow import _parse_json_result, _transport_for

# ── 工具与参数形态（真机采样，见模块 docstring）──
MONEY_TOOL = 'queryMoneyHistory'
FUND_FLOW_TOOL = 'queryFundSummaryHistory'
#: 股票流水工具的账户键（未用的传空串）
STOCK_FLOW_KEYS = ('fundKey', 'rzrqFundKey', 'manualId')
#: 一次最多翻多少页（count=200 时约 4000 行）。上限只为防上游异常，不当作分页策略。
MAX_PAGES = 20

#: 两种模式：历史流水 / 期初建仓
MODE_HISTORY = 'history'
MODE_OPENING = 'opening'
MODES = (MODE_HISTORY, MODE_OPENING)

#: 上游操作名 → 本地业务类型。**只登记真机见过的名字**（上游新增名字会被标成
#: 「未登记映射」的错误行，而不是静默丢弃——静默丢弃会让用户以为这段区间没有交易）。
STOCK_OP_MAP = {
    '买入': BusinessType.BUY,
    '卖出': BusinessType.SELL,
    '派息': BusinessType.DIVIDEND_CASH,
    '缴税': BusinessType.TAX,
    '转入': BusinessType.DEPOSIT,
    '转出': BusinessType.WITHDRAW,
}
FUND_OP_MAP = {
    '申购': BusinessType.BUY,
    '赎回': BusinessType.SELL,
    '现价分红': BusinessType.DIVIDEND_CASH,
    '分红再投': BusinessType.DIVIDEND_REINVEST,
    # 转换是「赎回 A + 申购 B」的两腿，这里按方向各自成行；两腿都会落库，
    # 份额一进一出，净额与现金都对得上。
    '基金转换出': BusinessType.SELL,
    '基金转换入': BusinessType.BUY,
}
#: 现金类：只有金额、没有数量与价格（派息 / 缴税）
AMOUNT_ONLY_OPS = frozenset({BusinessType.DIVIDEND_CASH, BusinessType.TAX})

#: 落库来源标记。**复用同花顺导入**而不是新增枚举值：``PositionSource`` 在
#: ``core/constants.py``（体量守卫冻结、只减不增），为一个展示字段顶破闸门不值得；
#: 语义上也成立 —— 数据同样出自同花顺，只是走接口而不是交割单文件。
#: 真要细分（文件导入 / 接口同步）时，给 ``PositionSource`` 加成员并同步减掉
#: constants.py 里等量的行，否则守卫会红。
FLOW_SOURCE = PositionSource.BROKER_THS.value

#: 近似重复的金额容差（相对）：手工录入常有几毛钱的手续费差
NEAR_DUP_PCT = Decimal('0.01')

_NORMALIZER = StockCodeNormalizer()


class FlowPreviewError(ValueError):
    """预览入参不合法（模式 / 区间 / 账本）。视图层转 422。"""


# ── 基础转换 ──
def _dec(value: Any) -> Decimal:
    """上游数值一律字符串，偶有空串 / 占位符 ⇒ 0（与券商解析器同口径）。"""
    text = str(value or '').strip().replace(',', '')
    if not text or text in ('-', '--', '/', '—', 'nan', 'None'):
        return Decimal('0')
    try:
        return Decimal(text)
    except (InvalidOperation, ValueError):
        return Decimal('0')


def _stock_identity(code: str) -> Tuple[str, str]:
    """上游 6 位代码 → (库内标准形态, asset_type)。

    场所固定 EXCHANGE：``queryMoneyHistory`` 只覆盖场内品种。类型判定交给
    ``StockCodeNormalizer``（可转债 / ETF / 股票的唯一真相源），不在这里手写前缀表。
    """
    normalized, _market, suggested = _NORMALIZER.normalize(code, venue=EXCHANGE)
    return (normalized or code), (suggested or 'stock')


def _iso_date(raw: Any) -> Optional[str]:
    """``yyyy-MM-dd`` → 原样；其它形态一律 None（错误行会带出原文，不猜日期）。"""
    text = str(raw or '').strip()
    try:
        return datetime.strptime(text, '%Y-%m-%d').date().isoformat()
    except ValueError:
        return None


def _fingerprint(*parts: Any) -> str:
    joined = '|'.join(str(p) for p in parts)
    return hashlib.md5(joined.encode('utf-8')).hexdigest()[:32]


def _row(
    *,
    trade_date: Optional[str],
    asset_type: str,
    symbol: str,
    name: str,
    op_type: str,
    quantity: Decimal,
    price: Decimal,
    amount: Decimal,
    fee: Decimal,
    account_name: str,
    ledger_id: int,
    import_hash: str,
    error: Optional[str] = None,
) -> Dict[str, Any]:
    """预览行（字段与 ``domains/importers`` 的预览行同构，可直接回传给 confirm）。"""
    return {
        'trade_date': trade_date or '',
        'type': asset_type,
        'symbol': symbol,
        'name': name,
        'op_type': op_type,
        'quantity': float(quantity),
        'price': float(price),
        'amount': float(amount),
        'fee': float(fee),
        'account_name': account_name,
        'ledger_id': ledger_id,
        'import_hash': import_hash,
        'source': FLOW_SOURCE,
        'is_duplicate': False,
        'error': error,
    }


def _bad_row(source: Dict[str, Any], message: str, ledger_id: int, account_name: str = '') -> Dict[str, Any]:
    """无法映射的行也要出现在预览里：**数量**能对账，「这一行被吞了」对不了账。"""
    return _row(
        trade_date=_iso_date(source.get('entryDate') or source.get('confirmDate')),
        asset_type='stock',
        symbol=str(source.get('stockCode') or source.get('fundCode') or ''),
        name=str(source.get('stockName') or source.get('fundName') or ''),
        op_type='',
        quantity=Decimal('0'),
        price=Decimal('0'),
        amount=Decimal('0'),
        fee=Decimal('0'),
        account_name=account_name,
        ledger_id=ledger_id,
        import_hash='',
        error=message,
    )


def _fill_trade_triplet(quantity: Decimal, price: Decimal, amount: Decimal) -> Tuple[Decimal, Decimal, Decimal]:
    """``数量 / 单价 / 金额`` 三者缺一时按恒等式补齐（缺两个就补不了，原样返回）。

    上游偶发只给两个字段（真机：``entryMoney`` 空串 / ``entryPrice`` 空串）。三者
    满足 ``金额 = 数量 × 单价``，所以缺哪个都能反算；不做“猜”，也不把缺项当 0 落库。
    """
    if amount <= 0 and quantity > 0 and price > 0:
        return quantity, price, (quantity * price).quantize(Decimal('0.01'))
    if price <= 0 and quantity > 0 and amount > 0:
        return quantity, (amount / quantity).quantize(Decimal('0.0001')), amount
    return quantity, price, amount


def _trade_field_problem(biz: BusinessType, quantity: Decimal, price: Decimal, amount: Decimal) -> Optional[str]:
    """成交类行的字段完整性；返回给用户看的原文（None = 可以落库）。

    判据与落库侧 ``ledger_guard.regular_field_error`` 对齐：买入 / 股份转入要数量
    与价格，卖出 / 转出要数量。区别只在于**时机**——这里在预览里就标「无法导入」，
    而不是让用户勾选提交后从回执里看到「数量必须大于 0」。
    """
    if biz not in (BusinessType.BUY, BusinessType.SELL, BusinessType.DEPOSIT, BusinessType.WITHDRAW):
        return None
    if quantity <= 0:
        hint = f'上游只给了金额 {amount:.2f}，没有成交数量与单价'
        if amount <= 0:
            hint = '上游这行的数量、单价、金额都是空的'
        return f'{hint}，落库会变成零份额成交（不扣减持仓），未生成导入行；请手工补一笔'
    if biz in (BusinessType.BUY, BusinessType.DEPOSIT) and price <= 0:
        return '上游这行没有成交单价（数量与金额也补不出来），无法计算持仓成本，未生成导入行'
    return None


# ── 映射：股票 ──
def map_stock_row(raw: Dict[str, Any], *, account_name: str, ledger_id: int, provider: str) -> Dict[str, Any]:
    """一行 ``queryMoneyHistory`` → 预览行。

    金额口径：``entryMoney`` 是**成交金额（不含费）**，``feeTotal`` 单列 —— 真机
    样本 3500 份 @0.96 = 3360.0000，与 ``entryMoney`` 分毫不差，故不做加减。

    ``entryMoney`` 为空不要当 0 记（2026-11-30 真机样本：南方原油 79 份 @1.26
    的 ``entryMoney`` 是空串）。落 0 会让这笔买入变成「零元买入」——持仓有份额、
    现金没出去，资产凭空变多；所以先按 ``数量×单价`` 补成交额，单价缺时反过来用
    ``金额÷数量`` 补单价（与基金通道同法，两者都是恒等式，不是猜）。
    """
    op_name = str(raw.get('opName') or '').strip()
    biz = STOCK_OP_MAP.get(op_name)
    if biz is None:
        return _bad_row(raw, f'上游操作名「{op_name}」未登记映射，未生成导入行', ledger_id, account_name)

    code = str(raw.get('stockCode') or '').strip()
    if not code:
        return _bad_row(raw, '上游这一行没有证券代码', ledger_id, account_name)
    symbol, asset_type = _stock_identity(code)
    trade_date = _iso_date(raw.get('entryDate'))
    if trade_date is None:
        return _bad_row(raw, f'成交日期无法解析（原文 {raw.get("entryDate")!r}）', ledger_id, account_name)

    quantity = _dec(raw.get('entryCount'))
    price = _dec(raw.get('entryPrice'))
    amount = _dec(raw.get('entryMoney'))
    fee = _dec(raw.get('feeTotal'))
    if biz in AMOUNT_ONLY_OPS:
        # 派息 / 缴税：只有金额（真机里 entryCount / entryPrice 是空串）
        quantity, price = Decimal('0'), Decimal('0')
    elif biz in (BusinessType.DEPOSIT, BusinessType.WITHDRAW):
        # 股份转入 / 转出：只有份额，没有成交金额（真机里 entryMoney = 0）
        amount, fee = Decimal('0'), Decimal('0')
    else:
        quantity, price, amount = _fill_trade_triplet(quantity, price, amount)

    # 成交类字段缺到无法落库的行，在**预览**就标出来：落库校验（数量>0）
    # 只会在提交时拒绝，用户却以为「新增」可以导，白勾一遍。
    problem = _trade_field_problem(biz, quantity, price, amount)
    if problem:
        return _bad_row(raw, problem, ledger_id, account_name)

    fp = _fingerprint(provider, account_name, trade_date, symbol, biz.code, quantity, amount, fee)
    return _row(
        trade_date=trade_date,
        asset_type=asset_type,
        symbol=symbol,
        name=str(raw.get('stockName') or ''),
        op_type=biz.code,
        quantity=quantity,
        price=price,
        amount=amount,
        fee=fee,
        account_name=account_name,
        ledger_id=ledger_id,
        import_hash=fp,
    )


# ── 映射：基金 ──
def map_fund_row(row: Dict[str, Any], *, account_name: str, ledger_id: int, provider: str) -> Dict[str, Any]:
    """一行基金流水（已按 ``columns`` 折成 dict）→ 预览行。

    基金流水没有价格列，价格按 ``transAmount / transCount`` 反算：真机样本
    申购 3000.00 元 / 3591.52 份 = 0.8353（当日确认净值）。份额为 0 的行
    （现价分红）价格只能是 0，与 ``AMOUNT_ONLY_OPS`` 同处理。
    """
    op_name = str(row.get('opName') or '').strip()
    biz = FUND_OP_MAP.get(op_name)
    if biz is None:
        return _bad_row(row, f'上游操作名「{op_name}」未登记映射，未生成导入行', ledger_id, account_name)

    code = str(row.get('fundCode') or '').strip()
    if not code:
        return _bad_row(row, '上游这一行没有基金代码', ledger_id, account_name)
    trade_date = _iso_date(row.get('confirmDate'))
    if trade_date is None:
        return _bad_row(row, f'确认日期无法解析（原文 {row.get("confirmDate")!r}）', ledger_id, account_name)

    amount = _dec(row.get('transAmount'))
    quantity = _dec(row.get('transCount'))
    price = Decimal('0')
    if quantity > 0 and amount > 0:
        price = (amount / quantity).quantize(Decimal('0.0001'))
    if biz in AMOUNT_ONLY_OPS:
        quantity, price = Decimal('0'), Decimal('0')

    fp = _fingerprint(provider, account_name, trade_date, code, biz.code, quantity, amount, Decimal('0'))
    return _row(
        trade_date=trade_date,
        asset_type='fund',
        symbol=code,  # 场外基金：裸 6 位码（core/venues 约定）
        name=str(row.get('fundName') or ''),
        op_type=biz.code,
        quantity=quantity,
        price=price,
        amount=amount,
        fee=Decimal('0'),
        account_name=account_name,
        ledger_id=ledger_id,
        import_hash=fp,
    )


# ── 拉取 ──
def _stock_args(page: int, count: int, account: Dict[str, Any], start: str, end: str) -> Dict[str, str]:
    args = {key: '' for key in STOCK_FLOW_KEYS}
    args.update({'page': str(page), 'count': str(count), 'startDate': start, 'endDate': end})
    args[account['param']] = account['id']
    return args


def fetch_stock_rows(transport: Any, token: str, account: Dict[str, Any], start: str, end: str) -> List[Dict[str, Any]]:
    """翻完全部页；``maxPage`` 是上游自己给的页数，不用「空页」猜终点。"""
    rows: List[Dict[str, Any]] = []
    page, max_page = 1, 1
    while page <= max_page and page <= MAX_PAGES:
        args = _stock_args(page, 200, account, start, end)
        text = transport.call_tool(MONEY_TOOL, args, token=token, capability='flow_sync')
        payload = _parse_json_result(text, 'tzzb', '股票流水')
        max_page = int(payload.get('maxPage') or 1)
        batch = payload.get('list')
        if not isinstance(batch, list):
            break
        rows.extend(item for item in batch if isinstance(item, dict))
        page += 1
    if page > MAX_PAGES + 1:
        logger.warning('股票流水超过 {} 页，本次只取了前 {} 页（请缩小日期区间重试）', MAX_PAGES, MAX_PAGES)
    return rows


def fetch_fund_rows(transport: Any, token: str, account: Dict[str, Any], months: List[str]) -> List[Dict[str, Any]]:
    """基金流水是列式表：把 ``columns`` 与 ``rows`` 折成 dict 列表。"""
    args = {'monthList': ','.join(months), 'fundId': '', 'custId': ''}
    args[account['param']] = account['id']
    text = transport.call_tool(FUND_FLOW_TOOL, args, token=token, capability='flow_sync')
    payload = _parse_json_result(text, 'tzzb', '基金流水')
    blocks = payload.get('data')
    if not isinstance(blocks, list):
        return []
    rows: List[Dict[str, Any]] = []
    for block in blocks:
        table = (block or {}).get('list') or {}
        columns = table.get('columns') or []
        for raw in table.get('rows') or []:
            if isinstance(raw, list) and len(raw) == len(columns):
                rows.append(dict(zip(columns, raw)))
    return rows


# ── 幂等：指纹占位 + 近似重复 ──
def assign_hashes(rows: List[Dict[str, Any]]) -> None:
    """同指纹行**折叠为一条**（就地删重复），避免同一笔在账本里写两遍。

    2026-11-30 P0：旧版给同指纹第 2/3 条加 ``#2`` / ``#3`` 后缀，假定它们是分笔
    成交；真机入库后本地账本出现 ``fp`` + ``fp#2`` 成对记录（ledger 12 的
    5014/5015、4419/4421、4897/4899），证明那只是上游重复行。既然指纹已包含
    日期 / 代码 / 方向 / 数量 / 金额 / 费用，就没有字段能区分两笔，不能放行。
    """
    seen: set[str] = set()
    kept: List[Dict[str, Any]] = []
    for row in rows:
        fp = row.get('import_hash') or ''
        if not fp or row.get('error'):
            kept.append(row)
            continue
        if fp in seen:
            logger.warning('上游返回完全同形的流水（指纹 {}），已折叠为一条以避免重复记账', fp)
            continue
        seen.add(fp)
        kept.append(row)
    rows[:] = kept


def _local_hashes(db: Session, ledger_id: int, hashes: List[str]) -> set:
    """本地**该账本**已占用的 import_hash。

    必须带 ``ledger_id`` 过滤：``uq_txn_import_hash`` 的唯一键是
    ``(ledger_id, import_hash)``，跨账本命中会把「另一个账本早就导过同一笔」
    误判成本账本已导过 —— 新账本的第一笔流水就此被静默吞掉。真机实测过这个形态
    （同一账户同步到两个账本时，第二个账本一条也进不来）。
    """
    from app.domains.transactions.models import Transaction  # noqa: PLC0415 - 避免循环导入

    existing: set = set()
    for start in range(0, len(hashes), 400):  # SQLite 变量上限 999
        chunk = hashes[start : start + 400]
        existing.update(
            h
            for (h,) in db.query(Transaction.import_hash)
            .filter(Transaction.ledger_id == ledger_id, Transaction.import_hash.in_(chunk))
            .all()
            if h
        )
    return existing


def _near_local_index(db: Session, ledger_id: int) -> Dict[Tuple[str, str, str], List[Tuple[Decimal, int]]]:
    """本地该账本已有流水的 (代码, 日期, 类型) 索引 → [(金额元, 流水 id)]。

    只用来判「这笔本地是不是已经手工录过」，不参与任何写入决策 —— 所以容忍
    ``symbol_norm`` 为空（历史行）而用 ``symbol`` 原文做键。

    **日期必须走 ``effective_day_expr``（COALESCE(trade_date, confirm_date)）**：
    历史导入只填了确认日、``trade_date`` 是 NULL（真实库账本 12 有 1,465 笔）。
    早先这里直接取 ``trade_date``，NULL 变成字符串 ``'None'``，与上游行的真实日期
    永远对不上 ⇒ 同一笔交易被 2026-11-30 的流水同步又写了一遍，持仓成倍虚高。
    """
    from app.domains.transactions.dates import effective_day_expr  # noqa: PLC0415
    from app.domains.transactions.models import Transaction  # noqa: PLC0415

    index: Dict[Tuple[str, str, str], List[Tuple[Decimal, int]]] = {}
    query = db.query(Transaction.symbol, effective_day_expr(), Transaction.txn_type, Transaction.amount, Transaction.id)
    for symbol, day_value, txn_type, amount, txn_id in query.filter(Transaction.ledger_id == ledger_id).all():
        day = str(day_value or '')[:10]
        key = (str(symbol or ''), day, str(txn_type or ''))
        index.setdefault(key, []).append((Decimal(int(amount or 0)) / Decimal('100'), txn_id))
    return index


def _is_near_duplicate(row: Dict[str, Any], index: Dict[Tuple[str, str, str], List[Tuple[Decimal, int]]]) -> bool:
    candidates = index.get((row['symbol'], row['trade_date'], row['op_type']))
    if not candidates:
        return False
    amount = Decimal(str(row.get('amount') or 0))
    for local_amount, _txn_id in candidates:
        base = max(abs(local_amount), abs(amount), Decimal('1'))
        if abs(local_amount - amount) / base <= NEAR_DUP_PCT:
            return True
    return False


def mark_duplicates(db: Session, ledger_id: int, rows: List[Dict[str, Any]]) -> None:
    """就地打 ``is_duplicate``：指纹命中（同一次同步重跑）或本地已有近似流水。"""
    hashes = [r['import_hash'] for r in rows if r.get('import_hash')]
    existing = _local_hashes(db, ledger_id, hashes)
    index: Optional[Dict[Tuple[str, str, str], List[Tuple[Decimal, int]]]] = None
    for row in rows:
        if row.get('error'):
            continue
        if row['import_hash'] in existing:
            row['is_duplicate'] = True
            continue
        if index is None:  # 只在确实需要比对时才把本地流水读进内存
            index = _near_local_index(db, ledger_id)
        row['is_duplicate'] = _is_near_duplicate(row, index)


# ── 期初建仓 ──
def opening_rows(
    holdings: List[Dict[str, Any]], *, account_name: str, ledger_id: int, as_of: str, provider: str
) -> List[Dict[str, Any]]:
    """上游持仓 → 期初建仓行（每只一笔 ``deposit``）。

    为什么是 ``deposit`` 而不是 ``buy``：这笔持仓不是今天买的，用 ``buy`` 会凭空
    生成一笔当日现金流出，扭曲资金流与 XIRR 的现金流时点。``deposit`` 只记账
    「这些份额和成本在此刻已在我账上」，日期取对账基准日。
    """
    rows: List[Dict[str, Any]] = []
    for item in holdings:
        code = str(item.get('code') or '').strip()
        quantity = _dec(item.get('quantity'))
        cost = _dec(item.get('costPrice'))
        if not code or quantity <= 0:
            continue
        symbol, asset_type = _stock_identity(code)
        amount = (quantity * cost).quantize(Decimal('0.01'))
        fp = _fingerprint(provider, account_name, 'opening', symbol, quantity, cost)
        error = None if cost > 0 else '成本价为 0，无法作为期初建仓（请手工录入该持仓）'
        rows.append(
            _row(
                trade_date=as_of,
                asset_type=asset_type,
                symbol=symbol,
                name=str(item.get('name') or ''),
                op_type=BusinessType.DEPOSIT.code,
                quantity=quantity,
                price=cost,
                amount=amount,
                fee=Decimal('0'),
                account_name=account_name,
                ledger_id=ledger_id,
                import_hash=fp,
                error=error,
            )
        )
    return rows


# ── 入口 ──
def _counts(rows: List[Dict[str, Any]]) -> Dict[str, int]:
    errors = sum(1 for r in rows if r.get('error'))
    duplicates = sum(1 for r in rows if r.get('is_duplicate') and not r.get('error'))
    return {
        'total': len(rows),
        'new': len(rows) - errors - duplicates,
        'duplicate': duplicates,
        'error': errors,
    }


def _fetch_holdings(transport: Any, token: str, account: Dict[str, Any]) -> List[Dict[str, Any]]:
    """拉该账户的上游持仓（期初建仓的数据源，与对账用同一套解析）。"""
    from app.services.mcp.sync_flow import (  # noqa: PLC0415
        SYNC_TOOLS,
        _parse_holdings,
        build_tool_args,
        tool_for_accounts,
    )

    tool = tool_for_accounts([account])
    args = build_tool_args(tool, [account])
    text = transport.call_tool(tool, args, token=token, capability='flow_opening')
    payload = _parse_json_result(text, 'tzzb', '持仓')
    if SYNC_TOOLS[tool][0] == 'stock':
        _reasons, _summary, items = _parse_holdings(
            payload,
            list_key='holdings',
            code_key='stockCode',
            name_key='stockName',
            summary_keys=('totalAsset', 'totalMarketValue'),
            what='持仓',
        )
    else:
        _reasons, _summary, items = _parse_holdings(
            payload,
            list_key='funds',
            code_key='fundCode',
            name_key='fundName',
            summary_keys=('totalAsset',),
            what='基金持仓',
        )
    return items


def preview_flows(
    provider: str,
    user_id: int,
    *,
    account: Dict[str, Any],
    ledger_id: int,
    mode: str = MODE_HISTORY,
    as_of: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> Dict[str, Any]:
    """预览入口：拉上游 → 映射 → 打重复标记，**不写任何东西**。

    ``account`` 形如 ``{'group', 'id', 'name', 'param'}``（账户发现的结果原样传回）。
    ``mode='history'`` 拉成交流水；``mode='opening'`` 拿上游持仓生成期初建仓行。
    返回 ``{mode, provider, account, ledger, as_of, counts, rows}``。
    """
    from app.core.database import user_session  # noqa: PLC0415
    from app.domains.ledgers.models import Ledger  # noqa: PLC0415

    if mode not in MODES:
        raise FlowPreviewError(f'未知模式 {mode!r}：只支持 {"/".join(MODES)}')
    group = str(account.get('group') or '')
    account_id = str(account.get('id') or '')
    if not group or not account_id:
        raise FlowPreviewError('缺少账户（group + id）')
    if not account.get('param'):
        # 工具参数名由组唯一决定（`core/venues` 之外的第二个映射，真源在 sync_flow）：
        # 前端只需回传 group/id，参数名不让它自己拼。
        from app.services.mcp.sync_flow import ACCOUNT_GROUPS  # noqa: PLC0415

        account = dict(account, param=ACCOUNT_GROUPS.get(group, ('', ''))[1])
    if not account['param']:
        raise FlowPreviewError(f'未知账户类型 {group!r}')

    with user_session() as db:
        from app.domains.users.models import User  # noqa: PLC0415

        user = db.get(User, user_id)
        if user is None or not user.family_id:
            raise FlowPreviewError('当前账号没有家庭归属，无法确定落点账本')
        # 必须带 family 条件：账本 id 是可枚举的，只按 id 取会让「写进别人账本」这条
        # 越权路径从预览一路通到落库（`commit_flows` 里有第二道校验，但第一道不能缺）。
        ledger = db.query(Ledger).filter(Ledger.id == ledger_id, Ledger.family_id == user.family_id).first()
        if ledger is None:
            raise FlowPreviewError('目标账本不存在或不属于当前账号')
        ledger_name = ledger.name
    # 落库行的 ``account_name`` 是**上游账户名**（「股票账户」/「招商证券」），不是账本名：
    # 账本是本地容器，账户是数据的出处，两栏混填之后「这个账户在本地哪个账本」反而查不出来。
    account_name = str(account.get('name') or '') or ledger_name

    transport, token = _transport_for(provider, user_id)
    as_of = as_of or today_shanghai().isoformat()

    if mode == MODE_OPENING:
        holdings = _fetch_holdings(transport, token, account)
        rows = opening_rows(holdings, account_name=account_name, ledger_id=ledger_id, as_of=as_of, provider=provider)
    elif group in ('fund_id', 'cust_id'):
        months = _month_list(start, end, as_of)
        raw = fetch_fund_rows(transport, token, account, months)
        rows = [map_fund_row(r, account_name=account_name, ledger_id=ledger_id, provider=provider) for r in raw]
    else:
        start_day, end_day = _stock_range(start, end, as_of)
        raw = fetch_stock_rows(transport, token, account, start_day, end_day)
        rows = [map_stock_row(r, account_name=account_name, ledger_id=ledger_id, provider=provider) for r in raw]

    assign_hashes(rows)
    with user_session() as db:
        mark_duplicates(db, ledger_id, rows)

    return {
        'mode': mode,
        'provider': provider,
        'account': account,
        'ledger': {'id': ledger_id, 'name': ledger_name},
        'as_of': as_of,
        'counts': _counts(rows),
        'rows': rows,
    }


#: 提交前「库里已有同一笔」的金额容差（元）：金额精确到分，1 分内视为同一笔。
_DUP_AMOUNT_TOLERANCE = Decimal('0.01')


def _mark_already_recorded(ledger_ids: set, rows: List[Dict[str, Any]]) -> int:
    """把「库里已经有同一笔」的行标成 ``is_duplicate``，返回标记行数。

    WHY 预览判过还要再判一次：预览行是客户端回传的，账本/日期都可能被改过，也可能
    隔几天才点提交；而历史导入的行 ``trade_date`` 是 NULL、指纹也来自另一套公式，
    只有「有效日 + 标的 + 方向 + 金额」才认得出它们是同一笔。

    同一笔本地流水只能抵一次：命中后从候选里摘掉，免得两笔同额上游行被同一行吞掉。
    """
    from app.core.database import user_session  # noqa: PLC0415
    from app.domains.transactions.dates import effective_day_expr  # noqa: PLC0415
    from app.domains.transactions.models import Transaction  # noqa: PLC0415

    with user_session() as db:
        index: Dict[Tuple[str, str, str], List[Decimal]] = {}
        query = db.query(Transaction.symbol, effective_day_expr(), Transaction.txn_type, Transaction.amount)
        for symbol, day_value, txn_type, amount in query.filter(Transaction.ledger_id.in_(ledger_ids)).all():
            key = (str(symbol or ''), str(day_value or '')[:10], str(txn_type or ''))
            index.setdefault(key, []).append(Decimal(int(amount or 0)) / Decimal('100'))

    marked = 0
    for row in rows:
        if row.get('error') or row.get('keep_duplicate'):
            continue
        key = (row['symbol'], str(row.get('trade_date') or '')[:10], str(row.get('op_type') or ''))
        candidates = index.get(key)
        if not candidates:
            continue
        amount = Decimal(str(row.get('amount') or 0))
        for candidate in candidates:
            if abs(candidate - amount) <= _DUP_AMOUNT_TOLERANCE:
                candidates.remove(candidate)
                row['is_duplicate'] = True
                marked += 1
                break
    return marked


def commit_flows(rows: List[Dict[str, Any]], family_id: int) -> Dict[str, Any]:
    """落库入口：逐行校验账本归属，再交给既有的导入编排（不另写一份写库逻辑）。

    为什么一定要校验 ``ledger_id``：预览行是**客户端回传**的，用户可以改。不校验
    就等于「谁能调这个接口，谁就能往任意家庭的账本里塞流水」——这是权限边界，
    不是数据校验。``commit_import_rows`` 只按 family 过滤补录，不校验行归属。
    """
    from app.core.database import user_session  # noqa: PLC0415
    from app.domains.ledgers.models import Ledger  # noqa: PLC0415
    from app.services.importer.import_entry import commit_import_rows  # noqa: PLC0415

    ledger_ids = {int(row.get('ledger_id') or 0) for row in rows}
    if 0 in ledger_ids:
        raise FlowPreviewError('有流水行缺少目标账本（ledger_id）')

    # P0 兜底：客户端回传的行可能被改过（比如手工加回 #2），同一批里同账本同
    # 指纹只能出现一次；否则编排层的 hash 去重会把它当成两笔不同记录放行。
    keys = [(int(row['ledger_id']), str(row['import_hash'])) for row in rows if row.get('import_hash')]
    if len(keys) != len(set(keys)):
        raise FlowPreviewError('提交中出现重复指纹的流水，已拒绝写入（防止同一笔记两遍）')

    with user_session() as db:
        owned = {
            ledger_id
            for (ledger_id,) in db.query(Ledger.id).filter(Ledger.id.in_(ledger_ids), Ledger.family_id == family_id)
        }
    if ledger_ids - owned:
        raise FlowPreviewError('目标账本不属于当前账户，已拒绝写入')
    # 最后一道闸：库里已有的同一笔（含历史导入的无日期行）直接标重复，不再写第二遍
    _mark_already_recorded(ledger_ids, rows)
    result = commit_import_rows(rows, family_id)
    _mark_source(rows, ledger_ids)
    return result


def _mark_source(rows: List[Dict[str, Any]], ledger_ids: set) -> None:
    """落库后补打来源标记。

    为什么不靠导入链路透传 ``source``：``_build_import_data`` 在
    ``services/importer/orchestrator_parse.py``（体量守卫冻结在 553 行，只减不增），
    为这一个字段要净腾出 18 行。而来源标记只是「这条流水从哪来」，**不影响任何
    金额 / 份额 / 成本**，用一条按幂等键圈定的 UPDATE 更局部，也不会波及所有
    既有导入路径（那边的 ``source`` 值域从未被校验过，实测有 ``'ths'`` 这种
    不在枚举里的脏值）。

    圈定判据用 ``import_hash``（本次预览行自己算的，唯一键与账本绑定），
    同时兼容 ``:keep`` 后缀行，避免「勾了保留但没打上来源」。
    """
    from app.core.database import user_session  # noqa: PLC0415
    from app.domains.transactions.models import Transaction  # noqa: PLC0415
    from app.services.importer.orchestrator_commit import KEEP_HASH_SUFFIX  # noqa: PLC0415

    hashes = [str(r['import_hash']) for r in rows if r.get('import_hash') and not r.get('error')]
    if not hashes:
        return
    targets = hashes + [h + KEEP_HASH_SUFFIX for h in hashes]
    with user_session() as db:
        db.query(Transaction).filter(
            Transaction.ledger_id.in_(ledger_ids),
            Transaction.import_hash.in_(targets),
        ).update({'source': FLOW_SOURCE}, synchronize_session=False)
        db.commit()


def _stock_range(start: Optional[str], end: Optional[str], as_of: str) -> Tuple[str, str]:
    """股票流水要 yyyyMMdd；缺省取「近一年」——上游一年约 500 行，一屏能看完。"""
    end_day = start_or_end(end, as_of)
    start_day = start_or_end(start, f'{int(end_day[:4]) - 1}{end_day[4:]}')
    return start_day.replace('-', ''), end_day.replace('-', '')


def start_or_end(value: Optional[str], fallback: str) -> str:
    """把 ``yyyy-MM-dd`` / ``yyyyMMdd`` 归一成 ``yyyy-MM-dd``（非法回退 fallback）。"""
    if not value:
        return fallback
    text = str(value).strip()
    for fmt in ('%Y-%m-%d', '%Y%m%d'):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return fallback


def _month_list(start: Optional[str], end: Optional[str], as_of: str) -> List[str]:
    """区间 → 月份列表（上游一次最多吃 12 个月；跨年也只按实际月份数给）。"""
    end_day = start_or_end(end, as_of)
    start_day = start_or_end(start, f'{int(end_day[:4]) - 1}{end_day[5:]}')
    year, month = int(start_day[:4]), int(start_day[5:7])
    last = (int(end_day[:4]), int(end_day[5:7]))
    months: List[str] = []
    while (year, month) <= last and len(months) < 12:
        months.append(f'{year:04d}-{month:02d}')
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


__all__ = [
    'FUND_OP_MAP',
    'MODES',
    'MODE_HISTORY',
    'MODE_OPENING',
    'STOCK_OP_MAP',
    'FlowPreviewError',
    'assign_hashes',
    'commit_flows',
    'fetch_fund_rows',
    'fetch_stock_rows',
    'map_fund_row',
    'map_stock_row',
    'mark_duplicates',
    'opening_rows',
    'preview_flows',
]
