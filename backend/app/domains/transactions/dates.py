# -*- coding: utf-8 -*-
"""流水「有效日」的唯一口径：排序、筛选、写入补全都从这里取。

## 为什么需要一层

`transactions` 有两列日期，**语义不同、可空性不同**：

- ``trade_date``（DateTime）—— 下单日，用户/文件给的业务事实；
- ``confirm_date``（Date）—— 确认日，份额真正登记的那天（基金 T+1）。

历史导入只填确认日（真实库 1,930 笔里 1,491 笔 ``trade_date`` 为 NULL），于是
「这笔账算哪天」必须有一个**兜底口径**。此前这个口径被实现了 4 遍，且互相不一致：

| 场景 | 旧实现 | 后果 |
|---|---|---|
| 列表排序（#2171 / #2712） | ``COALESCE(trade_date, confirm_date)`` | 正确 |
| 时间范围筛选 | 裸 ``trade_date >= start`` | **把只有确认日的行整批漏掉**（近 30 天实测少 28/61 笔） |
| 持仓份额累加 | 裸 ``ORDER BY trade_date, id`` | NULL 排最前 ⇒ 顺序退化成 id 顺序（当前结果恰好等价，见下） |
| 区间上界 ``<= end`` | 与 Date 类型的列比较 | 当天带时分秒的行（``2026-01-20 00:00:00``）被漏掉 |

同一个语义四处实现、其中三处错，正是「两份实现必然分叉」的教科书案例。本模块把它收成
**一个表达式 + 两个函数**，任何读写路径都不再自己拼 SQL。

## 为什么排序统一到有效日

份额推导（``derive_state_from_txns``）是纯求和，**对顺序不敏感**——所以这不是在修某个
数值错误，而是消除一个**脆弱前提**：现在的正确性依赖「插入顺序恰好等于时间顺序」
（真实库 181 个持仓符合，0 个不符，因为券商导出本身按时间排序）。一旦补录一笔历史流水，
id 顺序与时间顺序立刻脱钩；等哪天推导里出现「先卖后买要截断到 0」这类状态化逻辑，
错误就会静默出现。排序与判定用同一个键，是让这个前提**不再需要**。

## Nullable 到底怎么办

``trade_date`` 列保持可空（存量 1,491 笔不改一个字节——把 ``confirm_date`` 回填成
``trade_date`` 会伪造一个差 1~2 天的交易日，那是**新增错误记录**）。写入侧不再拿确认日
伪造交易日：**有确认日、缺交易日**时保留 NULL（对账表格里叫「交易日期」的那一列必须
真的是交易日，而不是确认日换了个列名）；读取侧由本模块的 ``COALESCE`` 兜住这类
「只有确认日」的历史流水。这条口径对存量与新写入一视同仁，才不需要动存量数据。

但**两侧都缺**时仍落今天（东八区业务日），不能留 NULL：``COALESCE(NULL, NULL)`` 还是
NULL，这类行会被所有日期窗口统计与范围筛选静默漏掉（#3396 CI 实测：手工建仓不带日期
⇒ ``get_trading_behavior`` 统计到 0 笔）。「无日期行不再新增」仍是硬约束。
"""

from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy import String, and_, cast, func, or_
from sqlalchemy.orm import Query

from app.core.time_utils import today_shanghai
from app.domains.transactions.models import Transaction


def effective_day_expr():
    """「这笔账算哪天」的 SQL 表达式：``COALESCE(trade_date, confirm_date)``。

    **为什么转文本再合并**：两列类型不同（``trade_date`` 是 DateTime / ``confirm_date``
    是 Date），SQLite 对 ``CAST('2025-06-20' AS DATETIME)`` 走 NUMERIC 亲和性，把日期当
    「以年份开头的数字」（→ 2025.0），数字恒排于文本之前，「只有确认日」的行会被整批甩到
    最前（开发实测踩到）。转文本后两边都是 ISO 形式（``YYYY-MM-DD[ HH:MM:SS]``），
    字典序即时间序，跨 SQLite / Postgres 一致。

    同一口径也用于筛选（见 :func:`filter_by_effective_range`）——**排序键与筛选键必须
    是同一个值**，否则「列表里看得见、筛出来却看不见」这类自相矛盾永远查不完。
    """
    return func.coalesce(
        cast(Transaction.trade_date, String),
        cast(Transaction.confirm_date, String),
    )


def order_by_effective_day(query: Query, *, descending: bool = True) -> Query:
    """按有效日排序，并列用 ``id`` 兜底（同一天多笔必须有确定顺序，否则翻页会重复/漏行）。

    历史判据（#2171 / #2712 定稿，迁移自 ``transaction_service``）：

    - **WHY 不是 ``created_at``**：那是写入时间。批量导入的历史流水会让整张表退化成
      「导入批次顺序」，真机实测 ``SZ000638`` 的 24 笔排出来是
      ``2023-02-03 → 2023-02-15 → 2023-02-07 → 2023-03-16 → …``（同一批 ``created_at``
      挤在毫秒内、并列区间顺序未定义），用户看到的就是「乱序」。
    - **WHY 不是 ``confirm_date`` 单列**：反过来也有只有交易日的行（基金确认日待定），
      单列排序会把它们整批沉底——屏幕上印的是「交易日优先、确认日兜底」的那个日期，
      排序键必须与展示值一致。
    - **WHY ``id`` 兜底**：同一天多笔的 ``created_at`` 常精确到同一微秒，没有它翻页会在
      并列区间里重复或漏行。

    ``descending=False`` 给「按时间正序累加」的写路径用（持仓重算 / 修复工具），
    唯一目的是让它们与读侧共用同一个键，不再各写一份 ``ORDER BY trade_date``。
    """
    key = effective_day_expr()
    if descending:
        return query.order_by(key.desc(), Transaction.id.desc())
    return query.order_by(key.asc(), Transaction.id.asc())


def as_day(value) -> Optional[date]:
    """把任意入参（date / datetime / ``YYYY-MM-DD`` 字符串 / 空值）归一成 date。

    公开为 ``as_day`` 的动机（#3396）：导入预览回传的可空日期与编辑弹窗的日期补丁
    都需要「解析不出就保持 None（缺失态）」的同一把尺子，此前 ``_parse_row_date``
    与 ``filter_by_effective_range`` 各养了一份。
    """
    if value is None or value == '':
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def filter_by_effective_range(query: Query, start=None, end=None) -> Query:
    """按有效日筛选 ``[start, end]``（**闭区间**，两端含当天）。

    WHY 半开区间：有效日表达式是文本，而 ``trade_date`` 带时分秒
    （真实库 159 笔形如 ``2026-01-20 00:00:00.000000``）。用 ``expr <= '2026-01-20'``
    做上界会把当天 00:00:00 的行**排除**——用户选了「到 1 月 20 日」，20 号那天的账却
    不显示。改成 ``expr < '2026-01-21'``，两种存量形态（``YYYY-MM-DD`` /
    ``YYYY-MM-DD HH:MM:SS``）都命中。

    起止解析不出来时**忽略该端**（保持旧行为：不因一个坏参数把整张表筛空，也不 500）。
    """
    start_day, end_day = as_day(start), as_day(end)
    key = effective_day_expr()
    if start_day is not None:
        query = query.filter(key >= start_day.isoformat())
    if end_day is not None:
        query = query.filter(key < (end_day + timedelta(days=1)).isoformat())
    return query


def confirm_day_expr():
    """「这笔账**归属**哪天」的 SQL 表达式：``COALESCE(confirm_date, trade_date)``。

    与 :func:`effective_day_expr` 是**两个方向相反的口径，不能互换**：

    - 展示 / 排序 / 列表筛选（:func:`effective_day_expr`）：**trade_date 优先**——
      用户视角「这笔账是哪天发生的」；
    - 份额登记 / 现金流归属（本函数）：**confirm_date 优先**——基金份额在确认日
      （T+1）才真实变动，快照与现金流锚点都按确认日切分（#3451 / #3452 定下的
      「确认日缺失回退交易日」口径的 SQL 版，与 ``analytics.behavior._txn_date``
      同语义）。渠道导入的流水普遍只有 ``trade_date``，若 SQL 窗口只比
      ``confirm_date``，NULL 恒假，这类流水会被整批丢出候选集——Python 侧再怎么
      兜底都轮不到执行（#3453 普查结论）。

    转文本合并的原因同 :func:`effective_day_expr`（两列类型不同，SQLite 的 NUMERIC
    亲和性会把日期当数字），字典序即时间序，跨 SQLite / Postgres 一致。
    """
    return func.coalesce(
        cast(Transaction.confirm_date, String),
        cast(Transaction.trade_date, String),
    )


def filter_by_confirm_range(query: Query, start=None, end=None) -> Query:
    """按归属日（confirm_date 优先、trade_date 兜底）筛选 ``[start, end]`` 闭区间。

    半开上界的推导见 :func:`filter_by_effective_range`（``trade_date`` 是 DateTime
    可能带时分秒，``expr <= '当天'`` 会把当天带时间的行排除，改 ``< 次日``）。
    """
    start_day, end_day = as_day(start), as_day(end)
    key = confirm_day_expr()
    if start_day is not None:
        query = query.filter(key >= start_day.isoformat())
    if end_day is not None:
        query = query.filter(key < (end_day + timedelta(days=1)).isoformat())
    return query


def confirm_day_matches(day):
    """SQL 判定「这笔流水的归属日 == ``day``」，供判重键用。

    ``confirm_date`` 相等，或 ``confirm_date`` 缺失时 ``trade_date`` 落在该日内
    （半开区间；``trade_date`` 是 DateTime，等值比较会漏掉带时分秒的行）。
    两列**都有**的行只认 confirm_date：归属口径下确认日是权威值（与锚点切分一致）。
    """
    d = as_day(day)
    if d is None:
        return and_(Transaction.confirm_date.is_(None), Transaction.trade_date.is_(None))
    return or_(
        Transaction.confirm_date == d,
        and_(
            Transaction.confirm_date.is_(None),
            Transaction.trade_date >= d,
            Transaction.trade_date < d + timedelta(days=1),
        ),
    )


def resolve_trade_date(trade_date, confirm_date=None):
    """归一化交易日：**绝不拿 ``confirm_date`` 冒充 T 日**，但也不留真·空日期。

    交易日（T 日）和确认日（基金 T+1/ T+2）是两个不同事实；对账表格的「交易日期」列
    必须显示真正的 T 日。以前这里缺交易日就拿确认日顶上，库里从此分不出「同一天成交」
    与「T+1 确认」，用户拿交割单逐笔核对时看到的日期永远是确认日。

    三级口径：

    1. 给了 ``trade_date`` ⇒ 原样保留；
    2. 只给 ``confirm_date`` ⇒ 返回 ``None``。此时**已知** T ≠ 确认日，写确认日就是
       把差 1~2 天的偏差固化成错误记录；读取侧 ``COALESCE`` 会兜住这类「只有确认日」行；
    3. 两个都没有 ⇒ 今天（东八区业务日）。这是手工建仓 / API 的默认假设：当场记账，
       交易日即当天。**不能返回 ``None``**——``COALESCE(NULL, NULL)`` 仍为 NULL，
       这类行会被所有日期窗口统计与范围筛选静默漏掉（#3396 CI 实测）。
    """
    if trade_date is not None and trade_date != '':
        return trade_date
    if confirm_date is not None and confirm_date != '':
        return None
    return today_shanghai()


def txn_day(txn) -> Optional[date]:
    """单条流水的**归属日**（Python 版）：``confirm_date`` 优先、``trade_date`` 兜底。

    与 :func:`confirm_day_expr` 同序——问的是「份额哪天真正变动」，而不是「用户看到
    的是哪天」。这条语义曾被实现了五份（``analytics.behavior._txn_date`` /
    ``analytics.cleared_cycles._txn_date`` / ``analytics.trading_behavior._txn_date`` /
    ``position_write_support._txn_effective_date`` / ``reconciliation_theory.txn_date``），
    现已全部改为调用本函数。**别再加第六份**。

    接受两种流水表示（历史包袱）：
    - ORM 对象（或同形态 duck-type 对象）：读 ``confirm_date`` / ``trade_date`` 属性；
    - ``dict``：读同名键（``reconciliation_theory`` 的理论值核对按字典传流水）。

    只认 date / datetime —— **字符串不解析**。调用方拿到的是 ORM 列或已解析的值；
    真要解析字符串用 :func:`as_day`（它容错、会返回 None）。两者别混用：`as_day`
    对 ``''`` 与垃圾串返回 None，而本函数对它们同样返回 None，但**不做格式猜测**。

    两列都缺 ⇒ ``None``：时间线上无处安放，由调用方决定「跳过」还是「告警」——
    **不得**回落到今天，那会把历史流水伪装成今天的交易。
    """
    if isinstance(txn, dict):
        d = txn.get('confirm_date')
        if d is None:
            d = txn.get('trade_date')
    else:
        d = getattr(txn, 'confirm_date', None)
        if d is None:
            d = getattr(txn, 'trade_date', None)
    if isinstance(d, datetime):
        return d.date()
    return d if isinstance(d, date) else None


def preview_row_day(row) -> Optional[date]:
    """**预览行**（``dict``，日期常是字符串）的有效日：确认日优先、申请日兜底。

    与 :func:`txn_day` 同序，差别只在输入形态：预览行来自 JSON / 表单，先走
    :func:`as_day` 解析；``txn_day`` 只认 ``date`` / ``datetime`` 对象、不做格式猜测。
    两列优先级必须与归属口径一致，否则「判重用的日期」与「落库后的归属日」会错位，
    同一天的两笔既能躲过判重、又算进两天（``importer.batch_duplicate`` /
    ``near_duplicate`` 曾各写一份，2026-12 收在此处）。
    """
    return as_day(row.get('confirm_date')) or as_day(row.get('trade_date'))


def earliest_confirm_day(db, family_id: int) -> Optional[str]:
    """本家庭最早一笔流水的**确认日**（ISO 字符串），「缺省全期」类统计的起点。

    为什么用 ``confirm_date`` 而不是 ``trade_date``：真实库 1927 笔里 1211 笔
    ``trade_date`` 为空（历史导入只落确认日），拿它求最小值会把起点推到「第一笔
    有交易日的流水」，区间凭空少一段；``confirm_date`` 100% 填充，且盈亏引擎本身
    就按确认日结算。

    这条查询曾在 ``ai_recognizer/tools``、``analytics/benchmark_comparison``、
    ``analytics/trading_behavior`` 各写一遍（三处逐字相同）。收在这里的理由与
    :func:`confirm_day_expr` 相同：**归属日只有一个口径**，求边界也得用它。
    """
    earliest = db.query(func.min(Transaction.confirm_date)).filter(Transaction.family_id == family_id).scalar()
    return earliest.isoformat() if earliest else None


def patch_txn_dates(txn, data: dict) -> bool:
    """编辑弹窗的日期补丁：按键应用 ``trade_date`` / ``confirm_date`` 并做终值守卫。

    确认日编辑入口（确认日可修，联动规则见 TransactionEditDialog）的解析与校验收在这里，
    服务层只负责把 ``ValueError`` 转成对外 400——本模块不感知 HTTP 错误类型，
    避免反向依赖服务层（``ledger_write_service`` 经 ``trading`` 依赖本模块，不能倒挂）。

    一致性守卫：确认日是交易日之后份额登记的那天（场外基金 T+1/T+2，场内同日），
    早于交易日即口径错乱。两列**都是编辑入口**，单改一列就可能把另一列落在过去，
    故用终值统一把关，而不是在两个 if 里各拦一遍。``trade_date`` 列是 DateTime
    （存量行可能带时分秒），归一成 date 再比，避免类型不兼容。

    返回是否触碰了日期字段（供调用方决定清 ``import_hash`` / 留痕）。
    """
    touched = False
    if 'trade_date' in data and data['trade_date'] is not None:
        try:
            txn.trade_date = datetime.strptime(data['trade_date'], '%Y-%m-%d').date()
        except (ValueError, TypeError):
            raise ValueError('trade_date 格式应为 YYYY-MM-DD') from None
        touched = True
    if 'confirm_date' in data:
        if data['confirm_date'] is None:
            txn.confirm_date = None
        else:
            try:
                txn.confirm_date = datetime.strptime(data['confirm_date'], '%Y-%m-%d').date()
            except (ValueError, TypeError):
                raise ValueError('confirm_date 格式应为 YYYY-MM-DD') from None
            touched = True
    if txn.trade_date is not None and txn.confirm_date is not None:
        trade_day = txn.trade_date.date() if isinstance(txn.trade_date, datetime) else txn.trade_date
        if txn.confirm_date < trade_day:
            raise ValueError('确认日不能早于交易日期')
    return touched


def prepare_write_kwargs(kwargs: dict) -> dict:
    """流水写入前的 kwargs 收敛点：只归一化 ``trade_date``，不伪造事实。

    #2875 曾在此加过「ledger_id 为空即 ValueError」的硬拦，**已按 owner 2026-11-05
    定案撤掉**：全仓 `TransactionService.create` 的十余处调用里，手工建仓 / API 等
    合法路径本来就不带账本，汇点硬拦会让它们 400（CI 实测 65 例回归）。
    真实库 26 笔 `ledger_id IS NULL` 全部来自导入器（TAX 分支漏传 / enrich 传
    None），因此账本完整性由**导入路径的显式护栏**负责：
    `orchestrator_commit` 在 `_build_import_data` 后把缺账本行计入
    `commit_errors`，TAX 分支补传 `ledger_id`；存量 NULL 由
    `scripts/fix_orphan_ledger_null.py` 按 `account_name` 归属回填。

    只管**新行**；交易日口径见 :func:`resolve_trade_date`。确认日由调用方显式传入，
    这里绝不用它回填交易日。
    """
    kwargs['trade_date'] = resolve_trade_date(kwargs.get('trade_date'), kwargs.get('confirm_date'))
    return kwargs


__all__ = [
    'as_day',
    'confirm_day_expr',
    'confirm_day_matches',
    'earliest_confirm_day',
    'effective_day_expr',
    'filter_by_confirm_range',
    'filter_by_effective_range',
    'order_by_effective_day',
    'patch_txn_dates',
    'prepare_write_kwargs',
    'resolve_trade_date',
    'txn_day',
]
