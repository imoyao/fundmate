# -*- coding: utf-8 -*-
"""框架中立契约的三个锚点（源 #3761 / CNB #1721，D175）。

本模块**不引入任何编排框架、不改任何执行路径**——它把「将来真要换框架（LangGraph
/ DeepAgents / 别的）时哪些东西必须保持不动」写成可判据的常量与断言，让
「防腐层」从口头约定变成机器能查的东西。D19/D115/D174 的裁定不变：当前维持自写
两阶段主循环，框架引入是**条件触发**（T1~T5 / S1~S4，见 `docs/spec/decisions.md` D174）。

三份契约（对应卡面验收第 2 条）：

1. **消息 / 轮次**（`MESSAGE_KEYS` / `ENVELOPE_TYPES`）
   - 当前 `agent_session.messages` 是扁平 `[{user, assistant}]`，**没有** id / parent_id
     ——这是 #3760「重新生成」要补的前置（前端 `useAgentChat.ts` 已先给消息发本地 id）。
   - 本契约钉的是「四态轮信封」的稳定：`result` / `clarify` / `error` / `cancelled`
     是 HTTP 与 SSE 两条路径**同构**的权威结果，换框架时这一层不许改名（前端按它分派）。
2. **工具**（`TOOL_FIELDS` / `tool_contract_violations()`）
   - 现有 `TOOLS_METADATA` 只有 `name / description / parameters` 三键（实测 32 条），
     卡面要的 `scope / read-only / provenance` 目前是**隐式**的：
     * `read-only` → 由 `tool_session`（只读会话、关掉物化）与「工具模块零 commit」保证；
     * `scope` → 由 `apply_server_context` 的 `_INTERNAL_CTX_KEYS` 权威注入 + 域预筛保证；
     * `provenance` → 由 `plan_executor.source_line` 把「数据来源」拼进叙事 prompt 保证。
   - 本契约把这三条**从隐式变显式**：一份定义同时喂自研循环 / MCP（`mcp_adapter`
     原样透传 `TOOLS_METADATA`）/ 未来框架。新增工具只要进注册表就自动被校验，
     不用手写第四份声明（S4 的架构前提）。
3. **状态 / 中断**（`session_state_keys()` / `SNAPSHOT_FIELDS`）
   - `SessionState` + `ALLOWED_KEYS` 白名单是加载路径防线（G3 防篡改）；
   - `cancellation.snapshot_session` / `restore_session` 覆盖五处；
   - `run_agent(checkpoint=...)` 与 `_TurnContext.cancel_checkpoint` 是检查点注入点。

判据边界（**只判结构存在，不判语义对不对**）：本模块只回答「承重字段还在不在、
有没有被悄悄改名/删掉」，不回答「工具描述写得好不好」。语义由既有回归网
（`test_tool_budget` / `test_tools_*` / `test_skills_bridge` 等）覆盖。
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence, Tuple

# ── 契约 1：消息 / 轮次 ────────────────────────────────────────────────────

#: 四态轮信封（`agent_loop` 产出 + `chat_stream` 的 `turn` 事件 **同构**）。
#: 改这里 = 改对外契约：前端按 `type` 分派，老客户端不会收到提示。
ENVELOPE_TYPES: Tuple[str, ...] = ('result', 'clarify', 'error', 'cancelled')

#: SSE 事件名（`chat_stream` 的 EVENT_* 单一真源）。`turn` 是权威结果，
#: `block` 是已定稿小节，`thinking` 与正文分离——都不是「改名也不影响别人」的东西。
STREAM_EVENT_NAMES: Tuple[str, ...] = ('meta', 'block', 'thinking', 'turn', 'error')

#: 消息 / 轮次契约的目标字段（卡面验收 1 点名的四项 + 分支指针）。
#: ⚠️ 现状 `agent_session.messages` 是 `[{user, assistant}]` —— **尚未**有这四列，
#: 这是 #3760 的前置改造；本常量是**目标形状**，`message_contract_gaps()` 会把缺口报出来，
#: 不许把它读成「已经实现了」。
MESSAGE_KEYS: Tuple[str, ...] = ('message_id', 'parent_id', 'role', 'created_at')

#: 会话状态契约：`SessionState` 的字段 + `AgentSession` 的承载列。
#: 前者是「工作内存」，后者是「落库口径」——两者合一才叫「状态契约」。
SESSION_COLUMNS: Tuple[str, ...] = ('state', 'messages', 'summary', 'key_facts', 'turn_count')

# ── 契约 2：工具 ────────────────────────────────────────────────────────────

#: 工具定义的**必备形状**（卡面验收 2 点名的六项）。其中
#: `scope / read_only / provenance` 是**隐式**能力，本契约负责把它们锚到具体模块上（见
#: `TOOL_CONTRACT_ANCHORS`），而不是要求立刻往 32 条元数据里各塞三个字段——
#: 那是「大重构」，卡面明写「不做」。
TOOL_FIELDS: Tuple[str, ...] = (
    'name',
    'description',
    'parameters',
    'scope',
    'read_only',
    'provenance',
)

#: 隐式契约的**落点**（锚点路径 + 符号名）。改这些文件的对应符号 = 破了契约。
TOOL_CONTRACT_ANCHORS: Dict[str, Tuple[str, ...]] = {
    'scope': ('tools._INTERNAL_CTX_KEYS', 'tools.apply_server_context', 'tool_domains.DOMAIN_TOOLS'),
    'read_only': ('tool_session.tool_session', 'tools.ToolExecutor'),
    'provenance': ('plan_executor.source_line', 'agent_trace'),
}

#: 必须出现在 `TOOLS_METADATA` 里的键（自研循环 / MCP / 未来框架**共用**这一份）。
REQUIRED_TOOL_META_KEYS: Tuple[str, ...] = ('name', 'description', 'parameters')

# ── 契约 3：状态 / 中断 ─────────────────────────────────────────────────────

#: `SessionState` 白名单（G3 防篡改，加载路径防线）。
SESSION_STATE_KEYS: Tuple[str, ...] = ('goal', 'missing_params', 'collected_params', 'history', 'loop')

#: `cancellation.snapshot_session` 覆盖的五处（取消时整轮还原——只还原消息会留半截状态）。
SNAPSHOT_FIELDS: Tuple[str, ...] = ('turn_count', 'messages', 'state', 'key_facts', 'summary')

#: 状态 / 中断契约的锚点符号。
STATE_CONTRACT_ANCHORS: Tuple[str, ...] = (
    'cancellation.request_cancel',
    'cancellation.is_cancelled_since',
    'cancellation.snapshot_session',
    'cancellation.restore_session',
    'agent_loop._TurnContext.cancel_checkpoint',
    'agent_loop.run_agent',
)

# ── 触发条件（T1~T5 / S1~S4，D174 已拍板）────────────────────────────────

#: 框架引入触发条件（满足任一 ⇒ 另开卡评估并显式重开 D19）。
TRIGGERS: Dict[str, str] = {
    'T1': '跨请求运行数分钟以上、可暂停/人工审批/断点续跑的长任务',
    'T2': '生产上确需 ≥2 个隔离上下文的专业 Agent 协作',
    'T3': '工具 + Skill 数超提示预算，需动态发现/检索/分层加载',
    'T4': '同一 Agent 暴露到多个运行时/消息渠道并统一记忆与调度',
    'T5': '监管或内部审计要求逐节点解释「为什么做出这个决策」',
    'S1': '编排/重试/中断恢复/审批代码压过业务逻辑，且只有一两人能改',
    'S2': 'Skill 超 15~20 个后频繁出现「不知道加载哪个/依赖没装/冲突」',
    'S3': '单任务需串 5 个以上 Agent/步骤且人工介入点持续增加',
    'S4': '每加一个 Skill 或数据源都要改核心调度代码，而不是只加一个 manifest',
}


def envelope_types() -> Tuple[str, ...]:
    """对外暴露的四态轮信封（供测试与文档引用，避免各抄一份）。"""
    return ENVELOPE_TYPES


def tool_contract_violations(metadata: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """检查 `TOOLS_METADATA` 是否**全部**带齐三大必备键；返回违规条目（空列表 = 通过）。

    为什么只查三键、不查 `scope/read_only/provenance`：后三者是**隐式**契约，
    锚在模块符号上（`TOOL_CONTRACT_ANCHORS`），不是每条元数据里的字面字段——
    卡面明写「不做大重构」。把隐式项当字段查，会把 32 条全判成违规（假红）。
    """
    violations: List[Dict[str, Any]] = []
    for meta in metadata:
        missing = [key for key in REQUIRED_TOOL_META_KEYS if not meta.get(key)]
        if missing:
            violations.append({'name': meta.get('name') or '<unnamed>', 'missing': missing})
    return violations


def duplicate_tool_names(metadata: Sequence[Mapping[str, Any]]) -> List[str]:
    """查出重名的工具（重名 = 后来者静默覆盖前者，`_FUNCTION_MAP` 是 dict）。"""
    seen: set = set()
    dups: List[str] = []
    for meta in metadata:
        name = str(meta.get('name') or '')
        if name in seen:
            dups.append(name)
        seen.add(name)
    return dups


def message_contract_gaps(messages: Sequence[Mapping[str, Any]]) -> List[str]:
    """报告当前 `agent_session.messages` 相对 `MESSAGE_KEYS` 的缺口。

    **默认应当返回非空**（现状是 `[{user, assistant}]`，四个字段一个都没有）——
    这条判据的价值是「让缺口可见」，不是「断言它不存在」：
    #3760 把它补上时，此函数会自然地返回 `[]`，那才是它该消失的时刻。
    """
    if not messages:
        return list(MESSAGE_KEYS)
    sample = messages[-1]
    return [key for key in MESSAGE_KEYS if key not in sample]


def envelope_types_in_source(source: str) -> List[str]:
    """从 `agent_loop` 源码的 **return 字典字面量**里抠出全部信封 `type` 值。

    为什么用 AST 而不是正则：`response_format={'type': 'json_object'}` 同样长得像
    `'type': '<x>'`，正则会把上游协议字段一起抓进来（假红）。AST 只认
    `Return` 语句里的 dict 字面量 —— 那才是「这一轮返回给调用方的信封」。
    改一个信封名、或塞第五种，与 `ENVELOPE_TYPES` 立刻不等。
    """
    import ast as _ast

    found = set()
    for node in _ast.walk(_ast.parse(source)):
        if not isinstance(node, _ast.Return) or node.value is None:
            continue
        value = node.value
        if not isinstance(value, _ast.Dict):
            continue
        for key, val in zip(value.keys, value.values):
            if isinstance(key, _ast.Constant) and key.value == 'type' and isinstance(val, _ast.Constant):
                if isinstance(val.value, str):
                    found.add(val.value)
    return sorted(found)


def snapshot_fields_in_source(source: str) -> List[str]:
    """从 `cancellation.snapshot_session` 源码里抠出被快照的字段名。

    判据是「`snapshot_session` 里 `session.<field>` 出现过的全部字段」——
    把 `SNAPSHOT_FIELDS` 与它对表：少快照一处（取消后状态留半截）即报红。
    """
    import re as _re

    return sorted(set(_re.findall(r'session\.([a-z_]+)', source)))


__all__ = [
    'ENVELOPE_TYPES',
    'MESSAGE_KEYS',
    'REQUIRED_TOOL_META_KEYS',
    'SESSION_COLUMNS',
    'SESSION_STATE_KEYS',
    'SNAPSHOT_FIELDS',
    'STATE_CONTRACT_ANCHORS',
    'STREAM_EVENT_NAMES',
    'TOOL_CONTRACT_ANCHORS',
    'TOOL_FIELDS',
    'TRIGGERS',
    'duplicate_tool_names',
    'envelope_types_in_source',
    'envelope_types',
    'message_contract_gaps',
    'snapshot_fields_in_source',
    'tool_contract_violations',
]
