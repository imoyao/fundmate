# -*- coding: utf-8 -*-
"""判断层提示词路径索引（#4205）：紧凑、不挤掉事实包、不触发截断回归。"""

import json

from app.services.manager import manager_narrative_prompt as prompt
from tests.services.test_manager_narrative import BUNDLE

FINGERPRINT = 'f' * 64


def test_user_content_includes_compact_path_hint_without_truncation():
    bundle = dict(BUNDLE, fact_fingerprint=FINGERPRINT)
    content = prompt.build_user_content(bundle, legs='default', fact_fingerprint=FINGERPRINT)
    assert len(content) <= prompt.MAX_FACT_CHARS
    data = json.loads(content)
    assert 'fact_bundle' in data  # 未被截断成 fact_bundle_prefix
    assert 'fact_ref_path_hint' in data
    hint = data['fact_ref_path_hint']
    assert 'attribution.alpha_annual' in hint
    assert 'evidence_anchors.anchors[i].quote' in hint
    assert '[i=0..0]' in hint


def test_path_hint_respects_budget():
    assert prompt.build_path_hint(BUNDLE, budget=0) == ''
    assert prompt.build_path_hint(BUNDLE, budget=10) == ''
    small = prompt.build_path_hint(BUNDLE, budget=120)
    assert small and len(small) <= 120


def test_oversized_bundle_still_truncates_without_path_hint():
    huge = dict(BUNDLE)
    huge['padding'] = 'x' * (prompt.MAX_FACT_CHARS + 100)
    content = prompt.build_user_content(huge, legs='default', fact_fingerprint=FINGERPRINT)
    assert len(content) <= prompt.MAX_FACT_CHARS
    data = json.loads(content)
    assert 'fact_bundle_prefix' in data
    assert 'fact_ref_path_hint' not in data
