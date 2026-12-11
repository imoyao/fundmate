# -*- coding: utf-8 -*-
"""产品 → 温度计绑定：关键词层级、置信度、兜底语义。"""

from app.services.thermometer import binding
from app.services.thermometer.registry import FALLBACK_KEY


def test_name_keyword_binds_dividend():
    verdict = binding.classify_product('华泰柏瑞红利低波ETF联接A')
    assert verdict['key'] == 'dividend'
    assert verdict['confidence'] == 'medium'
    assert verdict['needs_review'] is False
    assert verdict['matched'] == '红利'


def test_user_tag_beats_name_keyword():
    """用户标签是最高置信：名称像军工但用户自己打了「红利」标签，听用户的。"""
    verdict = binding.classify_product('航天军工主题A', tags=['红利'])
    assert verdict['key'] == 'dividend'
    assert verdict['confidence'] == 'high'
    assert '你的标签' in verdict['reason']


def test_group_also_counts_as_explicit():
    verdict = binding.classify_product('某某主题混合', groups=['军工观察仓'])
    assert verdict['key'] == 'military'
    assert verdict['confidence'] == 'high'


def test_convertible_product_binds_convertible_thermometer():
    verdict = binding.classify_product('兴全可转债混合')
    assert verdict['key'] == 'convertible'


def test_balanced_name_binds_composite_with_medium_confidence():
    """均衡型命中综合温度，属于「识别成功」，不该被标成待确认。"""
    verdict = binding.classify_product('全天候多资产策略')
    assert verdict['key'] == FALLBACK_KEY
    assert verdict['confidence'] == 'medium'
    assert verdict['needs_review'] is False


def test_unknown_product_falls_back_and_flags_review():
    """识别不出来的产品不硬猜主题，而是标 needs_review 让人补标签。"""
    verdict = binding.classify_product('某某灵活成长A')
    assert verdict['key'] == FALLBACK_KEY
    assert verdict['confidence'] == 'low'
    assert verdict['needs_review'] is True
    assert '未识别' in verdict['reason']


def test_unrelated_name_does_not_match_substring_accidentally():
    """「航空」不能把「航空航天」以外的普通词误伤；反向也要能命中。"""
    assert binding.classify_product('华夏航空航天混合')['key'] == 'military'
    assert binding.classify_product('南方中证1000指数A')['key'] == FALLBACK_KEY
    assert binding.classify_product('南方中证1000指数A')['needs_review'] is True


def test_summarise_counts_and_names():
    products = [
        {'key': 'dividend', 'symbol': '1', 'name': '红利A', 'origin': 'holding', 'needs_review': False},
        {'key': 'dividend', 'symbol': '2', 'name': '红利B', 'origin': 'watch', 'needs_review': False},
        {'key': 'military', 'symbol': '3', 'name': '军工A', 'origin': 'watch', 'needs_review': True},
    ]
    summary = binding.summarise(products)
    assert summary['dividend']['count'] == 2
    assert summary['dividend']['holding_count'] == 1
    assert summary['dividend']['names'] == ['红利A', '红利B']
    assert summary['military']['needs_review'] == 1
