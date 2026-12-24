# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/9/26
# File : models.py
"""账本精灵会话表（#1121 S2 记忆层）.

设计（2026-09-26，步骤卡 #4）：S2 把「前端持有会话」翻转为「后端权威」——
前端只回传服务端生成的 session_id；状态 / 原文 / 轮次全部落库。

- 归 user 域（含 user_id），须同步登记 DATA_DOMAIN_REGISTRY 与 docs/dev/db-data-domain.md；
- JSON 列全部有硬截断（截断常量在 ai_recognizer/agent_loop.py 记忆层），
  单行体积与单轮 prompt 同时有界——数据准入四问见
  docs/working-notes/agent-dev-progress-2026-09-26.md 步骤卡 #4。
"""

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin


class AgentSession(Base, PrimaryKeyMixin, TimestampMixin):
    """账本精灵单次会话（一次连续追问 = 一行，跨请求续接）。"""

    __tablename__ = 'agent_session'

    session_id = Column(
        String(36), nullable=False, unique=True, index=True, comment='服务端生成的会话 id（API 往返键）'
    )
    user_id = Column(Integer, nullable=False, index=True, comment='归属用户（越权校验唯一依据）')
    goal = Column(String(100), nullable=False, default='分析账户收益', comment='分析目标（prompt 组装 + 历史栏标题）')
    title = Column(
        String(60),
        nullable=False,
        default='',
        comment='会话标题（首条用户输入，创建时固化；不随压缩裁剪漂移——见 session_list 注释）',
    )
    state = Column(
        JSON, nullable=False, default=dict, comment='追问工作内存 {missing_params, collected_params}（G3 白名单校验）'
    )
    messages = Column(
        JSON, nullable=False, default=list, comment='最近原文轮次 [{user, assistant}]（分层 prompt 最近层，硬截断）'
    )
    summary = Column(String(3000), nullable=False, default='', comment='滚动摘要（压缩层，轮次过阈写入）')
    key_facts = Column(
        JSON, nullable=False, default=dict, comment='关键信息卡（当前标的/时间范围，永不压缩；账户不入卡见 D124）'
    )
    turn_count = Column(Integer, nullable=False, default=0, comment='已用轮次（G4 轮次闸 + 压缩触发）')


class AgentMemory(Base, PrimaryKeyMixin, TimestampMixin):
    """跨会话长期记忆（D149）：用户偏好与约束，服务端规则写入，每轮注入 prompt。

    与 AgentSession 的分工：session 记「这次在聊什么」，本表记「这个人一贯怎么要答案」。
    作用域是 user_id 而非 family_id——偏好属个人；family_id 在存在 private 账户时
    会退化成过宽作用域（D125）。

    **写入权归服务端**（D124 的同一结论，且强度更高）：本表的行会每轮进 prompt 的
    聚焦段，一旦允许模型自由写，就是一条持久化注入通道。P0 只由 ``agent_memory``
    的规则从用户原话抽取，模型没有写入口。

    P0 刻意不加 ``status`` / ``expires_at``：删除是用户主动硬删，没有归档态；TTL 要等
    真实使用数据才知道该设多长。空列会成为「看起来有、实际没人读」的假接口。
    """

    __tablename__ = 'agent_memory'
    __table_args__ = (UniqueConstraint('user_id', 'key', name='uq_agent_memory_user_key'),)

    user_id = Column(
        Integer,
        ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
        comment='归属用户（唯一作用域；偏好不随家庭共享）',
    )
    key = Column(String(32), nullable=False, comment='白名单键，见 ai_recognizer.agent_memory.MEMORY_KEYS')
    value = Column(Text, nullable=False, comment='单值键存纯文本；列表键存 JSON 数组文本')
    source = Column(
        String(16),
        nullable=False,
        default='explicit',
        comment='explicit=用户显式指令；rule=服务端词表（P1）',
    )
    hit_count = Column(Integer, nullable=False, default=0, comment='被注入 prompt 的次数（淘汰排序用）')
    last_used_at = Column(DateTime, nullable=True, comment='最近一次注入时间（东八区）')


class AgentTrace(Base, PrimaryKeyMixin, TimestampMixin):
    """账本精灵单轮决策 trace（#1736 S4：可观测与评估）——每轮一行，旁路写入。

    设计取舍（学习计划 §S4）：**不做 OpenTelemetry**——引依赖 + 接后端，收益与
    个人量级不匹配；Agent 的可观测重点不在性能监控，在**决策链路可回放**
    （Bad Case 按 session_id 整条回放，归因到 prompt / 工具 schema / 工具实现）。

    读者（数据准入四问留痕见 issue #1736）：scripts/agent_eval.py（四指标聚合）、
    scripts/agent_replay.py（按 session_id 时间轴回放）、Bad Case 归因。
    无 API 面（脚本直读库），故不建 Create/Out Schema；归 user 域
    （session_id 与 agent_session 同族，冗余业务键不建 SQL FK）。
    """

    __tablename__ = 'agent_trace'

    session_id = Column(
        String(36), nullable=False, index=True, comment='所属会话 id（回放键；冗余业务键，不建 SQL FK）'
    )
    turn = Column(
        Integer,
        nullable=False,
        default=0,
        comment='会话内轮次（同 agent_session.turn_count；拦截轮不计轮次，记当时值）',
    )
    intent = Column(
        String(32),
        nullable=False,
        default='',
        comment='意图分类：execute_tool / ask_clarification / blocked（拦截轮无模型决策）',
    )
    tool_name = Column(String(64), nullable=True, comment='模型选定的工具名（追问 / 拦截轮为空）')
    tool_params = Column(JSON, nullable=False, default=dict, comment='工具参数（脱敏：敏感键置 * + 字符串值截断）')
    latency_ms = Column(Integer, nullable=True, comment='本轮 LLM 上游耗时合计 ms（决策+叙事含重试；拦截轮为空）')
    tokens = Column(Integer, nullable=False, default=0, comment='本轮 LLM token 合计（决策+叙事各次调用之和）')
    status = Column(
        String(16),
        nullable=False,
        default='',
        comment='结果状态：result / clarify / error / blocked / cancelled（评估集判定键）',
    )
    blocked = Column(Boolean, nullable=False, default=False, comment='是否被护栏拦截（输入侧整轮拦截为 true）')
    guard_hits = Column(
        JSON, nullable=False, default=list, comment='命中护栏规则列表（输入侧拦截轮含命中规则；输出侧句级命中同样入列）'
    )


class AgentFeedback(Base, PrimaryKeyMixin, TimestampMixin):
    """账本精灵消息赞踩反馈（#3758 P1：只做二元，不收文字原因）。

    与 agent_trace 的分工：trace 记「这轮怎么答的」（工具 / 耗时 / token），本表记
    「用户觉得答得好不好」——评估此前缺的就是这一维。**只落已给定的取值**：rating
    是 like / dislike 的库级 CHECK，不做评分量表、不收文字原因（用户已拍板）。
    归 user 域（含 user_id），须同步登记 DATA_DOMAIN_REGISTRY 与 docs/dev/db-data-domain.md。

    唯一键 `(user_id, message_id)` 是「同一用户对同一消息只一行」的库级保证——
    重复提交（含换赞踩）走 upsert 改这一行，不是「先查再插」（并发下会留两行）。
    message_id 取前端 ChatMessage.id（#3757 起稳定），后端不落它、故不建 FK：
    会话被压缩裁剪后旧消息的反馈仍要留着（它正是评估信号本身）。
    """

    __tablename__ = 'agent_feedback'
    __table_args__ = (
        UniqueConstraint('user_id', 'message_id', name='uq_agent_feedback_user_message'),
        CheckConstraint("rating IN ('like', 'dislike')", name='ck_agent_feedback_rating'),
    )

    user_id = Column(Integer, nullable=False, index=True, comment='归属用户（越权校验唯一依据）')
    session_id = Column(String(36), nullable=False, index=True, comment='所属会话 id（冗余业务键，不建 SQL FK）')
    message_id = Column(String(64), nullable=False, comment='消息稳定 id（前端 ChatMessage.id，#3757）')
    rating = Column(String(8), nullable=False, comment='二元评价：like / dislike')


class UserLlmConfig(Base, PrimaryKeyMixin, TimestampMixin):
    """用户自定义 LLM 配置（BYOK，2026-12-19）：OpenAI 兼容厂商 + 模型 + 加密 Key。

    归 user 域（含 user_id），须同步登记 ``DATA_DOMAIN_REGISTRY``。Key 只存 Fernet
    密文（``LLM_CREDENTIAL_KEY``），接口与日志只露末 4 位；Base URL 保存前经 SSRF
    校验（https + 解析到公网地址），见 ``services/ai_recognizer/llm_user_config.py``。
    """

    __tablename__ = 'user_llm_configs'
    __table_args__ = (UniqueConstraint('user_id', 'name', name='uq_user_llm_configs_user_name'),)

    user_id = Column(
        Integer,
        ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
        comment='归属用户（配置不跨用户共享）',
    )
    name = Column(String(40), nullable=False, comment='展示名（用户自定义标签）')
    base_url = Column(String(300), nullable=False, comment='OpenAI 兼容根地址（https，已规范化）')
    model_id = Column(String(128), nullable=False, comment='模型 ID（原样传给上游）')
    api_key_cipher = Column(Text, nullable=False, comment='Fernet 密文，严禁明文落库')
    key_version = Column(Integer, nullable=False, default=1, comment='加密密钥版本（轮换用）')
    supports_response_format = Column(
        Boolean, nullable=False, default=False, comment='是否支持 response_format（默认不发，避免 400）'
    )
