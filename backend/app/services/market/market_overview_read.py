# -*- coding: utf-8 -*-
"""探市大类资产观察的**读库组装**层（#3817）。

从 `market_snapshot_store` 拆出：store 只管「写 + 编排」，本模块只管「把库里的行
组装成前端消费的 overview 结构」。拆分动因——读侧判据（按资产取最新、只按可取资产判完整）
让 store 顶穿体量/复杂度闸门（`scripts/guard_service_size.py`），而读组装本身是独立职责。

两个判据（实测前每请求 ~1s，命中后 ~10ms）：
1. **按资产取最新那行**，不要求同日齐：A 股 / 港股 / 美股 / 商品交易日天然错开
   （美股 12-17 收盘对应北京时间 12-18），「同日集齐 20 个品种」在真实交易日几乎不可能，
   于是每请求都判缺 → 退回实时取数；
2. **完整性只按可取资产**（`available=True`）判定：软占位缺行不算缺，缺了按配置 reason
   现场合成占位项，不把「占位没落库」当成「快照不完整」。

组装结构与 `MarketOverviewService.get_overview()` **完全一致**（含 notes / as_of_note），
额外带 from_snapshot / snapshot_date 两个字段，仅用于排障时识别来源。
"""

from datetime import date as date_cls
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.time_utils import now_shanghai
from app.domains.market.models import MarketAssetDaily, MarketBondYieldDaily
from app.services.market.market_asset_config import AS_OF_NOTE, ASSET_CONFIG, OVERVIEW_NOTES
from app.services.market.market_service import (
    ANOMALY_ABS_THRESHOLD,
    ANOMALY_SIGMA_MULTIPLE,
    ANOMALY_SIGMA_WINDOW,
    MarketOverviewService,
)


def _date_str(d: Optional[date_cls]) -> Optional[str]:
    return d.strftime('%Y-%m-%d') if d else None


def _f(v: Any) -> Optional[float]:
    return float(v) if v is not None else None


def _latest_rows_by_asset(db: Session) -> Dict[str, MarketAssetDaily]:
    """每个资产取**自己最新的一行**（asset_key → row）。

    为什么不是「某一天的全部行」：各市场收盘错位，要求同日齐会永远判缺
    （见模块 docstring 判据 1）。查询是「分组取 max(trade_date) 再等值 join」，
    20 个品种 × 一行的索引级开销，与资产总数无关。
    """
    newest = (
        db.query(MarketAssetDaily.asset_key, func.max(MarketAssetDaily.trade_date).label('trade_date'))
        .group_by(MarketAssetDaily.asset_key)
        .subquery()
    )
    rows = (
        db.query(MarketAssetDaily)
        .join(
            newest,
            (MarketAssetDaily.asset_key == newest.c.asset_key) & (MarketAssetDaily.trade_date == newest.c.trade_date),
        )
        .all()
    )
    return {r.asset_key: r for r in rows}


def load_overview_from_db(db: Session) -> Optional[Dict[str, Any]]:
    """读库组装 overview；库里没有任何快照、或缺某个**可取资产**时返回 None。"""
    rows = _latest_rows_by_asset(db)
    latest = max((r.trade_date for r in rows.values()), default=None)
    if latest is None:
        return None

    required = [a['key'] for a in ASSET_CONFIG if a.get('available', True)]
    if any(k not in rows for k in required):
        return None

    bond_row = (
        db.query(MarketBondYieldDaily)
        .filter(MarketBondYieldDaily.trade_date <= latest)
        .order_by(MarketBondYieldDaily.trade_date.desc())
        .first()
    )
    bond_yield = None
    if bond_row:
        bond_yield = {
            'cn_10y': _f(bond_row.cn_10y),
            'cn_10y_change_bp': _f(bond_row.cn_10y_change_bp),
            'us_10y': _f(bond_row.us_10y),
            'us_10y_change_bp': _f(bond_row.us_10y_change_bp),
            'trade_date': _date_str(bond_row.trade_date),
        }

    groups_map: Dict[str, List[Dict[str, Any]]] = {c: [] for c in MarketOverviewService.CATEGORY_ORDER}
    unavailable_count = 0
    anomaly_count = 0
    for asset in ASSET_CONFIG:
        if asset['key'] in rows:
            item = _asset_item_from_row(asset, rows[asset['key']])
        else:
            # 软占位没落库（见 store 的 `_upsert_asset` 日期回退）：按配置原因现场合成，
            # 结构对齐实时路径，前端无需区分来源。
            item = MarketOverviewService._unavailable_item(asset, asset.get('reason', '暂无可靠数据源'))
        if not item['available']:
            unavailable_count += 1
        if item['anomaly']:
            anomaly_count += 1
        groups_map.setdefault(asset['category'], []).append(item)

    groups = [
        {'category': c, 'assets': groups_map[c]} for c in MarketOverviewService.CATEGORY_ORDER if groups_map.get(c)
    ]
    return {
        'updated_at': now_shanghai().strftime('%Y-%m-%d %H:%M:%S'),
        'as_of_note': AS_OF_NOTE,
        'groups': groups,
        'unavailable_count': unavailable_count,
        'anomaly_count': anomaly_count,
        'bond_yield': bond_yield,
        'notes': list(OVERVIEW_NOTES),
        'from_snapshot': True,
        'snapshot_date': _date_str(latest),
    }


def _asset_item_from_row(asset: Dict[str, Any], row: MarketAssetDaily) -> Dict[str, Any]:
    """把一行快照还原成前端消费的资产项（结构对齐实时路径）。"""
    position = None
    if row.position_percentile is not None:
        position = {
            'percentile': _f(row.position_percentile),
            'label': row.position_label,
            'basis': row.position_basis,
            'window': row.position_window,
        }
    anomaly = None
    if row.anomaly:
        anomaly = {
            'rule': row.anomaly_rule,
            'sigma': _f(row.anomaly_sigma),
            'sigma_window': ANOMALY_SIGMA_WINDOW,
            'sigma_multiple': ANOMALY_SIGMA_MULTIPLE,
            'abs_threshold': ANOMALY_ABS_THRESHOLD,
            'today_pct': _f(row.change_pct),
            'basis_note': row.anomaly_basis_note,
        }
    return {
        'key': asset['key'],
        'name': asset['name'],
        'category': asset['category'],
        'available': bool(row.available),
        'change_pct': _f(row.change_pct),
        'trade_date': _date_str(row.trade_date),
        'data_asof': row.data_asof,
        'position': position,
        'anomaly': anomaly,
        'caliber': asset.get('caliber'),
        'reason': row.reason,
    }
