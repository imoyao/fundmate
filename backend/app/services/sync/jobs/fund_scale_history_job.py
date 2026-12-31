# -*- coding: utf-8 -*-
"""季频规模史（`fund_scale_history`）同步任务：持仓 ∪ 自选池逐只 F10（源 CNB #1941）。

## 为什么要有这个 job（它补的是「有脚本、没人跑」那一格）

`fund_scale_history`（季频总份额 / 期末净资产）此前**只能靠人工跑**
`scripts/backfill_fund_scale_history.py`。后果与 #2120 P0-2（冷集净值那条）同构：

- 用户打开基金详情，RF2「规模暴增」恒显示「规模数据不足 5 期」——
  **不是没有数据源，是没人去抓**；
- 唯一覆盖那 240 只还是当初手动回填的，新进自选 / 换持仓之后永远补不上。

本 job 与 `services/fund/fund_scale_on_demand.py`（打开详情时单只按需补）分工：

| 路径 | 触发 | 覆盖谁 |
|---|---|---|
| 本 job（季频调度） | 每季度首月 2 日 | 持仓 ∪ 自选（**用户可能看、但还没打开**的那批） |
| `fund_scale_on_demand` | 用户打开某只基金详情 | 用户**真的打开**的那只（含榜单点进去的） |

两者幂等、共用唯一写入口 `fund_scale_history_store.save_scale_history`，
重复跑无副作用。

## 成本与限量（data-strategy.md §4.3 第 3 条）

逐只 1 次 F10 `gmbd` 请求（**一次给全史**，不是逐季拉）；目标池 = 持仓 ∪ 自选
（实测 ~240 只，≈2–4 分钟），`MAX_TARGETS=500` 硬上限超限截断并告警。
`__full__` 与空 targets 都表示「无受限目标池」→ **显式跳过，不退化为全库**
（全库 3 万只 ≈ 3 万次请求，必撞限流）。

## 为什么是季频（而不是每日）

季报数据一年只变 4 次（1/4/7/10 月披露上季末），日跑 99.9% 的行无变化——
按 `#1934` 的判据（数据日变化吗），它不该进每日调度，只进季度 cron。
触发日撞休市照跑（`REST_DAY_JOB_NAMES`）：季度窗口 3 个月才一次，
若因周末跳过就要再等 3 个月。
"""

from typing import List, Optional

from loguru import logger

from app.services.common.job_base import SyncJob
from app.services.fund.fund_scale_history_store import save_scale_history

#: 逐只抓取的硬上限：超过即截断并告警，防一次同步变成数小时的外部请求风暴。
MAX_TARGETS = 500
#: 全量占位符：对逐只抓取类 job 不构成有效目标池。
FULL_PLACEHOLDER = '__full__'


class FundScaleHistoryJob(SyncJob):
    """季频规模史（份额 / 净资产 / 申赎）回填 —— 持仓 ∪ 自选池（#1941）。"""

    @property
    def _allow_empty_data(self) -> bool:
        # 目标池为空（或全部抓取失败）时静默跳过，不阻断整体同步。
        # ⚠️ 这里的「空」只可能来自「没给 targets」或「上游抓不到」，
        # 绝不来自「自动放大到全库」——见模块 docstring 的限量纪律。
        return True

    def get_name(self) -> str:
        return 'fund_scale_history'

    def resolve_pool(self, targets: Optional[List[str]]) -> List[str]:
        """解析受限目标池：剔除占位符 / 空值、去重保序、超限截断（同 fund_position）。

        `__full__` 与空列表语义相同 —— 「无受限目标池」，返回空列表由调用方跳过。
        """
        seen: set = set()
        pool: List[str] = []
        for raw in targets or []:
            code = str(raw or '').strip()
            if not code or code == FULL_PLACEHOLDER:
                continue
            if not (len(code) == 6 and code.isdigit()):
                continue  # 规模史只对场外基金裸 6 位码有意义（场内 ETF 走别的源）
            if code in seen:
                continue
            seen.add(code)
            pool.append(code)
        if len(pool) > MAX_TARGETS:
            logger.warning(f'fund_scale_history 目标池 {len(pool)} 只超上限 {MAX_TARGETS}，已截断')
            self.stats['truncated'] = len(pool) - MAX_TARGETS
            pool = pool[:MAX_TARGETS]
        return pool

    def _fetch_data(self, full_sync: bool, targets: List[str]) -> List[dict]:
        """逐只抓 F10 `gmbd` 全史。**不做 targets 为空时取全库的兜底**（见模块 docstring）。"""
        codes = self.resolve_pool(targets)
        if not codes:
            return []

        out: List[dict] = []
        for code in codes:
            try:
                rows = self.adapter.fetch_scale_history(code)
            except Exception as e:  # noqa: BLE001 - 单只失败不拖垮整批
                self.stats.setdefault('errors', []).append(
                    {'target': code, 'stage': 'fund_scale_history_fetch', 'reason': str(e)}
                )
                continue
            if not rows:
                # 上游明确无规模史（新基金 / 未披露）——合法空，记 skipped_targets 供审计
                self.stats.setdefault('skipped_targets', []).append(code)
                continue
            out.append({'fund_code': code, 'rows': rows})
        return out

    def _validate_data(self, raw_data: List[dict]) -> List[dict]:
        return [item for item in raw_data if item.get('fund_code') and item.get('rows')]

    def _deduplicate(self, data: List[dict]) -> List[dict]:
        """按 `fund_code` 去重（同一只基金一次运行里只处理一次）。

        **不按库内已有值过滤**：本 job 的写入对象恰恰是「库里已有行」（覆盖式补正），
        按已有值去重会把要更新的行整批丢掉（`fund_manager` job 踩过同样的坑）。
        """
        seen: set = set()
        deduped: List[dict] = []
        for item in data:
            code = item['fund_code']
            if code in seen:
                continue
            seen.add(code)
            deduped.append(item)
        return deduped

    def _save_data(self, new_data: List[dict]) -> None:
        """按唯一写入口逐只 upsert（每只一次提交：单只失败不回滚已成功的那批）。"""
        inserted_total = updated_total = 0
        for item in new_data:
            try:
                inserted, updated = save_scale_history(self.db, item['fund_code'], item['rows'], commit=False)
            except Exception as e:  # noqa: BLE001 - 单只写库失败不拖垮整批
                self.db.rollback()
                self.stats.setdefault('errors', []).append(
                    {'target': item['fund_code'], 'stage': 'fund_scale_history_save', 'reason': str(e)}
                )
                continue
            self.db.commit()
            inserted_total += inserted
            updated_total += updated
        self.stats['scale_history'] = {'inserted': inserted_total, 'updated': updated_total}
        logger.info(f'规模史写入完成: 新增 {inserted_total} / 覆盖 {updated_total} 期')


__all__ = ['FULL_PLACEHOLDER', 'MAX_TARGETS', 'FundScaleHistoryJob']
