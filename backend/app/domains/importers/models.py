# -*- coding: utf-8 -*-
"""导入域模型：产品名称别名表（#3643 补码记忆层①）。

- 系统级共享（owner 2026-12-14 裁定）：单机/单家庭安装内不绑用户，将来真做
  SaaS 多租户时另行评估加租户键——本表**没有** user/family 维度。
- 永不过期：别名是用户在导入 commit 时亲自确认的映射，不可再推导，删除 =
  周期性重复劳动；纠正走改码（prev_symbol 留痕），不走 TTL（同卡裁定）。
- 写入只发生在导入 commit 成功后（见 importer/name_alias.record_import_aliases）；
  解析期 enrich 先查本表、再查账本名称反查（三级链 ①→②→③，链序只在
  name_alias.fill_symbols_from_memory 的调用处定义）。
"""

from sqlalchemy import Column, Index, String

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin


class ProductNameAlias(Base, PrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'product_name_aliases'
    __table_args__ = (
        Index('uq_product_name_aliases_norm', 'normalized_name', unique=True),
        {'comment': '产品名称别名（导入补码记忆层，#3643）'},
    )

    #: 归一化产品名（NFKC 全半角归一 + 去除全部空白 + 大写），判重与检索键
    normalized_name = Column(String(120), nullable=False, comment='归一化产品名')
    #: 最近一次见到的原始产品名（归一化名会变大写，展示用原文）
    name = Column(String(120), nullable=False, comment='原始产品名（展示用）')
    #: 用户确认（或渠道导出带出）的产品代码；OTC 裸码 / 场内带前缀，原样存
    symbol = Column(String(30), nullable=False, comment='确认的产品代码')
    asset_type = Column(String(20), default='fund', nullable=False, comment='资产类型（v1 仅 fund）')
    #: user_confirmed = 导入 commit 确认（本卡唯一写入值）；inferred 预留给
    #: 可再推导的自动建议（那类才谈过期），**本期不写**。
    origin = Column(String(20), default='user_confirmed', nullable=False, comment='映射来源')
    #: 最后一次确认时的导入来源（licaitong_fund / ths_stock / manual…），审计用
    source_hint = Column(String(30), default='', nullable=False, comment='最后确认来源')
    #: 改码前的旧代码（留痕不静默删，对齐 #3448「不替用户删确认结果」）
    prev_symbol = Column(String(30), nullable=True, comment='改码前旧代码')
