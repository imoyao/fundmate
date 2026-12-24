# -*- coding: utf-8 -*-
"""探市大类资产观察的快照**写层 + 编排**（#1460 P1；读组装已拆至 #3817）。

职责边界：
- 本模块是 market_asset_daily / market_bond_yield_daily 的**唯一写入口**；
- 写：同步任务 market_asset_daily_job 每日一次；接口在库里缺数据时兜底回写；
- 读：`/api/market/overview` 优先读库，读组装在 `market_overview_read`（按资产取最新，
  不要求同日齐——各市场交易日错开，同日齐永远判缺，见该模块 docstring）；
- 编排：`resolve_overview` 负责「读库命中 → 直接返回；未命中 → 实时取数 + 回写」。

回写把**软占位的归属日**退回「本次结果里真实资产的最新交易日」，而不是「今天」：
否则 `max(trade_date)` 永远指向只有占位的今天，快照永远判缺、每请求实时取数（#3817）。
"""

from datetime import date as date_cls
from datetime import datetime
from typing import Any, Dict, List, Optional

from loguru import logger
from sqlalchemy.orm import Session

from app.core.database import market_session
from app.core.time_utils import now_shanghai
from app.domains.market.models import MarketAssetDaily, MarketBondYieldDaily
from app.services.market.market_asset_config import ASSET_CONFIG
from app.services.market.market_overview_read import load_overview_from_db
from app.services.market.market_service import MarketOverviewService

__all__ = ['load_overview_from_db', 'resolve_overview', 'save_overview_to_db']

# 配置里本来就取不到的品种数（软占位）。实时结果里「不可取数」超过这个数，
# 说明本次是**降级结果**（源抖了 / 熔断了），不该写进快照——否则一次瞬时故障会把
# 当天锁成「每天都缺这几张卡」，要等次日 job 才能自愈（#3817）。
_PLACEHOLDER_COUNT = sum(1 for a in ASSET_CONFIG if not a.get('available', True))


def _to_date(value: Any) -> date_cls:
    """解析源侧日期；解析不出时回退今天（调用方应尽量显式给 fallback，见 `_upsert_asset`）。"""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date_cls):
        return value
    if value:
        try:
            return datetime.strptime(str(value)[:10], '%Y-%m-%d').date()
        except (ValueError, TypeError):
            pass
    return now_shanghai().date()


def is_degraded(overview: Dict[str, Any]) -> bool:
    """本次实时结果是否「比配置基线更差」：不可取数项多于配置里本来就缺的品种数。

    探市有 1 个永久缺源品种（比特币）；多于它说明有原本可取的资产本次失败了
    （源抖动 / 东财熔断），这种结果不该写进快照（#3817）。
    """
    return overview.get('unavailable_count', 0) > _PLACEHOLDER_COUNT


def resolve_overview(force: bool) -> Dict[str, Any]:
    """读库优先组装 overview；库里无完整数据时实时取数并回写（#1460）。

    编排逻辑集中在 store 层，视图只调本函数（视图层职责边界 #1606）。
    读库 / 回写失败一律静默降级到实时路径：快照是加速手段，不应成为新故障点。
    """
    if not force:
        try:
            with market_session() as db:
                snapshot = load_overview_from_db(db)
            if snapshot:
                return snapshot
        except Exception as e:  # noqa: BLE001 - 快照缺失/异常时降级实时取数，不抛 500
            logger.warning('读大类资产快照失败，降级为实时取数: {}', e)

    # 走到这里说明库里没有可用快照 → 实时取数（含软占位降级，不整体 500）
    overview = MarketOverviewService.get_overview(force_refresh=force)

    # 兜底回写：本次实时结果存下来，下次请求即可读库（毫秒级命中）。
    # **降级结果不回写**：一次瞬时故障（源抖动 / 熔断）不该把当天锁成「这几张卡一直缺」，
    # 否则要等次日 job 才自愈（#3817）。读侧会继续走实时，靠 30 分钟序列缓存与熔断控成本。
    if is_degraded(overview):
        logger.info('大类资产本次为降级结果（{} 项不可取数），跳过快照回写', overview.get('unavailable_count'))
        return overview

    try:
        with market_session() as db:
            save_overview_to_db(db, overview)
    except Exception as e:  # noqa: BLE001 - 回写失败不影响本次响应
        logger.warning('大类资产快照回写失败（不影响本次响应）: {}', e)
    return overview


# ── 写 ──


def save_overview_to_db(db: Session, overview: Dict[str, Any]) -> None:
    """把一次实时取数的结果回写为快照（upsert），供后续请求直接读库。"""
    assets: List[Dict[str, Any]] = []
    for group in overview.get('groups') or []:
        assets.extend(group.get('assets') or [])
    if not assets:
        return

    # 软占位（available=False 且源侧没给日期）不能落在「今天」（#3817，理由见模块 docstring）。
    fallback = max((_to_date(a.get('trade_date')) for a in assets if a.get('trade_date')), default=None)
    for a in assets:
        _upsert_asset(db, a, fallback)
    bond = overview.get('bond_yield')
    if bond:
        _upsert_bond(db, bond)
    # 只 flush、不 commit：请求上下文由 teardown_request_session 统一提交（#1632），
    # job / CLI 这类非请求上下文由调用方自行 commit。
    db.flush()


def _upsert_asset(db: Session, a: Dict[str, Any], fallback_date: Optional[date_cls] = None) -> None:
    trade_date = _to_date(a.get('trade_date')) if a.get('trade_date') else (fallback_date or now_shanghai().date())
    pos = a.get('position') or {}
    ano = a.get('anomaly') or {}
    values = {
        'close': a.get('close'),
        'change_pct': a.get('change_pct'),
        'position_percentile': pos.get('percentile'),
        'position_label': pos.get('label'),
        'position_basis': pos.get('basis'),
        'position_window': pos.get('window'),
        'anomaly': bool(ano),
        'anomaly_sigma': ano.get('sigma'),
        'anomaly_rule': ano.get('rule'),
        'anomaly_basis_note': ano.get('basis_note'),
        'available': bool(a.get('available', True)),
        'reason': a.get('reason'),
        'caliber': a.get('caliber'),
        'data_asof': a.get('data_asof'),
    }
    row = (
        db.query(MarketAssetDaily)
        .filter(MarketAssetDaily.asset_key == a.get('key'), MarketAssetDaily.trade_date == trade_date)
        .first()
    )
    if row is None:
        db.add(MarketAssetDaily(asset_key=a.get('key'), trade_date=trade_date, **values, source='akshare'))
    else:
        for k, v in values.items():
            setattr(row, k, v)


def _upsert_bond(db: Session, bond: Dict[str, Any]) -> None:
    trade_date = _to_date(bond.get('trade_date'))
    values = {
        'cn_10y': bond.get('cn_10y'),
        'cn_10y_change_bp': bond.get('cn_10y_change_bp'),
        'us_10y': bond.get('us_10y'),
        'us_10y_change_bp': bond.get('us_10y_change_bp'),
    }
    row = db.query(MarketBondYieldDaily).filter(MarketBondYieldDaily.trade_date == trade_date).first()
    if row is None:
        db.add(MarketBondYieldDaily(trade_date=trade_date, **values, source='akshare'))
    else:
        for k, v in values.items():
            setattr(row, k, v)
