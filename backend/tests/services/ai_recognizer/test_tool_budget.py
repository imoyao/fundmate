# -*- coding: utf-8 -*-
"""决策轮工具装载预算（``tool_budget``）回归网。

三条不可退让的性质，逐条单独用例：
1. **集合相等**：注册表里的工具必须**全部**被归类（常驻或某域）。新增工具忘了归类时
   它只会在窄域提问里永久隐身——最隐蔽的一类能力丢失，故用集合相等而不是「至少一个」。
2. **fail-open**：无域命中必须与预筛前**逐字相同**（含工具顺序），否则就是「拿不准就少给」。
3. **只影响可见性**：预筛没装进 prompt 的工具，``ToolExecutor`` 仍能校验、仍能派发。
"""

import json
import pathlib

from app.services.ai_recognizer import (
    agent_loop,
    catalog_render,
    prompt_time,
    time_scope,
    tool_budget,
    tool_domains,
    tools_mcp,
)
from app.services.ai_recognizer import tools as tools_mod
from app.services.ai_recognizer.tool_visibility import is_agent_visible
from app.services.mcp import registry as mcp_registry


def _agent_visible_metas():
    """注册表里对模型可见的工具（internal 元工具在 prompt/全景边界被有意过滤）。"""
    return [m for m in tools_mod.TOOLS_METADATA if is_agent_visible(m['name'])]


#: 代表性问句 → 该问句**必须**能看见的工具。线索改了也要全绿，否则就是漏能力。
GOLDEN = (
    ('我有多少资产', 'get_assets_overview'),
    ('我今年的收益率是多少', 'get_portfolio_performance'),
    ('我跑赢沪深300了吗', 'get_portfolio_vs_benchmark'),
    ('我持仓哪些亏得最多', 'list_position_pnl'),
    ('我最近交易太频繁了吗', 'get_trading_behavior'),
    ('我的收益主要来自哪里', 'get_return_attribution'),
    ('帮我看下 000001 的净值', 'get_fund_nav'),
    ('现在市场温度多少', 'get_market_temperature'),
    ('我的自选表现怎么样', 'get_watchlist_home_summary'),
    ('我的自选有哪些', 'list_watchlist'),
    ('特别关注有哪些', 'list_watchlist'),
    ('帮我做个再平衡建议', 'get_rebalance_reference'),
    ('易方达蓝筹的基金经理是谁', 'get_fund_profile'),
    ('005827 近三年业绩如何', 'get_fund_performance'),
    ('这只基金重仓了什么', 'get_fund_holdings'),
    ('它的风格漂移了吗', 'get_fund_style'),
    ('这只基金历任经理任期收益如何', 'get_manager_tenure_returns'),
    ('这只基金有什么风险点', 'get_fund_diagnosis'),
    # 语义核验后修正（2026-12-02）：提问无任何「逐持仓」线索，而 list_position_pnl
    # 的描述明确写着「逐持仓（而非组合汇总）」；get_assets_overview 声明返回
    # 「已实现与未实现盈亏」——「总盈亏」的汇总数字归它，不是用例放水。
    ('我的账户总盈亏', 'get_assets_overview'),
    ('市场拥挤吗', 'get_market_temperature'),
    ('110011 的持仓和风格', 'get_fund_holdings'),
    ('我买卖基金的频率正常吗', 'get_trading_behavior'),
    ('今年赚了多少', 'get_portfolio_performance'),
    ('估值分位高不高', 'get_market_temperature'),
    ('最近 GDP 增速多少', 'query_macro_indicator'),
    ('CPI 高不高', 'query_macro_indicator'),
    ('制造业 PMI 是多少', 'query_macro_indicator'),
    ('现在 LPR 多少', 'query_macro_indicator'),
)

#: 指代型问句的单轮评测背景。A/B harness 每轮独立、没有会话历史，
# 「这只基金 / 它」在真实会话里由上文消解——不给背景时模型反问基金代码
# 是**正确行为**，不能按选错工具计。harness 把背景拼在问句前重放。
CONTEXT = {
    '这只基金重仓了什么': '（对话背景：用户上一轮刚查了 110011 的净值，正在看这只基金）',
    '它的风格漂移了吗': '（对话背景：用户上一轮刚查了 110011 的净值，正在看这只基金）',
}


def _registered_names() -> set:
    return {m['name'] for m in tools_mod.TOOLS_METADATA}


def test_every_registered_tool_is_classified():
    """集合相等：注册表 = 常驻 ∪ 各域。新增工具漏归类 → 红。

    MCP 段是「白名单为上限」的动态域：注册表里可能只有白名单的**子集**
    （采样为空 / Token 缺失时零装载，见 conftest 钉空），故等价断言只对自有部分
    成立；MCP 部分钉两条结构性事实：域表 == 白名单（派生不断链）、
    白名单声明的 provider 必须真实注册（写错 provider 名 = 装载期静默零工具）。
    """
    grouped = set(tool_budget._CORE_TOOLS)
    for names in tool_budget._DOMAIN_TOOLS.values():
        grouped |= set(names)
    registered = _registered_names()
    missing = registered - grouped
    assert not missing, f'这些工具没归类，窄域提问里会永久看不见：{sorted(missing)}'
    assert not (grouped - set(tools_mcp.MCP_TOOLS)) - registered, (
        f'归类里有不存在的工具：{sorted((grouped - set(tools_mcp.MCP_TOOLS)) - registered)}'
    )
    # MCP 结构断言（不依赖采样状态，任何环境下确定）
    assert set(tool_budget._DOMAIN_TOOLS['mcp']) == set(tools_mcp.MCP_TOOLS), 'mcp 域表必须派生自白名单'
    for spec in tools_mcp.MCP_TOOLS.values():
        mcp_registry.get_provider(spec.provider)  # 未注册 provider 会抛 KeyError → 红


def test_mcp_domain_cues_are_narrow():
    """MCP 域线索窄而准：能力名词命中，高频词不误伤。

    误命中不会报错、只会把 16 条 MCP schema 白装进与 MCP 无关的提问——
    悄悄变贵，比漏判更隐蔽（漏判有 fail-open 兜底，误判没有）。
    """
    for question in (
        '帮我回测一下这个组合',
        '这几只基金的相关性怎么样',
        '做个蒙特卡洛模拟看看收益概率',
        '最近有什么财经资讯',
        '协鑫集成跌是行业问题还是它自己的问题，看看基金经理观点',
    ):
        assert 'mcp' in tool_budget.matched_domains(question), question
    for question in (
        '帮我看下 000001 的净值',
        '我的账户总盈亏多少',
        '最近 GDP 增速多少',
        '市场温度多少',
        '我哪些持仓在亏钱',
    ):
        assert 'mcp' not in tool_budget.matched_domains(question), question


def test_domain_cues_cover_every_domain():
    """每个域都要有线索，否则该域永远不命中（等同没分组）。"""
    assert set(tool_budget._DOMAIN_CUES) == set(tool_budget._DOMAIN_TOOLS)


def test_fail_open_returns_full_catalog_verbatim():
    """无域命中 → 全量渲染，逐字等于 ``_FULL_CATALOG``（预筛退化为空操作）。

    基线从「JSON 字面量」改为「全量渲染常量」——序列化格式是本方案的变更对象，
    但「fail-open 不改变任何输出」这条语义不变，且新增了确定性断言。
    """
    for text in ('', '   ', '你好', '帮我看看这个'):
        assert tool_budget.matched_domains(text) == ()
        assert tool_budget.select_tools(text) == list(tools_mod.TOOLS_METADATA)
        assert tool_budget.tool_catalog(text) == tool_budget._FULL_CATALOG
    # 渲染必须是确定性的：同一份元数据两次渲染逐字相同，否则前缀缓存永远不命中
    assert tool_budget.render_catalog(tools_mod.TOOLS_METADATA) == tool_budget._FULL_CATALOG


def test_golden_questions_keep_required_tool_visible():
    """20 条代表问句，所需工具必须在本轮清单里（线索漂移的正向网）。"""
    for question, required in GOLDEN:
        names = [t['name'] for t in tool_budget.select_tools(question)]
        assert required in names, f'「{question}」看不见 {required}（命中域：{tool_budget.matched_domains(question)}）'


def test_narrow_question_actually_saves_budget():
    """窄域提问要真省——否则预筛没有存在意义（基金域省一半以上，市场域省八成以上）。"""
    fund = tool_budget.budget_stats('帮我看下 000001 的净值')
    assert fund['saved_ratio'] > 0.5, fund
    market = tool_budget.budget_stats('现在市场温度多少')
    assert market['saved_ratio'] > 0.8, market


def test_macro_question_is_narrow_and_saves_budget():
    """宏观域只装「常驻 + 宏观 1」，不装基金 / 账户域（常驻随工具增长，别钉死数字）。

    常驻里 ``resolve_target``（名称→代码）与 ``list_portfolios``（组合名唯一来源）都必须在
    每个域可见：前者修「只给名称」的断链，后者修「问我的组合却凭记忆编名字」。
    """
    stats = tool_budget.budget_stats('最近 GDP 增速多少')
    names = {t['name'] for t in tool_budget.select_tools('最近 GDP 增速多少')}

    assert stats['domains'] == ('macro',)
    # 判据是「组成」而不是「今天恰好几个」：加一个常驻工具不该把这条判据判红
    # （钉死数字的写法在 2026-12-20 加 list_portfolios 时确实红了一次）。
    assert names == set(tool_budget._CORE_TOOLS) | {'query_macro_indicator'}
    assert stats['tools'] == len(names)
    # 两个新常驻工具确实抬高成本，但宏观域仍不得装基金 / 账户工具：门槛按实测留余量。
    assert stats['saved_ratio'] > 0.6, stats


def test_macro_cues_do_not_leak_into_fund_or_account_questions():
    """「同比 / 增长 / 数据」这类词在基金与账户提问里也出现——宏观线索刻意不含它们。

    漏配这几条，纯基金提问会把宏观工具白装进去（省 60% 掉回省 50%），
    而错配的代价不会报错，只会悄悄变贵。
    """
    for question in (
        '这只基金近一年同比涨了多少',
        '基金规模增长快吗',
        '帮我看看持仓数据',
        '我的收益同比增长了吗',
    ):
        assert 'macro' not in tool_budget.matched_domains(question), question


def test_subset_keeps_full_metadata_order():
    """子集按原表顺序输出：人工核对与 diff 都按原表读，避免「顺序也是逻辑」被悄悄改。"""
    names = [t['name'] for t in tools_mod.TOOLS_METADATA]
    picked = [t['name'] for t in tool_budget.select_tools('这只基金重仓了什么')]
    assert picked == [n for n in names if n in set(picked)]


def test_decision_prompt_is_prefiltered_but_validation_stays_full():
    """预筛只决定「模型看见什么」，不影响「能不能调」——这是本设计的安全底线。"""
    question = '帮我看下 000001 的净值'
    prompt = agent_loop._decision_system_prompt(question)
    assert 'get_fund_nav' in prompt
    assert 'get_rebalance_reference' not in prompt, '账户域工具不该出现在纯基金提问里'
    # 但派发侧仍认它：ToolExecutor 按全量 TOOLS_METADATA 校验
    tools_mod._validate_params('get_rebalance_reference', {})
    assert 'get_rebalance_reference' in tools_mod._FUNCTION_MAP


def test_decision_prompt_default_keeps_full_catalog():
    """既有调用点（无 user_input）必须拿到全量清单——不能因预筛改变默认行为。"""
    prompt = agent_loop._decision_system_prompt()
    for meta in _agent_visible_metas():
        assert meta['name'] in prompt


def test_compact_rendering_saves_at_least_30_percent():
    """紧凑渲染的降本幅度是设计契约：低于 30% 则本方案没有存在意义。

    实测基线 8155（JSON）→ 5249（签名式）。写死下限而不是精确值，
    因为工具增删会改变分子分母；但「显著更小」这条不能漂。
    """
    raw = json.dumps(tools_mod.TOOLS_METADATA, ensure_ascii=False)
    saved = 1 - len(tool_budget._FULL_CATALOG) / len(raw)

    assert saved >= 0.30, f'紧凑渲染只省 {saved:.1%}，低于 30% 的设计契约'


def test_compact_rendering_keeps_every_tool_and_required_marker():
    """降体积不能丢信息：一工具一行，必填参数不能退化成可选。"""
    lines = tool_budget._FULL_CATALOG.splitlines()

    assert len(lines) == len(_agent_visible_metas())
    for meta in _agent_visible_metas():
        line = tool_budget.render_tool(meta)
        assert line.startswith(meta['name'] + '('), f'{meta["name"]} 未按签名式渲染'
        for name in (meta.get('parameters') or {}).get('required') or ():
            assert f'{name}:' in line, f'{meta["name"]} 的必填参数 {name} 丢了类型声明'
            assert f'{name}?:' not in line, f'{meta["name"]} 的必填参数 {name} 被误标为可选'


def test_injected_params_are_not_repeated_per_tool():
    """「服务端自动注入」由表头统一声明，逐工具不再重复整句。"""
    assert catalog_render.INJECT_TAG in tool_budget._FULL_CATALOG
    assert tool_budget._FULL_CATALOG.count('服务端自动注入') == 0


def test_capability_panorama_covers_every_domain():
    """每个域都必须出现在能力全景里。

    这是「不丢能力」的硬约束：预筛把某域工具藏起来时，模型仍能从全景里知道
    该能力存在，从而说「我可以查 X」而不是「当前不支持」。
    """
    for domain, label in tool_domains.DOMAIN_LABELS.items():
        assert label in tool_budget.CAPABILITY_PANORAMA, f'能力全景缺「{label}」（{domain} 域）'


def test_capability_panorama_labels_cover_every_registered_tool():
    """全景是**派生**的（``render_capability_panorama``），派生输入必须完整。

    每个注册工具必须有 ``TOOL_LABELS`` 条目且出现在全景里——新增工具忘配标签时，
    它会从全景里静默消失（模型对该能力的认知缺失），此用例直接红。
    """
    for meta in _agent_visible_metas():
        name = meta['name']
        label = tool_domains.TOOL_LABELS.get(name, '').strip()
        assert label, f'{name} 缺 TOOL_LABELS 条目（能力全景派生输入不完整）'
        assert label in tool_budget.CAPABILITY_PANORAMA, f'能力全景缺「{label}」（{name}）'


def test_capability_panorama_sections_track_domain_tables():
    """全景分段必须与域表**逐一对应**——钉死「派生」而非手写。

    若有人把手写文字改回去，域表变动（加域 / 调整工具）时全景必然漂移；
    本用例按 ``PANORAMA_ORDER`` 逐段重算期望文本，派生实现一改就红。
    """
    for header, names in tool_domains.PANORAMA_ORDER:
        visible = [n for n in names if is_agent_visible(n)]
        expected = '%s：%s；' % (header, '、'.join(tool_domains.TOOL_LABELS[n] for n in visible))
        assert expected in tool_budget.CAPABILITY_PANORAMA, f'全景缺分段「{expected}」'


def test_enum_params_declare_hard_constraint():
    """enum 参数的渲染必须带「值必取自可选值」硬约束。

    executor 会拒绝集外值（``tools._validate_value``），但清单若不显式声明，
    模型会把可选值当建议自由发挥——约束必须与校验同见。
    """
    for meta in tools_mod.TOOLS_METADATA:
        props = (meta.get('parameters') or {}).get('properties') or {}
        for pname, spec in props.items():
            if 'enum' not in spec:
                continue
            line = tool_budget.render_tool(meta)
            assert '值必取自可选值' in line, f'{meta["name"]}.{pname} 有 enum 但清单未声明硬约束'


def test_capability_panorama_sits_in_the_stable_prefix():
    """能力全景必须落在「预筛前后逐字相同」的公共前缀内。

    否则跨域切换时会跟着工具清单一起变，缓存断点前移，兜底本身也失效。
    """
    fund = tool_budget.decision_prompt('ROLE', 'L1', 'PLAN', '帮我看下 000001 的净值')
    market = tool_budget.decision_prompt('ROLE', 'L1', 'PLAN', '现在市场温度多少')

    assert tool_budget.CAPABILITY_PANORAMA in fund
    assert fund.index(tool_budget.CAPABILITY_PANORAMA) < fund.index('get_fund_nav')

    common = 0
    for a, b in zip(fund, market):
        if a != b:
            break
        common += 1
    end_of_panorama = fund.index(tool_budget.CAPABILITY_PANORAMA) + len(tool_budget.CAPABILITY_PANORAMA)
    assert common >= end_of_panorama, f'公共前缀 {common} 未覆盖能力全景终点 {end_of_panorama}'


def test_ab_script_reuses_golden_set():
    """A/B 脚本必须**导入**本文件的 GOLDEN，不得另抄一份。

    两套问句必然在某人改线索后漂移：脚本继续报「零退化」，回归网却早已换了问句。
    这条用例只在源码层面钉一个 import，成本为零，防的是最隐蔽的一类自证。
    """
    script = pathlib.Path(__file__).resolve().parents[3] / 'scripts' / 'ab_tool_catalog.py'
    source = script.read_text(encoding='utf-8')

    # 按「导入行含 GOLDEN」判，不按整串字面量——isort 会把同模块的 CONTEXT 并进同一行
    import_line = next(
        line for line in source.splitlines() if 'tests.services.ai_recognizer.test_tool_budget import' in line
    )
    assert 'GOLDEN' in import_line, 'A/B 脚本改成了自带问句集'
    assert 'CONTEXT' in import_line, 'A/B 脚本没有导入单源的指代背景表'
    assert 'GOLDEN = ' not in source, 'A/B 脚本里出现了本地的 GOLDEN 定义'


def test_decision_prompt_puts_today_at_the_very_end(monkeypatch):
    """日期必须在**最末尾**——位置是成本契约，不是排版偏好。

    放中段时，日期一变（每天一次），它后面的一切（清单 / Plan 指令 / 用户消息）
    在跨天首个请求全部 miss；放末尾只损失日期自己那约 20 字符。
    判据：带上日期后，正文与「不带日期」时**逐字相同**，日期只是追加。
    """
    tail = '\n今天是 2026-12-03。'
    monkeypatch.setattr(tool_budget.prompt_time, 'today_line', lambda: '')
    no_date = tool_budget.decision_prompt('ROLE', 'L1', 'PLAN', '帮我看下 000001 的净值')
    monkeypatch.setattr(tool_budget.prompt_time, 'today_line', lambda: tail)
    with_date = tool_budget.decision_prompt('ROLE', 'L1', 'PLAN', '帮我看下 000001 的净值')
    assert with_date.endswith(tail)
    assert with_date == no_date + tail


def test_today_line_uses_business_day(monkeypatch):
    """生产路径取业务日 today_shanghai()，不是容器本地日（UTC 16-24 会差一天）。"""
    monkeypatch.setattr(prompt_time, 'today_shanghai', lambda: '2026-12-03')
    assert prompt_time.today_line() == '\n今天是 2026-12-03。'
    assert prompt_time.today_clause() == '今天是 2026-12-03。\n'


def test_decision_prompt_keeps_fail_open_catalog_after_today():
    """加日期不得改变 fail-open 语义：无 user_input 时清单仍是全量。"""
    prompt = tool_budget.decision_prompt('ROLE', 'L1', 'PLAN', '')
    for meta in _agent_visible_metas():
        assert meta['name'] in prompt


def test_period_table_precedes_today_and_today_stays_last(monkeypatch):
    """时间区间表是静态段，可以进前缀；日期必须仍在**最末尾**（位置即成本契约）。

    顺序反了（表在日期之后）会让日期一变就把它后面的整张表挤出缓存，
    与 ``today_line`` 模块头那句「当量差约 160 倍」是同一件事。
    """
    tail = '\n今天是 2026-12-04。'
    monkeypatch.setattr(tool_budget.prompt_time, 'today_line', lambda: tail)
    prompt = tool_budget.decision_prompt('ROLE', 'L1', 'PLAN', '我近三个月收益如何')
    assert prompt.index('时间区间表') < prompt.index('今天是 2026-12-04')
    assert prompt.endswith(tail)


def test_period_schema_is_rendered_for_every_date_tool():
    """三个日期类工具必须都渲染出 period，且 schema 里带 period 的枚举域。

    漏一个 = 该工具只能靠模型算日期，且 ``_validate_params`` 会把 period 当未知参数
    ——失败是显式的，但用户感知是「这个功能坏了」，故在测试期钉住。
    """
    catalog = tool_budget.tool_catalog('')
    for name in sorted(time_scope.DATE_TOOLS):
        line = next(row for row in catalog.splitlines() if row.startswith(name + '('))
        assert 'period?' in line, '%s 的清单里没有 period 参数' % name
        assert 'period=custom' in line, '%s 的参数说明没写 custom 用法' % name

    for meta in tools_mod.TOOLS_METADATA:
        if meta['name'] in time_scope.DATE_TOOLS:
            spec = meta['parameters']['properties']['period']
            assert spec['enum'] == list(time_scope.relative_time.PERIOD_KEYS)
            assert 'start_date' in meta['parameters']['properties']
            assert 'end_date' in meta['parameters']['properties']
