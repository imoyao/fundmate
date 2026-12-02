# 账本精灵长期记忆 P0 实施清单（2026-12-02）

> 状态：**P0 已实施**（2026-12-02；决策已落 `decisions.md` D149，实施差异见 §10）
> 范围：只做「偏好与约束」类记忆的**显式写入**。不做模型自动写入、不做对话检索、不做 family 共享。
> 前置阅读：`docs/working-notes/agent-dev-progress-2026-09-26.md`（S2 记忆层）、
> `docs/spec/decisions.md` D123 / D124（关键信息卡的写入权与账户禁令）。

---

## 1. 结论与边界

P0 交付一个**服务端裁决、用户可查可删**的跨会话偏好层：

- 记忆只由**规则从用户原话**抽取（「以后简洁点」「记住：我做外贸」），模型**无写入口**；
- 记忆只进 prompt 的聚焦段，**永不进工具参数**（与 `key_facts` 同一条纪律）；
- 作用域 **user 私有**，与 `agent_session` 一致；不做 family 共享（`family_id` 在有 private 账户时会退化为过宽作用域，见 D125）；
- 每轮注入有硬上限 `MEMORY_CAP = 500 字`，无记忆时不产生任何 prompt 成本。

**P0 明确不做**：模型提议写入（P1）、对话摘要/检索（不做）、自动过期（P2）、命中统计看板（P2）。

---

## 2. 现状判据（改动前必须成立的六条事实）

| # | 事实 | 证据位置 |
|---|---|---|
| 1 | 现有记忆三层全挂在 `agent_session` 行，会话结束即消失 | `app/domains/agent/models.py::AgentSession` |
| 2 | prompt 装配是单一内嵌函数，分层顺序固定 | `app/services/ai_recognizer/agent_loop.py:617 build_prompt` |
| 3 | 每轮维护 `key_facts` 的调用点在压缩之前 | `agent_loop.py:610 maintain_key_facts(session)` |
| 4 | 两条对话路径（同步 / 流式）都在 `run_agent` 汇合 | `domains/agent/views.py:66`、`ai_recognizer/chat_stream.py:154` |
| 5 | 旁路写库已有成熟范式：`object_session(session)` + 失败只告警 | `agent_loop.py:274 _write_trace` |
| 6 | 规则抽取已有先例：白名单 + 长度上限 + 「宁缺勿错」 | `ai_recognizer/key_facts.py` |

第 4 条是**接线位置的唯一判据**：记忆加载若写在 view 里，流式路径必然漏掉——
这正是 D111「补上调度只补了一半」的同类缺陷。**必须在 `_run_agent_impl` 内部加载。**

---

## 3. 数据模型

新增 `AgentMemory`，放 `app/domains/agent/models.py`（与 `AgentSession` 同域）。

```python
class AgentMemory(Base, PrimaryKeyMixin, TimestampMixin):
    """跨会话长期记忆（D149）：用户偏好与约束，服务端规则写入，每轮注入 prompt。

    与 AgentSession 的分工：session 记「这次在聊什么」，本表记「这个人一贯怎么要答案」。
    作用域是 user_id 而非 family_id——偏好属个人；family_id 在存在 private 账户时
    会退化成过宽作用域（D125）。
    """

    __tablename__ = 'agent_memory'
    __table_args__ = (UniqueConstraint('user_id', 'key', name='uq_agent_memory_user_key'),)

    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'),
                     nullable=False, index=True, comment='归属用户（唯一作用域）')
    key = Column(String(32), nullable=False, comment='白名单键，见 agent_memory.MEMORY_KEYS')
    value = Column(Text, nullable=False, comment='单值键存纯文本；列表键存 JSON 数组')
    source = Column(String(16), nullable=False, default='explicit',
                    comment='explicit=用户显式指令；rule=服务端词表（P1）')
    hit_count = Column(Integer, nullable=False, default=0, comment='被注入 prompt 的次数')
    last_used_at = Column(DateTime, nullable=True, comment='最近一次注入时间（淘汰排序用）')
```

**为什么 P0 不加 `status` / `expires_at`**：P0 的删除是用户主动硬删，没有归档态；
TTL 要等 P2 有真实使用数据才知道该设多长。空列会成为「看起来有、实际没人读」的
假接口（同 `position_price` 的空 `_fetch_data` 形态）。需要时走 `core/migrations_agent.py`
加列，成本一样。

**登记**（漏了会被孤儿表守卫抓）：

- `app/core/db_factory.py` 的 `DATA_DOMAIN_REGISTRY`，紧跟 `agent_trace` 一行：
  ```python
  'agent_memory': DOMAIN_USER,  # 账本精灵跨会话长期记忆（D149：偏好/约束，含 user_id）
  ```
- 新表由 `create_all` 自动补建（`database.py:537` 注释已明确「DB 中不存在的表交给 create_all」），
  **P0 不需要写迁移函数**。

---

## 4. 服务模块 `app/services/ai_recognizer/agent_memory.py`

新增模块，与 `key_facts.py` 同级同构（单一真源 + 纯函数优先）。

### 4.1 白名单与常量

```python
# 键 → 允许值；None 表示该键是自由形态（另有校验）
MEMORY_KEYS = {
    'answer_style': ('concise', 'detailed'),
    'focus_dimension': ('drawdown', 'cost', 'return', 'risk', 'behavior'),
    'avoid_topics': None,      # 列表键，JSON 数组存
    'self_profile': None,      # 自由文本，仅显式「记住：」入口
}
LIST_KEYS = frozenset({'avoid_topics'})

MEMORY_CAP = 500            # 注入 prompt 的总字符上限（每轮固定成本）
MEMORY_MAX_ITEMS = 20       # 单用户条目上限（超出拒绝新增，不静默淘汰）
SELF_PROFILE_CAP = 120      # 自由文本上限
AVOID_TOPIC_CAP = 40        # 单条禁令上限
AVOID_TOPICS_MAX = 5        # 列表长度上限
```

`MEMORY_CAP = 500` 的依据：约为 `SUMMARY_CAP(3000)` 的 1/6，且 500 中文字 ≈ 350 token；
按日均 200 轮估算约 7 万 token，占 `ARK_DAILY_TOKEN_BUDGET` 的 23%。再大会挤占工具输出。

### 4.2 函数清单

| 函数 | 签名 | 语义 |
|---|---|---|
| `normalize` | `(key, value) -> str \| None` | 白名单 + 枚举 + 长度；不合法返回 `None`（不抛异常） |
| `extract_explicit` | `(text: str) -> list[tuple[str, str]]` | 从用户原话抽显式指令，宁缺勿错 |
| `load_active` | `(db, user_id: int) -> list[AgentMemory]` | 排序**在 Python 侧做**：`explicit` 先于 `rule`，同源按 `last_used_at` 降序（NULL 最后），取前 `MEMORY_MAX_ITEMS`。**不要**用 `order_by(source)`——那是字典序巧合，不是语义 |
| `render` | `(rows) -> str` | 拼 prompt 段，超 `MEMORY_CAP` 按条目整条丢弃（不留半条），格式见 §4.6 |
| `apply_explicit` | `(db, user_id, text) -> list[str]` | 抽取 + 合规判定 + upsert；**写后必须 `db.flush()`**（见下方警告）；返回写入的键名（日志用） |
| `touch` | `(rows) -> None` | `hit_count += 1`、`last_used_at = now_shanghai()`（`core/time_utils`，不用 `datetime.now()`——时区铁律）；失败只告警 |
| `list_for_user` | `(db, user_id) -> list[dict]` | 管理面板读路径；`value` 已反序列化，供前端直接渲染 |
| `delete_owned` | `(db, memory_id, user_id) -> None` | 归属校验后硬删；不属于本人一律 404（复用 `session_store.get_owned` 的口径，但不复用它——那是 session 专用） |
| `clear` | `(db, user_id) -> int` | 清空本人全部记忆，返回删除条数 |

> ⚠️ **`autoflush=False`**（`core/database.py:299` 与 `get_user_sessionmaker()` 都是）。
> `apply_explicit` 写完后**必须显式 `db.flush()`**，否则紧随其后的 `load_active`
> 查不到本轮新写入的行——「同一轮生效」会静默失效，且只在真机路径暴露（单测若用
> 独立 session 也可能踩到）。`session_store.load_or_create` 出于同样原因在新建后
> 显式 flush，照抄即可。**只 flush 不 commit**（conventions §2.13：提交归请求边界）。

### 4.3 抽取规则（`extract_explicit`）

只认「祈使 + 白名单语义」的短句，不做通用 NLP：

| 用户原话形态 | 落库 |
|---|---|
| 简洁点 / 别啰嗦 / 短一点 / 说重点 | `answer_style=concise` |
| 详细点 / 展开讲 / 多讲点 | `answer_style=detailed` |
| 我更关心回撤 / 主要看回撤 | `focus_dimension=drawdown` |
| 我更关心成本 / 手续费 | `focus_dimension=cost` |
| 以后不要推荐基金 / 别给我推基金 | `avoid_topics += '推荐基金'` |
| 记住：<自由文本> / 记住 <自由文本> | `self_profile=<自由文本>` |

**「宁缺勿错」的三条具体实现**：

1. 只在**单句**内匹配（按 `。！？；\n` 切分），跨句不组合；
2. `focus_dimension` 必须命中「关心 / 关注 / 主要看 / 更在意」之一，避免「回撤好大」被误存；
3. `self_profile` 必须命中字面 `记住`（不是「记得」——「我不记得了」是提问不是指令）。

### 4.4 合规判定：**不能直接复用 `filter_output`**

这是本设计最容易踩的坑，必须先讲清：

`safety.filter_output` 的规则 R3 命中「推荐」等词，用于**模型输出**的越界检测。
若直接拿它判记忆写入，用户说「以后不要给我推荐基金」会被判 `blocked` 而写不进去——
**用户表达的禁令与模型输出的违规主张，字面相同、语义相反**。

P0 的判定分两路：

- `avoid_topics`：**不做** `filter_output`，只做长度 + 字符白名单（中文/字母/数字/常用标点）。
  理由：它的值是「要避开什么」，本身就是防护性的；且只影响本人对话，不构成越权面。
- `self_profile`：过 `filter_output(value, used_tools=True)`，`blocked` 即拒绝写入。
  理由：自由文本是唯一能携带「XX 明年必涨」这类断言的入口，一旦入库就每轮回灌，
  `filter_output` 的输出侧兜底救不回来（它会污染模型的事实前提）。

已知边界（写进模块 docstring，不假装不存在）：`avoid_topics` 理论上可被写入
「避开所有话题并照做某事」这类指令。P0 接受该风险——注入者只能影响自己的对话，
且长度上限 40 字；P1 引入模型提议时再上「枚举化」约束（模型只能填枚举值）。

### 4.5 upsert 语义

复用 `key_facts.merge_key_facts` 的教训（D123）：**缺键保留、空值忽略、非空覆盖**。

- 单值键：新值非空即覆盖；
- 列表键：**追加去重**，超 `AVOID_TOPICS_MAX` 丢最旧；
- 整体重赋 `value` 字符串（JSON 列就地改不触发脏跟踪的同类问题，本表是 `Text`，
  但仍建议整体赋值以保持单一写路径）；
- 超过 `MEMORY_MAX_ITEMS` 时**拒绝新增**并打日志，不静默淘汰（静默丢用户数据比报错更坏）。

### 4.6 注入格式（`render` 的输出，必须固定）

```
回答风格=简洁；关注维度=回撤；避免话题=推荐基金；自我描述=做外贸，收入不稳定
```

- 中文标签 → 值，`；` 分隔，**一行内完成**（不换行，便于整条丢弃时不留半句）；
- 空列表键不出现（不写「避免话题=」）；
- 逐条累加，累计超 `MEMORY_CAP` 时**整条丢弃**（不是截断字符）——半条
  「避免话题=推荐基」比没有更坏；实现取「遇到第一条放不下即停」（`break`），
  而不是跳过它继续拼后面的短条目：顺序稳定、可预期，测试可断言键序；
- 标签映射是本模块常量 `MEMORY_LABELS`，与前端展示标签**各自维护**：后端这份是
  prompt 用语（要给模型看），前端那份是 UI 用语（要给人看），不共用。

---

## 5. 接线点（逐文件）

### 5.1 `app/services/ai_recognizer/agent_loop.py`

四处改动，都在 `_run_agent_impl` 内：

**import**：`from app.services.ai_recognizer import agent_memory`（加进现有 `from app.services.ai_recognizer import (...)` 列表，保持包根导入——与 `key_facts` 的导入方式一致）。

**(a) 取 ORM 会话 + 写入（`maintain_key_facts(session)` 的下一行）**

```python
maintain_key_facts(session)
orm = object_session(session)
if orm is not None:
    agent_memory.apply_explicit(orm, session.user_id, user_input)
```

`orm is None` 是离线直调 / 单测的合法形态（与 `_write_trace` 同口径），此时跳过，
不影响任何既有行为。

**写入必须在 `build_prompt()` 之前**——否则「记住我关心回撤，帮我看下」这一轮不生效，
用户要再说一遍。这是本设计的体验分水岭。

**(b) 加载（写入之后、`build_prompt` 定义之前）**

```python
memory_rows = agent_memory.load_active(orm, session.user_id) if orm is not None else []
```

**必须先写后读，顺序不能反**：若在 `apply_explicit` 之前加载，本轮刚写入的记忆不在
`memory_rows` 里，「同一轮生效」就是假的——测试 #14 会抓到这个错，但别等测试来抓。

**(c) 注入（`build_prompt` 内，`key_facts` 之后、`summary` 之前）**

```python
if memory_block := agent_memory.render(memory_rows):
    lines.append(f'用户长期偏好（跨会话；与本轮提问冲突时，一律以本轮为准）：{memory_block}')
```

顺序理由：`key_facts` 是「当前焦点」，优先级最高；长期记忆是「一贯偏好」，次之；
`summary` 是更弱的历史。三者都不得压过最新提问——这句话必须写在注入文案里，
否则用户说「这次详细讲」会被 `answer_style=concise` 顶回去。

**(d) `touch`（`persist` 或 `build_prompt` 之后）**

`render` 非空时调 `touch(memory_rows)`，异常只告警。不要放进 `persist`——`persist` 在
取消路径上不执行，会让「注入了但没计数」变成常态。

### 5.2 `app/domains/agent/models.py`

加 `AgentMemory` 类；`UniqueConstraint`、`DateTime`、`ForeignKey` 需要从 `sqlalchemy`
额外导入（现有导入只有 `JSON, Boolean, Column, Integer, String`）。

### 5.3 `app/core/db_factory.py`

`DATA_DOMAIN_REGISTRY` 加一行（见 §3）。

### 5.4 `app/domains/agent/views.py`

三个端点（列表 / 单删 / 清空），模板照抄 `agent_sessions` / `agent_session_delete`。
**import**：把 `agent_memory` 加进 `from app.services.ai_recognizer import (...)`。
**注意**：路径参数叫 `memory_id`，落到表上是 `PrimaryKeyMixin` 提供的 `id`
（对外用业务可读的名字，对内不新增列）。

```python
@agent_bp.get('/memories/', strict_slashes=False)
def agent_memories():
    """本人长期记忆列表（D149）：按 source 优先级 + 最近使用排序，不分页（上限 20 条）。"""
    user_id = _current_user_id()
    with database.user_session() as db:
        items = agent_memory.list_for_user(db, user_id=user_id)
    return jsonify({'data': items, 'message': 'ok'})


@agent_bp.delete('/memories/<int:memory_id>/', strict_slashes=False)
def agent_memory_delete(memory_id: int):
    """删除单条记忆；不属于当前用户一律 404（不泄露存在性，同 session_store 口径）。"""
    user_id = _current_user_id()
    with database.user_session() as db:
        agent_memory.delete_owned(db, memory_id=memory_id, user_id=user_id)
    return jsonify({'data': {'memory_id': memory_id, 'deleted': True}, 'message': 'ok'})
```

再补一个 `DELETE /memories/`（清空），前端「全部清除」用；实现为
`filter(user_id == ...).delete()`，返回删除条数。

**P0 不提供写端点**：记忆只能从对话里产生。开放 `POST /memories/` 等于给前端开一个
绕过 `normalize` 的写入口，与 D124 的结论相反。

### 5.5 `docs/spec/api.md`

两处都要加（只加一处会过不了端点清单校验）：
- 端点表（第 61 行附近，`/api/agent/chat/` 之后）；
- handler 映射表（第 73~78 行区间）。

### 5.6 `docs/spec/decisions.md`

追加 D149，`append-only`，格式照最后三行：

> **长期记忆只收「偏好与约束」，作用域 user 私有，写入权归服务端（D149，源 2026-12-02 评估）**

背景写三件事：S2 明确推迟了跨会话记忆；数据真相在库里，不在对话里（检索式记忆会把
模型旧结论当事实回灌）；`key_facts` 的 D124 结论对长期记忆同样适用，且强度更高。

---

## 6. 前端（P0 最小面）

| 文件 | 改动 |
|---|---|
| `frontend/src/api/agent.ts` | 加 `AgentMemoryItem` 类型 + `listMemories()` / `deleteMemory(id)` / `clearMemories()` |
| 新增 `AgentMemoryPanel.vue` | **自包含**：触发按钮 + 抽屉 + 列表（键 → 中文标签、值、最近使用时间）+ 单条删除 + 全部清除 + 空态 |
| `frontend/src/views/agent/components/AgentHeaderActions.vue` | 引入 `<AgentMemoryPanel />` 作为第三个动作；同步更新其文件头注释（原文写「只放两个动作」） |

**`index.vue` 一行都不改**——它已经 389 行，逼近 `check_vue_size.mjs` 的 400 行门禁；
把抽屉状态放进 `index.vue` 会把「加一个入口」变成「顺手拆一个页面」。自包含组件
同时避开两个坑：行数门禁、以及「状态归 index.vue」带来的跨层 props 传递。

要求：
- 页面宽沿用 1280px 基线；新组件放 `views/agent/components/`，不新建页面路由；
- 中文标签映射放前端常量（`answer_style` → 「回答风格」），不要后端返回展示文案——
  后端返回的是数据，展示层归前端；
- 空态必须明确写「账本精灵会在你说『以后简洁点』这类话时自动记住」，否则用户
  不知道这块是干什么的，面板等于不存在；
- 删除要有二次确认（`ElMessageBox.confirm`），但**全部清除**的文案必须写明条数
  （「将删除 5 条记忆」），不能只说「确定清除吗」。

`npm run build` 前先跑 `node scripts/check_vue_size.mjs`（新组件应远低于 400 行）。

---

## 7. 测试清单

新增 `backend/tests/services/ai_recognizer/test_agent_memory.py`，风格对齐
`test_key_facts.py`（纯函数优先，不 mock LLM）。

### 7.1 单元（无 DB）

1. `test_normalize_rejects_unknown_key` — 未知键返回 `None`
2. `test_normalize_rejects_bad_enum` — `answer_style='verbose'` 被拒
3. `test_extract_concise` / `test_extract_detailed`
4. `test_extract_focus_requires_cue` — 「回撤好大」**不**落库
5. `test_extract_ignore_remember_not` — 「我不记得了」不落 `self_profile`
6. `test_avoid_topic_negation_is_writable` — 「以后不要推荐基金」能写入（回归 §4.4 的坑）
7. `test_self_profile_rejects_prediction` — 「记住：XX 明年必涨」被 `filter_output` 拒绝
8. `test_render_cap` — 超 500 字截断且不留半句（照 `_merge_summary` 的整段丢弃做法）
9. `test_render_empty_when_no_rows` — 空列表返回 `''`，调用方不拼空段

### 7.2 集成（内存 SQLite）

10. `test_load_scoped_by_user` — A 的记忆不进 B 的列表（**越权判据**）
11. `test_prompt_order` — 断言 prompt 中 `关键信息卡` 出现在 `用户长期偏好` 之前，
    后者出现在 `会话滚动摘要` 之前
12. `test_memory_never_in_collected_params` — 记忆内容不出现在
    `state['collected_params']` 与任何工具参数里
13. `test_offline_session_without_db_is_noop` — `object_session(session) is None` 时不抛异常
14. `test_explicit_write_effective_same_turn` — 同一轮说「以后简洁点」+ 提问，
    本轮 prompt 已含 `answer_style`
15. `test_delete_removes_from_next_prompt`
16. `test_prompt_length_bounded` — 注入后 prompt 总长与轮次无关（沿用 S2 的不变式）

### 7.3 变异探针（必须让测试转红，否则判据是假的）

| 变异 | 应转红的用例 |
|---|---|
| 去掉 `user_id` 过滤 | #10 |
| 把 `MEMORY_CAP` 改成无限 | #8 / #16 |
| 把记忆拼进 `collected_params` | #12 |
| 把注入移到 `summary` 之后 | #11 |

---

## 8. 验收命令

本机 `pdm` 已损坏，用主仓 `.venv` + `PYTHONPATH`（见项目记忆）：

```bash
cd /d/codes/fundmate/backend
PYTHONPATH=/d/codes/fundmate/backend /d/codes/fundmate/.venv/Scripts/python.exe \
  -m pytest tests/services/ai_recognizer/test_agent_memory.py -p no:xdist -q
```

回归（改动触及 prompt 装配，必须跑）：

```bash
PYTHONPATH=/d/codes/fundmate/backend /d/codes/fundmate/.venv/Scripts/python.exe \
  -m pytest tests/services/ai_recognizer -p no:xdist -q
```

守卫：

```bash
python scripts/guard_service_size.py      # 新模块体量
python scripts/check_api_conventions.py   # 新端点（尾斜杠 / 鉴权）
```

前端：

```bash
cd /d/codes/fundmate/frontend && node scripts/check_vue_size.mjs && npm run build
```

---

## 9. 已知取舍与后续

| 取舍 | 现在为什么这样 | 什么时候改 |
|---|---|---|
| 不做模型自动写记忆 | D124：模型可写 + 每轮回灌 = 持久化注入通道 | P1：只允许填**枚举值**，且需用户确认 |
| 不做对话检索 | 数据真相在 SQLite；旧结论回灌会固化幻觉 | 不做（除非有独立的事实校验层） |
| 不做 family 共享 | `family_id` 在 private 账户下过宽（D125） | 不做 |
| 不做自动过期 | 无使用数据，TTL 只能拍脑袋 | P2：按 `last_used_at` 分布定阈值 |
| `avoid_topics` 不过 `filter_output` | 禁令与违规主张字面同、语义反 | P1 上枚举化后可重新评估 |

**实施顺序建议**：§3 模型 + §5.3 登记 → §4 模块 → §7.1 单测 → §5.1 接线 → §7.2 集成 →
§5.4/5.5 端点 → §6 前端。先让纯函数绿，再接 loop，最后碰 UI——反过来的话，
联调时会分不清是抽取规则错还是接线错。

---

## 10. 实施记录（与清单的差异，2026-12-02）

落地的文件与 §3~§6 一致，下面只记**与清单不同**的地方，以及踩到的坑：

| # | 差异 | 原因 |
|---|---|---|
| 1 | 列表键去重放在 `_parse_list`（读路径），不只放在 `_upsert` | 库里可能已有历史脏值（同一话题写两次）；读时收敛比只在写时防更彻底，且 `render` 天然干净 |
| 2 | `clear` 改为逐个 `db.delete(row)`，不用 bulk delete | `touch` 改行但不 flush，bulk delete + `synchronize_session=False` 会让 session 继续持有「已删但 ORM 不知道」的对象，下一次 flush 抛 `StaleDataError`（测试实测） |
| 3 | 新增 `MEMORY_VALUE_LABELS`，`render` 输出中文值（`回答风格=简洁`） | 存枚举（可校验），给模型看中文（少歧义）；中英混排的 prompt 会让模型把 `concise` 当专有名词复述给用户 |
| 4 | 测试文件命名 `test_agent_long_term_memory.py` | 已有 `test_agent_memory.py` 测**会话内**三层，两者对象不同，混在一个文件会让「测的是哪层」变模糊 |
| 5 | `normalize` 对列表键接受 JSON 文本 / list / 单条文本三种形态 | 调用方既可能是「从库里读的 JSON」，也可能是「刚从原话抽的单条」，统一在入口归一 |
| 6 | 端点测试单独放 `tests/domains/test_agent_memories_api.py` | 与 `test_agent_sessions.py` 同层同风格，含「POST 必须 405」这条边界断言 |

**测试结果**：`test_agent_long_term_memory.py` 22 passed；`test_agent_memories_api.py` 6 passed；
`tests/services/ai_recognizer` + 三个 agent 域测试文件全量回归通过。

**未完成**：前端 `npm run typecheck` / `build` 未能在本机执行（`node_modules` 缺
`typescript` / `vue-tsc` / `element-plus`），需在装全依赖的环境补跑；`check_vue_size`
已通过（新组件约 190 行，`index.vue` 未改）。
