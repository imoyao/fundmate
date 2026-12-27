# -*- coding: utf-8 -*-
"""报告快照入库、幂等、隔离、上期对比与多版本对照（#4168 / P3）。"""

from __future__ import annotations

import copy
import re
from datetime import datetime

from app.services.manager import manager_report_snapshot as snaps
from tests.services.test_manager_narrative import BUNDLE, FINGERPRINT, _payload
from tests.services.test_manager_report_html import _series

MGR_CODE = 'abcdef123456'
USER_ID = 42
FAMILY_ID = 7


def _fact() -> dict:
    return dict(BUNDLE, fact_fingerprint=FINGERPRINT, name='梁辰', mgr_code=MGR_CODE, company='易方达')


def _narrative(**overrides):
    payload = _payload()
    payload.update(overrides)
    return payload


def _save(db, fact=None, series=None, narrative=None, **kwargs):
    return snaps.save_snapshot(
        db,
        user_id=kwargs.pop('user_id', USER_ID),
        family_id=kwargs.pop('family_id', FAMILY_ID),
        mgr_code=MGR_CODE,
        legs=kwargs.pop('legs', 'default'),
        audience=kwargs.pop('audience', 'public'),
        fact=fact if fact is not None else _fact(),
        series=series if series is not None else _series(),
        narrative=narrative,
        html_bytes=kwargs.pop('html_bytes', 1024),
        model_source=kwargs.pop('model_source', ''),
    )


def test_save_snapshot_idempotent_and_user_isolated(db):
    first = _save(db)
    second = _save(db)
    assert first['id'] == second['id']
    assert len(snaps.list_snapshots(db, USER_ID, FAMILY_ID)) == 1

    other_user = _save(db, user_id=USER_ID + 1)
    assert other_user['id'] != first['id']
    assert snaps.get_snapshot(db, USER_ID + 1, first['id']) is None
    assert snaps.get_snapshot(db, USER_ID, other_user['id']) is None
    assert len(snaps.list_snapshots(db, USER_ID, FAMILY_ID + 1)) == 0


def test_snapshot_render_is_deterministic_and_strips_private_fields(db):
    narrative = _narrative()
    row_data = _save(db, narrative=narrative)
    row = snaps.get_snapshot(db, USER_ID, row_data['id'])
    html_text = snaps.render_snapshot_html(row)
    assert not re.search(r'<link\b|<script[^>]+src=|@import|url\(\s*https?://', html_text, re.I)
    assert 'echarts.init' in html_text
    assert '梁辰' in html_text
    assert 'representative_products' not in html_text
    assert row_data['summary']
    assert row_data['key_numbers']['alpha_annual'] is not None


def test_compare_with_previous_first_generation(db):
    current = _save(db)
    row = snaps.get_snapshot(db, USER_ID, current['id'])
    diff = snaps.compare_with_previous(db, USER_ID, row)
    assert diff['first_generated'] is True
    assert diff['previous'] is None
    assert '首次生成' in diff['notice']
    assert diff['key_number_changes'] == []


def test_compare_with_previous_detects_verdict_rules_and_numbers(db):
    first_fact = _fact()
    first_fact['attribution']['alpha_annual'] = 2.0
    first_fact['conclusion']['summary'] = '旧结论：暂不跟踪'
    first_fact['conclusion']['rules'][0]['passed'] = False
    _save(db, fact=first_fact)

    next_fact = copy.deepcopy(first_fact)
    next_fact['attribution']['alpha_annual'] = 5.5
    next_fact['conclusion']['summary'] = '新结论：值得跟踪'
    next_fact['conclusion']['rules'][0]['passed'] = True
    next_fact['fact_fingerprint'] = 'fp-next'
    second = _save(db, fact=next_fact)

    row = snaps.get_snapshot(db, USER_ID, second['id'])
    diff = snaps.compare_with_previous(db, USER_ID, row)
    assert diff['first_generated'] is False
    assert diff['verdict_change']['changed'] is True
    assert diff['verdict_change']['previous'] == '旧结论：暂不跟踪'
    assert diff['verdict_change']['current'] == '新结论：值得跟踪'
    assert any(c['key'] == 'alpha_annual' and c['delta'] == 3.5 for c in diff['key_number_changes'])
    assert diff['condition_changes']


def test_multi_version_compare_grouped_by_prompt_version(db):
    first = _save(db, narrative=_narrative(prompt_version='lm-v2'))
    second = _save(
        db,
        fact=dict(_fact(), fact_fingerprint='fp-v3'),
        narrative=_narrative(prompt_version='lm-v3', contract_version='v2'),
        model_source='byok-model',
    )
    result = snaps.compare_snapshots(db, USER_ID, first['id'], second['id'])
    assert result['same_mgr'] is True
    assert result['same_prompt_version'] is False
    assert result['left']['prompt_version'] == 'lm-v2'
    assert result['right']['prompt_version'] == 'lm-v3'
    assert result['right']['model_source'] == 'byok-model'
    assert snaps.compare_snapshots(db, USER_ID, first['id'], 999999) == {}


def test_created_at_is_serialized(db):
    row_data = _save(db)
    assert isinstance(datetime.fromisoformat(row_data['created_at']), datetime)
