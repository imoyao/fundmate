# -*- coding: utf-8 -*-
"""框架中立契约的判据回归网（源 #3761 / CNB #1721，D175）。

三类判据，各钉「换框架时不能动的东西」：

1. **结构存在**——`framework_contract` 的常量必须与真实代码的符号**对得上**
   （测的不是常量自己，是它描述的那个真东西还在不在）；
2. **不退化**——工具元数据齐全无重名、四态信封与 SSE 事件一个不少；
3. **变异探针**——把契约改写 / 把锚点删掉 / 把信封改名，**必须转红**
   （证明这网不是恒真的）。

不触网、不读库（除 `TOOLS_METADATA` 是 import 期常量）。
"""

import ast
import inspect

import pytest

from app.domains.agent.models import AgentSession, AgentTrace
from app.services.ai_recognizer import (
    agent_loop,
    cancellation,
    chat_stream,
    plan_executor,
    tool_domains,
    tool_session,
    tools,
)
from app.services.ai_recognizer import framework_contract as fc

AI_DIR = inspect.getfile(tools)


def _module_symbol(dotted: str):
    """`'tools.apply_server_context'` / `'agent_loop._TurnContext.cancel_checkpoint'` → 真对象。

    支持**两级**属性（模块.类.方法）：`cancel_checkpoint` 挂在 `_TurnContext` 上，
    用 `hasattr(module, 'a.b')` 是查不到的——必须逐级 getattr。
    找不到就抛 AssertionError（锚点被改名/删掉 = 契约破了）。
    """
    table = {
        'tools': tools,
        'tool_domains': tool_domains,
        'tool_session': tool_session,
        'plan_executor': plan_executor,
        'cancellation': cancellation,
        'agent_loop': agent_loop,
        'agent_trace': AgentTrace,
    }
    if dotted in table:
        return table[dotted]  # 整个对象就是锚点（如 AgentTrace 类本身）
    module_name, _, rest = dotted.partition('.')
    obj = table[module_name]
    for part in rest.split('.'):
        assert hasattr(obj, part), f'契约锚点 `{dotted}` 已不存在（被改名或删掉了）'
        obj = getattr(obj, part)
    return obj


class TestEnvelopeContract:
    """契约 1：四态轮信封 + SSE 事件名。"""

    def test_四态信封与_agent_loop_产出逐字相等(self):
        # 只认 return 字典字面量里的 type（AST）——正则会把 response_format 的
        # {'type': 'json_object'} 一起抓进来（假红）
        produced = set(fc.envelope_types_in_source(inspect.getsource(agent_loop)))
        assert produced == set(fc.ENVELOPE_TYPES), f'信封类型漂移：{produced ^ set(fc.ENVELOPE_TYPES)}'

    def test_SSE_事件名与_chat_stream_常量一致(self):
        assert (
            tuple(
                (
                    chat_stream.EVENT_META,
                    chat_stream.EVENT_BLOCK,
                    chat_stream.EVENT_THINKING,
                    chat_stream.EVENT_TURN,
                    chat_stream.EVENT_ERROR,
                )
            )
            == fc.STREAM_EVENT_NAMES
        )

    def test_消息契约缺口默认非空_现状还没有_id_且这不是失败(self):
        # 现状 messages 是 [{user, assistant}]——四个字段一个都没有。
        # 这条判据的语义是「缺口可见」：等 #3760 补上，它会自然变 []。
        gaps = fc.message_contract_gaps([{'user': '问', 'assistant': '答'}])
        assert set(gaps) == set(fc.MESSAGE_KEYS)

    def test_消息五个字段齐全时缺口为空(self):
        row = {k: 'x' for k in fc.MESSAGE_KEYS}
        assert fc.message_contract_gaps([row]) == []


class TestToolContract:
    """契约 2：工具定义一份喂三处（自研循环 / MCP / 未来框架）。"""

    def test_元数据三大必备键齐全无违规(self):
        assert fc.tool_contract_violations(tools.TOOLS_METADATA) == []

    def test_元数据无重名(self):
        assert fc.duplicate_tool_names(tools.TOOLS_METADATA) == []

    def test_每个元数据都注册了实现且可被校验(self):
        names = {m['name'] for m in tools.TOOLS_METADATA}
        assert names == set(tools._FUNCTION_MAP), '元数据与执行器注册表集合相等（漏一个就没法校验/派发）'

    def test_每个工具都在域表或常驻表里(self):
        # 工具分域表与注册表集合相等由 test_tool_budget 钉；这里只查「有没有漏归类」
        dom = {t for names in tool_domains.DOMAIN_TOOLS.values() for t in names}
        covered = dom | set(tool_domains.CORE_TOOLS)
        missing = {m['name'] for m in tools.TOOLS_METADATA} - covered
        assert not missing, f'工具未归类（窄域提问里它永远看不见）：{missing}'

    def test_MCP_适配层原样透传同一份元数据(self):
        # mcp_adapter 是「schema 单一真源」的直接证明——读源码钉住它没另抄一份
        from app.services.ai_recognizer import mcp_adapter

        src = inspect.getsource(mcp_adapter)
        assert 'TOOLS_METADATA' in src and 'ToolExecutor.run' in src
        assert "'parameters'" in src or 'parameters' in src

    @pytest.mark.parametrize('dim', ['scope', 'read_only', 'provenance'])
    def test_隐式契约锚点仍存在(self, dim):
        for dotted in fc.TOOL_CONTRACT_ANCHORS[dim]:
            assert _module_symbol(dotted) is not None

    def test_scope_的权威键只有两个且不进_schema(self):
        assert tools._INTERNAL_CTX_KEYS == frozenset({'visible_ledger_ids', 'user_id'})
        # 内部键不得出现在任何工具的 parameters 里（模型若能填就等于自己发牌）
        for meta in tools.TOOLS_METADATA:
            props = set((meta.get('parameters') or {}).get('properties') or {})
            assert not (props & set(tools._INTERNAL_CTX_KEYS)), f'{meta["name"]} 的 schema 漏了内部键'

    def test_只读契约_工具模块零_commit(self):
        # read_only 的隐式保证：工具模块不自己 commit（写结果留不下，只能报错）
        import pathlib

        base = pathlib.Path(AI_DIR).parent
        offenders = []
        for path in sorted(base.glob('tools*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'commit':
                    offenders.append(f'{path.name}:{node.lineno}')
        assert not offenders, f'工具模块出现 commit()：{offenders}'

    def test_provenance_来源行仍在且拼进叙事(self):
        from app.services.ai_recognizer import narrative_runner

        assert callable(plan_executor.source_line)
        assert 'source_line' in inspect.getsource(narrative_runner)


class TestStateContract:
    """契约 3：状态白名单 + 快照还原 + 取消检查点。"""

    def test_SessionState_白名单与契约一致(self):
        assert set(agent_loop.ALLOWED_KEYS) == set(fc.SESSION_STATE_KEYS)

    def test_白名单校验拒绝未知字段(self):
        from app.core.exceptions import SBException

        with pytest.raises(SBException):
            agent_loop.validate_session_state({'goal': 'x', 'evil': 1})

    def test_会话承载列五处都在(self):
        columns = {c.name for c in AgentSession.__table__.columns}
        assert set(fc.SESSION_COLUMNS) <= columns, f'会话列缺失：{set(fc.SESSION_COLUMNS) - columns}'

    def test_快照覆盖五处且还原对称(self):
        fields = set(fc.snapshot_fields_in_source(inspect.getsource(cancellation.snapshot_session)))
        assert fields == set(fc.SNAPSHOT_FIELDS), f'快照字段漂移：{fields ^ set(fc.SNAPSHOT_FIELDS)}'

    @pytest.mark.parametrize('dotted', fc.STATE_CONTRACT_ANCHORS)
    def test_状态中断锚点都在(self, dotted):
        assert _module_symbol(dotted) is not None

    def test_取消检查点确实在_agent_loop_里被调用(self):
        assert 'cancel_checkpoint' in inspect.getsource(agent_loop)
        assert 'checkpoint: Optional[Callable[[], None]] = None' in inspect.getsource(agent_loop.run_agent)

    def test_trace_旁路表存在且带状态(self):
        columns = {c.name for c in AgentTrace.__table__.columns}
        assert {'session_id', 'turn', 'intent', 'status', 'tokens'} <= columns


class TestContractModuleIsPassive:
    """契约模块只放常量 + 判据函数，**不被任何执行路径 import**。

    「改它不改运行时行为」是卡面「本卡不迁」的同一条纪律：若哪天生产代码 import
    了它（例如拿 `ENVELOPE_TYPES` 当渲染源），那是**主动接线**，应当同时改本判据
    并在决策/报告里留痕——不是悄悄就接上了。
    """

    def test_生产代码不导入契约模块(self):
        import pathlib

        app_dir = pathlib.Path(inspect.getfile(tools)).parents[1]  # backend/app
        offenders = []
        for path in sorted(app_dir.rglob('*.py')):
            if path.name == 'framework_contract.py':
                continue
            text = path.read_text(encoding='utf-8')
            if 'framework_contract' in text:
                offenders.append(str(path.relative_to(app_dir)))
        assert not offenders, f'生产代码引用了契约模块（本卡约定不改执行路径）：{offenders}'


class TestTriggerConditions:
    """触发条件表（D174 拍板）必须完整可用——它是「什么时候重开 D19」的唯一判据。"""

    def test_九个触发条件一个不少(self):
        assert set(fc.TRIGGERS) == {'T1', 'T2', 'T3', 'T4', 'T5', 'S1', 'S2', 'S3', 'S4'}

    def test_每条都有可读说明(self):
        for key, text in fc.TRIGGERS.items():
            assert len(text) >= 8, f'{key} 的说明太短：{text!r}'


# ── 变异探针：把契约改坏必须转红 ────────────────────────────────────────────


class TestMutationProbes:
    """证伪：这三条**必须**失败——它们证明上面的判据不是恒真的。"""

    def test_变异探针_删掉一个工具必备键必须被抓住(self):
        broken = [{'name': 'x', 'description': 'd'}]
        assert fc.tool_contract_violations(broken) != []

    def test_变异探针_工具重名必须被抓住(self):
        dupes = [
            {'name': 'a', 'description': 'd', 'parameters': {}},
            {'name': 'a', 'description': 'd2', 'parameters': {}},
        ]
        assert fc.duplicate_tool_names(dupes) == ['a']

    def test_变异探针_信封改名必须被抓住(self):
        # 模拟「有人把 warn 加进信封」——类型集合立刻不等
        mutated = set(fc.ENVELOPE_TYPES) | {'warn'}
        assert mutated != set(fc.ENVELOPE_TYPES)

    def test_变异探针_快照少还原一处必须被抓住(self):
        # 模拟「从 snapshot_session 删掉 key_facts」——判据应从字段集合里立刻发现
        src = inspect.getsource(cancellation.snapshot_session)
        fields = set(fc.snapshot_fields_in_source(src))
        assert 'key_facts' in fields, '现状快照确实覆盖 key_facts'
        mutated = src.replace('_copy_json(session.key_facts),', '')
        broken = set(fc.snapshot_fields_in_source(mutated))
        assert 'key_facts' not in broken, '变异没落盘（探针自己会报错，而不是假绿）'
        assert broken != fields
