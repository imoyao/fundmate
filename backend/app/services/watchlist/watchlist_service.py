# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/6/13 13:41
# File : watchlist_service.py
# -*- coding: utf-8 -*-
"""自选模块服务层：分组数据构建"""

from datetime import date, datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from loguru import logger
from sqlalchemy import distinct, func, or_, select
from sqlalchemy.orm import Query, Session

from app.core.coerce import to_float_or_none as _to_float
from app.core.constants import MANAGER_SYMBOL_PREFIX, TYPE_LABELS
from app.core.money import Money
from app.core.symbol_utils import get_normalizer
from app.core.venues import asset_types_of_venue, venue_of_asset_type, venue_of_symbol_form
from app.domains.funds.models import AdvisorPortfolio, DailyWorth, Fund, Manager
from app.domains.indices.models import IndexCatalog
from app.domains.ledgers.visibility import restrict_visible
from app.domains.positions.models import Position
from app.domains.price_history.models import PriceHistory
from app.domains.securities.models import ConvertibleBondTerm, Security
from app.domains.watchlist.models import WatchlistGroup, WatchlistItem, WatchlistItemGroup, WatchlistItemTag
from app.services.common import async_backfill
from app.services.common.manager_symbol import find_watchlist_duplicate, manager_symbol
from app.services.common.position_scope import active_holdings

GROUP_COLORS = {
    'all': '#999',
    'holding': '#ff4d4f',
    'watching': '#52c41a',
    'cleared': '#fa8c16',
    'exchange': '#1890ff',
    'otc': '#722ed1',
    'favorite': '#a6a6d2',
}


def compute_latest_quote(db: Session, symbol: str) -> Optional[dict]:
    """最近交易日的静态行情：收盘价（场内）/ 确认净值（场外基金）+ 涨跌幅（#1104）。

    取数口径：
    - 场内（股票 / ETF / 可转债）→ `price_history.close`，**未复权**。刻意不用
      `adj_close`：那是前复权价，会随分红除权重算，不能当「当前价」展示 / 算盈亏；
    - 场外基金 → `daily_worth.unit_nav`（6 位纯数字代码）；
    - 指数 → `index_daily.close`（#3817 P3，符号形态由 `index_quote` 对上）；
    - 都没有（组合 / 经理行、或行情未回补）→ None，由调用方回退持仓快照。

    为什么要有它：`positions.current_price` 只覆盖**有持仓**的标的，未持仓的自选行
    完全没有价；且场内那份长期不被刷新（导入当天的快照）。本函数让「最新价」对任何
    已回补行情的标的都有值，并附带数据日期供前端判断新鲜度。

    返回 {'trade_date': date, 'close': float, 'change_pct': float | None,
    'prev_close': float | None}。

    `prev_close` 是**同一口径下的前一个价点**（场内 = 上一交易日收盘价，场外 = 上一
    交易日单位净值），供前端算「当日盈亏」的分母。它本来就是算 `change_pct` 时的中间
    量，此前算完即弃；现在下发，前端未开实时 / 收盘后也能算当日盈亏，不必等实时通道
    （与 #2007 持仓页 `prev_close` 同义，但来源不同：那边来自 `position_price` job
    写入的 positions 快照，这边是最近两根历史价）。
    """
    rows = (
        db.query(PriceHistory.trade_date, PriceHistory.close)
        .filter(PriceHistory.symbol == symbol, PriceHistory.close.isnot(None))
        .order_by(PriceHistory.trade_date.desc())
        .limit(2)
        .all()
    )
    if rows:
        quote = _build_quote(rows[0][0], rows[0][1], rows[1][1] if len(rows) > 1 else None)
        if quote:
            return quote

    if symbol and len(symbol) == 6 and symbol.isdigit():
        nav_rows = (
            db.query(DailyWorth.date, DailyWorth.unit_nav)
            .filter(DailyWorth.fund_code == symbol, DailyWorth.unit_nav.isnot(None))
            .order_by(DailyWorth.date.desc())
            .limit(2)
            .all()
        )
        if nav_rows:
            return _build_quote(nav_rows[0][0], nav_rows[0][1], nav_rows[1][1] if len(nav_rows) > 1 else None)

    # 指数（#3817 P3）：自选 symbol 是命名空间形态（SH000300 / CSI930950 / 881001），
    # 而点位在 index_daily 存原生形态（000300.SH / 930950.CSI / 881001.WI）——
    # 上面两条按原样 symbol 的链路都查不到，万得指数加自选后最新价恒 `—`。
    # 候选映射只做同命名空间推导（不跨交易所回退），见 services/index_quote。
    from app.services.index.index_quote import index_quote_for_symbol

    return index_quote_for_symbol(db, symbol)


def _build_quote(trade_date, close, prev_close) -> Optional[dict]:
    """组装行情项：价格无效返回 None；涨跌幅样本不足（只有一根 K 线）时为 None。

    `prev_close` 无论涨跌幅是否成立都照实下发——只关心「上一价点」的调用方（当日盈亏）
    不必自己重算；样本不足时它是 None，前端据此降级为 `—`。
    """
    close_value = _to_float(close)
    if close_value is None or close_value <= 0:
        return None
    change_pct = None
    prev_value = _to_float(prev_close)
    if prev_value:
        change_pct = round((close_value - prev_value) / prev_value * 100, 2)
    return {
        'trade_date': trade_date,
        'close': close_value,
        'change_pct': change_pct,
        'prev_close': prev_value if prev_value else None,
    }


def build_groups_data(db: Session, family_id: int) -> list[dict]:
    """构建分组列表数据（系统分组 + 自定义分组），包含资产数量"""
    groups_data = list()

    def _item_base():
        return db.query(WatchlistItem).filter(WatchlistItem.family_id == family_id)

    # 1. 全部（自选清单 ∪ 真实持仓，同一 symbol 自选记录优先去重——
    # 与「全部」分组列表返回条数保持一致，避免出现「全部 < 持仓」的口径矛盾）
    watchlist_symbols = {
        sym for (sym,) in db.query(WatchlistItem.symbol).filter(WatchlistItem.family_id == family_id).all()
    }
    pos_q = active_holdings(db.query(Position.symbol)).filter(Position.family_id == family_id)
    if watchlist_symbols:
        pos_q = pos_q.filter(Position.symbol.notin_(watchlist_symbols))
    all_count = _item_base().count() + pos_q.distinct().count()
    groups_data.append(
        {
            'key': 'all',
            'label': '全部',
            'color': GROUP_COLORS['all'],
            'count': all_count,
            'is_system': True,
        }
    )

    # 2. 持仓（真实持仓口径：positions 表 active 持仓按 symbol 去重，
    # 不再依赖 watchlist.status 快照——自选页「持仓」分组 = 全部真实持仓）
    holding_count = (
        active_holdings(db.query(Position.symbol)).filter(Position.family_id == family_id).distinct().count()
    )
    groups_data.append(
        {
            'key': 'holding',
            'label': '持仓',
            'color': GROUP_COLORS['holding'],
            'count': holding_count,
            'is_system': True,
        }
    )

    # 3. 观察中
    groups_data.append(
        {
            'key': 'watching',
            'label': '观察中',
            'color': GROUP_COLORS['watching'],
            'count': _item_base().filter(WatchlistItem.status == 'WATCHING').count(),
            'is_system': True,
        }
    )

    # 4. 已清仓（构建子查询，并显式 select 消除警告）
    position_sum = (
        db.query(Position.symbol, func.sum(Position.quantity).label('total_qty'))
        .filter(Position.family_id == family_id)
        .group_by(Position.symbol)
        .subquery()
    )
    cleared_symbols = db.query(position_sum.c.symbol).filter(position_sum.c.total_qty == 0).subquery()
    groups_data.append(
        {
            'key': 'cleared',
            'label': '已清仓',
            'color': GROUP_COLORS['cleared'],
            'count': _item_base().filter(WatchlistItem.symbol.in_(select(cleared_symbols))).count(),
            'is_system': True,
        }
    )

    # 5. 场内资产
    groups_data.append(
        {
            'key': 'exchange',
            'label': '场内资产',
            'color': GROUP_COLORS['exchange'],
            'count': _item_base().filter(WatchlistItem.venue == 'EXCHANGE').count(),
            'is_system': True,
        }
    )

    # 6. 场外基金
    groups_data.append(
        {
            'key': 'otc',
            'label': '场外基金',
            'color': GROUP_COLORS['otc'],
            'count': _item_base().filter(WatchlistItem.venue == 'OTC').count(),
            'is_system': True,
        }
    )

    # 7. 特别关注
    groups_data.append(
        {
            'key': 'favorite',
            'label': '特别关注',
            'color': GROUP_COLORS['favorite'],
            'count': _item_base().filter(WatchlistItem.favorite).count(),
            'is_system': True,
        }
    )

    # 8. 自定义分组
    custom_groups = (
        db.query(WatchlistGroup)
        .filter(WatchlistGroup.is_system.is_(False), WatchlistGroup.family_id == family_id)
        # id 兜底：历史分组 sort_order 全是默认 0，同值时必须保持稳定顺序（否则每次查询次序不定）
        .order_by(WatchlistGroup.sort_order, WatchlistGroup.id)
        .all()
    )
    for g in custom_groups:
        groups_data.append(
            {
                'id': g.id,
                'name': g.name,
                'color': g.color or '#C5C9B8',
                'sort_order': g.sort_order,
                'is_system': False,
                'entity_type': g.entity_type,
                'count': db.query(WatchlistItemGroup).filter(WatchlistItemGroup.group_id == g.id).count(),
            }
        )

    return groups_data


def lookup_manager(symbol: str, db: Session):
    """按 watchlist symbol（`MGR_<mgr_code>`）回查 managers 表；非经理符号返回 None。

    mgr_code 大小写不敏感——搜索侧（asset_search）原样输出、历史行存在大小写混存，
    等值匹配会漏查（2026-09-10 用户反馈：经理名显示为 sha256 派生码）。
    """
    if not symbol or symbol[: len(MANAGER_SYMBOL_PREFIX)].upper() != MANAGER_SYMBOL_PREFIX:
        return None
    code = symbol[len(MANAGER_SYMBOL_PREFIX) :]
    if not code:
        return None
    return db.query(Manager).filter(func.lower(Manager.mgr_code) == code.lower()).first()


def bare_code_of(symbol: str) -> str:
    """提取 symbol 的**裸数字代码**部分（去交易所/命名空间前缀）。

    `SZ159857` → `159857`、`SH000906` → `000906`、`CSI930950` → `930950`。

    存在的理由：`watchlist.symbol` 是**带前缀**形态（场内 `SH/SZ`、指数
    `SH/SZ/CSI/CNI`），而承载名称的 `funds.fund_code` 与 `index_catalog.index_code`
    一律按**裸 6 位码**存储——不折算前缀就永远等值查不到（2026-09-14 用户反馈：
    自选页部分 ETF/指数名显示成 `SZ159857` 这样的代码）。

    本函数与 views._bare_code 同义（后者服务估值/回撤 enrich）。此处独立实现是为
    避免 service 层反向依赖 domains 层视图；两者语义须保持一致（纯数字过滤）。
    """
    return ''.join(ch for ch in (symbol or '') if ch.isdigit())


#: 「指数 / 场内」形态的市场前缀（2 字 / 3 字）。与 :func:`looks_like_exchange_code` 同处一地，
#: 裸码反查的两半（抽数字 + 判形态）必须一起读，缺一半就会出 #2029 那种错名。
_MARKET_PREFIXES_2 = ('SH', 'SZ', 'BJ', 'HK', 'US', 'CR')
_MARKET_PREFIXES_3 = ('CSI', 'CNI')


def looks_like_exchange_code(symbol: str) -> bool:
    """symbol 是否为「指数 / 场内」形态（带市场前缀或纯数字）。

    **必须与 :func:`bare_code_of` 成对使用**——裸码反查只对这些形态开放。
    ``bare_code_of`` 抹掉了命名空间：``ZH012926``（且慢投顾组合「远足」）→ ``012926``，
    恰好是真实基金「民生加银中证500指数增强A」；``MGR_xxx``（基金经理）会压成一串数字。
    不限定形态就等于拿别人码空间里的数字去撞 ``funds`` / ``index_catalog``，把投顾组合与
    基金经理错标成一只无关的基金名（#2029）。

    单一来源：``product_identity._infer_asset_type_from_catalog`` 的 ``allow_bare`` 亦用本函数。
    该判据历史上**两处各存一份**，一边有闸门一边没有——这正是 #2029 得以发生的前提，
    故收口于此，勿再复制到别处。
    """
    code = (symbol or '').strip().upper()
    return bool(code) and (code.isdigit() or code[:2] in _MARKET_PREFIXES_2 or code[:3] in _MARKET_PREFIXES_3)


def resolve_display_name(symbol: str, db: Session, asset_type: Optional[str] = None) -> str:
    """资产展示名**反查链**（自选列表页与首页自选摘要共用，禁止再各写一份）。

    ⚠️ #1508 起：凡手上已有 `WatchlistItem` 的调用点，一律改用
    :func:`resolve_item_display_name`（**快照优先**，本函数仅作快照缺失时的兜底）。
    本函数仍在「只有裸 symbol、没有 item」的场景使用（如持仓缺口、估值 enrich）。

    优先级：Manager.name（MGR_ 前缀）→ Security.name → 可转债名 →
    AdvisorPortfolio.name → Fund.name（精确 + 裸码回退）→ symbol 兜底。

    投顾组合（#1167，且慢 ZHxxxx / 蛋卷 CSIxxxx / 中欧财富 81000000xx / 天天基金 combo）既不在 Securities 也不在
    Funds；基金经理（#1286）只在 managers 表。不补这两层，界面会把原始代码 /
    sha256 派生码甩给用户，编号对用户毫无意义。

    历史教训（本函数即为此收口）：views._get_display_info 与
    services._get_display_name 曾是两份实现，前者补了 Manager/AdvisorPortfolio、
    后者没补 → 自选列表页正常、首页自选组件仍显示 MGR_xxx。同一展示需求两处实现
    必然漂移，故收口为单一实现，改一处即两处生效。

    ── 裸码回退（#1497，2026-09-14）──
    场内 ETF / 指数 / 场内基金在 watchlist 里是带前缀码（`SZ159857`、`SH000906`），
    但 funds/index_catalog 按裸码存名 → 原实现等值比对必落空，名称退化成代码。
    故新增**裸码**回退：指数查 `index_catalog`、其余查 `funds`。

    ⚠️ 裸码回退只对「指数 / 场内」形态开放（:func:`looks_like_exchange_code` 闸门，#2029）。
    平台原生码里的数字与市场码无关：投顾组合 `ZH012926`（且慢「远足」）的裸码 `012926`
    恰好是真实基金「民生加银中证500指数增强A」，而基金分支原本排在 `AdvisorPortfolio`
    **之前** → 组合名被这只基金劫持（库里名字一直是对的，错在读取端反查）。
    实测本库 114 个投顾组合有 18 个裸码撞基金。**先判形态、再抽数字**，两步缺一不可。

    为何需要 asset_type 参与：裸码跨表**不唯一**。实测 `SH000906` 的裸码 `000906`
    同时命中 `index_catalog`（中证800）与 `funds`（广发全球精选股票(QDII)美元A）。
    故 asset_type 为 'index' 时名称**只认 `index_catalog`**，且**未命中也不回退 funds**——
    本库两表同码重叠 258 条，回退会把「沪深300(000300)」错标成「德邦德利货币A(000300)」；
    宁可退回 symbol 显示代码，也不给一个错的名字。其余类型才落 funds 裸码回退。

    asset_type 缺省为 None（历史调用点未传）时仍走安全的保守顺序：裸码只补 funds，
    不动指数（指数语义靠调用方显式传 'index' 才启用，避免无类型信息时猜错）。

    ── 可转债（#1499，2026-09-14）──
    可转债名称在 `convertible_bond_terms.name`，而该表**曾被漏掉**（securities 只装股票）。
    2026-09-14 前该表为 0 行（`convertible_bond` 同步任务从未跑），补分支后仍需数据落库
    才生效——**代码与数据两端都到位，可转债名才不会退化成代码**。
    """
    from app.services.securities.hk_security_basics import to_security_code

    mgr = lookup_manager(symbol, db)
    if mgr and mgr.name:
        return mgr.name
    # 港股：watchlist 侧存 HK00700，securities 契约存 00700.HK（只转换读取口径）
    sec = db.query(Security).filter_by(symbol=to_security_code(symbol) or symbol).first()
    if sec and sec.name:
        return sec.name

    # 可转债：名称在 convertible_bond_terms（symbol 同为 SH110081 带前缀形态，#1499）。
    # securities 表**只装股票**，可转债不在其中 → 不补此分支名称必退化成代码。
    # 该表 symbol 与 watchlist.symbol 同构（均 SH/SZ + 6 位），等值匹配即可，无需裸码回退。
    bond = db.query(ConvertibleBondTerm).filter_by(symbol=symbol).first()
    if bond and bond.name:
        return bond.name

    # 投顾组合（#1167）：平台原生码（ZHxxxx / SIxxxx / J7 / LONG_WIN / 天天 combo）形态独有，
    # 与 funds 码空间本无交集 → 按「形态独特性」先判（与
    # product_identity._infer_asset_type_from_catalog 同一排序哲学）。
    # 不能留在基金分支之后：基金精确匹配与裸码回退都排在它前面，只要码撞上 funds
    # （本库 114 个组合里 18 个裸码撞基金）就先 return，组合分支沦为死代码（#2029）。
    advisor = db.query(AdvisorPortfolio).filter_by(code=symbol).first()
    if advisor and advisor.name:
        return advisor.name

    # 指数：symbol 是 SH000906/CSI930950 形态，名称只在 index_catalog（按裸码存）。
    if (asset_type or '').strip().lower() == 'index':
        # 指数语义已由调用方确定 → 名称**只认 index_catalog**，未命中时**不得回退 funds**
        # （#1497 review 补漏，2026-09-14）：裸码跨表不唯一，本库 index_catalog 与 funds
        # 同码重叠 258 条且撞的是主流码——000300 指数=沪深300 / funds=德邦德利货币A，
        # 000905 指数=中证500 / funds=鹏华安盈宝货币A。回退会把指数错标成一只无关的
        # 货币基金名，比显示代码更糟（与 watchlist_display.enrich_item 处注释的意图一致）。
        idx = db.query(IndexCatalog).filter_by(index_code=bare_code_of(symbol)).first()
        if idx and idx.name:
            return idx.name
    else:
        fund = db.query(Fund).filter_by(fund_code=symbol).first()
        if fund and fund.name:
            return fund.name
        # 裸码回退：场内 ETF/基金 symbol 带 SH/SZ 前缀，funds.fund_code 存裸码（#1497）。
        # 仅在带前缀等值查未命中时尝试，不改变原有精确匹配的优先级。
        # **形态闸门**（#2029）：只对指数/场内形态开放。`ZH012926`（且慢「远足」）的裸码
        # `012926` 是真实基金「民生加银中证500指数增强A」，`MGR_xxx` 会压成一串数字——
        # 不限定形态就是拿别人码空间里的数字去撞 funds，把组合/经理错标成无关基金名。
        if looks_like_exchange_code(symbol):
            bare = bare_code_of(symbol)
            if bare and bare != symbol:
                fund = db.query(Fund).filter_by(fund_code=bare).first()
                if fund and fund.name:
                    return fund.name

    return symbol


def resolve_item_display_name(item: WatchlistItem, db: Session) -> str:
    """**带快照优先**的展示名解析（#1508）——凡手上已有 WatchlistItem 的调用点都应走这里。

    优先级：`watchlist.name` 快照 → :func:`resolve_display_name` 反查链 → symbol 兜底。

    为什么要快照优先：`resolve_display_name` 是**读时重猜**——在 funds/index_catalog/
    securities/convertible_bond_terms/advisor_portfolios/managers 六张**码空间重叠**的表里
    按裸码反查（本库 index_catalog 与 funds 同码重叠 258 条）。只要创建时把名称落库，
    读取端就不必再猜，从根上消灭「显示成无关基金名」这一类 bug（#1497/#1499 的根因）。

    快照可空（历史行 / 无名称来源）→ 落回反查链，行为与快照引入前完全一致，**不倒退**。
    """
    snap = (getattr(item, 'name', None) or '').strip()
    if snap:
        return snap
    return resolve_display_name(item.symbol, db, item.asset_type)


def normalize_and_infer_venue(
    symbol: str,
    venue: Optional[str] = None,
    asset_type: Optional[str] = None,
) -> Dict[str, Any]:
    symbol = symbol.strip().upper()

    # #1286 品种差异化维度：经理/组合为非交易实体，无市场与交易场所属性，
    # market/venue 存空串（SQLite UNIQUE 中 NULL 互不相等，存 NULL 会使唯一性失效）。
    # symbol 保留平台原生码（经理 MGR_ 前缀 + 权威外部 id；组合 tgcode/ZHxxxx 等）。
    if asset_type in ('manager', 'portfolio'):
        return {'symbol': manager_symbol(symbol) if asset_type == 'manager' else symbol, 'market': '', 'venue': ''}

    # 指数（index）：symbol 已是聚合搜索归一化的命名空间码（SH000300 / CSI930950 / CNIxxxx），
    # 不能落入下方 EXCHANGE 分支——normalizer 会把它改写成 SH/SZ（market 失真），
    # 且 CSI/CNI 的空 venue 既不是 OTC 也不是 EXCHANGE，会直接抛 ValueError（#1362 评审：指数无法加入自选）。
    # market 由命名空间前缀推断，venue 原样透传搜索返回的值（EXCHANGE / 空串）。
    if asset_type == 'index':
        if symbol[:2] in ('SH', 'SZ'):
            idx_market = 'CN_A'
        elif symbol[:3] in ('CSI', 'CNI'):
            idx_market = symbol[:3]
        else:
            idx_market = ''
        return {'symbol': symbol, 'market': idx_market, 'venue': venue or ''}

    # 空串视同未指定（详情只读 resolver 对场内品种不回填 venue），缺省推断收口 core/venues
    venue = (venue or '').strip().upper() or None
    if venue is None:
        inferred = venue_of_symbol_form(symbol, asset_type) or venue_of_asset_type(asset_type)
        if not inferred and (asset_type or '').strip().lower() in asset_types_of_venue(''):
            return {'symbol': symbol, 'market': '', 'venue': ''}
        if not inferred:
            raise ValueError('缺少 asset_type 或 venue，无法判断资产类型')
        venue = inferred

    # 场外基金直接返回原始代码
    if venue == 'OTC':
        return {'symbol': symbol, 'market': 'CN_A', 'venue': 'OTC'}

    # 场内资产标准化
    if venue == 'EXCHANGE':
        normalizer = get_normalizer()
        normalized, market, _ = normalizer.normalize(symbol)
        # market 存 normalizer 命名空间（SH/SZ/BJ/HK/CR），勿归一成契约市场 CN_A：
        # cross_domain._join_key 拿它当跨域冗余键，to_security_key 只认 SH/SZ/BJ/HK，
        # 改存 CN_A 会让场内自选的市场侧资料/估值全取不到（2026-10-10 核实）。
        # 「已持有 vs 暂无持仓」在出口用 to_contract_market 修（#1969 P0），读侧用 market_aliases 兼容；写入口径不动。
        return {'symbol': normalized or symbol, 'market': market or 'UNKNOWN', 'venue': 'EXCHANGE'}

    # 其他未知 venue 也报错
    raise ValueError(f'无效的 venue 值: {venue}')


def resolve_create_group_ids(db: Session, raw_group_ids: Any, family_id: int) -> list[int]:
    """校验并归一「创建自选时一并归入的自定义分组」id 列表（#2106）。

    - 空 / 不传 → 空列表（行为与现状一致：只落「全部」）；
    - 只接受**本家庭**的**自定义**分组：不存在 / 他人家庭 / 系统虚拟分组一律拒绝，
      抛 ``ValueError``（由视图转 400）。

    **必须在插入 item 之前调用**：请求事务的提交发生在 teardown，若先 flush item
    再校验分组，ValueError 被视图转成 4xx 后事务仍会正常提交——留下「自选进了、
    分组没进」的半截数据。校验前置才能保证「不落库」。
    """
    if not raw_group_ids:
        return []
    if not isinstance(raw_group_ids, (list, tuple, set)):
        raise ValueError('group_ids 必须是分组 id 数组')
    try:
        wanted = {int(gid) for gid in raw_group_ids}
    except (TypeError, ValueError):
        raise ValueError('group_ids 必须是分组 id 数组')
    if not wanted:
        return []
    # is_system 允许 NULL：老库里自定义分组可能是 NULL（列可空），只排除显式 True 的系统虚拟分组
    rows = (
        db.query(WatchlistGroup.id)
        .filter(
            WatchlistGroup.id.in_(wanted),
            WatchlistGroup.family_id == family_id,
            or_(WatchlistGroup.is_system.is_(False), WatchlistGroup.is_system.is_(None)),
        )
        .all()
    )
    valid = {gid for (gid,) in rows}
    invalid = wanted - valid
    if invalid:
        raise ValueError(f'分组不存在或无权限：{", ".join(str(i) for i in sorted(invalid))}')
    return sorted(valid)


def create_watchlist_item(db: Session, data: Dict[str, Any], family_id: int) -> WatchlistItem:
    """创建自选资产并触发异步回填。

    事务（#1609 / §2.13）：本服务只 ``flush()``，**不 commit**——提交由请求边界
    （``get_db`` 的 teardown）统一完成；调用方仅 `watchlist.views.create_item`（请求路径）。

    分组（#2106）：``data['group_ids']`` 可选，传入则在**同一事务**内写
    ``watchlist_item_group`` 关联（多对多，可多组）；校验见
    :func:`resolve_create_group_ids`。
    """
    # 写入前归一为小写，与后端 asset_types 单一来源（stock/etf/fund/bond/index）及 positions 域一致，
    # 并修正历史大写（STOCK/ETF/...）导致 venue 推断（asset_type=='fund'）失效的问题（#1171）。
    raw_asset_type = (data.get('asset_type') or '').strip().lower() or None
    # 名称快照（#1508）：搜索接口已回显 name，前端随 symbol 一并提交；此处落库，
    # 读取端 resolve_item_display_name 即优先用快照，不再跨表反查重猜（#1497 根因）。
    # strip 后空串归一为 None（避免把空串当「已命名」而跳过兜底）；超长截断到列宽。
    raw_name = (data.get('name') or '').strip()
    name = raw_name[:100] or None
    normalized = normalize_and_infer_venue(
        data['symbol'],
        data.get('venue'),
        raw_asset_type,
    )
    symbol = normalized['symbol']

    # 查重（家庭维度）；#4060 经理大小写不敏感，防与历史大写行并存
    existing = find_watchlist_duplicate(db, symbol, raw_asset_type, normalized, family_id)
    if existing:
        raise ValueError('该资产已在自选列表中')

    # 分组归属校验前置（#2106）：非法 group_ids 在插入 item 之前就拒绝，
    # 否则 4xx 响应后事务照样提交，会留下「进了自选但没进分组」的半截数据。
    group_ids = resolve_create_group_ids(db, data.get('group_ids'), family_id)

    # 持仓状态判断（家庭维度）
    has_position = db.query(Position).filter(Position.symbol == symbol, Position.family_id == family_id).first()
    status = 'HOLDING' if has_position else 'WATCHING'

    item = WatchlistItem(
        symbol=symbol,
        name=name,
        market=normalized['market'],
        asset_type=raw_asset_type,
        venue=normalized['venue'],
        status=status,
        add_reason=data.get('add_reason'),
        is_pinned=data.get('is_pinned', False),
        pinned_at=date.today() if data.get('is_pinned') else None,
        cost_price=data.get('cost_price'),
        quantity=data.get('quantity'),
        family_id=family_id,
    )
    db.add(item)
    db.flush()
    db.refresh(item)

    # 分组关联（#2106）：与 item 同一事务，创建即归组（「全部」是虚拟口径，不写关联）
    if group_ids:
        db.add_all([WatchlistItemGroup(item_id=item.id, group_id=gid) for gid in group_ids])
        db.flush()

    # 异步回填
    try:
        backfill_type = 'fund' if (data['symbol'].isdigit() and len(data['symbol']) == 6) else 'stock'
        async_backfill.trigger_backfill(backfill_type, data['symbol'])
    except Exception:
        pass

    return item


def infer_venue_for_asset_type(asset_type: Optional[str]) -> Optional[str]:
    """持仓无 venue 列，按资产类型推断与 watchlist 一致的 venue（与 list_holding_items 同源）。

    - 经理/组合/指数：无交易场所，存空串；
    - 基金/货基：OTC；其余（股票/ETF/可转债）：EXCHANGE。
    normalize_and_infer_venue 对经理/组合/指数会忽略传入 venue，故空串安全。
    """
    at = (asset_type or '').strip().lower()
    if at in ('manager', 'portfolio', 'index'):
        return ''
    if at in ('fund', 'money_fund'):
        return 'OTC'
    return 'EXCHANGE'


def normalize_for_position(symbol: str, asset_type: Optional[str]) -> Dict[str, Any]:
    """把持仓 (symbol, asset_type) 归一到与 watchlist 唯一键一致的 (symbol, market, venue)。"""
    venue = infer_venue_for_asset_type(asset_type)
    return normalize_and_infer_venue(symbol, venue, asset_type)


def _find_watchlist_item_for_position(
    db: Session, family_id: int, symbol: str, asset_type: Optional[str]
) -> Optional[WatchlistItem]:
    """按 symbol 定位持仓对应的自选记录（优先精确市场/venue 匹配，否则仅 symbol）。"""
    norm = normalize_for_position(symbol, asset_type)
    item = (
        db.query(WatchlistItem)
        .filter_by(
            symbol=norm['symbol'],
            market=norm['market'],
            venue=norm['venue'],
            family_id=family_id,
        )
        .first()
    )
    if item is None:
        item = db.query(WatchlistItem).filter_by(symbol=norm['symbol'], family_id=family_id).first()
    return item


def ensure_watchlist_for_positions(db: Session, family_id: int, symbols: Optional[List[str]] = None) -> int:
    """为活跃持仓补齐 HOLDING 自选记录（买入即入自选 / 一键加入）。

    - 已存在 → 升级为 HOLDING（缺失时创建）；
    - 单标的失败仅记录日志、不中断整批（持仓写入路径要求静默，#1458 后续）。
    返回新建数量（已存在升级不计入，避免一次买入多次计数）。

    **不在此处提交事务**：本函数常被持仓写入链路（import/orchestrator 的
    `with db.begin()` 上下文）调用，提前 commit 会关闭外层事务导致后续操作
    报 "closed transaction"。改由各调用方在自身事务内统一提交（视图端点显式
    commit）。
    """
    active_q = active_holdings(db.query(Position)).filter(Position.family_id == family_id)
    if symbols is not None:
        active_q = active_q.filter(Position.symbol.in_(symbols))
    positions = active_q.all()

    seen: set = set()
    created = 0
    for pos in positions:
        if pos.symbol in seen:
            continue  # 同一 symbol 多账户行已聚合
        seen.add(pos.symbol)
        try:
            item = _find_watchlist_item_for_position(db, family_id, pos.symbol, pos.asset_type)
            if item is None:
                norm = normalize_for_position(pos.symbol, pos.asset_type)
                item = WatchlistItem(
                    symbol=norm['symbol'],
                    # 名称快照（#1508）：持仓表已存 name 快照（positions.name），
                    # 买入自动入自选时顺手带上，避免新行又落到读时反查。
                    name=(pos.name or '').strip()[:100] or None,
                    market=norm['market'],
                    asset_type=(pos.asset_type or '').strip().lower() or None,
                    venue=norm['venue'],
                    status='HOLDING',
                    family_id=family_id,
                )
                db.add(item)
                created += 1
            else:
                # 存量补写（#1508）：老行无快照、持仓侧有名称 → 顺手回填一次（只补不改）。
                if not (item.name or '').strip() and (pos.name or '').strip():
                    item.name = pos.name.strip()[:100]
                if item.status != 'HOLDING':
                    item.status = 'HOLDING'
        except Exception:
            logger.exception('ensure_watchlist_for_positions 单标的失败: family=%s symbol=%s', family_id, pos.symbol)
    return created


def reconcile_watchlist_status(db: Session, family_id: int, symbols: Optional[List[str]] = None) -> Tuple[int, int]:
    """卖出/重算后对齐自选状态：有活跃持仓→确保 HOLDING；无活跃持仓但状态 HOLDING→降级 WATCHING。

    返回 (promoted, demoted)。单标的失败仅记录日志、不中断整批。

    **不在此处提交事务**：同 ensure_watchlist_for_positions（见其 docstring），
    由调用方在自身事务内统一提交。
    """
    active_q = active_holdings(db.query(Position.symbol)).filter(Position.family_id == family_id)
    if symbols is not None:
        active_q = active_q.filter(Position.symbol.in_(symbols))
    active_symbols = {s for (s,) in active_q.distinct().all()}

    items_q = db.query(WatchlistItem).filter(WatchlistItem.family_id == family_id)
    if symbols is not None:
        items_q = items_q.filter(WatchlistItem.symbol.in_(symbols))

    promoted = 0
    demoted = 0
    for item in items_q.all():
        try:
            if item.symbol in active_symbols:
                if item.status != 'HOLDING':
                    item.status = 'HOLDING'
                    promoted += 1
            else:
                if item.status == 'HOLDING':
                    item.status = 'WATCHING'
                    demoted += 1
        except Exception:
            logger.exception('reconcile_watchlist_status 单标的失败: family=%s symbol=%s', family_id, item.symbol)
    return promoted, demoted


def get_holding_gaps(db: Session, family_id: int) -> List[Dict[str, Any]]:
    """返回「有活跃持仓但未加入自选」的标的列表（前端 banner 引导一键加入）。

    判定：活跃持仓 symbol 在 watchlist 中不存在记录即为缺口。
    """
    watchlist_symbols = {
        sym for (sym,) in db.query(WatchlistItem.symbol).filter(WatchlistItem.family_id == family_id).all()
    }
    rows = (
        active_holdings(db.query(Position.symbol, Position.name, Position.asset_type))
        .filter(Position.family_id == family_id)
        .distinct()
        .all()
    )
    gaps: List[Dict[str, Any]] = []
    seen: set = set()
    for symbol, name, asset_type in rows:
        if symbol in seen:
            continue
        seen.add(symbol)
        norm = normalize_for_position(symbol, asset_type)
        if norm['symbol'] in watchlist_symbols:
            continue
        gaps.append(
            {
                'symbol': norm['symbol'],
                'name': name or resolve_display_name(symbol, db, asset_type),
                'asset_type': (asset_type or '').strip().lower() or None,
            }
        )
    return gaps


def _market_value_subq(db: Session, family_id: int, visible_ids: Optional[Set[int]]):
    """按标的汇总活跃持仓市值（首页排序用的子查询）。可见性口径见 `build_home_summary`。"""
    return (
        restrict_visible(
            active_holdings(
                db.query(
                    Position.symbol,
                    func.sum(Position.quantity * Position.current_price).label('market_value'),
                )
            ),
            Position.ledger_id,
            visible_ids,
        )
        .filter(Position.family_id == family_id)
        .group_by(Position.symbol)
        .subquery()
    )


def _symbol_holding_stats(db: Session, family_id: int, symbol: str, visible_ids: Optional[Set[int]]):
    """单标的持仓聚合（份额 / 成本 / 市值 / 均价），与自选列表 `_compute_holding_stats` 同口径。"""
    return (
        restrict_visible(
            active_holdings(
                db.query(
                    func.sum(Position.quantity).label('qty_units'),
                    func.sum(Position.quantity * Position.avg_price).label('cost_raw'),
                    func.sum(Position.quantity * Position.current_price).label('value_raw'),
                    func.avg(Position.current_price).label('avg_price_units'),
                )
            ),
            Position.ledger_id,
            visible_ids,
        )
        .filter(Position.symbol == symbol, Position.family_id == family_id)
        .first()
    )


def build_home_summary(db: Session, family_id: int, visible_ids: Optional[Set[int]] = None) -> List[Dict[str, Any]]:
    """构建首页自选摘要数据。

    `visible_ids`（#3246）：自选表是家庭共享的（无 owner / ledger 列），但**持仓市值是钱**
    ——同一只票的合计市值会含别人账户的份额。传集合则两处持仓聚合都收到可见账户；标的行
    本身不筛（「这只票在自选里」不是资产信息）。`/watchlist` 页面走 `_compute_holding_stats`，
    不在本参数覆盖内。
    """
    pinned = (
        db.query(WatchlistItem)
        .filter(WatchlistItem.is_pinned, WatchlistItem.family_id == family_id)
        .order_by(WatchlistItem.pinned_at.desc())
        .limit(6)
        .all()
    )
    result_items = list(pinned)
    pinned_ids = {item.id for item in pinned}

    if len(result_items) < 5:
        needed = 5 - len(result_items)
        market_value_subq = _market_value_subq(db, family_id, visible_ids)
        holding_items = (
            db.query(WatchlistItem, market_value_subq.c.market_value)
            .filter(
                WatchlistItem.status == 'HOLDING',
                WatchlistItem.family_id == family_id,
                ~WatchlistItem.id.in_(pinned_ids) if pinned_ids else True,
            )
            .outerjoin(market_value_subq, WatchlistItem.symbol == market_value_subq.c.symbol)
            .order_by(market_value_subq.c.market_value.desc().nullslast())
            .limit(needed)
            .all()
        )
        for item, _ in holding_items:
            result_items.append(item)

    result_items = result_items[:5]

    data = []
    for item in result_items:
        display_name = resolve_item_display_name(item, db)
        # 持仓统计一次查询取全（#1954）：原先为了拿市值 + 均价跑两段聚合，
        # 现合并为一段，口径与自选列表 `_compute_holding_stats` 完全一致——
        # quantity 存最小单位(0.0001 份)、avg_price/current_price 存 0.0001元，
        # 换算统一走 Money（禁止裸乘除 float）。
        # 注意与 positions 无关的标的（纯观察）返回 None 三个字段，前端按「无持仓」降级。
        stats = _symbol_holding_stats(db, family_id, item.symbol, visible_ids)
        qty_units = stats.qty_units if stats else None
        if qty_units:
            # quantity(×10000) × price(×10000) = ×1e8，multiply_price_quantity ÷1e6 得 分，cents_to_yuan ÷100 得 元
            position_value = Money.cents_to_yuan(Money.multiply_price_quantity(stats.value_raw, 1))
            cost_value = Money.cents_to_yuan(Money.multiply_price_quantity(stats.cost_raw, 1))
            holding_quantity = Money.min_unit_to_shares(qty_units)
            holding_cost_price = cost_value / holding_quantity if holding_quantity else 0.0
            holding_pnl = position_value - cost_value
            holding_pnl_percent = (holding_pnl / cost_value * 100) if cost_value else 0.0
            avg_price_units = stats.avg_price_units
        else:
            # 无持仓：市值口径与自选页一致（0.0 而非 None，前端据此显示 ¥0.00 而非 --），
            # 持仓三项为 None 表示「无持仓」，前端渲染 --。
            position_value = 0.0
            holding_quantity = holding_cost_price = holding_pnl = holding_pnl_percent = None
            avg_price_units = stats.avg_price_units if stats else None
        # 最新价 / 涨跌幅（#1104）：与自选列表同源——优先最近交易日收盘价 / 确认净值，
        # 没有行情才回退持仓快照。原先只读 positions.current_price，场内标的一直是
        # 导入当天的旧价，与自选页显示不一致（首页摘要同样是用户可见的入口）。
        quote = compute_latest_quote(db, item.symbol)
        if quote:
            price_value = round(quote['close'], 4)
            change_pct = quote['change_pct']
        else:
            price_value = Money.price_units_to_yuan(avg_price_units) if avg_price_units else None
            change_pct = None
        # 行情数据日期：前端据此标注「最新价」的新鲜度（与自选列表 price_as_of 同义，#1954）。
        price_as_of = quote['trade_date'].isoformat() if quote and quote['trade_date'] else None
        # 资产类型小写归一后取中文标签（单一来源 TYPE_LABELS，与 enrich_item 同一口径）。
        asset_type = item.asset_type.lower() if item.asset_type else None
        data.append(
            {
                'id': item.id,
                'symbol': item.symbol,
                'display_name': display_name,
                'is_pinned': item.is_pinned,
                'current_price': price_value,
                'change_pct': change_pct,
                'price_as_of': price_as_of,
                'position_market_value': round(position_value, 2),
                'status': item.status,
                # watchlist.asset_type 历史存放大写（STOCK/ETF/...），对外统一归一为小写，
                # 与 watchlist_display.enrich_item 及 positions 域保持一致（#1171）。
                'asset_type': asset_type,
                # 资产类型中文标签：此前首页摘要**不下发**该字段，前端 ProductDisplay
                # 恒收到 undefined，导致产品信息列所有品类都不显示类别（#1954）。
                'type_label': TYPE_LABELS.get(asset_type) if asset_type else None,
                'venue': item.venue,
                # 真实持仓统计（与自选列表同源，#1954）：首页「持仓收益」列需要，
                # 无持仓时为 None，前端降级 --。
                'holding_quantity': round(holding_quantity, 4) if holding_quantity is not None else None,
                'holding_cost_price': round(holding_cost_price, 4) if holding_cost_price is not None else None,
                'holding_pnl': round(holding_pnl, 2) if holding_pnl is not None else None,
                'holding_pnl_percent': round(holding_pnl_percent, 2) if holding_pnl_percent is not None else None,
            }
        )

    return data


def get_filtered_items_query(
    db: Session,
    family_id: int,
    status: Optional[str] = None,
    venue: Optional[str] = None,
    market: Optional[str] = None,
    group_id: Optional[int] = None,
    search: Optional[str] = None,
    favorite: bool = False,
    symbol: Optional[str] = None,
    tag_ids_str: Optional[str] = None,
    tag_id: Optional[int] = None,
    asset_types: Optional[str] = None,
) -> Tuple[Query, int]:
    """根据筛选条件构建查询对象并返回总条数：(query, total)。"""
    query = db.query(WatchlistItem).filter(WatchlistItem.family_id == family_id)

    if symbol:
        query = query.filter(WatchlistItem.symbol == symbol)

    # 资产类型多选：逗号分隔小写，历史大写（STOCK/ETF）统一 lower 比较，避免筛选漏行（#1171）
    if asset_types:
        type_list = [t.strip().lower() for t in asset_types.split(',') if t.strip()]
        if type_list:
            query = query.filter(func.lower(WatchlistItem.asset_type).in_(type_list))

    if group_id:
        query = query.join(WatchlistItem.group_links).filter(WatchlistItemGroup.group_id == group_id)

    # 持仓状态读时派生（#3855）：写路径不再维护 `watchlist.status`，按有无活跃持仓过滤（与展示层同口径）
    held_symbols = active_holdings(db.query(Position.symbol)).filter(Position.quantity > 0)
    cleared_symbols = None
    if status and status == 'cleared':
        position_sum = (
            select(Position.symbol, func.sum(Position.quantity).label('total_qty'))
            .where(Position.family_id == family_id)
            .group_by(Position.symbol)
            .subquery()
        )
        cleared_symbols = select(position_sum.c.symbol).where(position_sum.c.total_qty == 0).subquery()
    if status == 'HOLDING':
        query = query.filter(WatchlistItem.symbol.in_(held_symbols))
    elif status == 'WATCHING':
        query = query.filter(WatchlistItem.symbol.notin_(held_symbols))
    elif status == 'cleared':
        query = query.filter(WatchlistItem.symbol.in_(select(cleared_symbols)))

    if venue:
        query = query.filter(WatchlistItem.venue == venue)
    if market:
        query = query.filter(WatchlistItem.market == market)
    if favorite:
        query = query.filter(WatchlistItem.favorite)

    if tag_ids_str:
        try:
            tag_id_list = [int(tid.strip()) for tid in tag_ids_str.split(',') if tid.strip()]
        except ValueError:
            raise ValueError('tag_ids 参数格式错误')
        if tag_id_list:
            item_ids_sub_query = select(distinct(WatchlistItemTag.item_id)).filter(
                WatchlistItemTag.tag_id.in_(tag_id_list)
            )
            query = query.filter(WatchlistItem.id.in_(item_ids_sub_query))
    elif tag_id:
        query = query.join(WatchlistItem.tag_links).filter(WatchlistItemTag.tag_id == tag_id)

    if search:
        like = f'%{search}%'
        # 搜索同时匹配「代码」与「名称」：名称散落在 securities / funds / positions
        # 三张表的 name 字段，先收集名称命中的标准化代码，再并入 symbol 过滤
        # （自选以 symbol 唯一标识，无法直接对 WatchlistItem 做名称 like）。
        conditions = [WatchlistItem.symbol.ilike(like)]
        name_symbols: set = set()
        name_symbols.update(s for (s,) in db.query(Security.symbol).filter(Security.name.ilike(like)).all())
        name_symbols.update(s for (s,) in db.query(Fund.fund_code).filter(Fund.name.ilike(like)).all())
        name_symbols.update(s for (s,) in db.query(Position.symbol).filter(Position.name.ilike(like)).all())
        if name_symbols:
            conditions.append(WatchlistItem.symbol.in_(name_symbols))
        query = query.filter(or_(*conditions))

    # 计算总数（清仓状态特殊处理）
    if status == 'cleared' and cleared_symbols is not None:
        total = (
            db.query(WatchlistItem)
            .filter(WatchlistItem.symbol.in_(cleared_symbols), WatchlistItem.family_id == family_id)
            .count()
        )
    else:
        total = query.count()

    return query, total


# ─────────── 清仓智能提示条件（#2720 从 watchlist/views.py 下沉）───────────


def _effective_dates(txns) -> List[Any]:
    """一组流水的「有效日期」：优先 trade_date，整组都缺时回退 confirm_date。

    与 `pnl_calendar._effective_date` / `dividend_service._event_date` 同口径。
    返回空列表表示该侧两个日期都缺——调用方必须按「算不出持有天数」处理，
    **不能**拿空序列去 `min()` / `max()`（会抛 ValueError → 500）。
    """
    vals = [t.trade_date for t in txns if t.trade_date]
    if vals:
        return [v.date() if isinstance(v, datetime) else v for v in vals]
    return [t.confirm_date for t in txns if t.confirm_date]


def smart_prompt_conditions(item: WatchlistItem, transactions: List[Any]) -> Dict[str, Any]:
    """清仓时「特别关注」的智能提示条件判定。

    #2720 从 `watchlist/views.py` 下沉（该文件受 `check_view_thickness.py` 冻结）：
    180 天 / 6 笔的阈值判定与「有效日期」兜底属业务口径，视图只留
    「取数 → 调服务 → 组信封」。阈值刻意留字面量在本函数——前端与文档一律以
    返回的 `should_prompt` 与各 `*_gt_*` 布尔为准，不另抄一份。
    """
    buy_txns = [t for t in transactions if t.txn_type == 'buy']
    sell_txns = [t for t in transactions if t.txn_type == 'sell']
    trade_count = len(buy_txns) + len(sell_txns)

    holding_days = 0
    if buy_txns and sell_txns:
        buy_dates = _effective_dates(buy_txns)
        sell_dates = _effective_dates(sell_txns)
        if buy_dates and sell_dates:
            holding_days = (max(sell_dates) - min(buy_dates)).days

    return {
        'holding_days_gt_180': holding_days > 180,
        'trade_count_gt_6': trade_count > 6,
        'has_notes': bool(item.notes),
        'holding_days': holding_days,
        'trade_count': trade_count,
        'should_prompt': (holding_days > 180) or (trade_count > 6) or bool(item.notes),
    }
