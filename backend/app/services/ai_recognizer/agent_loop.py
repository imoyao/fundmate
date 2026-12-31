# -*- coding: utf-8 -*-
"""账本精灵对话循环（AgentLoop）：多轮追问收敛 + 工具调用。

设计（2026-08-18 与用户确认；2026-09-26 S2 演进为服务端权威会话，#1121 步骤卡 #4）：
- 不引 LangGraph；用轻量循环做状态路由（ask_clarification / execute_tool）；
- 强制结构化输出兜底：call_llm 传 response_format json_object；但模型仍可能漂移
  （推理模型还会先输出 reasoning_content），故 parse_agent_action 复用 extract_json_array
  的容错思路解析单对象，解析失败一律当澄清；
- 所有数值只在 ToolExecutor 执行后注入 prompt，追问阶段模型只聊逻辑，属防幻觉安全区；
- 单轮调用预算：追问 1 次；正常 2 次（决策 + 叙事轮）；工具失败 3 次；记忆压缩另加 1 次。

S2 记忆层（2026-09-26）：
- 会话状态 / 原文 / 轮次由**服务端持有**（agent_session 行，session_store 加载后传入），
  前端只回传 session_id——修 P2（前端持有导致丢最早信息）与 P4（状态可篡改）；
- prompt 分层组装：goal → 关键信息卡（永不压缩）→ 滚动摘要 → 最近 3 轮原文 →
  已收集参数 → 本轮指令，**每层硬截断**，单轮 prompt 与轮次无关
  （旧实现整段 json.dumps(全部 history)，无上界）；
- 轮次过阈（>6）且原文超窗时，把最旧轮次用便宜模型压进摘要层；压缩失败降级为
  硬截断并打 [agent.memory] 日志——**有界性优先于完整性**，完整性由摘要层
  在下次成功压缩时补回。

S3 护栏（2026-09-27，#1121 步骤卡 #5，设计 agent-guardrail-layer-design-2026-08-17.md）：
- **输入侧前置拦截**（`safety.check_input`）：命中越界句式（预测/建议/收益承诺）
  直接回标准话术，**不进模型**——顺序即成本（设计 §6），且这类回答由确定性话术给出，
  模型没有机会在「用户反复追问」下松口；
- **重复追问**（`safety.repeat_tracker`）：同一问法连续 N 次 → 强制标准话术；
- **输出侧兜底**（`safety.filter_output`）：最终回复逐句扫描，命中句替换为免责声明
  （设计 §7.3，不整篇拒答）；情绪复合（D）则给回复加风险提示前缀。
- 前置拦截与重复追问**不消耗轮次闸、不产生模型调用**（零 token 成本）；
  三者均为纯函数/规则，可确定性单测，不依赖 mock LLM。

模型档位：账本精灵走 ARK_MODEL_AGENT（2026-11-17 起 glm-5-2-260617，纯文本推理模型），
OCR 仍走 ARK_MODEL（视觉档）；两者同端点、OpenAI 兼容协议，换模型只改常量。

历史说明（2026-09-09 合并 session_manager.py）：对外符号 SessionState /
validate_session_state 保留（S2 起用作**加载路径防线**：DB 内容同样过白名单）；
init_session / merge_user_input 随 S2 移除——历史改存 agent_session.messages 列，
「把原文塞进 state.history」的旧模式不复存在（步骤卡 #4 已记录该决策）。
"""

import json
import re
import time
from typing import Callable, List, Optional, TypedDict

from loguru import logger
from sqlalchemy.orm import object_session

from app.core.exceptions import ErrorCode, SBException
from app.domains.agent.models import AgentSession, AgentTrace
from app.services.ai_recognizer import (
    agent_decision,
    agent_memory,
    agent_prose_labels,
    agent_provenance,
    cancellation,
    fallback_replies,
    guards,
    llm,
    loop_guard,
    loop_guard_recovery,
    narrative_runner,
    plan_executor,
    registry,
    safety,
    session_store,
    skills_bridge,
    thinking,
    tool_budget,
    tool_errors,
    turn_messages,
    turn_usage,
)
from app.services.ai_recognizer.key_facts import maintain_key_facts, merge_key_facts, normalize_key_facts
from app.services.ai_recognizer.narrative_blocks import parse_narrative_blocks
from app.services.ai_recognizer.tools import ToolExecutor

# ── 分层记忆参数（#1121 S2，步骤卡 #4）────────────────────────────────────
# 每层各有硬上限 → 单轮 prompt 字符数与轮次无关（验收「收敛有上界」由此保证）
RECENT_KEEP = 3  # prompt 保留的最近原文轮数
COMPRESS_MIN_TURNS = 6  # turn_count > 6 才允许压缩（学习计划 S2 阈值）
COMPRESS_WINDOW = 8  # 原文条数超过该窗口才触发一次压缩（摊薄压缩调用成本）
HARD_RAW_CAP = 12  # 压缩失败降级时的原文硬上限（最后一道有界防线）
TURN_SIDE_CAP = 800  # 单侧原文截断（user / assistant 各自）
SUMMARY_CAP = 3000  # 滚动摘要总长上限
KEY_FACTS_CAP = 800  # 关键信息卡 JSON 序列化上限
COMPRESS_DIGEST_CAP = 500  # 单次压缩产出的摘要增量上限

# ─────────────────────────────────────────────────────────────────────────────
# 会话状态（S2 起为服务端持有的「追问工作内存」）
#
# - 状态存 agent_session.state 列，由 session_store 加载后传入 run_agent；
# - G3 白名单校验保留：DB 内容 / 历史遗留状态同样只认白名单字段，不执行任何 DB/SQL
#   （前端已无法直接注入状态，注入面从「每轮可注入」收敛为「改库才能注入」）。
# ─────────────────────────────────────────────────────────────────────────────


# 会话状态结构：目标 / 缺失参数 / 已收集参数 / 对话历史摘要
class SessionState(TypedDict, total=False):
    goal: str
    missing_params: List[str]
    collected_params: dict
    history: List[dict]


# G3 白名单：状态只允许这些字段，否则视为篡改拒绝（加载路径防线）；loop=防打转计数
ALLOWED_KEYS = {'goal', 'missing_params', 'collected_params', 'history', 'loop'}


def validate_session_state(state) -> SessionState:
    """白名单校验会话状态（G3 防篡改，S2 起作用于加载路径）。

    只认 ALLOWED_KEYS，字段类型不符即拒绝；不碰 DB、不执行任何危险逻辑。
    """
    if not isinstance(state, dict):
        raise SBException(ErrorCode.INVALID_PARAMS.code, 'session_state 必须为对象', 400)
    cleaned: SessionState = SessionState()
    for k, v in state.items():
        if k not in ALLOWED_KEYS:
            # 未知字段：拒绝，防止被篡改后注入非法状态
            raise SBException(ErrorCode.INVALID_PARAMS.code, f'session_state 含未授权字段: {k}', 400)
        if k == 'goal' and not isinstance(v, str):
            raise SBException(ErrorCode.INVALID_PARAMS.code, 'goal 必须为字符串', 400)
        if k == 'missing_params' and not isinstance(v, list):
            raise SBException(ErrorCode.INVALID_PARAMS.code, 'missing_params 必须为数组', 400)
        if k == 'collected_params' and not isinstance(v, dict):
            raise SBException(ErrorCode.INVALID_PARAMS.code, 'collected_params 必须为对象', 400)
        if k == 'history' and not isinstance(v, list):
            raise SBException(ErrorCode.INVALID_PARAMS.code, 'history 必须为数组', 400)
        if k == 'loop' and not isinstance(v, dict):
            raise SBException(ErrorCode.INVALID_PARAMS.code, 'loop 必须为对象', 400)
        cleaned[k] = v  # type: ignore[literal-required]
    return cleaned


# ─────────────────────────────────────────────────────────────────────────────
# 分层记忆（S2）：截断 → 压缩 → 组装
# ─────────────────────────────────────────────────────────────────────────────


def _truncate(text, cap: int) -> str:
    """硬截断（超长截到 cap 并带省略号）；所有进 prompt / 落库的自由文本必经。"""
    if not isinstance(text, str):
        text = str(text)
    return text if len(text) <= cap else text[: cap - 1] + '…'


def _dumps(obj, cap: int) -> str:
    """JSON 序列化 + 总长硬截断（结构化层的有界防线）。"""
    text = json.dumps(obj, ensure_ascii=False)
    return text if len(text) <= cap else text[:cap] + '…'


def _extract_first_json_object(text):
    """从模型输出容错抠出第一个 JSON 对象（去围栏、截首 { 到末 }），失败返回 None。"""
    if not text or not isinstance(text, str):
        return None
    fence = re.search(r'```(?:json)?\s*(.*?)```', text, re.S)
    if fence:
        text = fence.group(1)
    start, end = text.find('{'), text.rfind('}')
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        obj = json.loads(text[start : end + 1])
    except (json.JSONDecodeError, TypeError):
        return None
    return obj if isinstance(obj, dict) else None


def _summarize(old_turns: list, goal: Optional[str], llm_call=None) -> tuple:
    """最旧轮次 → (摘要增量, 关键信息卡)。失败上抛，由 _maybe_compress 降级。

    模型走账本精灵档（ARK_MODEL_AGENT），与 OCR 视觉档解耦。
    llm_call：本轮绑定了思考档位的模型调用器（D145，缺省 = 原 call_llm）。
    """
    payload = json.dumps(old_turns, ensure_ascii=False)
    prompt = (
        f'分析目标：{goal or ""}\n'
        f'需要压缩的更早对话轮次：{payload}\n'
        '只输出单个 JSON 对象（不要解释文字、不要 markdown 围栏）：'
        '{"digest": "不超过 200 字的摘要，保留标的 / 账户 / 时间范围 / 关键结论", '
        '"key_facts": {"标的": "", "时间范围": ""}}'
    )
    raw = (llm_call or llm.call_llm)(
        content=[{'type': 'text', 'text': prompt}],
        system_prompt='你是会话记忆压缩器，只输出单个 JSON 对象。',
        response_format={'type': 'json_object'},
        temperature=0.1,
        model=llm.ARK_MODEL_AGENT,
    )
    obj = _extract_first_json_object(raw)
    if obj is None:
        raise ValueError(f'压缩输出不可解析：{str(raw)[:120]}')
    digest = _truncate(str(obj.get('digest') or ''), COMPRESS_DIGEST_CAP)
    facts = obj.get('key_facts')
    return digest, facts if isinstance(facts, dict) else {}


def _merge_summary(summary: str, digest: str) -> str:
    """把本次 digest 并入滚动摘要，保持 ≤ SUMMARY_CAP：**满额时丢最旧、保最新**。

    旧实现 `(summary + '\\n' + digest)[:SUMMARY_CAP]` 是头截断——追加在尾、截断也在尾，
    触顶后切掉的正是刚压进来的那段（实测第 14 次起整段丢失、日志仍报「压缩完成」，
    见 #2657）。这里改为保留尾部，并在段落边界切开，避免把一句摘要劈成半个残句。

    边界：早期约束仍可能被丢（例如首轮的「只看沪深300」）。补偿机制只有 `key_facts`
    关键信息卡，而它是「当前焦点」不是「历史约束全集」；彻底解决需独立长期事实通道。
    """
    merged = f'{summary}\n{digest}'.strip() if summary else digest
    if len(merged) <= SUMMARY_CAP:
        return merged
    tail = merged[-SUMMARY_CAP:]
    cut = tail.find('\n')
    if 0 <= cut < len(tail) - 1:  # 首段是被截断的残句 → 整段丢掉，别留半句
        tail = tail[cut + 1 :]
    logger.warning(
        '[agent.memory] 摘要满 {} 字，丢弃最旧 {} 字（本次新增 {} 字已保留），摘要 {} 字',
        SUMMARY_CAP,
        len(merged) - len(tail),
        len(digest),
        len(tail),
    )
    return tail


def _maybe_compress(session: AgentSession, llm_call=None, force: bool = False) -> None:
    """轮次过阈且原文超窗 → 最旧轮次压进摘要层 + 关键信息卡（替换式，当前焦点优先）。

    ``force``（G4 软化：超限续聊轮）跳过双条件直接压缩一次；无可压旧轮次时无事发生，
    有界性由逐层硬截断保证。失败降级：**有界性优先**——保留最近 HARD_RAW_CAP 条原文并打
    日志，下轮再试；完整性损失靠成功时的摘要层补回（步骤卡 #4 关键决策）。压缩同步跑在
    本轮内，故与本轮其它模型调用同档（D145）。
    """
    msgs = list(session.messages or [])
    turns = session.turn_count or 0
    if force or (turns > COMPRESS_MIN_TURNS and len(msgs) > COMPRESS_WINDOW):
        old, recent = msgs[:-RECENT_KEEP], msgs[-RECENT_KEEP:]
        try:
            digest, facts = _summarize(turn_messages.for_prompt(old), session.goal, llm_call)
        except Exception as exc:  # noqa: BLE001 — 压缩属旁路优化，任何异常都不得中断对话
            logger.warning('[agent.memory] 压缩失败，降级硬截断保留最近 {} 条：{}', HARD_RAW_CAP, exc)
            session.messages = msgs[-HARD_RAW_CAP:]
            return
        summary = (session.summary or '').strip()
        session.summary = _merge_summary(summary, digest)
        session.key_facts = merge_key_facts(session.key_facts, facts)  # 缺键保留、空值忽略、非空覆盖
        session.messages = recent
        logger.info(
            '[agent.memory] 压缩完成：{} 条原文并入摘要，保留 {} 条，摘要 {} 字',
            len(old),
            len(recent),
            len(session.summary),
        )
        return
    # 防御：未触发压缩（轮次未到 / 上次压缩失败后原文继续增长）也要保证有界
    if len(msgs) > HARD_RAW_CAP:
        logger.warning('[agent.memory] 原文超 {} 条且未压缩，截断最旧 {} 条', HARD_RAW_CAP, len(msgs) - HARD_RAW_CAP)
        session.messages = msgs[-HARD_RAW_CAP:]


# ── S4 决策 trace（#1736）：每轮一行，旁路写入 ─────────────────────────────
# 读者与数据准入四问留痕见 issue #1736（agent_eval 四指标聚合 / agent_replay 时间轴回放 /
# Bad Case 归因）。写失败只告警不打断对话——可观测是旁路，trace 本身不能成为新故障点。
_SENSITIVE_PARAM_KEYS = frozenset({'password', 'token', 'secret', 'api_key', 'apikey', 'authorization', 'credential'})
_PARAM_VALUE_CAP = 100  # 字符串参数值入库截断（防长文本撑大 JSON 列）


def _redact_params(params: Optional[dict]) -> dict:
    """工具参数脱敏（入库前）：敏感键值置 *，字符串值硬截断，其余 JSON 标量原样。"""
    if not params:
        return {}
    out = {}
    for key, value in params.items():
        if str(key).lower() in _SENSITIVE_PARAM_KEYS:
            out[key] = '***'
        elif isinstance(value, str):
            out[key] = value[:_PARAM_VALUE_CAP]
        elif isinstance(value, (int, float, bool)) or value is None:
            out[key] = value
        else:
            out[key] = str(value)[:_PARAM_VALUE_CAP]
    return out


def _write_trace(
    session: AgentSession,
    *,
    intent: str,
    status: str,
    tool_name: Optional[str] = None,
    tool_params: Optional[dict] = None,
    latency_ms: Optional[int] = None,
    tokens: int = 0,
    blocked: bool = False,
    guard_hits: Optional[list] = None,
    turn: Optional[int] = None,
) -> None:
    """落一行 agent_trace（#1736 S4）；不 commit——与会话行同生命周期（§2.13）。

    turn 取写入时刻的 session.turn_count：正常轮已自增（即本轮编号），
    拦截轮不计轮次（记当时值，status=blocked 可与正常轮区分）。
    **取消轮是例外**：取消会把 turn_count 还原（「该轮从未发生」），故取消那行
    trace 显式传 turn=本轮编号，否则会记成上一轮的编号（可观测性失真）。
    会话行未挂 Session（离线构造，如单测直接 new）→ 跳过，不报错。
    """
    try:
        orm = object_session(session)
        if orm is None:
            return
        orm.add(
            AgentTrace(
                session_id=session.session_id,
                turn=(session.turn_count or 0) if turn is None else int(turn),
                intent=intent,
                tool_name=tool_name,
                tool_params=_redact_params(tool_params),
                latency_ms=int(latency_ms) if latency_ms is not None else None,
                tokens=int(tokens),
                status=status,
                blocked=blocked,
                guard_hits=list(guard_hits or []),
            )
        )
    except Exception:  # noqa: BLE001  旁路：trace 失败绝不打断对话
        # loguru 无 exc_info kwarg（会被 message.format 当占位参数 → IndexError 反杀对话）
        logger.exception('[agent.trace] 落 trace 失败（旁路继续）')


def _record_blocked_turn(
    session: AgentSession,
    state: SessionState,
    user_input: str,
    reply: str,
    guard_hits: Optional[list] = None,
) -> dict:
    """护栏拦截回合的统一收尾（S3）：原文照常落库，但不消耗轮次闸、不调模型。

    为什么要落库：用户的提问与我们给出的标准话术都真实发生过，历史会话回放
    （#1719）必须能看到；否则刷新后这段对话凭空消失，与「服务端权威上下文」相悖。
    为什么不计轮次：轮次闸（G4）约束的是**模型调用成本**，拦截回合零模型调用，
    不该占用用户的分析轮次预算。
    S4（#1736）：同步落 trace（status=blocked, blocked=True）——评估报告
    「被拦截数」与重放时间轴由此可查。
    """
    session.messages = turn_messages.append_turn(session.messages, user_input, reply, TURN_SIDE_CAP)
    session.state = dict(state)
    _write_trace(session, intent='blocked', status='blocked', blocked=True, guard_hits=guard_hits)
    return {'type': 'result', 'content': reply, 'data': {}, 'session_id': session.session_id}


AGENT_SYSTEM_PROMPT = """你是多多贝账本精灵（投顾助手）。
你的输出**必须**是单个 JSON 对象，不要包含任何解释文字或 markdown 围栏。
字段：
- action: "ask_clarification"（信息不足需追问）或 "execute_tool"（信息齐全可执行）
- missing_params: 信息不足时，缺失参数名的数组
- content: 向用户说的话（追问时即问题，执行前可简述即将做什么）
- tool_name: action=execute_tool 时，要调用的工具名（必须是已知工具）
- tool_params: action=execute_tool 时，工具参数对象
选择铁律：
- **以用户最新一轮提问为准**：选中的工具必须直接回答该提问；提示词里的分析目标只是背景，
  禁止为了它偏离用户提问，禁止反问用户「是否继续原目标」。
- 最新提问含多个子问题时：优先输出 plan 数组按下方编排说明逐步取证，不要只挑一个工具；
  单一核心问题才直接给 tool_name。禁止因为「无法一次全部覆盖」而整体追问。
- 只有缺少执行所需的关键参数（如基金代码、时间范围）时才 ask_clarification，
  missing_params 必须是真实缺失的参数名；没有工具能回答时在 content 说明不在可查范围，并给出能查的范围与问法示例。
"""

# ── L1 数据真实性铁律（#1121 G7，设计文档 §4）────────────────────────────
# 两轮共用同一段常量：L1 的失效点是「模型用自身知识补数据」，决策轮与叙事轮都会发生，
# 内联两份必然漂移；清单不用 ✅/❌ 是因为 prompt 会诱导模型输出同形态文字（本项目禁 Emoji）。
# 「宁可说我不知道」是设计 §4 标注的最管用一句：先给模型安全出口，否则它倾向硬编。
_L1_DATA_TRUTH = (
    '数据真实性铁律：\n'
    '- 你没有用户的任何实际数据；本轮回复中的每个数字、每条持仓、每个指标都必须能在工具返回里找到出处。\n'
    '- 工具先行、数据为真、严禁编造：工具未返回的信息一律视为「不知道」，'
    '禁止用你的通用知识推测、估算或补全。\n'
    '- 数据有缺口不等于终局：先换工具或换口径再取证一次（如同类工具、同持仓的其他标的），'
    '穷尽后才如实说明「这份数据里没有」，不要把一次工具返回的覆盖面当成全部能力。\n'
    '- 宁可说「我不知道」，不可编造答案。\n'
    '- 回复前自查三问：① 有没有任何数字不是工具返回的？删掉；② 有没有提到用户持仓却未经查询？删掉；'
    '③ 有没有「我觉得应该」而非工具返回的表述？删掉。\n'
    '边界（能 / 不能）：\n'
    '- 能：查已发生的持仓、净值、收益等真实数据；梳理你的买卖行为模式；提供分析框架；查公开市场信息。\n'
    '- 不能：预测涨跌；评判基金经理好坏；给出买卖建议；保证任何策略有效。\n'
    '- 「不能给出买卖建议」约束的是指令与时点；持仓集中度、结构对照等客观分析与复核动作属于分析框架，应当主动给。\n'
)


def _decision_system_prompt(user_input: str = '') -> str:
    """决策轮 system prompt（工具清单按问题域预筛，拼装见 ``tool_budget.decision_prompt``）。"""
    return tool_budget.decision_prompt(AGENT_SYSTEM_PROMPT, _L1_DATA_TRUTH, plan_executor.PLAN_INSTRUCTION, user_input)


def parse_agent_action(response_str: str) -> dict:
    """容错解析模型输出的 agent action（复用 extract_json_array 的兜底思路，针对单对象）。

    任何解析异常/非法 action 都降级为 ask_clarification，绝不误执行工具，保证不崩。
    """
    if not response_str or not isinstance(response_str, str):
        return {'action': 'ask_clarification', 'error': 'empty_response'}
    text = response_str
    # 去 ```json ... ``` 围栏
    fence = re.search(r'```(?:json)?\s*(.*?)```', text, re.S)
    if fence:
        text = fence.group(1)
    # 截取第一个 { 到最后一个 } 的片段
    start, end = text.find('{'), text.rfind('}')
    if start == -1 or end == -1 or end <= start:
        return {'action': 'ask_clarification', 'error': 'no_json_object'}
    text = text[start : end + 1]
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return {'action': 'ask_clarification', 'error': 'json_decode_error'}
    if not isinstance(obj, dict):
        return {'action': 'ask_clarification', 'error': 'not_object'}
    action = obj.get('action')
    if action not in ('ask_clarification', 'execute_tool', 'use_skill'):
        # 模型没给合法 action：视为需澄清，避免误执行工具
        obj['action'] = 'ask_clarification'
        obj['error'] = 'invalid_action'
    return obj


def run_agent(
    user_input: str,
    session: AgentSession,
    server_ctx: Optional[dict] = None,
    turn_id: Optional[str] = None,
    thinking_mode: str = 'auto',
    on_block=None,
    checkpoint: Optional[Callable[[], None]] = None,
) -> dict:
    """单次对话决策：返回 clarify / result / error / cancelled（各态均携带 session_id）。

    #1714 协作式取消：本层只管取消标志的生命周期（记录本轮开始时刻 +
    finally 回收标志），检查点与幽灵轮次语义在 _run_agent_impl 内。
    时间戳口径见 cancellation.is_cancelled_since——旧轮残留标志对新轮不可见，
    故不做入口 clear（那会误清「请求刚发出、用户极快点停止」的合法置位）。

    turn_id（2026-12-01）：客户端为**本轮**生成的随机 id。带它时取消按轮寻址，
    首轮（客户端还没有 session_id）也能被取消；同时保留会话键的判断，兼容
    未升级的旧页面（它们只会带 session_id）。两个键的规则见 cancellation 模块注释。

    S2（#1121）：会话状态 / 原文 / 轮次服务端持有——本函数只操作传入的 session 行，
    不自己开会话、不 commit（conventions §2.13：HTTP 路径由 teardown_request_session
    统一提交，直调方自行决定，见 session_store）。

    server_ctx：服务端权威上下文（HTTP 路径传 {'family_id': ...}），
    P1——工具执行时权威值覆盖候选值，缺省 None 仅用于离线直调（回退口径见 tools.py）。

    thinking_mode（D145）：本轮深度思考档位（auto / fast / deep），缺省 auto。
    映射在唯一出口 thinking.param_for_mode：auto → 不传参数（服务端默认 / 运维兜底
    ARK_AGENT_THINKING）、fast → disabled、deep → enabled。档位是**对外契约**，
    thinking 是**上游两态**——两者分层，前端改档位名不必动上游参数。

    checkpoint（2026-12-09，SQLite 写锁边界）
    ----------------------------------------
    可选回调：在**本轮首个必须落库的写点之后**调用一次（当前 = 长期记忆写 + 轮次/
    原文占位 flush 之后、第一次模型调用之前）。传了它，调用方就在此刻提交并把
    SQLite 写锁还回去；不传（离线直调 / 单测）则一切照旧，由调用方自己决定提交时机。

    为什么需要它：本机的写事务是 `BEGIN IMMEDIATE`（`core/db_factory.py`），
    **一开始就拿写锁**。而 `run_agent` 一轮要跑 1~N 次模型调用（本机实测 34s/次）。
    若把「本轮开始」的写攒到轮末提交，这 30s+ 里整库只有一个写者能活——工具自己的
    会话、token 记账、浏览器里的任何写操作都会排队到 `busy_timeout=30s` 后报
    `database is locked`（2026-12-09 真机：`get_portfolio_vs_benchmark` 两次 30s
    后失败，重试也必然失败，因为锁在**同一请求**手里）。

    checkpoint 之后本轮其余写（persist 的原文回填 / trace / 记忆命中计数）仍是
    内存态，由调用方在轮末**一次短提交**落库——那段没有网络调用，持锁毫秒级。
    取消语义不受影响：中途提交过的「本轮开始」状态，取消时由
    `cancellation.restore_session` 还原成快照值、随同一次轮末提交写回原值
    （见该函数 docstring）。
    """
    started_at = time.perf_counter()

    def _cancelled() -> bool:
        """检查点谓词：轮次级键认任何时刻的置位，会话键只认本轮开始之后的。"""
        if turn_id and cancellation.is_cancelled(turn_id):
            return True
        return cancellation.is_cancelled_since(session.session_id, started_at)

    # 登记归属供取消端点做 404 校验；未登记也不影响取消（竞态窗口内先于登记到达）
    if turn_id:
        cancellation.bind_turn(turn_id, session.session_id)
    try:
        llm_call = thinking.bind(thinking_mode)
        out = _run_agent_impl(
            user_input,
            session,
            server_ctx,
            cancel_check=_cancelled,
            llm_call=llm_call,
            on_block=on_block,
            checkpoint=checkpoint,
        )
        return turn_messages.attach_message_id(session, out)
    finally:
        # 回收本轮消费的标志，防残留误伤后续轮
        if turn_id:
            cancellation.clear(turn_id)
            cancellation.unbind_turn(turn_id)
        else:
            cancellation.clear(session.session_id)


def _never_cancelled() -> bool:
    """缺省取消谓词（离线直调 / 单元测试不带取消时用它，保持判定点单一）."""
    return False


def _restore_and_cancel(session: AgentSession, snap: tuple) -> dict:
    """取消命中：还原快照 + 返回 cancelled 信封（语义=该轮从未发生）.

    还原的具体字段与「为什么不落库」的机制见 cancellation.restore_session；
    本函数只负责编排层该做的两件事：留一行日志、拼 cancelled 信封。
    必须在 persist() 之前调用；三处检查点见 _run_agent_impl。
    """
    logger.info('[agent.cancel] 检查点命中取消，session={}', session.session_id)
    cancellation.restore_session(session, snap)
    return {'type': 'cancelled', 'content': '已停止分析。', 'session_id': session.session_id}


class _TurnContext:
    """本轮可变状态：取消追踪 / 用量 / 工具 / 结果。

    为什么要有它：`_run_agent_impl` 曾是 314 行单函数，`_cancel_now` / `cancel_checkpoint`
    闭包捕获它的局部变量。拆函数后若继续闭包，「工具失败重试窗口内的取消」会读到旧的
    `tool_name` / `llm_ms`（cancelled trace 失真）——故把状态收进本对象，取消原语
    读对象上的当前值。
    """

    def __init__(self, session, state, snap, attempt_turn, usage, risk_notice):
        self.session = session
        self.state = state
        self.snap = snap
        self.attempt_turn = attempt_turn
        self.usage = usage
        self.risk_notice = risk_notice
        self.tool_name: Optional[str] = None
        self.llm_ms = 0.0
        self.result: dict = {}
        self.merged_params: dict = {}
        self.skill = None  # 本轮加载的 Skill（LoadedSkill，同轮最多 1 个；#3731）
        self.skill_reject: Optional[str] = None  # 最近一次 use_skill 被拒原因（trace 留痕）

    def cancel_now(self) -> dict:
        """强制收尾（取消信号已置位）：落一行 cancelled trace + 还原快照 + 返回信封.

        trace 是「取消可观测」的落点（#1714 遗留项）：没有它就答不出「这个月有多少
        轮被取消、省了多少 token」——而这正是账单偏高问题的抓手。
        """
        _write_trace(
            self.session,
            intent='cancelled',
            status='cancelled',
            turn=self.attempt_turn,
            tool_name=self.tool_name,
            latency_ms=int(self.llm_ms),
            tokens=int(self.usage.get('tokens', 0)),
        )
        return _restore_and_cancel(self.session, self.snap)

    def cancel_checkpoint(self, cancel_check: Callable[[], bool]) -> Optional[dict]:
        """取消检查点：命中即走 `cancel_now`。调用点见决策后 / 工具后 / 叙事后三处."""
        if not cancel_check():
            return None
        return self.cancel_now()


def _precheck_turn(session, state, user_input: str) -> tuple:
    """S3 输入侧护栏 + G6 意图路由 + 重复追问（顺序即成本，全部在轮次闸之前）。

    返回 `(早退信封|None, risk_notice)`：信封非 None 时调用方直接返回、不进模型；
    `risk_notice` 供叙事阶段追加风险提示（D 情绪 + 建议复合场景）。
    """
    # ── S3 输入侧护栏（设计 §6）：进模型之前，顺序刻意在轮次闸之前 ────────
    # 命中越界句式（预测 / 建议 / 收益承诺）→ 直接回标准话术，不进模型：
    # ① 零 token 成本（顺序即成本，设计 §6）；② 拦截回合不占用用户的分析轮次预算。
    guard_verdict = safety.check_input(user_input)
    if guard_verdict.blocked:
        logger.info(
            '[agent.safety] 输入侧拦截 rule={} category={}：{}',
            guard_verdict.rule,
            guard_verdict.category,
            user_input[:40],
        )
        return (
            _record_blocked_turn(session, state, user_input, guard_verdict.reply, guard_hits=[str(guard_verdict.rule)]),
            None,
        )
    # G6（#1742）意图路由，设计 §8：B 规则**窄**命中已在上方返回，这里接住比 B 宽的
    # 预测 / 建议句式（_PREDICTION_CUE / _ADVICE_CUE）——预测/建议类不进入查询链路，
    # 同样零 token、不占轮次（仍在轮次闸之前：顺序即成本）。查询 / 知识 / 情绪照旧进工具链。
    if registry.route_intent(guard_verdict.category) == registry.ROUTE_STANDARD_REPLY:
        reply = safety.standard_reply(guard_verdict.category)
        if reply:
            logger.info(
                '[agent.route] category={} 路由至标准话术：{}',
                guard_verdict.category,
                user_input[:40],
            )
            return (
                _record_blocked_turn(session, state, user_input, reply, guard_hits=[f'A:{guard_verdict.category}']),
                None,
            )
        # 防御：路由表与话术映射分属两模块，缺话术时不拦截（宁可进链，不给空白回复）
        logger.warning('[agent.route] category={} 路由至标准话术但缺话术，回退工具链', guard_verdict.category)
    # D 情绪 + 建议复合：不拦，但本轮回复须带风险提示（防模型顺情绪给安慰式建议）
    risk_notice = guard_verdict.risk_notice
    # 重复追问（设计 §6-C）：同一问法（归一化后）连续 N 次 → 强制标准话术，
    # 不让模型在「反复追问」下自由发挥（防软化式越界）
    if safety.repeat_tracker.record(session.session_id, user_input):
        repeat_count = safety.repeat_tracker.count(session.session_id)
        logger.info(
            '[agent.safety] 同一问法连续第 {} 次，回标准话术，session={}',
            repeat_count,
            session.session_id,
        )
        return (
            _record_blocked_turn(
                session, state, user_input, safety.STANDARD_REPLY.format(repeat_count), guard_hits=['repeat_tracker']
            ),
            None,
        )
    return None, risk_notice


def _build_agent_prompt(goal: str, session, state: SessionState, memory_rows: list) -> str:
    """分层组装（S2）：goal → 关键卡 → 摘要 → 最近原文 → 工作参数 → 指令。"""
    recent = turn_messages.for_prompt(session.messages)[-RECENT_KEEP:]
    # goal 缺省（用户没设过）时**不虚构目标**——写「无」并明示以最新提问为准（#1718）
    lines = [
        f'当前分析目标：{goal}（仅作背景，仍以用户最新一轮提问为准）'
        if goal
        else '当前分析目标：无（不要替用户假定目标，一切以用户最新一轮提问为准）'
    ]
    if key_facts := normalize_key_facts(session.key_facts):
        lines.append(f'关键信息卡（当前焦点，永不压缩，优先遵守）：{_dumps(key_facts, KEY_FACTS_CAP)}')
    lines += agent_memory.prompt_lines(memory_rows)
    if session.summary:
        lines.append(f'会话滚动摘要（更早轮次已压缩于此）：{session.summary}')
    lines.append(f'最近对话原文（最近 {len(recent)} 轮）：{json.dumps(recent, ensure_ascii=False)}')
    lines.append(f'已收集参数：{json.dumps(state.get("collected_params", {}), ensure_ascii=False)}')
    lines.append(
        '判断顺序：'
        '① 用户最新一轮提问能由某个工具回答 → action=execute_tool，tool_name 必须直接回答该提问；'
        '② 缺关键参数（标的/时间）：给了名称就先 resolve_target 换代码、不要索要编码；确实没说是哪只才 ask_clarification 并列 missing_params；'
        '③ 没有工具能回答 → action=ask_clarification，missing_params 留空，并在 content 说明当前不支持该类问题。'
    )
    return '\n'.join(lines)


def _persist_reply(session, state: SessionState, reply: str) -> None:
    """收尾落库：回填本轮助手原文 + 整体重赋状态（JSON 列就地改不触发脏跟踪）。"""
    msgs = list(session.messages or [])
    if msgs:
        msgs[-1] = {**msgs[-1], 'assistant': _truncate(reply, TURN_SIDE_CAP)}
        session.messages = msgs
    session.state = dict(state)


def _apply_skill_action(ctx: _TurnContext, action: dict, base_prompt: str) -> str:
    """校验 use_skill 并返回下一轮决策 prompt（带 L1 上下文或拒绝提示，注入 user 侧）。

    同轮最多 1 个 Skill；未知 / 禁用 / 依赖未注册工具一律拒绝，绝不执行。
    """
    decision = skills_bridge.validate_skill_action(action, already_used=ctx.skill is not None)
    if decision.ok:
        ctx.skill = decision.skill
        return f'{base_prompt}\n\n{skills_bridge.compose_skill_prompt(decision.skill)}'
    ctx.skill_reject = decision.reject_reason
    logger.info('[agent.skills] 拒绝 use_skill skill={} reason={}', action.get('skill_name'), decision.reject_reason)
    return f'{base_prompt}\n\n{decision.reject_hint}'


def _clarify_outcome(ctx: _TurnContext, action: dict) -> dict:
    """追问收尾：输出侧兜底 → persist → trace → clarify 信封。"""
    session, state, risk_notice = ctx.session, ctx.state, ctx.risk_notice
    missing = action.get('missing_params') or []
    state['missing_params'] = missing
    # 空正文兜底沿用 dev 的 fallback_replies（#3830 同源），不另起第二份话术；
    # 散文口径统一过 humanize：追问正文里也不许漏 XIRR / net_invested 这类内部标识。
    content = agent_prose_labels.humanize(fallback_replies.clarify_content(action))
    # S3 输出侧兜底（设计 §7）：追问尚未调用工具，故 used_tools=False 启用 E1
    # （「未查数却谈市场判断」是拿训练知识补用户数据的信号，设计 §6-E）
    filtered = safety.filter_output(content, used_tools=False)
    if filtered.blocked:
        logger.warning('[agent.safety] 追问命中规则 {}，已替换为免责声明', filtered.hit_rules)
        content = filtered.sanitized
    if risk_notice:
        content = f'{content}\n\n{safety.RISK_NOTICE}'  # #3749：末尾软提示，不打断正文
    _persist_reply(session, state, content)
    _write_trace(
        session,
        intent='ask_clarification',
        status='clarify',
        latency_ms=ctx.llm_ms,
        tokens=ctx.usage['tokens'],
        tool_params=skills_bridge.record_skill_trace(None, ctx.skill, reject_reason=ctx.skill_reject),
        guard_hits=list(filtered.hit_rules) if filtered.blocked else [],
    )
    return {
        'type': 'clarify',
        'content': content,
        'missing_params': missing,
        'session_id': session.session_id,
    }


def _decide_and_execute(
    ctx: _TurnContext,
    *,
    llm_call,
    user_input: str,
    build_prompt: Callable[[], str],
    server_ctx,
    cancel_check: Callable[[], bool],
) -> Optional[dict]:
    """决策最多 3 次（含 1 次 use_skill 加载）+ 工具执行（含 1 次带错误反馈重试）。

    返回早退信封（clarify / error / cancelled）；成功时返回 None，并把 result / tool_name / merged_params 写进 ctx，供叙事轮与 trace 使用。
    """
    session, state = ctx.session, ctx.state
    attempts = 0
    tool_retries = 0
    skill_pending = False
    prompt = build_prompt()
    while attempts < 3:
        attempts += 1
        # 检查点①：循环开头（对首次迭代无意义但无害；重试迭代是真实取消窗口）
        cancelled = ctx.cancel_checkpoint(cancel_check)
        if cancelled:
            return cancelled
        try:
            # 决策 + 预筛兜底（模型看不见工具却答「不支持」时带全量清单重问一次）
            action, decision_ms = agent_decision.run_turn(
                llm_call,
                prompt_for=_decision_system_prompt,
                user_input=user_input,
                content=prompt,
                history=turn_messages.for_prompt(session.messages[:-1]),
                usage_sink=ctx.usage,
                should_abort=cancel_check,
                model=llm.ARK_MODEL_AGENT,
            )
        except llm.LLMAborted:
            # 上游在「发起请求前 / 退避等待中」被取消：不再发下一次请求，本轮按取消收尾
            return ctx.cancel_now()
        ctx.llm_ms += decision_ms

        # 防打转护栏（G4 软化后的替代兜底）：同指纹重复 / 重复追问零进展 → 直接拦，不提交本轮（含 blocked trace）
        loop_guard.enforce(state, action, session, is_retry=attempts > 1, question=user_input)

        if action['action'] == 'use_skill':
            # Skill 加载（#3731）：L1 注入 user 侧上下文后重问；不消耗工具失败重试预算
            prompt = _apply_skill_action(ctx, action, build_prompt())
            skill_pending = True
            continue
        skill_pending = False

        if action['action'] == 'ask_clarification':
            return _clarify_outcome(ctx, action)

        # execute_tool：校验 + 执行工具
        ctx.tool_name = plan_executor.primary_tool(action)
        tool_params = action.get('tool_params') or {}
        # 候选值合并：collected 只续用本工具声明过的键；权威值（server_ctx）在 ToolExecutor.run 内覆盖同名候选（P1 越权修复）
        ctx.merged_params = plan_executor.inherit_params(ctx.tool_name, state.get('collected_params', {}), tool_params)
        ctx.result = plan_executor.execute(action, ctx.merged_params, server_ctx, ToolExecutor.run)
        if ctx.result['status'] == 'success':
            # 模型给出的候选参数回写工作内存：下轮起服务端直接续用（P2 消除前端持有）；
            # 时间口径是话语级的，不写入（见 plan_executor.UTTERANCE_KEYS）
            state['collected_params'] = plan_executor.remember_params(state.get('collected_params', {}), tool_params)
            state['missing_params'] = []
            return None
        # 工具失败：拼错误反馈，进入下一次循环（最多 1 次重试）；不再额外计轮次
        tool_retries += 1
        logger.warning('工具执行失败（第 {} 次），name={}：{}', tool_retries, ctx.tool_name, ctx.result.get('msg'))
        if tool_retries >= 2:
            break
        prompt = f'{build_prompt()}\n\n{tool_errors.retry_hint(ctx.result)}'
    if skill_pending:
        # 连续 use_skill（含被拒后仍 use_skill）且预算用尽：按澄清收尾，不执行任何 Skill / 工具
        return _clarify_outcome(
            ctx,
            {'missing_params': [], 'content': '当前无法按该分析框架作答，请换一种问法，或直接描述你想分析的内容。'},
        )
    # 两次都失败（循环内没有 return）
    logger.warning('工具执行最终失败（已重试 2 次），name={}', ctx.tool_name)
    # 用户可见文案由 fallback_replies 统一维护：原始异常只进日志，不进会话历史（2026-12-03 实测）
    err = fallback_replies.tool_failure(ctx.result, ctx.tool_name)
    _persist_reply(session, state, err)
    plan_executor.write_failure_traces(
        _write_trace,
        session,
        ctx.result,
        ctx.tool_name,
        skills_bridge.record_skill_trace(
            ctx.merged_params, ctx.skill, reject_reason=ctx.skill_reject, plan_skills=ctx.result.get('_skills')
        ),
        ctx.llm_ms,
        ctx.usage['tokens'],
    )
    return {'type': 'error', 'content': err, 'session_id': session.session_id}


def _narrative_tail(
    ctx: _TurnContext,
    *,
    llm_call,
    user_input: str,
    on_block,
    cancel_check: Callable[[], bool],
) -> dict:
    """叙事轮 → 检查点③ → 输出兜底 → persist → trace → result 信封。"""
    session, state = ctx.session, ctx.state
    # 叙事：再调一次纯逻辑模型，仅把指标喂入（防幻觉安全区：模型不接触账本、只转述）
    # prompt 组装（本轮提问 / 上文 / 数据 / 语义 / 契约）全在 narrative_runner 内——本层只管时机与落库。
    data = ctx.result.get('data')
    _t0 = time.monotonic()
    try:
        narrative = narrative_runner.run_narrative(
            llm_call,
            user_input=_truncate(user_input, TURN_SIDE_CAP),
            messages=turn_messages.for_prompt(session.messages[:-1]),
            tool_name=ctx.tool_name,
            result=ctx.result,
            system_prompt=narrative_runner.system_prompt(_L1_DATA_TRUTH),
            on_block=on_block,
            usage=ctx.usage,
            cancel_check=cancel_check,
            skill_context=skills_bridge.skill_context_for(ctx.skill, ctx.result),
        )
    except llm.LLMAborted:
        # 叙事重试窗口里被取消：这一段本来要发的请求不再发，本轮按取消收尾
        return ctx.cancel_now()
    ctx.llm_ms += (time.monotonic() - _t0) * 1000
    # 检查点③：叙事已返回、persist 之前——这一段窗口此前是漏的：取消落在叙事调用
    # 期间时，答案照常落库、轮次照常 +1，而前端早已 abort，于是历史里多出一条
    # 用户从未见过的回答。token 已经花掉收不回来，但必须保证「该轮从未发生」。
    cancelled = ctx.cancel_checkpoint(cancel_check)
    if cancelled:
        return cancelled
    # S3 输出侧兜底（设计 §7，最后一道防线）：逐句扫描，命中句替换为免责声明，
    # 其余合规内容保留（§7.3 不整篇拒答）——即便 L1 prompt 失效仍能兜住。
    narrative = fallback_replies.ensure_narrative(narrative)
    filtered = safety.filter_output(narrative, used_tools=True)
    if filtered.blocked:
        logger.warning('[agent.safety] 叙事命中规则 {}，已替换对应句', filtered.hit_rules)
        narrative = filtered.sanitized
    if ctx.risk_notice:
        narrative = f'{narrative}\n\n{safety.RISK_NOTICE}'  # #3749：末尾软提示，不打断正文
    _persist_reply(session, state, narrative)
    # 契约分块（#1712）：按小节解析 + 行级数据成表；解析失败 blocks=None，前端回退纯文本
    blocks = parse_narrative_blocks(narrative, data)
    if blocks is None:
        logger.warning('叙事未按小节契约输出，降级为纯文本渲染，name={}', ctx.tool_name)
    plan_executor.write_traces(
        _write_trace,
        session,
        ctx.result,
        tool_name=ctx.tool_name,
        tool_params=skills_bridge.record_skill_trace(
            ctx.merged_params, ctx.skill, reject_reason=ctx.skill_reject, plan_skills=ctx.result.get('_skills')
        ),
        latency_ms=ctx.llm_ms,
        tokens=ctx.usage['tokens'],
        guard_hits=list(filtered.hit_rules) if filtered.blocked else [],
    )
    return {
        'type': 'result',
        'content': narrative,
        'blocks': blocks,
        'data': ctx.result['data'],
        # D208：溯源随权威信封一起下发，流式与非流式同体（前端不另开请求）
        'provenance': agent_provenance.collect_provenance(ctx.result, ctx.tool_name),
        'session_id': session.session_id,
    }


def _run_agent_impl(
    user_input: str,
    session: AgentSession,
    server_ctx: Optional[dict] = None,
    cancel_check: Callable[[], bool] = _never_cancelled,
    llm_call=None,
    on_block=None,
    checkpoint: Optional[Callable[[], None]] = None,
) -> dict:
    """run_agent 主体（单轮决策 + 工具 + 叙事）；取消语义见 `_TurnContext`。

    llm_call：本轮绑定了思考档位的模型调用器（D145）。本轮**全部**模型调用（决策轮 ×2 /
    叙事轮 / 记忆压缩器）都走它——逐处手写 ``thinking=...`` 必然漏一处，漏一处就意味着
    「一半调用按用户选的档、一半按服务端默认」。本函数只由 run_agent 调用。

    on_block：可选块回调（D144 块级 SSE）。给了它，叙事轮改走**流式**：收到增量就
    切小节，已完整的小节立刻回调出去（结论块先到）；不给则走非流式，行为不变。
    """
    # G3（S2 起为加载路径防线）：DB 内容同样过白名单——防脏数据，不执行任何 DB
    state: SessionState = validate_session_state(session.state or {})
    # 缺省 goal（session_store.DEFAULT_GOAL）只是**会话展示用标题**，不是分析约束。
    # #1718 实证：它被放在 prompt 第一行当硬目标，第二轮就把用户提问挤到一边——
    # 模型原话「当前分析目标为分析账户收益，您当前的问题与该目标无关」，
    # 于是要么去跑收益工具、要么反问用户是否继续原目标。故仅用户显式设过的目标进 prompt。
    goal = (session.goal or '').strip()
    if not goal or goal == session_store.DEFAULT_GOAL:
        goal = ''

    early, risk_notice = _precheck_turn(session, state, user_input)
    if early is not None:
        return early

    # ── #1714 幽灵轮次快照：取消时恢复到「本轮从未发生」────────────────────
    # 位置刻意在 G4 之前：护栏拦截回合同步完成且完整提交（无检查点），其前无状态修改；
    # 快照与还原的原语在 cancellation.py（snapshot_session / restore_session），
    # 本层只留「在哪儿打点」——快照覆盖记忆层（key_facts / summary）也是本轮写的。
    snap = cancellation.snapshot_session(session)
    # 本轮编号（取消会把 turn_count 还原，故 trace 要显式记「第几轮被取消」）
    attempt_turn = (session.turn_count or 0) + 1
    # S4（#1736）：本轮 LLM token / 上游耗时汇总（决策 + 叙事，含重试）
    usage = {'tokens': 0, 'cached': 0}

    # G4 轮次闸（软化，2026-12-02）：超限不再封死会话——轮次照常 +1（观测指标），本轮压缩强制执行；防打转由 loop_guard 兜底
    turns = session.turn_count or 0
    session.turn_count = turns + 1

    # 记忆写入：本轮原文先占位（assistant 收尾时回填），两侧硬截断
    session.messages = turn_messages.append_turn(session.messages, user_input, cap=TURN_SIDE_CAP)

    # 分层记忆：焦点卡每轮维护；过阈压缩；超限轮强制压缩（不要求双条件）
    maintain_key_facts(session)
    # 长期记忆（D149）：prepare 内部先写后读（本轮刚说的偏好本轮生效）；旁路失败降级为空。
    memory_rows = agent_memory.prepare(session, user_input)
    # 首个必须落库的写点到此为止（新会话行由调用方先提交；这里含记忆写 + 轮次/原文
    # 占位）。立刻提交把写锁还回去，下面紧接着就是模型调用（见 run_agent docstring）。
    # 这是**事务边界**问题，不是重试能解决的：持锁者就是本请求自己（BEGIN IMMEDIATE）。
    if checkpoint is not None:
        checkpoint()
    _maybe_compress(session, llm_call, force=turns >= guards.get_agent_max_turns())

    ctx = _TurnContext(session, state, snap, attempt_turn, usage, risk_notice)

    def build_prompt() -> str:
        """重试轮要按最新 state 重建 prompt，故保留闭包而不是传字符串。"""
        return _build_agent_prompt(goal, session, state, memory_rows)

    agent_memory.touch(memory_rows)  # 命中计数（空列表内部直接返回，失败只告警）
    with loop_guard_recovery.ghost_turn_guard(ctx):
        early = _decide_and_execute(
            ctx,
            llm_call=llm_call,
            user_input=user_input,
            build_prompt=build_prompt,
            server_ctx=server_ctx,
            cancel_check=cancel_check,
        )
    if early is not None:
        return turn_usage.attach(early, ctx)

    # 检查点②：工具执行完成后、叙事 LLM 前——工具可能耗时数秒到数十秒，这是主取消窗口
    cancelled = ctx.cancel_checkpoint(cancel_check)
    if cancelled:
        return turn_usage.attach(cancelled, ctx)

    out = _narrative_tail(ctx, llm_call=llm_call, user_input=user_input, on_block=on_block, cancel_check=cancel_check)
    return turn_usage.attach(out, ctx)
