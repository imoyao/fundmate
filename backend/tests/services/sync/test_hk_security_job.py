# -*- coding: utf-8 -*-
"""港股名录补录：代码形态归一 + 本地 job 补录/幂等。"""

import pytest

from app.domains.funds.models import FundHolding
from app.domains.securities.models import Security
from app.domains.watchlist.models import WatchlistItem
from app.services.hk_security_basics import collect_hk_candidates, to_security_code
from app.services.sync.jobs.hk_security_job import HKSecuritySyncJob


def _holding(db, fund_code, stock_code, stock_name):
    db.add(
        FundHolding(
            fund_code=fund_code,
            report_period='2026Q2',
            holding_basis='top10',
            stock_code=stock_code,
            stock_name=stock_name,
            ratio=0.09,
            source='eastmoney',
        )
    )


@pytest.mark.parametrize(
    'raw, expected',
    [
        ('HK00700', '00700.HK'),
        ('hk700', '00700.HK'),
        ('00700.HK', '00700.HK'),
        ('03690.HK', '03690.HK'),
        ('600519', None),  # A 股裸码不猜港股
        ('SH600519', None),
        ('', None),
    ],
)
def test_to_security_code(raw, expected):
    assert to_security_code(raw) == expected


def test_collect_hk_candidates_prefers_fund_holding_name(db):
    _holding(db, '005827', '00700', '腾讯控股')
    _holding(db, '163417', '00700', '腾讯控股')
    db.add(WatchlistItem(symbol='HK03690', name='美团-W', market='HK', asset_type='stock', family_id=1))
    db.commit()

    candidates = {c['symbol']: c['name'] for c in collect_hk_candidates(db)}
    assert candidates['00700.HK'] == '腾讯控股'
    assert candidates['03690.HK'] == '美团-W'


def test_hk_security_job_upserts_with_hkd_and_fixes_wrong_currency(db):
    # 存量腾讯记录币种错误（CNY/sector=银行）：job 只纠市场/币种/名称，不动 sector
    db.add(Security(symbol='00700.HK', name='腾讯', market='CN_HK', type='stock', currency='CNY', sector='银行'))
    _holding(db, '005827', '00700', '腾讯控股')
    _holding(db, '005827', '03690', '美团-W')
    db.commit()

    job = HKSecuritySyncJob(None, db)
    job._save_data(job._deduplicate(job._validate_data(job._fetch_data(False, []))))

    tencent = db.query(Security).filter_by(symbol='00700.HK').one()
    assert tencent.name == '腾讯控股'
    assert tencent.currency == 'HKD'
    assert tencent.sector == '银行'  # 人工字段不覆盖

    meituan = db.query(Security).filter_by(symbol='03690.HK').one()
    assert meituan.name == '美团-W'
    assert meituan.market == 'CN_HK'
    assert meituan.currency == 'HKD'
    assert meituan.sector is None


def test_hk_security_job_idempotent(db):
    _holding(db, '005827', '00700', '腾讯控股')
    db.commit()

    job = HKSecuritySyncJob(None, db)
    data = job._deduplicate(job._validate_data(job._fetch_data(False, [])))
    job._save_data(data)
    first = job.stats['success']

    job2 = HKSecuritySyncJob(None, db)
    job2._save_data(data)
    assert first == 1
    assert job2.stats['success'] == 0  # 无变化，幂等
    assert db.query(Security).filter_by(symbol='00700.HK').count() == 1
