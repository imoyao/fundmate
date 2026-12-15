# -*- coding: utf-8 -*-
"""国家队信号订阅表（家庭级）。

数据准入四问（AGENTS.md「数据策略」）：
  1. 谁在用？—— 探市「国家队ETF」档的信号订阅抽屉（读写本表）+ 每日子扫描 job
     （读本表决定是否投递）。
  2. 什么场景？—— 用户订阅后，fundfof 宽基申赎监控台出现新护盘/减持异动时，
     在站内消息盒收到一条客观提醒。
  3. 缺了会怎样？—— 订阅配置无处落地，「订阅信号」无从谈起；提醒规则只能写死代码。
  4. 成本多大？—— 一家庭一行；每日 job 每家庭一次读 + 至多 7 条通知写入。

设计要点
--------
- **家庭级**：与 notifications 同口径（family_id 隔离），一人订阅全家共享。
- **CSV 存多选项**：levels / directions / category_ids 用逗号分隔字符串存储，
  而非三张关联表——取值域很小（档位 2 / 方向 2 / 类别 7），读多写极少，
  关联表的 JOIN 成本远大于收益。解析/校验收敛在 `services/nt_signal/derive.py`。
- **水印 `last_scan_day`**：记录已扫描到的交易日，job 只处理其后的新交易日，
  避免每次都重放历史异动（去重键虽能兜住重复，但水印省掉无谓的候选构造）。
"""

from sqlalchemy import Boolean, Column, Date, String

from app.core.database import Base, FamilyScopedMixin, PrimaryKeyMixin, TimestampMixin


class NtSignalSubscription(Base, PrimaryKeyMixin, TimestampMixin, FamilyScopedMixin):
    """单个家庭的国家队信号订阅配置（一家庭一行）。"""

    __tablename__ = 'nt_signal_subscriptions'

    is_enabled = Column(Boolean, nullable=False, default=False, comment='总开关（默认关，用户显式订阅才开）')
    #: 档位：P1 极端(|z|≥6) / P2 异动(3≤|z|<6)。CSV，默认两档都要。
    levels = Column(String(16), nullable=False, default='P1,P2', comment='订阅档位 CSV：P1/P2')
    #: 方向：buy 护盘(申购) / sell 减持(赎回)。CSV，默认都要。
    directions = Column(String(16), nullable=False, default='buy,sell', comment='订阅方向 CSV：buy/sell')
    #: 类别 id CSV；空串 = 全部核心类别（is_watch=False 的 6 类）。
    category_ids = Column(String(256), nullable=False, default='', comment='订阅类别 id CSV；空=全部核心类')
    #: 已扫描到的交易日水印（YYYY-MM-DD）；新的一天才构造候选。
    last_scan_day = Column(Date, nullable=True, comment='已扫描到的交易日；只处理其后的新异动')
