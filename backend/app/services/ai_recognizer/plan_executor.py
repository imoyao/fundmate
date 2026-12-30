# -*- coding: utf-8 -*-
"""P&E 最小编排：模型给结构，代码按序执行（owner 裁定 D101，#3049/#3050 后续）。

分工（D19 在计划型执行下的边界细化，见 docs/spec/decisions.md D101）：
- 模型只输出 plan **结构**：工具名顺序 + 参数引用占位；决策轮不接触任何工具数值；
- 代码按序调 ToolExecutor，把上一步结果按占位路径注入下一步参数，真实数值不经模型；
- 一次决策执行完整个 plan，不做「观察 → 再决策」循环（不引 ReAct）；
- 叙事轮仍只见最终聚合数据，与既有防幻觉安全区一致。

零新增外部依赖：不接 MCP、不做向量检索、不碰凭证；工具名一律过 TOOLS_METADATA 白名单。
单工具路径（action 不含 plan）逐键等价于改造前的 ToolExecutor.run 调用，既有 47 条
评估用例与全部 run_agent 单测行为不变。
"""

import json
from typing import Any, Callable, Optional

from loguru import logger

from app.services.ai_recognizer import skills_bridge, time_scope, tool_errors
from app.services.ai_recognizer.tools import TOOLS_METADATA, ToolExecutor
from app.services.rebalance.rebalance_interpretation import REBALANCE_NARRATIVE_GUIDE

MAX_STEPS = 4
_REF_KEY = '$from_step'


class _SkillStepSentinel:
    """skill 步骤在 outputs 里的占位：不产出可被 ``$from_step`` 引用的数据。"""


_SKILL_SENTINEL = _SkillStepSentinel()


def _tool_names() -> frozenset:
    """工具白名单必须在**执行时**读注册表，不能 import 期冻结。

    WHY（2026-12-16 实测）：MCP 工具（如 ``get_stock_basicinfo``）由
    ``tool_budget.select_tools`` 在首决策轮经 ``ensure_mcp_tools`` 懒加载进
    ``TOOLS_METADATA``；模型在 prompt 里看得见它、plan 选了它，但 import 期
    快照里没有它，于是被这里误判「不在白名单」，连错两轮、整轮 0 步成功。
    注册表是运行时权威源，实时读才能与「模型看见的工具面」一致。
    """
    return frozenset(m['name'] for m in TOOLS_METADATA)


#: **话语级**参数：只在提出这一问的那一轮里有意义，跨轮续用即错。
#:
#: WHY（2026-12-04 实测）：``period`` 与 ``fund_code`` 不是一类东西——后者是会话里
#: 稳定的**实体**（这只基金），前者是**本轮说法**（「上个月」）。混在一个
#: ``collected_params`` 里，上一轮问「上月」留下的 ``period=last_month`` 会在下一轮
#: 模型漏填时被静默续用 ⇒ 用户问「今年」却拿到上月数字，且**不报错**。
#: 时间窗的正确生命周期是「一轮」：模型漏填就当没给（工具走全期缺省），
#: 由叙事轮的缺口提示暴露，或由评估判据判红。
UTTERANCE_KEYS = frozenset({'period', 'start_date', 'end_date'})

PLAN_INSTRUCTION = (
    '\n多子问编排（plan）：一次提问含 2 个及以上独立子问、或后一问依赖前一问结果时，'
    '仍用 action=execute_tool，但改输出 plan 数组，不要输出 tool_name。\n'
    '每步形如 {"tool":"清单里的 name","tool_params":{...},"params_from":<更早步骤序号,可选>}；'
    '按依赖顺序排列，最多 ' + str(MAX_STEPS) + ' 步，每步 tool 必须取自上面的工具清单。\n'
    '工具名只能用清单里的 name（注册名），中文短标签只是展示名、不要当工具名提交；'
    '引用 path 必须按被引用工具实际返回的字段写，不确定就用工具说明里的字段名，不要凭印象猜。\n'
    '后一步需要前一步的结果时，把该参数值写成引用占位对象 '
    '{"$from_step":0,"path":"rows.0.symbol"}（path 用点号分隔，数字表示数组下标），'
    'params_from 写被引用的步骤序号。占位**必须是一个 JSON 对象**：不要写成字符串、'
    '不要用 {{ }} 或 ${} 包裹、也不要把键名与序号拼成 $from_step:0,path:x 这类文本。'
    '完整示例（两步，第 2 步取第 1 步结果的字段）：'
    '{"action":"execute_tool","plan":['
    '{"tool":"list_position_pnl","tool_params":{}},'
    '{"tool":"get_fund_nav","tool_params":{"symbol":{"$from_step":0,"path":"rows.0.symbol"}},'
    '"params_from":0}]}。'
    '不要凭空猜测任何数值，也不要把中间数值写进参数。\n'
    '服务端按序执行、把真实数值注入下一步参数，你不会看到中间结果。\n'
    '时间口径**按步各自声明**：某一步需要时间窗时，这一步的 tool_params 必须自己写 period'
    '（取值见上面的「时间区间表」）；不要只写在首步，也不要指望沿用上一步或上一轮的口径——'
    '服务端不会替你传递时间窗。\n'
    '覆盖要求：先把用户提问拆成独立子问；每个能由工具回答的子问在 plan 里各占一步，'
    '不要用一步数据敷衍多个子问，也不要丢弃任何一个子问；同一工具可重复出现在不同步骤'
    '（用不同参数或引用不同上一步结果）。方向性建议类子问只用提供客观参考的工具回答，'
    '不给买卖结论。最终按全部步骤的数据逐个回答用户的每个子问。\n'
    '单一子问仍用 tool_name + tool_params，不要输出 plan。'
)


def primary_tool(action: dict) -> Optional[str]:
    """取主工具名：单工具取 tool_name，多步取首个 tool 步骤（供日志 / 错误 / trace 兜底）。"""
    steps = action.get('plan')
    if isinstance(steps, list) and steps:
        for step in steps:
            if isinstance(step, dict) and isinstance(step.get('tool'), str):
                return step['tool']
        return None
    name = action.get('tool_name')
    return name if isinstance(name, str) else None


def _props_of(tool: Optional[str]) -> Optional[dict]:
    """工具声明的参数 schema；``None`` 表示不在白名单（留给校验器报「未知工具」）。"""
    meta = next((t for t in TOOLS_METADATA if t['name'] == tool), None)
    if meta is None:
        return None
    return (meta.get('parameters') or {}).get('properties') or {}


def inherit_params(tool: Optional[str], collected: dict, model_params: dict) -> dict:
    """合并「上轮工作内存」与「本轮模型参数」，collected 只续用当前工具声明过的键。

    WHY（2026-12-03 生产日志实锤）：``state.collected_params`` 是跨轮工作内存，原先
    无条件并进下一轮参数。用户先问基金 023887（collected 落了 ``fund_code``），再问
    「现在市场机会怎么样」→ ``get_market_temperature`` 是零参工具 → 校验报
    「未知参数: fund_code」→ 重试两次仍带着同一个键 → 整轮「分析失败」。
    collected 是服务端自己攒的上下文，不该让另一轮的工具替它背锅，故按声明键过滤
    （与 ``tools.apply_server_context`` 的「只覆盖声明过的键」同源）。

    模型本轮显式给的 ``tool_params`` **不过滤**：那才是需要 fail-closed 的输入，未知键
    仍报错，让模型自我修正；零参工具例外——它没有任何可用参数，全丢并记日志。
    """
    props = _props_of(tool)
    model_params = dict(model_params or {})
    if props is None:
        return {**(collected or {}), **model_params}
    if not props:
        dropped = sorted({**(collected or {}), **model_params})
        if dropped:
            logger.info('[agent.params] drop-params tool={} keys={}', tool, dropped)
        return {}
    stale = sorted(set(collected or {}) & UTTERANCE_KEYS & set(props))
    if stale:
        # 静默续用时间窗是本轮最危险的一种「看起来正常」：区间错了但回答照常生成
        logger.info('[agent.params] drop-stale-window tool={} keys={}', tool, stale)
    inherited = {k: v for k, v in (collected or {}).items() if k in props and k not in UTTERANCE_KEYS}
    dropped = sorted(set(collected or {}) - set(inherited))
    if dropped:
        logger.info('[agent.params] drop-collected tool={} keys={}', tool, dropped)
    return {**inherited, **model_params}


def remember_params(collected: dict, model_params: dict) -> dict:
    """把本轮模型参数并入跨轮工作内存；**时间口径不并入**（见 :data:`UTTERANCE_KEYS`）。

    不做这一步的话，写入端仍会把 ``period`` 存进会话状态：即便读取端已不继承，
    下一轮 system prompt 的「已收集参数」那一行仍会告诉模型「时间窗已经定了」，
    模型据此**主动省略** period —— 泄漏从参数层转移到提示层，症状一样。
    """
    keep = {k: v for k, v in (model_params or {}).items() if k not in UTTERANCE_KEYS}
    return {**(collected or {}), **keep}


def _strip_zero_arg(tool: Optional[str], params: dict) -> dict:
    """零参工具执行前再兜一次：plan 后续步、直接调 execute 的路径都不过 inherit_params。"""
    if params and _props_of(tool) == {}:
        logger.info('[agent.params] drop-params tool={} keys={}', tool, sorted(params))
        return {}
    return params


def _valid_steps(plan: Any):
    """校验模型给的 plan；返回 (steps, error)。steps 为 None 表示退回单工具路径。"""
    if plan is None or plan == []:
        return None, None
    if not isinstance(plan, list):
        return None, 'plan 必须是数组'
    if len(plan) > MAX_STEPS:
        return None, f'plan 最多 {MAX_STEPS} 步'
    skill_steps: set[int] = set()
    for i, step in enumerate(plan):
        if not isinstance(step, dict):
            return None, f'第 {i + 1} 步必须是映射'
        if step.get('type') == 'skill':
            err = _check_skill_step(step, i, skill_steps)
            if err:
                return None, err
            skill_steps.add(i)
            continue
        if 'type' in step:
            return None, f'第 {i + 1} 步未知步骤类型：{step.get("type")!r}'
        tool = step.get('tool')
        if tool not in _tool_names():
            return None, f'第 {i + 1} 步工具不在白名单：{tool!r}'
        raw_params = step.get('tool_params')
        # 不用 `or {}`：空 list / 空串 / 0 这类 falsy 非映射会被它静默吞成合法值
        if raw_params is not None and not isinstance(raw_params, dict):
            return None, f'第 {i + 1} 步 tool_params 必须是映射'
        ref = step.get('params_from')
        if ref is not None and (isinstance(ref, bool) or not isinstance(ref, int) or ref < 0 or ref >= i):
            return None, f'第 {i + 1} 步 params_from 必须引用更早步骤'
        if ref is not None and ref in skill_steps:
            return None, f'第 {i + 1} 步 params_from 不得引用 skill 步骤（skill 不产出数据引用）'
    return plan, None


def _check_skill_step(step: dict, index: int, skill_steps: set[int]) -> Optional[str]:
    """校验 plan 里的 ``{"type": "skill", "skill_name": ...}`` 步骤（#3731）。"""
    if 'tool' in step or 'params_from' in step:
        return f'第 {index + 1} 步 skill 步骤不得声明 tool / params_from'
    if skill_steps:
        return 'plan 最多 1 个 skill 步骤（同轮最多加载 1 个 Skill）'
    decision = skills_bridge.validate_plan_skill(step.get('skill_name'))
    if not decision.ok:
        return f'第 {index + 1} 步 skill 不可用：{decision.reject_hint}'
    return None


def _dig(obj: Any, path: str) -> Any:
    """按 a.b.0.c 取嵌套值；路径不存在即抛错，绝不静默补 None（防把缺失当 0）。"""
    cur = obj
    if cur is _SKILL_SENTINEL:
        raise ValueError('skill 步骤不产出数据引用，只能引用 tool 步骤')
    if not path:
        return cur
    for part in str(path).split('.'):
        if isinstance(cur, str):
            # ETF/连接器/MCP 工具把结果序列化成 JSON 字符串返回；不先解码就取不到字段
            try:
                cur = json.loads(cur)
            except ValueError:
                pass
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, (list, tuple)) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            raise ValueError(f'引用路径不可解析：{path}')
    return cur


_DANGLING_HINT = (
    '引用占位必须是一个 JSON 对象 {"$from_step":0,"path":"rows.0.symbol"}，'
    '不能写成字符串，也不能用 {{ }} / ${} 包裹或拼成 $from_step:0,path:x'
)


def _reject_dangling_ref(value: str) -> str:
    """字符串里残留 `$from_step` ⇒ 模型把占位写成了文本模板，提前给出可照做的错误。

    WHY：这类占位若原样透传，报错出在工具参数校验里（「symbol 类型不对」），
    模型看不出真正原因是占位格式，2026-11-11 真实数据 eval 就因此连错两轮、
    整轮 0 步成功。在这里拦下，错误信息直接说明正确写法，主循环的
    「带错误反馈重试一次」才有机会救回来。
    """
    if _REF_KEY in value:
        raise ValueError(f'参数值 {value!r} 是未展开的引用占位文本：{_DANGLING_HINT}')
    return value


def _resolve(value: Any, outputs: list) -> Any:
    """把参数里的引用占位换成上一步真实数值；这是纯代码侧注入，模型看不到。"""
    if isinstance(value, dict):
        if _REF_KEY not in value:
            return {k: _resolve(v, outputs) for k, v in value.items()}
        idx = value[_REF_KEY]
        if isinstance(idx, bool) or not isinstance(idx, int) or idx < 0 or idx >= len(outputs):
            raise ValueError(f'参数引用步骤越界：{idx!r}')
        return _dig(outputs[idx], value.get('path', ''))
    if isinstance(value, list):
        return [_resolve(v, outputs) for v in value]
    if isinstance(value, str):
        return _reject_dangling_ref(value)
    return value


def _arg_norm_trace_params(params: dict, note: Any) -> dict:
    """入参规范化 note（#3801）展平为 trace 参数标量键。

    ``agent_loop._redact_params`` 对非标量值只做 ``str()`` 截断，嵌套 dict 会糊成
    一行且容易超截断；故按 ``arg_norm_*`` 扁平键落库，便于复盘改写前后与多候选。
    """
    if not isinstance(note, dict) or not note.get('status'):
        return params
    out = dict(params or {})
    out['arg_norm_status'] = str(note['status'])
    for key in ('code', 'name', 'before', 'after', 'result_check', 'reason'):
        if note.get(key):
            out[f'arg_norm_{key}'] = str(note[key])
    if note.get('candidates'):
        out['arg_norm_candidates'] = '; '.join(str(c) for c in note['candidates'])
    return out


def _plan_payload(steps: list, pending: Optional[dict] = None) -> dict:
    """trace 结构；``pending`` 是**失败的那一步**（未成功但已尝试）。

    WHY（2026-12-04 实测）：失败路径原先不带 ``_plan``，``agent_loop`` 退回「按单工具
    落一行」，参数取顶层的 ``action['tool_params']``——而 plan 动作没有这个键，于是
    trace 里只剩 ``tool=<首步名> / params={}``。事后看，这读起来像「模型没填 period」，
    实际是**我们没记**。归因错了，下一轮修的就是空气。
    """
    traced = list(steps) + ([pending] if pending else [])
    return {'tools': [s['tool'] for s in traced], 'trace_steps': traced}


def execute(
    action: dict,
    merged_params: dict,
    server_ctx: Optional[dict] = None,
    runner: Optional[Callable] = None,
) -> dict:
    """执行一次决策：无 plan 走原单工具路径；有 plan 按序执行并注入参数。

    runner 由主循环显式传入（默认 ToolExecutor.run），既保留既有
    `monkeypatch(agent_loop.ToolExecutor, 'run', ...)` 的可观察面，也让本模块
    的单测无需 patch 全局注册表。
    """
    run = runner or ToolExecutor.run
    plan, err = _valid_steps(action.get('plan'))
    if err:
        return {'status': 'error', 'msg': f'plan 非法：{err}', 'err_kind': tool_errors.INVALID}
    if plan is None:
        tool = primary_tool(action)
        return run(tool, _strip_zero_arg(tool, merged_params), server_ctx=server_ctx)

    outputs: list = []
    trace_steps: list = []
    data_steps: list = []
    skill_meta: list = []
    for i, step in enumerate(plan):
        if step.get('type') == 'skill':
            decision = skills_bridge.validate_plan_skill(step.get('skill_name'))
            if not decision.ok:
                failed = {'tool': f'skill:{step.get("skill_name")}', 'params': {}, 'status': 'error'}
                return {
                    'status': 'error',
                    'msg': f'第 {i + 1} 步 skill 不可用：{decision.reject_hint}',
                    'err_kind': tool_errors.INVALID,
                    '_plan': _plan_payload(trace_steps, failed),
                }
            skill_meta.append(skills_bridge.skill_trace_fields(decision.skill))
            outputs.append(_SKILL_SENTINEL)  # 占位对齐下标；不产出可引用数据
            continue
        tool = step['tool']
        raw_params = step.get('tool_params') or {}
        # 首步沿用 collected_params（既有工作内存语义）；后续步只认模型给的结构
        if i == 0:
            raw_params = {**merged_params, **raw_params}
        failed = {'tool': tool, 'params': raw_params, 'status': 'error'}
        try:
            params = _resolve(raw_params, outputs)
        except ValueError as exc:
            return {
                'status': 'error',
                'msg': f'第 {i + 1} 步参数注入失败：{exc}',
                'err_kind': tool_errors.INVALID,
                '_plan': _plan_payload(trace_steps, failed),
            }
        out = run(tool, _strip_zero_arg(tool, params), server_ctx=server_ctx)
        step_norm = out.get('_arg_norm')
        if out.get('status') != 'success':
            # 保留 out 的 err_kind：丢掉它会让 DBUSY（争锁）退化成 INTERNAL，
            # 用户拿到的文案就从「稍等重试」变成「记录到日志」——分级在这一层断链
            if step_norm:
                failed = {**failed, '_arg_norm': step_norm}
            return {
                **out,
                'status': 'error',
                'msg': f'第 {i + 1} 步 {tool} 失败：{out.get("msg")}',
                '_plan': _plan_payload(trace_steps, failed),
            }
        outputs.append(out.get('data'))
        step_payload = {'tool': tool, 'data': out.get('data')}
        if out.get('time_scope'):
            # 多步时每步自己的口径跟在该步数据里，叙事轮不会把两步的区间混为一谈
            step_payload['time_scope'] = out['time_scope']
        data_steps.append(step_payload)
        # trace 只记模型给的结构占位，不记注入后的真实数值
        step_trace = {**failed, 'status': 'result'}
        if step_norm:
            step_trace['_arg_norm'] = step_norm
        trace_steps.append(step_trace)
    if skill_meta and trace_steps:
        # skill 命中信息并入最后一条 tool trace 的参数 JSON（AgentTrace 无独立 skill 列）
        trace_steps[-1]['params'] = {**trace_steps[-1]['params'], **skill_meta[0]}
    logger.info('[agent.plan] ok steps={} tools={}', len(plan), [s['tool'] for s in data_steps])
    out = {
        'status': 'success',
        'data': {'steps': data_steps},
        '_plan': {'tools': [s['tool'] for s in data_steps], 'trace_steps': trace_steps},
    }
    if skill_meta:
        out['_skills'] = skill_meta
    return out


def _description_of(name: Optional[str]) -> str:
    return next((str(m.get('description') or '') for m in TOOLS_METADATA if m.get('name') == name), '')


def describe(result: dict, tool_name: Optional[str]) -> str:
    """叙事轮的字段语义说明：单工具与改造前按名取 description 的结果逐字等价。"""
    tools = (result.get('_plan') or {}).get('tools')
    if not tools:
        return _description_of(tool_name)
    return '；'.join(f'{t}：{_description_of(t)}' for t in tools)


def source_line(result: dict, tool_name: Optional[str], data_json: str) -> str:
    """叙事 prompt 的数据来源行：单工具与原 f-string 逐字等价。

    场景级措辞指南（#3259 · L4）挂在这里而非 agent_loop：``source_line`` 已接收
    ``tool_name``，判断「是不是调仓解读工具」不新增 agent_loop 叙事组装处的分支——
    agent_loop 是 ``guard_service_size`` 冻结基线（max_cc 38）的重灾区，多一个三元就红。
    """
    guide = REBALANCE_NARRATIVE_GUIDE if tool_name == 'get_advisor_rebalance' else ''
    tools = (result.get('_plan') or {}).get('tools')
    # 时间口径由服务端算出（period → 绝对区间），叙事轮只转述、不再自己推日期。
    # 空串时整行与改造前**逐字相同**，故「单工具与原 f-string 等价」的既有判据不受影响。
    scope_line = time_scope.describe(result.get('time_scope'))
    if not tools:
        return f'{guide}{scope_line}基于以下分析数据（来自工具 {tool_name}）：{data_json}\n'
    return (
        f'{guide}基于以下按步骤分组的分析数据（来自 {len(tools)} 个工具，'
        f'steps 数组按执行顺序给出每步的 tool 与 data）：{data_json}\n'
        '必须逐个覆盖用户提问中能被对应步骤数据回答的每个子问，'
        '不要遗漏任何一步，也不要把某一步的数据说成另一步的。\n'
        # 「乱」的实测成因（2026-12-03 chain-01）：三份异构数据平级喂进来，模型会把
        # 「这份数据里没有近 3 个月」放在【结论】第一句，然后接一大段数字——读者先被告知
        # 查不到、再看到满屏数字，观感就是自相矛盾。约束顺序（先答后缺、一问一条）比
        # 约束内容有效：内容由数据决定，顺序是模型唯一能自主改善的东西。
        '【结论】第一句必须先正面回答能答的部分；数据缺口放在【明细】对应那条的末尾，'
        '不要用「这份数据里没有…」当作开篇。\n'
        '【明细】按用户提问的子问顺序分条作答（一问一条，条首点明是哪个子问），'
        '每条先给数字再给说明；不要把多个子问合并成一段。\n'
    )


def write_traces(
    writer: Callable,
    session: Any,
    result: dict,
    *,
    tool_name: Optional[str],
    tool_params: dict,
    latency_ms: Optional[int],
    tokens: int,
    guard_hits: list,
    status: str = 'result',
) -> None:
    """落 trace：单工具一条（与原调用逐参等价）；多步每步一条。

    ``status`` 是**整轮**结论（失败分支传 ``'error'``）；每步自带 ``status`` 时以步为准
    ——「第 1 步成功、第 2 步失败」必须能分开看，否则失败用例永远只能看到「某一轮错了」，
    看不出错在哪个工具、带的是哪套参数。

    统计口径只记在最后一条，避免多步时把 token / 耗时重复计数。
    """
    steps = (result.get('_plan') or {}).get('trace_steps')
    if not steps:
        writer(
            session,
            intent='execute_tool',
            status=status,
            tool_name=tool_name,
            tool_params=_arg_norm_trace_params(tool_params, result.get('_arg_norm')),
            latency_ms=latency_ms,
            tokens=tokens,
            guard_hits=guard_hits,
        )
        return
    for i, step in enumerate(steps):
        last = i == len(steps) - 1
        writer(
            session,
            intent='execute_tool',
            status=step.get('status', status),
            tool_name=step['tool'],
            tool_params=_arg_norm_trace_params(step['params'], step.get('_arg_norm')),
            latency_ms=latency_ms if last else None,
            tokens=tokens if last else 0,
            guard_hits=guard_hits if last else [],
        )


def write_failure_traces(
    writer: Callable,
    session: Any,
    result: dict,
    tool_name: Optional[str],
    params: dict,
    latency_ms: Optional[int],
    tokens: int,
) -> None:
    """失败轮落 trace（``status='error'``），逐步参数照样保留。

    WHY（2026-12-04 实测）：失败分支原先只落**一行**、参数取 ``action['tool_params']``
    ——而 plan 动作没有这个键，trace 里就只剩 ``tool=<首步> / params={}``。事后读起来
    像「模型没填 period」，实际是我们没记；归因错了，修的方向也就错了。
    """
    write_traces(
        writer,
        session,
        result,
        tool_name=tool_name,
        tool_params=params,
        latency_ms=latency_ms,
        tokens=tokens,
        guard_hits=[],
        status='error',
    )


__all__ = [
    'MAX_STEPS',
    'PLAN_INSTRUCTION',
    'UTTERANCE_KEYS',
    'describe',
    'execute',
    'inherit_params',
    'primary_tool',
    'remember_params',
    'source_line',
    'write_failure_traces',
    'write_traces',
]
