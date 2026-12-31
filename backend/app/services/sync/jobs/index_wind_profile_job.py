# -*- coding: utf-8 -*-
"""万得系指数档案同步任务（发布机构 / 基期 / 基点 / 成份个数）。

补的经典「空壳」缺口：万得系在 `index_catalog` 只有 (code, name)，详情页的
发布日期/样本数/发布机构全称靠中证官网取（不收录万得自有指数）。本 job 经
`adapters/wind_index_profile` 走 Wind 聚合网关 `get_index_basicinfo` 补齐，
落 `market_multi_items`（source='wind_index_profile'），读路径在
`services/index/index_valuation_lookup`（供 index_profile 聚合消费）。

目标池 = `index_catalog` 里 source='wind' 的条目（与 WIND_INDEX_CATALOG_PAIRS
同源，名录随月下重建自动增删，无需在本 job 再维护一份清单）。

降级语义（与 index_daily 的 Wind 路一致，#2476）：
- 未配置 Token / 地址 → `stats['degraded']` + warning，不进 errors——可选组件
  不可用不是数据故障；
- 配了但上游失败 → 进 `stats['errors']`（真故障）；
- 单只失败不拖垮整批（best-effort）。
"""

from typing import List, Optional

from loguru import logger
from sqlalchemy import func

from app.domains.indices.models import IndexCatalog
from app.domains.temperature.models import MarketMultiItem
from app.services.adapters import wind_index_profile
from app.services.common.job_base import SyncJob


class IndexWindProfileSyncJob(SyncJob):
    batch_size = 10  # 每目标 1 个 HTTP 请求（initialize + call），无需大

    @property
    def _allow_empty_data(self) -> bool:
        # 非交易日 / 上游空返回静默跳过，不阻断整体
        return True

    def get_name(self) -> str:
        return 'index_wind_profile'

    def _count_total(self, targets: Optional[List[str]], fetched: int) -> int:
        """分母 = 名录里 source='wind' 的真实条数（`__full__` 占位符不代表 1 只）。"""
        if not targets or (len(targets) == 1 and targets[0] == '__full__'):
            return len(self._catalog_targets())
        return super()._count_total(targets, fetched)

    def _catalog_targets(self) -> List[tuple]:
        rows = self.db.query(IndexCatalog.index_code, IndexCatalog.name).filter(IndexCatalog.source == 'wind').all()
        return [(str(code), str(name)) for code, name in rows if code and name]

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        if not wind_index_profile.is_available():
            self.stats['degraded'] = self.stats.get('degraded', 0) + 1
            self.logger.warning('Wind 聚合网关未配置（Token / 地址），跳过指数档案同步（降级，不进 errors）')
            return []
        pairs = self._catalog_targets()
        out: List[dict] = []
        for code, name in pairs:
            try:
                row = wind_index_profile.fetch_index_profile(code, name)
            except Exception as e:
                self.logger.warning(f'指数档案 {code}({name}) 获取失败: {e}')
                self.stats.setdefault('errors', []).append(
                    {'index_code': code, 'stage': 'fetch_profile', 'error': str(e)}
                )
                continue
            if row is not None:
                out.append(row)
        return out

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [r for r in raw_data if r.get('index_code')]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        seen = set()
        out = []
        for row in data:
            code = row['index_code']
            if code in seen:
                continue
            seen.add(code)
            out.append(row)
        return out

    def _save_data(self, new_data: List[dict]) -> None:
        if not new_data:
            return
        from app.core.time_utils import today_shanghai

        today = today_shanghai()
        # 按 source 删当天重插（与温度计「按 source 删当天重插」同口径）：
        # 档案是快照不是历史序列，重跑覆盖当日，不留隔日旧值。
        self.db.query(MarketMultiItem).filter(
            MarketMultiItem.source == wind_index_profile.SOURCE,
            func.date(MarketMultiItem.collected_at) == today,
        ).delete(synchronize_session=False)
        for row in new_data:
            self.db.add(
                MarketMultiItem(
                    source=wind_index_profile.SOURCE,
                    item_type='index',
                    item_code=row['index_code'],
                    item_name=row.get('index_name') or row['index_code'],
                    data={
                        'publisher_full_name': row.get('publisher_full_name'),
                        'base_date': row.get('base_date'),
                        'base_point': row.get('base_point'),
                        'constituent_count': row.get('constituent_count'),
                    },
                    collected_at=today,
                    stale=False,
                )
            )
        self.db.commit()
        logger.info(f'指数档案同步完成：{len(new_data)} 条（source={wind_index_profile.SOURCE}）')
