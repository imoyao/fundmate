# -*- coding: utf-8 -*-
"""国家队信号派生纯函数单测：档位/方向/水印/配置归一化。

断言口径与前端 `utils/fundfofSources.ts` 对齐：
- |z|≥6 → P1 极端；3≤|z|<6 → P2 异动；|z|<3 不产信号；
- z>0=buy 护盘 / z<0=sell 减持；综合指数 ≤35 强赎回 / ≥65 强申购 作为 P1；
- 水印 `last_scan_day` 之后的交易日才算新信号（不重放历史）。
"""

from datetime import date

from app.services.nt_signal import derive


def _dashboard(z_by_cat, composite=50, day='2026-12-15'):
    cats = [{'id': cid, 'name': cid, 'is_watch': False} for cid in z_by_cat]
    series = {cid: {'z': [z]} for cid, z in z_by_cat.items()}
    return {
        'dates': [day],
        'latest_day': day,
        'categories': cats,
        'series': series,
        'composite': [composite],
    }


def _config(levels=None, directions=None, category_ids=None):
    return derive.normalize_config(
        is_enabled=True,
        levels_raw=','.join(levels) if levels else None,
        directions_raw=','.join(directions) if directions else None,
        category_ids_raw=','.join(category_ids) if category_ids else None,
    )


def test_normalize_config_defaults():
    cfg = _config()
    assert cfg['levels'] == ['P1', 'P2']
    assert cfg['directions'] == ['buy', 'sell']
    assert cfg['category_ids'] == []


def test_normalize_config_filters_illegal():
    cfg = derive.normalize_config(
        is_enabled=True,
        levels_raw='P1,P3,P2',
        directions_raw='buy,hold,sell',
        category_ids_raw='csi300,,csi500',
    )
    assert cfg['levels'] == ['P1', 'P2']
    assert cfg['directions'] == ['buy', 'sell']
    assert cfg['category_ids'] == ['csi300', 'csi500']


def test_level_thresholds():
    assert derive._level_of(6.0) == 'P1'
    assert derive._level_of(-7.2) == 'P1'
    assert derive._level_of(3.0) == 'P2'
    assert derive._level_of(-5.9) == 'P2'
    assert derive._level_of(2.9) is None


def test_derive_signals_direction_and_level():
    # csi300 极端申购 / sse50 异动赎回 / csi500 正常
    d = _dashboard({'csi300': 6.5, 'sse50': -4.2, 'csi500': 1.0}, composite=50)
    cands, day = derive.derive_signals(d, _config(), None)
    assert day == '2026-12-15'
    by_key = {c['source_key']: c for c in cands}
    assert by_key['csi300:buy:P1']['level'] == 'P1'
    assert by_key['sse50:sell:P2']['level'] == 'P2'
    assert 'csi500' not in ' '.join(by_key)


def test_derive_signals_respects_level_filter():
    d = _dashboard({'csi300': 6.5, 'sse50': -4.2}, composite=50)
    cands, _ = derive.derive_signals(d, _config(levels=['P2']), None)
    keys = [c['source_key'] for c in cands]
    assert 'csi300:buy:P1' not in keys  # 极端档未订阅
    assert 'sse50:sell:P2' in keys


def test_derive_signals_respects_direction_filter():
    d = _dashboard({'csi300': 6.5, 'sse50': -4.2}, composite=50)
    cands, _ = derive.derive_signals(d, _config(directions=['buy']), None)
    keys = ' '.join(c['source_key'] for c in cands)
    assert 'sell' not in keys


def test_derive_signals_category_subset():
    d = _dashboard({'csi300': 6.5, 'sse50': -4.2}, composite=50)
    cands, _ = derive.derive_signals(d, _config(category_ids=['csi300']), None)
    assert all(c['source_key'].startswith('csi300:') or c['source_key'].startswith('composite:') for c in cands)


def test_derive_signals_composite_extreme():
    d = _dashboard({'csi300': 1.0}, composite=30)
    cands, _ = derive.derive_signals(d, _config(), None)
    assert any(c['source_key'] == 'composite:sell' and c['level'] == 'P1' for c in cands)
    d2 = _dashboard({'csi300': 1.0}, composite=70)
    cands2, _ = derive.derive_signals(d2, _config(), None)
    assert any(c['source_key'] == 'composite:buy' for c in cands2)


def test_watermark_skips_old_day():
    d = _dashboard({'csi300': 6.5}, day='2026-12-15')
    # 水印 >= 信号日 → 不重放
    cands, day = derive.derive_signals(d, _config(), date(2026, 12, 15))
    assert cands == [] and day is None
    # 水印早一天 → 正常产出
    cands, day = derive.derive_signals(d, _config(), date(2026, 12, 14))
    assert cands and day == '2026-12-15'


def test_disabled_config_no_signals():
    d = _dashboard({'csi300': 6.5}, composite=30)
    cfg = _config()
    cfg['is_enabled'] = False
    assert derive.derive_signals(d, cfg, None) == ([], None)


def test_candidate_has_dedup_key_and_no_advice():
    d = _dashboard({'csi300': 6.5}, composite=50)
    cands, _ = derive.derive_signals(d, _config(), None)
    c = next(c for c in cands if c['source_key'] == 'csi300:buy:P1')
    assert c['dedup_key'].endswith('2026-12-15')
    assert c['source_type'] == 'nt_signal'
    assert c['category'] == 'strategy'
    assert '不构成投资建议' in c['body']
    assert '建议买入' not in c['title'] + c['body']
