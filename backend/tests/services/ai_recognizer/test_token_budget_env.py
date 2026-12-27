# -*- coding: utf-8 -*-
"""全站 token 预算唯一 ENV 口径与 BYOK 不计账判据（#4080）。

用户 2026-12-25 拍板：只统一「全站 token 预算」，次数配额（OCR_DAILY_QUOTA 等）
维持原样，前端额度配置后置。本组用例锁定三件事：
1. 全站 token 预算只有一个 ENV 入口与保守默认值；
2. 系统档（charge=system）累加全站账本，BYOK（user）与免费档（free）不占；
3. 按 feature 的次数配额不受本口径影响，仍对系统档与 BYOK 同时生效。
"""

import pytest

from app.core.exceptions import SBException
from app.services.ai_recognizer import guards, token_budget, usage_stats


@pytest.fixture(autouse=True)
def _reset_warn_state():
    token_budget._warned_periods.clear()
    yield
    token_budget._warned_periods.clear()


class TestSingleEnvBudget:
    def test_conservative_default_and_env_override(self, monkeypatch):
        monkeypatch.delenv('ARK_DAILY_TOKEN_BUDGET', raising=False)
        assert token_budget.daily_budget() == token_budget.DEFAULT_DAILY_TOKEN_BUDGET
        assert token_budget.DEFAULT_DAILY_TOKEN_BUDGET == 300000
        monkeypatch.setenv('ARK_DAILY_TOKEN_BUDGET', '120000')
        assert token_budget.daily_budget() == 120000

    @pytest.mark.parametrize('bad', ['0', '-1'])
    def test_non_positive_budget_does_not_lock_site(self, monkeypatch, bad):
        """误设 0/负数兜底为 1，避免全站被自己的预算配置锁死。"""
        monkeypatch.setenv('ARK_DAILY_TOKEN_BUDGET', bad)
        assert token_budget.daily_budget() == 1


class TestChargeScope:
    def test_only_system_charge_counts_against_sitewide_tokens(self, db, monkeypatch):
        monkeypatch.setenv('ARK_DAILY_TOKEN_BUDGET', '10000')
        assert token_budget.used_tokens() == 0

        usage_stats.record({'total_tokens': 1200, 'prompt_tokens': 800, 'completion_tokens': 400}, charge='system')
        assert token_budget.used_tokens() == 1200

        usage_stats.record({'total_tokens': 9999}, charge='user')
        usage_stats.record({'total_tokens': 9999}, charge='free')
        assert token_budget.used_tokens() == 1200

    def test_byok_bypasses_budget_check_even_when_exhausted(self, db, monkeypatch):
        monkeypatch.setenv('ARK_DAILY_TOKEN_BUDGET', '1000')
        usage_stats.record({'total_tokens': 1000}, charge='system')
        with pytest.raises(SBException):
            guards.assert_available(1, check_budget=True)
        guards.assert_available(1, check_budget=False)  # BYOK / 免费档不烧系统预算


class TestFeatureQuotaUnchanged:
    def test_ocr_daily_quota_still_applies_to_every_user(self, db, monkeypatch):
        """本期不动次数配额：默认值 5 且仍按 (user_id, feature, period_date) 计次。"""
        assert guards.OCR_DAILY_QUOTA == 5
        monkeypatch.delenv('ARK_DAILY_TOKEN_BUDGET', raising=False)
        status = guards.consume_usage(42, feature='ocr_import')
        assert status['quota'] == 5
        assert status['used'] == 1
        assert guards.check_usage(42, feature='ocr_import')['remaining'] == 4
