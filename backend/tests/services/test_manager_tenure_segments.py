# -*- coding: utf-8 -*-
"""#3719 任期分段纯函数：共管 / 在任 / 重叠 / 空数据 / 裁剪。

无 DB、无网络，直接喂构造行，判定全在 app.services.manager.manager_tenure_segments。
"""

from datetime import date

from app.services.manager.manager_tenure_segments import (
    as_bool,
    as_date,
    build_overlay_bands,
    clip_segments,
    normalize_segments,
    sort_segments,
)


def _seg(name, begin, end=None, *, code=None, current=None):
    """构造一段归一化段（测试夹具，字段与 normalize_segments 出参一致）。"""
    return {
        'manager_name': name,
        'manager_code': code,
        'begin_date': as_date(begin),
        'end_date': as_date(end),
        'is_current': bool(current) if current is not None else end is None,
        'days_in_office': None,
    }


def test_normalize_兼容两套字段名与在任空值():
    rows = [
        # fundfof 形态：begin_date / is_current / end_date=None
        {
            'manager_name': '陈宇庭',
            'manager_code': 'HPSN0000000000001358',
            'begin_date': '2026-07-10',
            'end_date': None,
            'is_current': 1,
            'days_in_office': '110',
        },
        # 本地 manager_tenures 投影形态：start_date / current / 「至今」
        {
            'manager_name': '林英睿',
            'manager_code': 'HPSN0000000000001348',
            'start_date': '2016-12-16',
            'end_date': '至今',
            'current': 0,
        },
    ]
    out = normalize_segments(rows)
    assert len(out) == 2
    a = out[0]
    assert a['begin_date'] == date(2026, 7, 10)
    assert a['end_date'] is None and a['is_current'] is True
    assert a['days_in_office'] == 110
    # end_date='至今' → None → 在任，即使 current=0（源标记滞后也不信）
    assert out[1]['end_date'] is None and out[1]['is_current'] is True


def test_normalize_丢弃无姓名无效日期与倒序区间():
    rows = [
        {'manager_name': '', 'begin_date': '2020-01-01'},
        {'manager_name': '甲', 'begin_date': 'bad-date'},
        {'manager_name': '乙', 'begin_date': '2020-05-01', 'end_date': '2019-01-01'},
        {'manager_name': '丙', 'begin_date': '2020/01/02'},
    ]
    out = normalize_segments(rows)
    assert [s['manager_name'] for s in out] == ['丙']
    assert out[0]['begin_date'] == date(2020, 1, 2)


def test_as_bool_多形态():
    assert as_bool(True) and as_bool(1) and as_bool('yes') and as_bool('是')
    assert not as_bool(0) and not as_bool('false') and not as_bool(None)


def test_sort_按起始日稳定定序():
    segs = [_seg('后', '2021-01-01'), _seg('先', '2019-01-01')]
    assert [s['manager_name'] for s in sort_segments(segs)] == ['先', '后']


def test_clip_裁到视图轴且保留在任为空():
    segs = [
        _seg('早', '2015-01-01', '2016-01-01'),  # 完全在轴左
        _seg('中', '2020-01-01', '2021-01-01'),  # 部分重叠
        _seg('在任', '2021-06-01', None),  # 在任，延伸到轴末
        _seg('晚', '2030-01-01'),  # 完全在轴右
    ]
    out = clip_segments(segs, date(2020, 6, 1), date(2022, 1, 1))
    names = [s['manager_name'] for s in out]
    assert names == ['中', '在任']
    assert out[0]['begin_date'] == date(2020, 6, 1)  # 起始被夹到轴起点
    assert out[0]['end_date'] == date(2021, 1, 1)
    assert out[1]['end_date'] is None  # 在任段不被改写成「截至视图末日」


def test_共管_同日多经理合并为一段():
    segs = [
        _seg('甲', '2020-01-01', '2020-12-31'),
        _seg('乙', '2020-03-01', '2020-09-30'),
    ]
    bands = build_overlay_bands(segs, date(2020, 1, 1), date(2020, 12, 31))
    assert len(bands) == 3
    assert bands[0]['managers'][0]['name'] == '甲' and not bands[0]['is_co_managed']
    assert bands[1]['is_co_managed'] is True
    assert [m['name'] for m in bands[1]['managers']] == ['甲', '乙']
    assert bands[2]['is_co_managed'] is False


def test_在任_末尾段延伸到视图末日且标记在任():
    segs = [_seg('甲', '2020-01-01', '2020-06-30'), _seg('乙', '2020-07-01', None)]
    bands = build_overlay_bands(segs, date(2020, 1, 1), date(2020, 12, 31))
    assert len(bands) == 2
    assert bands[1]['start'] == '2020-07-01'
    assert bands[1]['end'] == '2020-12-31'  # 延伸到视图末日
    assert bands[1]['is_current'] is True
    assert bands[0]['is_current'] is False


def test_重叠_部分重叠产生共管带并在结束处断开():
    segs = [
        _seg('甲', '2020-01-01', '2020-08-31'),
        _seg('乙', '2020-06-01', '2020-12-31'),
    ]
    bands = build_overlay_bands(segs, date(2020, 1, 1), date(2020, 12, 31))
    assert [b['is_co_managed'] for b in bands] == [False, True, False]
    assert bands[1]['start'] == '2020-06-01' and bands[1]['end'] == '2020-08-31'


def test_同名不同code去重_不误判共管():
    # fundfof 001763 实测：刘晓龙两行同日期、不同 code，是一个人不是共管
    segs = [
        _seg('刘晓龙', '2015-12-09', '2017-03-28', code='A'),
        _seg('刘晓龙', '2015-12-09', '2017-03-28', code='B'),
    ]
    bands = build_overlay_bands(segs, date(2016, 1, 1), date(2016, 12, 31))
    assert len(bands) == 1
    assert len(bands[0]['managers']) == 1
    assert bands[0]['is_co_managed'] is False


def test_空数据_返回空色带():
    assert build_overlay_bands([], date(2020, 1, 1), date(2020, 12, 31)) == []


def test_在任段在后续视图仍显示_不因起始日早于视图而隐藏():
    # 在任经理（end_date=None）延伸到任意后续视图，不能按「起始日 < 视图起点」裁掉
    bands = build_overlay_bands([_seg('甲', '2020-01-01')], date(2021, 1, 1), date(2021, 12, 31))
    assert len(bands) == 1
    assert bands[0]['is_current'] is True


def test_视图无交集返回空():
    segs = [_seg('甲', '2020-01-01', '2020-06-30')]
    assert build_overlay_bands(segs, date(2021, 1, 1), date(2021, 6, 1)) == []


def test_to_dto_日期转ISO():
    from app.services.manager.manager_tenure_segments import to_dto

    dto = to_dto(_seg('甲', '2020-01-01', None, code='C'))
    assert dto['begin_date'] == '2020-01-01'
    assert dto['end_date'] is None
    assert dto['manager_code'] == 'C'
