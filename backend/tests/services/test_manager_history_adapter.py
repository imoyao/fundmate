# -*- coding: utf-8 -*-
"""F10 经理页表 B（历任基金一览）解析测试（#4197）。

只喂构造 HTML 夹具（结构照 2026-12 对 005827 / 000085 / 002190 的实测取样），
不联网、不落库。钉住三条口径：

1. 表 B 段落按 ``jl_office`` 切、标题里的 ``<a>`` 是经理姓名（**不猜归属**）；
2. 行判据是「9 列 + 首列 6 位基金码 + 起始日可解析」；``至今`` → ``is_current=True``；
3. 「管理人：<公司简称>」缺失时返回 ``None``，**不编公司名**。
"""

from datetime import date

from app.services.adapters.manager_history import (
    ManagerHistoryAdapter,
    parse_history_page,
)

_TITLE = '<div class="w782 jloff_tit"><label><a href="/jjjl_1.html">{name}</a>历任基金一览</label></div>'


def _row(cells):
    tds = ''.join(f'<td>{c}</td>' for c in cells)
    return f'<tr>{tds}</tr>'


def _section(name, rows):
    head = '<tr><th>基金代码</th><th>基金名称</th><th>基金类型</th><th>起始时间</th><th>截止时间</th><th>任职天数</th><th>任职回报</th><th>同类平均</th><th>同类排名</th></tr>'
    return (
        '<div class="jl_office">'
        + _TITLE.format(name=name)
        + '<table class="w782 comm jloff">'
        + head
        + ''.join(rows)
        + '</table></div>'
    )


_HTML = (
    '<html><body><div class="box"><span>管理人：<a href="#">易方达基金</a></span>'
    + _section(
        '张坤',
        [
            _row(
                [
                    '005827',
                    '易方达蓝筹精选混合',
                    '混合型-偏股',
                    '2018-09-05',
                    '至今',
                    '2890天',
                    '112.5%',
                    '35.1%',
                    '21|1520',
                ]
            ),
            _row(
                [
                    '000085',
                    '博时主题行业混合',
                    '混合型-偏股',
                    '2014-01-01',
                    '2015-06-01',
                    '516天',
                    '40.2%',
                    '20.0%',
                    '10|800',
                ]
            ),
            # 畸形：列数不足（8 列）→ 丢弃
            _row(['110011', '易方达中小盘', '混合型', '2010-01-01', '2012-01-01', '730天', '10%', '5%']),
            # 畸形：首列不是 6 位基金码 → 丢弃
            _row(['合计', '—', '—', '—', '—', '—', '—', '—', '—']),
        ],
    )
    + _section(
        '杨思亮',
        [
            _row(
                [
                    '002190',
                    '农银新能源主题',
                    '混合型-灵活',
                    '2021-05-01',
                    '2024-03-01',
                    '1035天',
                    '5.0%',
                    '1.0%',
                    '300|900',
                ]
            )
        ],
    )
    + '</div></body></html>'
)


def test_parse_company_name_and_two_sections():
    parsed = parse_history_page(_HTML)
    assert parsed['company_name'] == '易方达基金'
    rows = parsed['table_b']
    assert len(rows) == 3
    by_fund = {(r['manager_name'], r['fund_code']): r for r in rows}

    current = by_fund[('张坤', '005827')]
    assert current['start_date'] == date(2018, 9, 5)
    assert current['end_date'] is None and current['is_current'] is True
    assert current['return_text'] == '112.5%'

    ended = by_fund[('张坤', '000085')]
    assert ended['start_date'] == date(2014, 1, 1)
    assert ended['end_date'] == date(2015, 6, 1) and ended['is_current'] is False

    other = by_fund[('杨思亮', '002190')]
    assert other['fund_type'] == '混合型-灵活'


def test_missing_company_and_section_without_title():
    html = (
        '<div class="jl_office"><div class="w782 jloff_tit"><label>无链接标题</label></div>'
        '<table>'
        + _row(['005827', '某基金', '混合型', '2020-01-02', '至今', '10天', '--', '--', '--'])
        + '</table></div>'
    )
    parsed = parse_history_page(html)
    assert parsed['company_name'] is None
    assert parsed['table_b'] == [], '取不到经理名时整段跳过，不把行挂错人'


def test_invalid_start_date_dropped():
    html = _section(
        '张三',
        [_row(['005827', '某基金', '混合型', '无效日期', '至今', '10天', '--', '--', '--'])],
    )
    parsed = parse_history_page(html)
    assert parsed['table_b'] == []


def test_adapter_contract():
    adapter = ManagerHistoryAdapter()
    assert adapter.get_name() == 'tiantian_f10'
    assert adapter.PAGE_FORMAT == 'f10-jjjl-history-v1'
    assert adapter.get_version() == 'f10-jjjl-history-v1'
    assert callable(adapter.fetch_history)
