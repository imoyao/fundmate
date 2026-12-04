# Agent 相对时间归一化（时间口径）

> 状态：已实现（feat/relative-time-normalization）
> 适用范围：账本精灵 agent 的**全部**日期类工具；口径定义对前端/API 同样有效
> 单一真源：`backend/app/core/relative_time.py`（口径）+ `backend/app/services/ai_recognizer/time_scope.py`（接线）

---

## 1. 问题：相对时间的解析被外包给了模型的算术

改造前，system prompt 末尾只有一行「今天是 2026-12-04」（`prompt_time.today_line`），
工具参数 `start_date` / `end_date` 由模型**自己倒推**。工具侧只校验 `^\d{4}-\d{2}-\d{2}$`，
不校验语义——「end_date 是明年」「start 晚于 end」都能通过。

这不是「偶尔算错」，而是四类稳定失败：

| 失败形态 | 具体表现 | 为什么危险 |
|---|---|---|
| 口径漂移 | 「近三月」有时 90 天、有时 3 个自然月、有时「本月+上两月」 | 同一句话两次问，答案不同 |
| 边界错位 | 1 月问「去年」、3 月问「上个月」、闰年 2 月、季度首日 | 差一天在收益上肉眼几乎看不出 |
| 不可测 | 没有「输入文本 → 区间」的确定性函数 | 只能事后从 trace 反推 |
| 不可复现 | 同一个 today 下模型可能给出不同区间 | 缺陷无法用用例钉住 |

补丁式修法（每条提问单独纠正、给模型加一句「注意 2 月」）必然反复回潮，因为
**根因是职责错配**：模型该做「把自然语言映射成符号」，不该做「符号做日期算术」。

---

## 2. 方案：词汇 / 算术 / 契约 三层分离

```
用户：「上个月赚了多少」
        │
        ▼  模型只做「词汇层」：选一个枚举
  tool_params = {"period": "last_month"}
        │
        ▼  服务端做「算术层」：纯函数 (period, today) → 绝对区间
  {"start_date": "2026-11-01", "end_date": "2026-11-30"}
        │
        ▼  工具 → service（签名不变，仍收 ISO 日期）
        │
        ▼  叙事轮拿到 time_scope：「本次统计区间：上月（2026-11-01 至 2026-11-30）」
```

三层各自的责任边界：

| 层 | 位置 | 输入 → 输出 | 不许做什么 |
|---|---|---|---|
| 词汇层 | 工具 schema 的 `period` enum + prompt 的「时间区间表」 | 自然语言 → 枚举键 | 不许输出任何日期 |
| 算术层 | `core/relative_time.resolve` | `(period, today)` → `DateSpan` | 不读系统时间、不查库、不碰 Flask |
| 契约层 | `ai_recognizer/time_scope.normalize`（`ToolExecutor.run` 内、schema 校验前） | 模型参数 → 合法 ISO 参数 | 不静默纠正非法区间 |

关键取舍：**归一化放在工具边界，不放在每个 service**。下游
（`build_benchmark_comparison` / `build_trading_behavior` / `compute_range_attribution`）
仍收 ISO 日期，签名零改动；将来加一个周期只需改 `relative_time` 一处，不会在三个
service 里各写一遍——这正是「补漏洞」与「一次性解决」的分水岭。

---

## 3. 口径定义（冻结）

`today = 2026-12-04`（周五）为锚点。所有区间**两端闭区间**。

| period | 中文 | 区间 | 说明 |
|---|---|---|---|
| `today` / `yesterday` | 今天 / 昨天 | 单日 | |
| `last_7_days` | 近 7 天 | 11-28 ~ 12-04 | 含今天共 7 天 |
| `last_30_days` / `last_90_days` | 近 30/90 天 | 11-05 / 09-06 ~ 12-04 | **固定天数** |
| `this_week` / `last_week` | 本周 / 上周 | 11-30~12-04 / 11-23~11-29 | ISO 周，周一为首日 |
| `this_month` / `last_month` | 本月 / 上月 | 12-01~12-04 / 11-01~11-30 | 上月是**整月** |
| `last_3_months` | 近 3 个月 | **09-05** ~ 12-04 | **日历月**，非 90 天 |
| `last_6_months` / `last_12_months` | 近 6/12 个月 | 06-05 / 2025-12-05 ~ 12-04 | 同上 |
| `this_quarter` / `last_quarter` | 本季度 / 上季度 | 10-01~12-04 / 07-01~09-30 | 自然季度 |
| `this_year` / `last_year` | 今年 / 去年 | 01-01~12-04 / 2025-01-01~12-31 | |
| `custom` | 指定区间 | 用户给的 | 必须两端齐全，走校验 |

**`last_3_months` 与 `last_90_days` 是两回事**：前者是「往前 3 个日历月的次一日」，
后者是固定 90 天。2026-12-04 下前者起点 09-05、后者 09-06，差一天且全年每天都差一天。
两者都保留，prompt 里明确「近 3 个月用前者，近 90 天才用后者」。

月末钳位：`shift_months(2026-03-31, -1) = 2026-02-28`（闰年 2024 → 02-29）。
钳位方向向下，保证「往前 N 月再往后 N 月」不会跑到原日之后。

**口径不迁就数据**（owner 裁定 2026-12-04）：「上月」就是完整自然月（到 11-30），
而净值 T-1、基准缺段会使命中区间少最后几天。处理方式是**如实报缺口**而不是把口径
改成「上月到昨日」——用户说的是「上个月」，悄悄缩短窗口等于偷换了他要的时间范围，
而且缩短之后数字看起来更「完整」，反而更难被察觉。缺口由指标层按
`available=false` / `range_reason` / `coverage_gaps` 表达，叙事轮在对应段落说明；
本层（口径层）不做任何数据可用性判断。

---

## 4. 四条裁决（都不许静默）

1. **period 与日期同时给 → 以 period 为准**，日期丢弃并记 `scope.ignored`
   + `[agent.time]` 日志。理由不是「谁更权威」，而是**日期是模型算的、period 是意图的
   符号化表达**——前者正是要消灭的东西。
2. **只给日期、没给 period → 不报错，但按 custom 校验**（起点 ≤ 终点 ≤ 今天），
   并标 `scope.normalized = false`。这是兼容路径，也是一个**评测信号**：
   该布尔为 false 的轮次仍依赖模型算术，属需要继续收敛的形态。
3. **只给一端 → 保留「全期」语义**：`start_date` 缺省仍是「从最早一笔流水开始」，
   不能被自动补成今天。`custom` 要求两端齐全，两者语义必须分清。
4. **非法区间 → 抛 ValueError**（经 `ToolExecutor` 转 `err_kind=invalid`，
   模型收到错误后可自我修正）。不静默截断：把 end 截到今天会让用户以为未来数据可查，
   把 start 截到 1990 会永久掩盖「2025 写成 2015」这类笔误。
5. **时间口径是「话语级」参数，不是跨轮状态**（2026-12-04）。`period` / `start_date` /
   `end_date` 与 `fund_code` 不是一类东西：后者是会话里稳定的**实体**，前者是**本轮说法**
   （「上个月」）。放进 `collected_params` 由服务端跨轮续用，就会出现「用户问今年、
   模型漏填、静默按上月回答」——区间错了但不报错，比报错难发现得多。落地三处：
   读取端（`inherit_params`）不继承、写入端（`remember_params`）不入库、提示端
   （「已收集参数」那一行）自然不再告诉模型「时间窗已定」。
   **同理不跨步**：plan 第 2 步起不继承第 1 步的 `period`，缺就是缺（落工具缺省=全期），
   由评估判据钉住「每个日期类步骤各自声明口径」。

---

## 5. 落点

| 文件 | 改动 |
|---|---|
| `backend/app/core/relative_time.py` | 新增。口径表 + `resolve` / `shift_months` / `validate_open_range`，纯函数 |
| `backend/app/services/ai_recognizer/time_scope.py` | 新增。`DATE_TOOLS` / `normalize` / `describe` / `period_table` / `PERIOD_PARAMS` |
| `ai_recognizer/tools.py` | 三个日期类工具展开 `**time_scope.PERIOD_PARAMS`；`ToolExecutor.run` 在校验前归一化，成功结果带 `time_scope` |
| `ai_recognizer/tool_budget.py` | `decision_prompt` 在 `today_line()` **之前**追加静态「时间区间表」 |
| `ai_recognizer/plan_executor.py` | 多步执行把每步 `time_scope` 附在 `data_steps[i]`；`source_line` 单步拼口径行；`UTTERANCE_KEYS` + `remember_params` 管口径的生命周期；失败轮 `write_failure_traces` 按步落 trace |
| `ai_recognizer/agent_loop.py` | 回写工作内存改走 `remember_params`（口径不入库）；失败分支改走 `write_failure_traces`（不再只落一行空参） |

**缓存契约不变**：时间区间表是静态文本，位置固定在日期行之前；日期仍在 system prompt
最末尾，跨天只损失那一行（`prompt_time` 模块头的位置成本论证不受影响）。

**schema 单一真源**：`period` / `start_date` / `end_date` 三段的文案只在
`time_scope.PERIOD_PARAMS` 定义一次。此前同一句「起止日按今天倒推」在三个工具里各写一遍，
描述一旦不一致，模型就会犹豫该填哪个参数。

---

## 6. 验证

- `tests/core/test_relative_time.py`（21 条）：跨年 / 跨季 / 月末钳位 / 闰年 / ISO 周 /
  custom 四类非法输入 / `PERIOD_LABELS` 每个键都已实现（新增口径忘实现时测试期即红）。
- `tests/services/ai_recognizer/test_time_scope.py`（18 条）：四条裁决各有用例；
  含 `ToolExecutor.run` 集成（解析后的日期确实进了实现函数、结果带 `time_scope`、
  非法区间落到 `err_kind=invalid`、无日期工具不多一个 `None` 键），以及
  「无跨度必须追问、不得留兜底句」这条 owner 裁定的 prompt 断言。
- `test_tool_budget.py` 新增 2 条：时间区间表在日期之前且日期仍在末尾；三个日期类工具
  的清单都渲染出 `period` 且 `enum` 与 `PERIOD_LABELS` 一致。
- **变异探针 10 个，全部 CAUGHT**：
  ① `last_3_months` 改成 90 天 → 日历月用例红；
  ② 日期覆盖 period → `test_period_wins_over_model_computed_dates` 红；
  ③ prompt 去掉「不要自己计算日期」→ 禁令用例红；
  ④ `ToolExecutor.run` 不接线归一化 → 2 条集成用例红；
  ⑤ 单步 `period` 判据恒真 → `test_period_contract.py` 的「模型自算日期」用例红；
  ⑥ 多步 `period` 判据恒真 → 「全部步骤自算日期」用例红；
  ⑦ `inherit_params` 恢复继承话语级参数 → 跨轮泄漏用例红；
  ⑧ 失败返回丢掉 `_plan` → 失败逐步 trace 用例红；
  ⑨ `write_traces` 忽略逐步 `status` → 「首步成功、次步失败」用例红；
  ⑩ 评估判据去掉「每个日期步各自带对」→ `test_plan_date_step_without_period_fails` 红。
- **`expect.period` 判据**（`scripts/agent_eval.py`）：读 trace 里**模型原始参数**的
  `period`（归一化在 `ToolExecutor.run` 内部，不回写 `merged_params`），所以「模型自己
  倒推 start_date」会直接红。单步看末条 trace；多步要求**至少一步**带对，且**每个
  `DATE_TOOLS` 步骤各自**带对——只写首步时后续步会静默落到「全期」，两份口径并排喂给
  叙事轮，用户看到的是「近 3 个月」标题下的全历史数字。判据自身另有 9 条合成 trace 单测
  （`tests/agent_eval/test_period_contract.py`）防恒真/恒假。

### 6.1 真机 eval（2026-12-04，deepseek-chat 档）

| 用例 | 问法 | 模型给的 period | 结果 |
|---|---|---|---|
| `time-01` | 上个月我的收益怎么样 | `last_month` | **PASS**（端到端，区间 11-01~11-30） |
| `time-02` | 我最近赚了多少 | —（追问） | **PASS**（`status=clarify`） |
| `bench-01` | 我今年跑赢沪深300了吗 | `this_year` | 工具 `database is locked`（见下） |
| `bench-02` | 我的收益是本事还是市场给的 | `last_12_months` | 同上 |
| `chain-01` | 近 3 个月的持仓收益… | **不可见**（见下） | 工具 `database is locked`（首步即失败） |

**结论**：模型会把相对时间映射成 `period`，且无跨度时会追问——D151 的词汇层契约成立。
但**大区间用例目前跑不出端到端绿**，原因不在归一化：

**先纠正一处归因**：`chain-01` 的 trace 只有一行 `tool=get_portfolio_vs_benchmark /
params={}`，看起来像「模型没填 period」。实际是**我们没记**——失败分支退回「按单工具
落一行」，参数取 `action['tool_params']`，而 plan 动作根本没有这个键。plan 原本会逐步落
trace（多步多行），这是判据能区分「没填」与「没记」的唯一证据。已修（见 §4 裁决 5 与
`write_failure_traces`）；修完后重跑才能回答模型到底填了什么。

**已知缺陷（与本次改动无关，需单独修）**：agent 视图用 `database.user_session()` 包
`run_agent`，工具实现却用 `database.get_session()`（app 域）——两个 slot 是**两个
Session、两条连接**，指向同一 SQLite 文件。会话行 `add + flush` 后主事务一直持有写锁，
工具内一旦要写（`pnl_daily_snapshots` 物化补算 / 指数行情回写），就 `database is locked`，
busy 30~40s 后整轮记 error。冷数据（首次问「今年」「近三月」）必现；数据已在新鲜窗内
（`time-01` 的「上月」）则成功。`scripts/agent_eval.py` 加了请求上下文只能让**同域**会话
复用，跨域仍锁。

**解法定型（owner 裁定 2026-12-04）**：走「读路径不写库」——工具路径不落物化
（`persist=False`），物化交给 job / CLI；共享 Session 被否，理由是它把 40 秒的锁变成
整轮 30~150 秒的长事务（更糟）。另加兜底：物化是**缓存写**，争锁失败不得让整轮失败
（捕获 `database is locked` → rollback → 用已算出的值继续）。两者另开卡，不在本 PR。

---

## 7. 边界（明确不做）

- **口语模糊词必须追问，不代选口径**（owner 裁定 2026-12-04，取代初稿的「统一取近三月」）：
  「最近 / 这段时间 / 前段时间」没有跨度时，决策轮用 `ask_clarification` 追问
  （「近 3 个月 / 近半年 / 今年以来？」）。理由：无跨度的「最近赚了多少」是歧义句，
  模型若默默挑一个口径，用户拿到的仍是一个精确到分的百分比，且**没有任何线索**知道
  那是哪个区间——他不会去纠正一个看起来精确的数。追问的成本是一次交互，猜错的成本
  是一份被当成结论的错误区间收益。判据：`time-02` 期望 `status=clarify`。
- **自然语言绝对日期仍要模型转 ISO**（「2025 年 3 月」→ `custom` + 日期），
  故 custom 保留校验；要彻底消灭这次转换，需要引入日期 NER，收益不抵成本。
- **日历区间 ≠ 数据可用窗口**：本层只回答「用户要哪段时间」，净值 T-1、基准缺段等
  由指标层按可用数据收敛（`available=false` + `coverage_gaps`），两者不混。
- **时区**：`today` 一律由 `today_shanghai()` 提供，本层不读系统时间，也不接受调用方
  传 UTC 日期。
