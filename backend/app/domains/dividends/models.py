# -*- coding: utf-8 -*-
"""股息目标模型（#872）。

**为什么不建「分红事件表」**：现金分红 / 红利再投 / 送股 / 红利税的事实来源已经是
`transactions`（导入链路与手动记账写入），再建一张事件表就是把同一事实存两遍，
必然出现「流水有、事件表没有」的漂移。本域只补一份**用户私有配置**——
家庭级股息目标；逐持仓的实际股息率由 `services/dividend/dividend_service.py` 实时从流水算，
不落库，因此不存在「配置与流水两套真值」的问题。

2026-12-18 新增 ``FundDividend`` 是**公开基金分红档案**（哪只基金哪天登记、每份
派多少），来自易方达公开接口，与「用户是否收到这笔钱」无关。它与 transactions 的
关系是「公告事实 → 用户流水」而非同一事实存两遍：流水仍是用户到账的唯一真源。
"""

from sqlalchemy import Column, Date, Numeric, String, UniqueConstraint

from app.core.database import Base, FamilyScopedMixin, PrimaryKeyMixin, TimestampMixin


class DividendTarget(Base, PrimaryKeyMixin, TimestampMixin, FamilyScopedMixin):
    """家庭级股息目标：期望的年化股息率（%）。

    一个家庭一条（`uq_dividend_target_family`）：目标是组合层面的一个数
    （issue #872 的「股息目标组合」，如年化股息率 ≥ 4%），不做逐持仓多目标——
    逐持仓只呈现**实际**值，避免「给每只标的设目标」把配置面撑爆。
    """

    __tablename__ = 'dividend_targets'
    __table_args__ = (UniqueConstraint('family_id', name='uq_dividend_target_family'),)

    target_yield_pct = Column(Numeric(6, 2), nullable=False, comment='目标年化股息率(%)，如 4.00')
    notes = Column(String(200), nullable=True, comment='目标备注（如"退休现金流规划"）')


class FundDividend(Base, PrimaryKeyMixin, TimestampMixin):
    """公开基金分红档案（易方达 ``etf/dividends`` 实测 6 字段）。

    记录基金**公告层面**的分红事件：权益登记日 / 分红基准日 / 每份派息 / 场内与
    场外发放日。字段口径以官方 catalog 为准（``cashDvdPerShTax`` 为元/份，直接
    展示不换算）。不是用户到账流水——到账/再投事实仍只存 ``transactions``。

    写链路：``services/sync/jobs/fund_dividend_job.py``，按
    (fund_code, ex_record_date) 覆盖式 upsert，``source`` 记来源。
    """

    __tablename__ = 'fund_dividends'

    fund_code = Column(String(10), nullable=False, comment='基金代码（如 510880）')
    ex_record_date = Column(Date, nullable=False, comment='权益登记日（eqyRecordDt）')
    benefit_date = Column(Date, comment='分红计算基准日（dvdBenDt）')
    cash_per_share = Column(Numeric(12, 6), comment='每份分红金额（元，cashDvdPerShTax）')
    pay_date = Column(Date, comment='场内红利发放日（payDt）')
    offmarket_pay_date = Column(Date, comment='场外红利发放日（divPayDt）')
    source = Column(String(20), default='efund', comment='数据来源')

    __table_args__ = (UniqueConstraint('fund_code', 'ex_record_date', name='uq_fund_dividend_code_date'),)
