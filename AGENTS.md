# AGENTS.md

> 个人投资记账 / 家庭资产管理平台「多多贝」（fundmate）
> 仓库文档均为中文，提交信息用中文 + Conventional Commits。
> 权威规范在 `docs/spec/`（入口 `docs/spec/index.md`），`conventions.md` 为冻结区，变更需先在 `decisions.md` 记录决策。

---

## 目录

- [项目概述](#项目概述)
- [Git 分支规范](#git-分支规范)
- [目录边界](#目录边界)
- [技术栈与开发环境](#技术栈与开发环境)
- [后端开发](#后端开发)
- [前端开发](#前端开发)
- [前端交互修复：判据与验证](#前端交互修复判据与验证强制2026-10-06)
- [文档站与落地页](#文档站与落地页)
- [核心约束](#核心约束)
- [数据域架构（双引擎硬规则）](#数据域架构双引擎硬规则)
- [数据策略（按需存、禁止全量堆砌）](#数据策略按需存禁止全量堆砌)
- [双端协作（CNB ↔ GitHub）](#双端协作cnb--github)
  - [规则的生命周期：写进 AGENTS.md 不等于会被执行](#规则的生命周期写进-agentsmd-不等于会被执行2026-10-16)
- [Issue 全局治理（里程碑强制）](#issue-全局治理里程碑强制)
  - [提卡模板（`.github/ISSUE_TEMPLATE/`）](#提卡模板githubissue_template)
  - [里程碑全量清单与归属规则（2026-10-19 治理修订）](#里程碑全量清单与归属规则2026-10-19-治理修订)
  - [优先级标签（Q1-RED）：登记零摩擦 + 容量记账](#优先级标签q1-red登记零摩擦--容量记账)
- [双库架构 Issue 治理（里程碑 #14）](#双库架构-issue-治理里程碑-14)
- [自动化工具](#自动化工具)
- [Agent 操作套路（流程层）](#agent-操作套路流程层)
- [协作规范](#协作规范)
- [常用命令速查](#常用命令速查)

---

## 项目概述

- **主分支**：`main`（稳定，受保护，禁止直接 push）
- **集成分支**：`dev`（只接受功能分支的 PR 合并，禁止直接 push）
- **合并门禁（红灯不许合并）**：`ci.yml` 的 `质量门禁汇总`（job id `gate`）是 dev / main 的 **required status check**——任何上游 job（后端 / 前端 / 乱码 / changes）失败，gate 即失败，PR 不可合并。2026-09-11 实开，依据见 `docs/spec/decisions.md` D22。
  - **该门禁的效力随仓库可见性变化**：required check 由 GitHub branch protection 承载，**仅在仓库为 public、或账户为付费计划时生效**。若切回 private 且无付费计划，GitHub 会停用 protection，门禁随之降级为「红灯在 PR 上可见，但不阻止合并」——此时必须人工确认红灯原因再合并，否则升级计划。因此**不要把「有保护」写死为长期前提**。
  - 兜底守卫 `guard-direct-push`：拦截**直接 push `main`**（与仓库可见性无关）；`guard-direct-push` 已对准 `main`（旧版本误指已删除的 `M` 分支，等于空转）。
- **所有进入 `main` 的改动必须通过 PR**（功能分支 → `dev` → `main`）

---

## Git 分支规范

### 长期分支（仅两条）

- `main`：稳定主分支，仅接受 PR 合并。
- `dev`：集成分支，只接受功能分支的 PR 合并，**禁止直接 push**（含小改动）。

### 功能分支

- 新功能 / 较大改动：从 `dev` 切出 `feat/<简短描述>` 或 `fix/<...>`，开发完成后开 PR 合回 `dev`。
- 小改动（错别字、单文件微调、文档更新等）：同样从 `dev` 切分支（`fix/<...>`、`docs/<...>` 前缀），合并后删除分支——`dev` 不接受任何直接 push。
- 功能分支合入目标一律是 `dev`，**禁止**直接对 `main` 开 PR（紧急 hotfix 除外，但目标仍为 `main`）。

### 文档更新

- 随代码改动一起走 PR 合入 `dev`；纯文档改动从 `dev` 切 `docs/<...>` 分支走 PR，不直接提交 `dev`。

### 禁止事项

- 禁止向 `main` 直接 push（CI 会失败）。
- 禁止功能分支互相合并、或从错误 base 开 PR。
- 禁止新建长期分支（如 `staging`/`release` 等）。
- 历史遗留分支（`main-v2`、`M`、各类 `feat/*`/`fix/*`/`refactor/*`/`wip/*`/`backup/*`）已被清理，禁止复活或新建同名分支。

### PR 与 Review

**两种 PR，两种 base，没有第三种**（2026-10-11 明确，源自 CNB #123）：

| PR 类型 | base | 说明 |
|---|---|---|
| 功能 / 文档分支 PR | **`dev`** | 默认情况。从 `dev` 切分支，合回 `dev`。 |
| 发布 PR（`dev` → `main`） | **`main`** | 「发版」这一个动作，不做别的事。 |

- 除此之外**一律 base=`dev`**。看某个 PR 的 base 是不是 `main`，判据只有一个：
  **它是不是「把 `dev` 整体合回 `main`」的发版 PR**（head 就是 `dev` 自己）。
  head 是 `feat/*` / `fix/*` / `docs/*` 等功能分支、base 却填了 `main` ⇒ **错**，即使理由听起来合理。
- **不要因为「这个改动需要尽快生效」就把 base 改成 `main`**。它属于「该发版了」，
  正确做法是单独开一张发布 PR，把要生效的一批改动一起带过去——
  否则 `dev` 会被绕过，`main` 与 `dev` 各自长出对方没有的提交（CNB 侧 #123 实测已发生：
  `main` 独有 9 个提交、`dev` 独有 29 个，两边**互不包含**）。
- **CNB 镜像仓（`duoduobei/fundmate`）没有例外条款**：它同样只有 `dev` / `main` 两条长期分支，
  镜像脚本的改动照走「功能分支 → `dev`」。它曾因「cron 挂在 `main`，所以改动得直接进 `main`」
  连续 5 个 PR 以 `main` 为 base（#114 / #122 / #124 / #126 等），导致上面的分叉。
  **cron 挂在哪个分支，不构成绕过 `dev` 的理由**——正确做法是改变更分支 + 及时发版，
  见下方「CNB 镜像链路的挂钩分支纪律」。
- AI review（免费 GLM 总结 + 智能路由深度）自动在 PR 上评论。

#### CNB 镜像链路的挂钩分支纪律（2026-10-11，#123）

`duoduobei/fundmate` 的镜像作业由 `.cnb.yml` 的 cron 驱动，而 **CNB 的 `crontab` 事件只能挂在具体分支下**
（不能放 `$` 兜底）。**注意这句话说的是「必须是个具体分支」，从来没说「必须是 `main`」**——
2026-10-18 起本仓整组定时作业挂在 **`dev:`** 下（源 CNB #564，用户拍板），因为 `dev` 就是具体分支，
而且它是唯一活跃的那条：

- **改动照常提 `dev`**（`docs(bridge):` / `feat(bridge):` 等），合入即对 cron 生效，**不必等发版**；
- **不再需要「为了跑 cron 而发版」**：cron 读 `dev` 上那一版脚本；
- `main` 上**不挂 cron**，也不复制第二份（两份 = 每轮跑两遍、标签与评论重复，
  且「哪份才是真的」没人说得清）。判据：`scripts/guard_cron_covers_active_branch.py`
  （并入 `ci.yml` 的 `scripts_test`，阻断；含回退探针——拿修复前的真实 `.cnb.yml` 喂守卫确认它转红）。
- **历史代价（为什么这条要写死）**：cron 曾经挂 `main`，于是「改了脚本要等发版」，
  又为了「让它生效」而连续 5 个 PR 以 `main` 为 base（CNB #114 / #122 / #124 / #126），
  把两侧 `main` 岔成互不包含。「cron 挂在哪」**永远**不是绕过 `dev` 的理由。
- **判据（2026-10-14 二次修正，源 CNB #179）**：**发版滞后本身不是故障**。

  | 形态 | 判定 |
  |---|---|
  | `main` 独有提交是**发版 merge**（第二父是 `dev` 的祖先） | ✅ 正常（`main` 停在上一发版点） |
  | `main` 独有提交是**普通提交**，或 merge 的第二父不是 `dev` 的祖先 | ⚠️ **纪律违规**：有人绕过 `dev` |
  | `git cherry origin/dev origin/main` 有 `+` 行 | ⚠️ `main` 上有 `dev` 拿不到的改动 |

  ⚠️ **不要**把「`main` 独有提交数 > 0」当分叉判据：本仓发版后 `main` 必然多一个
  merge commit，且 `dev` 继续前进 ⇒ `main` 既不领先也不是 `dev` 的祖先。拿它报红
  就是**每次都喊狼来了**，红灯随之失去可信度。判据要二分，不要数数。

- **判据机器化**：已固化进 `scripts/bridge/check_branch_divergence.py`
  （只读本地 git、不联网），并挂进 `.cnb.yml` 的收尾阶段（**断链即建卡**，stage 不拦构建）：

  ```bash
  python scripts/bridge/check_branch_divergence.py --report   # 退出码 1 = 有新形态
  ```

  ⚠️ 内容级判据用 **`git cherry`（补丁等价）**，**不是** `git diff`：
  交叉合并（`main` 合过 `dev`、`dev` 又前进）下 `diff` 非空但 `main` 零独有内容，
  用 `diff` + 祖先关系会**假红**（2026-10-14 实测 7 个文件全是假阳性）。
  「拿不到输入」（`git cherry` / `git log` 失败）一律按红，**不得**降级成正常。

  ⚠️ **两个旧口径都产生过假红**，别再走回去：

  | 旧口径 | 为什么会误报 |
  |---|---|
  | ①「`main` 独有提交数 > 0 ⇒ 分叉」 | 发版 PR 必然给 `main` 留一个 merge commit 而**不引入内容** ⇒ 每次正常发版都红一次 |
  | ②「`git diff main dev` 非空 ⇒ 分叉」 | `diff` 是**双向**的，「`dev` 领先、`main` 停在旧版」也非空 ⇒ **假红** |

  ⚠️ 也**不要**改用「逐文件查 blob 历史」（`git log --find-object`）来绕开 ②：
  它只看得见「`main` 侧**存在**的路径」，`main` 上**纯删除**的改动会被跳过 ⇒ **假绿**
  （`main` 合过 `dev` 后又删了一个 `dev` 里还在的文件、`dev` 再前进 ⇒ 逐文件法报
  「两侧内容一致」，而 `git cherry` 报 `+`，是真违规）。判据只用
  **`git cherry <dev> <main>`（补丁等价）**，详细推导见 `docs/dev/github-cnb-mirror.md` §11。

  **退出码不吞**：分叉时 `.cnb.yml` 用非零退出码触发 `notify_mirror_divergence.py`
  建一张断链提醒卡（幂等，标题即幂等键）——crontab 的红灯没人盯，
  只进日志等于静默停摆。stage 整体仍不拦构建（建卡才是主任务）。
  成因侧另有 `pull_request` 反向守卫挂在 `main:` / `dev:` 之下（CNB 侧只读，直接 `exit 1`）。
  自检报红时，第一怀疑对象是「有 PR 用错了 base」——CNB #123 实测：base 用错
  ⇒ 两侧互不包含、且每层判据都可能报红，先查 base 能省掉一整轮排查。

#### git-sync **两个方向**都必须显式指定 `branch`，且不含 `main`（2026-10-13 ~ 10-14，#167 / #172）

**口径（用户 2026-10-14 在 CNB #167 明确）**：

> **CNB 的 `main` 与 GitHub 的 `main` 没有任何关系。** CNB `main` 只由 CNB 自己的发版 PR
> （`dev` → `main`）推进——**既不外推给 GitHub，也不被 GitHub 覆盖**。
> CNB 的 `dev` 推给 GitHub `dev` 可以；CNB 从 GitHub 拉代码也可以。
> 一句话判据：**CNB `main` 不得有 `dev` 没有的代码**（发版 merge commit 除外）。

两个方向各有一个「不写 `branch` 就会碰 `main`」的陷阱：

| 方向 | 不写 `branch` 时插件干什么 | 后果 |
|---|---|---|
| **push** | `git push <target> --all` | 把 CNB 的 `main` 一并推给 GitHub ⇒ 两侧 `main` 分叉（2026-10-13 实测 CNB 31 / GitHub 27，交集 0） |
| **pull** | 取 target **全部**分支，逐个 `pull --rebase` 后 **`git push origin <b> --force`** | **GitHub 的 `main` force 覆盖 CNB 的 `main`**（不看是否 fast-forward） |

- ⚠️ **「pull 只拉不推、不会分叉」是直觉错误**（2026-10-14 读插件 `entrypoint.sh` 实测）：
  pull **总会** `git push origin --force` 写回本地 origin；不写 `branch` 时遍历 target 全分支。
  **故 pull 也必须写 `branch: dev`**（此前 #172 那句「拉取方向不写 branch 是对的」已作废）。
- **四处都要写**：`push:`（推 dev）/ `crontab: 30`（兜底推 dev）/ `"**/!(main|dev)"`
  （`branch: ${CNB_BRANCH}`，推当前功能分支）/ `crontab: 0` 的 **pull（拉 dev）**。
- **判据机器化**：`python scripts/guard_git_sync_push_scope.py`（并入 `ci.yml` 的
  `layout_guard` job，阻断），覆盖两个方向的四条判据；回归网
  `scripts/tests/git_sync_push_scope.test.js`（含 **5 个**变异探针：push 三种 + pull 两种）。

#### `crontab` / `push` 下必须写成「job 列表 + 命名 stage」（2026-10-13，#167）

把 `stages:` **直接**挂在 `"crontab: ..."` 下（没有 `- name:` 包一层 job 对象）时，
stage 在 `get-build-stage` 里**查不到** ⇒ 作业内部推没推成功看不出来。
`crontab: 30` 因此长期「挂旧 sha、实际没推上去、却报绿」——**假绿比红灯更危险**。
两条 cron 与 `push:` 一律写成 `- name: <job 名> / stages: [ - name: <stage 名> ]`，
job 名与 stage 名都要写（后者是查询锚点）。

#### `.cnb.yml` 的事件写在分支下，不写顶层（2026-10-11，#152）

同一条平台限制的另一面，且**更容易踩**：`.cnb.yml` 的**顶层只认分支名**（与 `$`）。
事件（`push:` / `"crontab: ..."` / `web_trigger:`）必须写在**分支之下**。

写成顶层不会报「位置错」，而是被读成**一个名字叫 `push` 的分支**——随后报错形态全错位：

- `GetFileContent: not found` = **事件无定义**，不是「文件不存在」（平台拿默认分支的定义兜底）；
- 同一次事故里 `parse yaml failed` 又是另一件事（定义后来长出来、才轮到读文件内容）。

两者看着像「同一件事的两个阶段」，实际是两个独立原因——2026-10-11 连续 7 条流水线全红
就是被这两句话各带偏一次，注意力全在 `fundmate-secret`（Secret 仓库，API 一律 403），
而真正要改的是 `.cnb.yml` 的缩进。

- **判据机器化**：`python scripts/check_cnb_events.py`（并入 `ci.yml` 的 `scripts_test` job，
  阻断），回归网 `scripts/tests/branch_structure.test.js`；完整推导见
  `docs/dev/github-cnb-mirror.md` §12。
- **守卫白名单只能是单值键**：把 `main` / `dev` 写进「允许的顶层键」会让任何分支名都合法、
  判据当场失效。守卫自带自检探针（用真实存在的 `sync/mirror:` 反证）。

---

## 目录边界

```text
.
├── backend/                # 后端（PDM 管理）
│   ├── app/                # V2 代码（当前主代码）
│   │   ├── main.py         # 工厂函数 create_app()
│   │   ├── core/           # 核心基础设施（DB、money、auth、异常、补丁）
│   │   ├── domains/        # 领域分包（models, schemas, views）
│   │   ├── services/       # 领域/平台服务分包（common / adapters / mcp / sync / scheduler / <ctx>），顶层零模块
│   │   └── tools/          # CLI 入口（sync_cli, sync_metadata）
│   ├── fundmate/           # V1 代码（已于 2026-08-01 退役，禁止新增引用）
│   ├── tests/              # 测试（pytest，单进程）
│   ├── pyproject.toml      # PDM 配置（项目名历史遗留 `showbuy`）
│   └── invest.db           # 默认本地 SQLite（市场域）
├── frontend/               # Vue3 + TS + Element Plus + pure-admin（pnpm）
│   ├── src/
│   │   ├── api/            # 接口定义（按域）
│   │   ├── views/          # 页面组件（路由须在 router/modules 手工注册，name 与路由名一致）
│   │   └── ...
│   ├── package.json        # 前端依赖（pnpm 强制）
│   └── pnpm-lock.yaml
├── docs/                   # VitePress 文档站（根目录 package.json 管理）
│   ├── .vitepress/
│   ├── spec/               # 规范（conventions.md 冻结区）
│   └── working-notes/      # 内部备忘（全局屏蔽，文件名须英文 kebab-case + 日期后缀）
├── scripts/                # 根目录脚本（提交工具、守卫、文档/前端审计等）
├── site/                   # 主站共享资产（style.css, logo.svg 必须入库）
├── package.json            # 根目录：仅文档站依赖（落地页脚本已随移交移除）
├── wrangler.toml           # Cloudflare Pages 配置（应用站备线，输出 frontend/dist）
└── vercel.json             # Vercel 配置（应用站兜底：frontend/ 构建 + SPA 回退）
```

**重要**：
- 根 `package.json` 和 `frontend/package.json` 互不通用，勿混装依赖。
- `backend/pyproject.toml` 项目名 `showbuy` 是历史遗留，勿据此判断包归属。
- V1 代码（`backend/fundmate/`）已被守卫脚本 `scripts/forbid_v1_refs.sh` 拦截，禁止新增引用。

---

## 技术栈与开发环境

| 领域 | 技术 |
|------|------|
| 后端 | Python 3.12+，Flask/APIFlask，PDM，SQLite（开发）/ Turso（生产市场域）/ Supabase（生产用户域） |
| 前端 | Vue 3 + TypeScript + Vite，Element Plus，pure-admin，pnpm |
| 文档站 | VitePress（根目录 pnpm） |
| 落地页 | 已移交主站 duoduobei-web（duoduobei.com），本仓不再构建；应用站部署目标为前端 SPA |
| 测试 | 后端 pytest（**必须单进程**，因 xdist 多 worker 导致 OOM）；前端 Playwright E2E（`pnpm test:e2e`，**不进 per-PR 门禁**，见 `docs/dev/frontend-e2e.md`） |
| 代码检查 | Ruff（后端，120 行宽，单引号），ESLint + Prettier + Stylelint（前端） |
| 提交钩子 | pre-commit（后端 ruff），husky + commitlint（前端，但因 `ignore-scripts=true` 未实际安装） |

---

## 后端开发

### 架构概览

- **领域分包**：`backend/app/domains/<domain>/{models,schemas,views}.py`，每个域一个 `APIBlueprint`，路由在 `views.py`。
- **模型字段变更**：必须同步更新关联的 Create/Update/Out Schema（`conventions.md` §4.3）。
- **核心模块**：
  - `core/database.py`：SQLite + WAL，多引擎会话管理。
  - `core/money.py`：金额换算唯一入口（`Money` 类）。
  - `core/auth.py`：Supabase JWT 验签 + 白名单鉴权中间件。
  - `core/exceptions.py`：`SBException` + 统一错误信封。
  - `core/requests_patch.py`：东财 TLS 补丁（全局 `impersonate chrome`）。
  - `core/v8_guard.py`：`py_mini_racer` 并发构造守卫（进程级锁 + 启动预热），防止 akshare
    并发取数触发 V8 Fast Fail 硬杀后端（#1566；不要绕过它去「修」各调用点）。
  - `core/instance_guard.py`：**同一 DB 的 web 单实例守门**（`data/app_instance.lock`，排在
    `init_db()`/迁移之前）。SQLite 只允许一个写者，多实例共享同一库会让写请求等满
    `busy_timeout` 后报 `database is locked`；Windows 的 `SO_REUSEADDR` 还会让第二个
    `flask run` **不报端口占用**、静默多起一个实例（#1809）。冲突实例以**退出码 4** 退出，
    持有者 PID 记在 `data/app_instance.owner`；`APP_INSTANCE_GUARD=0` 可显式关闭。
    **退出码不能用 3**：3 是 werkzeug 重载器「请重载」的哨兵，冲突退 3 会让父进程无限
    拉子进程刷屏（#1810 初版即踩中，#1816 修正）。配套两道防线：重载父进程**只探查不持锁**，
    锁被占即在 `init_db()` 之前退出；`main.py` 导入期置
    `BaseWSGIServer.allow_reuse_address = False`，让第二个实例直接死在绑端口
    （打印 `Port <n> is in use by another program.`），同样见 #1816。
- **服务层（M28 分包，2026-12-31，#4273~#4278）**：`services/` **顶层零模块**——顶层只留 `__init__.py`，任何业务/共享模块一律落进 `services/<上下文>/` 包（判据 `scripts/guard_services_top_level.py`，白名单放宽 / 顶层平铺回潮即红）。分层图、依赖方向矩阵与命名规范见 `docs/spec/architecture.md` §6.2：
  - 平台包：`services/common/`（`job_base.py` 任务基类 `SyncJob`，sync / thermometer / bias 共用、**不属任何家族**；`import_records.py` 导入标准化记录，解析器 / `position_service` / OCR 共用；`scope.py` / `position_presenter.py` 等跨域共享底座）、`services/adapters/`（第三方数据适配层：xalpha / akshare / 东财直连 / 韭圈儿 / 各投顾平台；与 job 家族无关，跨家族共享，`#1607` 批次 3 从 `sync/adapters/` 上提）、`services/mcp/`（MCP 接入层）。
  - 编排包：`services/sync/`（同步编排器 + 各 `SyncJob` 实现，编排/注册类）、`services/scheduler/`（本机常驻每日调度，进程内 APScheduler；自选/持仓净值 + 温度计，#1467）。
  - 领域包：按上下文归位（`fund/` `position/` `pnl/` `ledger/` `watchlist/` `summary/` `penetration/` `nav/` `transaction/` `securities/` `price/` `account/` `family/` `thermometer/` `bias/` `importer/` `performance/` 等）；门面文件命名 `<ctx>_service.py`（`fund/fund_service.py`、`position/position_service.py`），模块名末段 `*_service` / `service` 即 R6 的「领域服务」；跨包出口是 `__init__.py` 重导出的公开名或 `api.py`。
  - 包级依赖方向判据 `scripts/guard_layer_direction.py`：R8 `services/common` 不得依赖单域服务包（只允许 common / adapters / mcp 平台包，存量 20 条精确冻结在 `R8_ALLOWLIST`，只减不增）；R9 跨包 import 不得直连内部模块（应走 `from app.services.B import 公开名` 或 `from app.services.B.api... import ...`，存量冻结在 `scripts/guard_cross_package_imports.baseline.json`，只减不增、陈旧条目也红）。
- **同步入口**：两套 CLI（`pdm run invoke grab.*` 和 `pdm run sync --job`），共用 `DataSyncOrchestrator`。
  **本机常驻**另有两条路：`.env` 置 `SCHEDULER_ENABLED=1` 随应用启动，或 `pdm run scheduler-daemon`
  独立守护（同机靠单实例锁只跑一份）；详见 `docs/dev/scheduler-tasks.md`。
  - **`--full-sync` 必须带范围（#824 / #1776 ④）**：逐标的回填型 job（`fund_nav` / `price_history` /
    `fund_detail_enrich` / `fund_manager` / `fund_type` / `fund_company_backfill` / `fund_position` /
    `position_price` / `dividend_split`）裸 `--full-sync` 由 CLI 直接拒绝（`sync/orchestrator.py` 的
    `SYMBOL_BACKFILL_JOBS` + `require_full_sync_scope`，接入 `sync_metadata.py` / `sync_cli.py`），
    必须配 `--targets <code>[,<code>...]` 或 `--target-file <csv>`（全市场逐标的全量回填会触发数据源封禁
    且耗时以小时计）；`--all --full-sync` 同样必须带 `--target-file`。列表型（`fund_list` / `stock_list`）/
    指数型（`index_*`）/ 温度计型 job 单次调用换全市场，裸 `--full-sync` 为其正常模式，不受限。
  - **基金净值止于 T-1（#824）**：`fund_nav_job._validate_data` 丢弃 `date >= today` 的记录——净值发布有
    滞后，T 日 / 未来净值尚未成立，不得入库。
  - **初始化/重建走 DB 快照，不走全市场拉取（#1776 ⑤）**：`pdm run sync --snapshot <path>` 导出市场域
    只读快照（31 张市场域表 + `snapshot_meta`，**不含用户私有数据**、排除 `sync_logs`），文件分发给用户后
    `pdm run sync --import-snapshot <file>` 本地导入（校验 magic / meta / 表白名单，按本地唯一约束
    `INSERT OR IGNORE` 幂等去重，不覆盖本地记录）。实现见 `services/sync/snapshot.py`，设计见
    `docs/working-notes/db-download-import-2026-08-09.md`。

### 日志（2026-08-09 统一）

- 所有新代码必须使用 `from loguru import logger`，**禁止**新增 `import logging`。
- 唯一例外：`app/__init__.py` 的 `InterceptHandler` 基类需要。
- 第三方库的 stdlib 日志由 `InterceptHandler` + `logging.basicConfig(force=True)` 接入 loguru。
- loguru 0.7.3 维持不变（structlog 学习曲线陡，logbook 已停滞）。

### 测试

- 命令：`pdm run pytest -p no:xdist`（单进程，防 OOM）。
- 夹具：`tests/conftest.py` 提供 `app`/`client`/`db`/`make_position` 等。
- **测试库既不是内存库、也不是复用的持久化库**：是**每用例一个临时文件**
  （`tmp_path/_fixture_app.db` + `_fixture_market.db`，用完即删），另有一个按源码指纹
  缓存的「完成态模板库」供 `shutil.copyfile` 秒级落地（#1722）。
  - 2026-09-27 起从 StaticPool 内存库切到文件库（#1721）：单连接下 B 会话 `close()`
    的 rollback 会连带回滚 A 的**未提交**写，生产不可能出现，却稳定制造
    `StaleDataError` 假阳性。shared-cache 内存 URI 也试过，表级锁导致
    `database table is locked`。完整三轮踩坑见 `conftest.py` 的 `_make_file_engine` docstring。
  - 想「改回内存库」前先读那段 docstring，别重复已否决的方案。
- **禁止**直接导入 `SessionLocal`（须用 `conftest` 夹具）。

- **本 worktree 的 `backend/.venv` 是空壳**（`pdm run` 会新建一个无依赖的 venv，
  `import sqlalchemy` 直接失败）。跑后端测试/ruff 用**主仓解释器**，不要用 `pdm run`：
  `D:/codes/fundmate/backend/.venv/Scripts/python.exe -m pytest <paths> -p no:xdist -q`
  （主仓路径以 `git rev-parse --git-common-dir` 上溯为准，此 worktree 实测为
  `D:/codes/fundmate`；换 worktree 前先重新确认，别照抄路径）。
- **默认不在本地跑全量测试，交给 CI**（`gh pr checks <pr>`）。实测同一份代码本地全量
  约 **2h40m**、CI 约 **8min**（原因未查清，勿编）。本地只跑**与改动直接相关**的测试
  文件（分钟级）；跑不完就推 CI，**不要**为凑「本地全绿」挂几小时的任务。

### 常用后端命令（`cd backend`）

| 目的 | 命令 |
|------|------|
| 安装依赖 | `pdm install`（含 dev 组：`pdm install -G dev`） |
| 运行 API | `pdm run flask --app app.main:app run --debug --host 0.0.0.0 --port 8000` |
| 测试 | `pdm run pytest -p no:xdist`（或 `pdm run invoke test`） |
| 同步任务 | `pdm run invoke grab.temperature` / `grab.all` / `grab.job <name>`<br>或 `pdm run sync --job temperature` |
| 全量回填 | `pdm run sync --job <name> --full-sync --targets <code>[,<code>...]`（或 `--target-file <csv>`）——逐标的回填型 job（`fund_nav` / `price_history` 等）**禁止裸 `--full-sync`** |
| 本机每日调度 | `pdm run invoke sched.status`（状态，只读）<br>`pdm run scheduler-daemon`（常驻守护，Ctrl+C 退出） |
| Lint & Format | `pdm run ruff check .` / `pdm run ruff format .` |
| 诊断东财抓取 | `pdm run python scripts/diag_em.py` |

---

## 前端开发

### 架构概览

- **路由**：由 `src/router/modules/*.ts` **手工注册**（每页一个模块文件）；`src/router/utils.ts` 的 `import.meta.glob("/src/views/**/*")` 仅用于按路径反查组件，**不自动生成路由**（`handleAsyncRoutes([])`，glob 结果未注入，#1703 实证）。新建页面须保证 `defineOptions.name` 与路由 name 一致（否则 keep-alive 失效）。
- **接口**：集中在 `src/api/`，按域划分，组件内**禁止**裸 axios。
- **产品域 API 按子域拆分（#2878）**：`src/api/products.ts` 只做 barrel（9 条 `export *`），21 个端点与 77 个顶层声明落在 `src/api/products/*.ts`（resolve / fund / fundRisk / indices / stock / manager / trend / advisor / pro）。新增端点写进对应子域模块，**禁止把实现写回公共入口**——这类回潮不会让测试变红，只会让文件悄悄长回巨型客户端。判据 `scripts/guard_products_api.mjs`（并入 `ci.yml` 的 `frontend` job，拦 barrel 混入实现 / 断转发 / 孤儿模块 / 子模块超 500 行 / 反向 import），回归网 `scripts/tests/guard_products_api.test.js` 由 `scripts_test` 统一收；手动入口 `node scripts/guard_products_api.mjs --report`。
- **登录**：Supabase Auth（`@supabase/supabase-js`），后端校验 JWT；登录/登出/路由守卫已配置。
- **新增页面路由**：`src/views/` 下的组件**不会**自动成路由，须在 `src/router/modules/` 新建模块文件注册（参考 `modules/agent.ts`，含 `meta.requiresAuth` 等）。
- **设计语言**：亮色 `frontend/design.md`，暗色 `design.dark.md`，**禁止硬编码 hex 色值**，必须使用 CSS 变量（`--color-rise`/`--color-fall` 等）。
- **离线图标只能用已注册的图标集（#2937）**：`components/ReIcon/src/offlineIcon.ts` 只 `addCollection` 了 `ep`，故 `IconifyIconOffline` / `@iconify/vue/dist/offline` 通道**禁止**写 `lucide:` / `mdi:` / `ri:` 等未注册前缀——未注册名会被渲染成一个空注释节点 `<!---->`，**不抛异常、不警告、类型检查与构建全绿**，只有肉眼能发现。缺图时二选一：换 `ep:*` 等价图形，或按 `components/CloudUploadIcon/index.vue` 的范式内联 SVG（不引入新图标集，判据同 `views/welcome/components/BoardActionIcon.vue`）。判据 `scripts/guard_offline_icon_prefixes.mjs`（并入 `ci.yml` 的 `frontend` job，按 **import 来源**区分在线/离线通道，故 `Icon as IconifyIconOffline` 这类在线别名不误报），回归网 `scripts/tests/guard_offline_icon_prefixes.test.js` 由 `scripts_test` 统一收；手动入口 `node scripts/guard_offline_icon_prefixes.mjs --report`。⚠️ `main.ts:38-40` 的 `addCollection` import 自 `@iconify/vue`（在线构建），与 `dist/offline` 是两份互不可见的 storage，**不算注册**。
- **强制复用组件**：清单在 `docs/design/components.md`（`SectionHeader` / `CardBlock` / `MetricCard` / `SegmentedControl` / `PageHeaderBar` 等），**禁止各页面重写同类结构**。其中**分段控制器只有 `SegmentedControl` 一个实现**：禁止页面再用 `el-segmented`（其选中滑块是 JS 绝对定位的独立子元素，几何与轨道各算各的，且带 `transition: all .3s`，每次点击都滑动/缩放一次——#1717 的根因），也禁止页面自写 `.xxx-segmented` 样式块。静态守卫 `scripts/guard_segmented.py`（并入 `layout_guard` job）拦截这两类回潮；其边界是**只拦 `-segmented` 命名**，`role="tablist"` 但另起名字的手写按钮组不在其内。

### 常用前端命令（`cd frontend`）

| 目的 | 命令 |
|------|------|
| 开发 | `pnpm dev`（端口 8848，`/api` 代理到 `http://127.0.0.1:8000`） |
| 类型检查 | `pnpm typecheck`（`tsc --noEmit && vue-tsc --noEmit --skipLibCheck`） |
| Lint | `pnpm lint`（eslint + prettier + stylelint） |
| 构建 | `pnpm build` |
| E2E（前端） | `pnpm test:e2e`（Playwright；自带 dev server 端口 **8849**，不依赖后端与真实 Supabase，见 `docs/dev/frontend-e2e.md`） |
| 提交 | husky + commitlint 强制 conventional commits（type 枚举见 `commitlint.config.js`） |

> ⚠️ **升级/安装依赖后必须重启 dev server**（Issue #972）。
> `pnpm up` / `pnpm install` 只改磁盘上的 `node_modules`，**已在运行的 vite 仍持有旧模块与旧
> 依赖预构建产物**，HMR 会把新旧版本混在一起，症状是「CSS/组件样式莫名错乱」「改了不生效」——
> 极易被误判成业务代码 bug（历史上误判过暗黑模式，见 #976）。
> `dev` 已内置 `frontend/build/dep-drift-guard.ts`：检测到 `pnpm-lock.yaml` / `package.json`
> 变化会自动 `server.restart(true)`；若日志提示不支持自动重启，则 **Ctrl+C 后重新 `pnpm dev`**。
> 需要临时关闭：`DISABLE_DEP_DRIFT_GUARD=1 pnpm dev`。

### 前端约束

- **经理编码 `MGR_` 前端正文一律不展示**（D213）：经理靠「名称 + 所属公司」识别（`ProductDisplay` 组件层兜底隐藏经理码；导出文件名 / 身份裁决弹窗 / 对比候选同口径）；**地址栏路由可含 `MGR_` / 裸 `mgr_code`**（内部标识与链接契约，不是展示位）。`MGR_` 前缀字面量只允许出现在唯一归一处（后端 `core/constants.py` / `services/common/manager_symbol.py` / `services/manager/manager_code.py`，前端 `utils/productIdentity.ts`），判据 `scripts/guard_mgr_prefix.py`（并入 `ci.yml` 的 `scripts_test`，阻断）。
- **禁止 `any` / `Record<string, any>`** 作为 API 入参/响应类型。
- **列表增删改成功后**必须主动清空列表缓存。
- 禁止 Emoji，涨红跌绿必须使用语义变量。
- **文案与信息密度、单一入口**：口径见 `frontend/design.md` 的「先删，再重排：信息密度的默认动作」「口径说明放哪儿：问号悬停，不进页面正文」与「一个数据只有一个可用入口（漏斗）」三节——改任何区块前先按那两节的删除清单过一遍（标语 / 机制套话 / 重复标签先删，删完看不懂就重排布局，而不是把字加回来），并确认同一份数据在页面上只出现一次、只带一个动作。**公式式解释文字（`A = B + C`）不得常驻页面**——数字先自解释，说不清就放一枚问号悬停（`components/BasisTip`），判据 `scripts/guard_inline_formula_copy.py`（阻断）。文案另见 Voice & Content 的「反 AI 味」小节（标题不塞句子、不对界面做旁白、通用版三段式不写、不自证清白）。同一次改动要同时不劣化用户体验、开发体验与 AI Agent 使用体验（判据集中、命名可 grep、单文件可读）。
- **页面规模只减不增**（源 #980）：`.vue` 单文件超 400 行即登记进 `scripts/vue-size-baseline.json`
  作为存量基线，此后**只能降不能涨**——基线内文件涨一行、或新增一个超阈文件，`scripts/check_vue_size.mjs`
  在 `frontend` job 直接判红（`--mode fail`），基线只接受下调（`--update-baseline` 上调会被脚本拒绝）。
  为什么这道闸非设不可：本卡拆过的 9 个页面里有 8 个在涨、4 个已重新越过 400 行
  （WatchlistFilterBar 332→497 / welcome 370→440 / reconcile-workbench 336→405 / watchlist/index 369→403），
  warn 模式只打印不拦截，等于没设。确实拆不动时，须在同一 PR 内腾出等量行数（净零也合规），
  不允许「先加功能、以后再拆」。
- **services / core 层模块体量/复杂度只减不增**（防 #2873 类上帝模块复发）：`backend/app/services/**/*.py` 与 `backend/app/core/**/*.py` 由 `scripts/guard_service_size.py`
  在 CI 的 `backend` job 钉死——存量按 `BASELINE` 冻结、只能降不能涨，新增文件走 `NEW_FILE_LIMITS`
  （lines ≤ 800 / 最长函数 ≤ 120 / 圈复杂度 ≤ 20），超标即判红；存量文件涨一行（或复杂度升一档）也判红。
  判据边界与回退探针见脚本 docstring 与 `scripts/tests/test_guard_service_size.py`。
  为什么非设不可：#2873 把 `position_service.py`（当时 2468 行）拆成多个单一职责模块，根因是**没有机器化的体量闸门**，
  业务规则持续堆进同一文件直到谁都不敢动；视图层已有 `scripts/check_view_thickness.py` 同款范式，services 层补上对称的一道。
- **导入预览的「金额 ÷ 份额 补单价」只有一份实现**：判据在
  `frontend/src/views/asset/investment/import/composables/smartFillPrice.ts`，由 AI/OCR 与文件上传两条通道
  共用；禁止在调用点手抄计算式或另打 `smartFilled` 标记。判据 `scripts/guard_smart_fill_parity.mjs`
  （并入 `ci.yml` 的 frontend job，阻断）——同一条规则曾两处各写一份，且文件通道把 `!isRowBlocked`
  当门禁、方向正好写反（该补的普通成交行一个没补，不该补的税额 / 兑付 / 分红行全补了）。
- **前端 Supabase 环境隔离**：`frontend/.env.development`（本地、不入库）与 `frontend/.env.production`（入库）
  **不得**指向同一个 Supabase 项目——开发期注册的测试账号会直接写进**生产** Auth 用户表，
  且当时没有任何报错。两条判据各管一半、互不重叠：
  入库文件的凭证完整性（`.env.production` / `.env.staging` 必须给出 URL + anon key；
  `.env.example` 只放占位）由 `scripts/guard_supabase_env_separation.py` 在 CI 拦合并；
  「dev 与 prod 是否同项目」要读**不入库**的 `.env.development`、CI 看不到，
  由 `frontend/build/supabase-env-guard.ts` 在 **dev server 启动**时兜（命中即拒绝启动）。
  本地排查可临时 `DISABLE_SUPABASE_ENV_GUARD=1 pnpm dev`（该开关只关本地这一半，CI 那半照拦）。

---

## 前端交互修复：判据与验证（强制，2026-10-06）

> 本节来自 #1830–#1842 排查、#1845 / #1883 / #1890 / #1891 / #1892 / #1896 六轮修复的复盘。
> 那一批问题里，**同一类形态反复出现三次**（`initialSnapshot = ref("")` 拿空串当基线、
> 成功路径不复位、宿主没接线），每一次的发现方式都相同：**先扫全仓，再逐处核实**。

### 一、加「未保存离开保护」前先答三问

扫描出「有录入 UI 但无守卫」的组件后，**不要直接加守卫**。按顺序核实这三问，任一命中就**不要加**：

| 问法 | 命中则 | 为什么 |
|---|---|---|
| **1 数据归谁管？** | 数据在别的 composable / context 里 → 不加 | 数据不在自己手里，守卫拦不住也不该拦。`CreateLedgerDialog`（#1897）字段全来自 `useImportWizardContext()`，纯展示组件 |
| **2 有草稿 / 自动保存吗？** | 有 `persist` / localStorage / draft → 不加 | 丢了能恢复，守卫是多余的打断。`EaccountManualPanel` 的 `useEaccountImport` 有 `draft` ×21 / `persist` ×5 |
| **3 关闭路径是显式的吗？** | 只有显式「取消 / 保存」→ 不加 | 静默丢失才需要拦。`RoadCardEditor` 无「点外部收起」，用户点的是有字的按钮，天然知道会丢 |

**反过来，三问都不命中就必须加**——`EditAccountDialog`（#1896）就是这样：数据自己管、
无草稿、13 个字段且弹窗可点遮罩关闭。更糟的是它**自己写了一份 `editFormSnapshot` 比较却只用来
禁用保存按钮**，没有任何人读它，于是「改了费率配置点关闭」全程静默丢弃。

> **判据是「数据归谁管」，不是「有没有守卫」。** 同一份 `AccountFormFields` 的三个宿主，
> 两个需要守卫、一个不需要——差别在数据归属，不在代码长相。

### 二、守门要分两层，组件层抓不到「宿主没接线」

`#1891` 那一页整块漏了守卫，但三个表单组件**本身都没问题**——问题是**没人读它们的 `isDirty`**。
组件层守门（断言 `isFormDirtyJson` 语义、断言组件用了共享 helper）**对此完全无能为力**，
因为出问题的不是组件，是宿主有没有把 `isDirty` 接进守卫。

所以新增「未保存」类守门时，**必须同时覆盖两层**：

- **组件层**：脏基线语义（`baseline === null` 视为不脏）、用共享 helper 不手写快照比较；
- **接线层**：宿主必须调 `useUnsavedChangesGuard`，且脏状态要真的读到了子组件的 `isDirty`
  （只断言 `isDirty` 存在不够——它可能像 `EditAccountDialog` 那样只被用来禁用按钮）。

接线层的断言要按**复用关系**枚举，而不是按文件：`AccountFormFields` 的三个宿主、
快速录入的三个表单，都要在名单里；名单扩到新成员时守门要一起扩。

### 二之二、弹窗类：只调 composable 不够，四路要各自接上（2026-10-06 踩过）

`useUnsavedChangesGuard` 内部的 `onBeforeRouteLeave` **只覆盖「路由离开」**那一路。
弹窗还有两路，必须调用方自己接：

| 路 | 谁接 | 不接的后果 |
|---|---|---|
| 路由离开 | composable 内部自动 | — |
| **关闭按钮 / ESC / 点遮罩** | 调用方挂 `:before-close="onBeforeClose"` | **点 × 直接关掉，数据静默丢失** |
| **底部「取消」等程序化 close** | 调用方包 `requestClose(close)` | 同上（程序化 close 走不到 `before-close`） |

#### 最容易犯的错：把「关闭时复位基线」当成拦截

`#1898` 就是这么错的，原话写在 PR 里：

> 「底部「取消」是程序化 `emit('update:visible', false)`，走不到 `before-close`，
> 但 `fillOnOpen(false)` 已在关闭时复位，两条路都覆盖到。」

**`fillOnOpen(false)` 跑在 `watch(props.visible)` 里——弹窗已经关了之后才复位基线。**
它的作用是「让**之后**的离开不再弹确认」，**阻止不了这次关闭**。把它当拦截手段，
结果就是：用户改了字段点 ×，弹窗直接关、数据没了，而 composable 内部那条路根本没被触发。

修法（`#1901` 补的）：`:before-close="onBeforeClose"` + 底部按钮
`@click="requestClose(() => emit('update:visible', false))"`。

#### 判别口诀

**「这个操作会让弹窗关掉吗？」** —— 会，就必须在**关闭之前**问。
在关闭之后执行的任何复位、清理、重置，都不是拦截。

#### 抽屉里的二级弹窗必须 `append-to-body`（2026-12-02 踩过）

抽屉为了让二级弹窗「只剩一层遮罩」，会给 `.recon-detail__body` 挂
`.recon-detail--dimmed`（`opacity: .3`）。**`opacity` 不是继承属性，但沿祖先链相乘**——
留在那个容器里的 `el-dialog` 会**连同自己的遮罩**被合成到 30%：面板半透明，底下的队列与
抽屉文字透上来。`getComputedStyle(弹窗).opacity` 恒为 1，看代码「属性都对」，只有真机截图
或沿祖先链相乘才见 0.3，所以它不可能靠审查拦住。

- **抽屉内渲染的 `<el-dialog>` 必须带 `append-to-body`**（判据 `scripts/guard_nested_dialog_teleport.py`；
  源 2026-12-02「补记这笔税」半透明弹窗）：判据扫 `reconcile-workbench` 里从 `ReconQueueDetail`
  按模板渲染**可达**的组件（两跳以上也跟）；页面层弹窗（如 `ReconBatchDialog`）不在抽屉身体里，
  不判但计数随输出打印。

### 三、守门通过 ≠ 守门有效：必须用探针自检

新写/改判据后，**跑一次绿不算数**。要临时注入一次回退，确认守门真的会红：

```powershell
# 临时把修复删掉 → 确认该条用例 not ok → 还原 → 确认恢复全绿
python - <<'PY'
import pathlib, subprocess
F = "frontend/src/views/asset/ledgers/components/EditAccountDialog.vue"
orig = pathlib.Path(F).read_text(encoding="utf-8")
pathlib.Path(F).write_text(orig.replace("markSaved();", "", 1), encoding="utf-8", newline="")
r = subprocess.run(["node", "--test", "scripts/tests/unsaved_guard_baseline.test.js"],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
print("CAUGHT" if any(l.startswith("not ok") for l in r.stdout.splitlines()) else "MISSED（守门失效）")
pathlib.Path(F).write_text(orig, encoding="utf-8", newline="")
PY
```

今天的两次真实拦截：#1891 那一版判据按**缩进**截取函数体，被 `CreateAccountDialog.handleCreate`
里第 98 行闭的是 `if (!name.trim())` 假失败；另一版用 `/set\s*\(/` 匹配不到对象方法的
`set: (v) => {}`（`set` 与 `(` 之间有冒号）。**判据自己先崩了两次**——所以判据写好后
必须在**真实代码**上跑，且要有一次回退验证。

### 三之二、判据必须有「失败态」：拿不到输入 ≠ 输入为空（2026-10-13，源 CNB #171）

上一节治的是「判据**写错方向**」（探针一插就发现它没红）。这一节治的是**更隐蔽的一类**：
判据方向没错、探针也拦得住，但它**没有失败态**——输入拿不到时，退化成一个看起来正常的结论。

真实事故：CNB 侧的「镜像卡状态回流」脚本用 `state=all` 拉 GitHub issue 来判断
「GitHub 已关、CNB 还开着」。匿名限额 60 次/时/IP 被同流水线的建卡 job 先耗尽 ⇒ 403 ⇒
函数 `break` 返回**空映射** ⇒ 调用方 `if not todo: print('✅ 无状态漂移，两侧已对齐')`。

**一张 issue 都没拉到，输出「已对齐」。** 它带 `|| true` 收尾，连红灯都没有——
于是这张网**从上线起一直绿、一直没干活**，所有人都以为它在织。

- **判据的失败语义必须显式**：拿不全 ⇒ 说「拿不全」，并**以非 0 退出**，
  **不得**退化成一个看起来正常的结论。修复后拿不全时打印
  「数据不完整，本次结论不可信」并返回 1——**这才是正确的红**。
- **「不会误标」不等于「结论可信」**：原代码注释写「少拉只是少标记、不会误标」——
  对**误标**是对的（逐张跳过而非猜），但它没意识到另一面：**少拉到 0 时结论完全反了**。
  写「降级是安全的」之前，先问一句「降到 0 会怎样」。
- **别用 `|| true` 吞掉判据的失败态**：收尾阶段不拦构建是对的（建卡才是主任务），
  但要把退出码**回显**出来（`rc=$?; [ $rc -ne 0 ] && echo '⚠️ …'`），否则失败态就地消失。
- 同类气味：`except: return []` / `if not data: continue` / `if not rows: print('无异常')`。
  **看到「空 ⇒ 正常」的等价，先问它区分不区分「空」和「没拿到」。**

### 三之三、探针咬不住的分支，往往在做假装的工作（2026-10-13，源 CNB #171）

**写完探针别只看「CAUGHT 数够不够」，还要看「有没有哪条 MISSED」。** MISSED 通常不是
探针写歪了，而是**被测代码里有一段死代码**——它看起来在兜底，其实条件恒真/恒假。

实测（口径改为「自动关」那一轮）：`run()` 里写着

```python
need_close = auto_close and card['cnb_state'] != 'closed'
```

看起来是「不重复关已关闭的卡」的兜底。但 `plan()` 只交出漂移卡，而
`state_drift()` 的定义已经排除「两侧都关」⇒ **该条件恒真**。改掉它，一个测试都不会红
（S5 探针 MISSED 就是这么发现的）。

- **处置是删掉它，不是给它补测试**：补一条「恒真条件的测试」等于把假的工作固化下来。
  真正承担幂等职责的是 `plan()`，就把契约**钉在 `plan()`**（`test_plan_永不交出已关闭的卡`）。
- **自查**：某条探针 MISSED 时，先问「改这段到底改没改变行为」——没改变 ⇒ 它是死代码。

### 三之四、切口径时，先问「存量数据按新口径该怎么办」（2026-10-13，源 CNB #171）

口径变更**只改代码是一半的活**。旧口径已经产出过的事实，必须被新口径**收编**——
否则系统会分裂成「新数据按新规矩、老数据按老规矩」两套真相，而这通常正是这次变更
要消灭的形态。

实测：镜像卡状态回流从「标记不关」改为「自动关」时，旧口径已产出 **13 张**
「评论已发过、卡还开着」的存量卡。若只改代码，它们会**永远漂着**——口径改了、
不一致还在，只是换了个说法。故 `run()` 里把两条判据**分开**：

| 动作 | 判据 |
|---|---|
| 发评论 | 幂等键（同一事实只发一次） |
| **关闭卡片** | **与评论无关**——漂移卡就该关（含存量卡） |

推而广之：改判据/改状态机/改命名规范时，都要单独答一句
**「按旧规则已经产生的数据，会被新规则重新处理一遍吗？」**

### 三之五、引用报错时看时态：**「那一刻找不到」≠「现在还没有」**（2026-10-14，源 CNB #269）

三之二是「**空 ≠ 没拿到**」（假绿）。这一条是它的镜像，同样常见、同样贵：
**拿一条历史构建的报错，断言此刻的事实**（假红）。

真实事故：`认领同步` 合并后的 `push` 构建（`10:10:37`）报 `GetFileContent: not found`，
我引用它写下「那个密钥文件**还没建**」。而用户 **4 分钟后**（`10:14`）就建好了——
截图里文件赫然在目。**报错没骗人**（它描述的是 `10:10` 那一刻），骗人的是**时态**：
把一个**时间点的事实**当成了**持续状态**。

- **引用构建/日志报错必须带构建号与时刻**，并自问：
  **「这条报错的观测时间，和我下结论的时间，差了多少？期间有没有人改过被引用的东西？」**
- **读不到的东西，不得断言其内容**（在 / 不在 / 是什么）。密钥仓库对本仓 API / token
  **一律 403 / Repository Not Found**（三种口径实测），所以「它在不在」是**用户那边的事实** ——
  正确的话是「我读不到，待你确认」，而不是「它不存在」。
- **链式推断要停在第一跳**：「读不到」的成因可能是「不在 / 名字不对 / 权限不对 / 分支不对」，
  把它**收敛成「不在」是猜**。
- **别拿跑错的构建当证据**：`cnb build get-build-logs` 的 `event` 字段分清作业类型 ——
  `issue.comment@npc`（NPC 回复触发的镜像作业）**不跑** `$` 段的 push 作业，
  拿它说「某推送作业还没绿」是张冠李戴。

推导与实测命令见 `docs/dev/github-cnb-mirror.md` §16.10。

### 三之六、**同一事实问两次，然后取第二次**：静默翻转结论的那一类（2026-10-18，源 CNB #573）

`machine_branch.py` 的演练路径这么写：

```python
code, _, _ = _git(['merge-tree', '--write-tree', base, merge])      # ① 取退出码
if code == 1:
    _, out, _ = _git(['merge-tree', '--write-tree', base, merge])   # ② 再跑一遍取输出
```

读起来毫无问题——「先看有没有冲突，有的话把冲突文件列出来」。**但它问了两次。**
只要 ② 的输出（或它对返回值的解包）与 ① 对不上，冲突清单就**恒为空**，
于是「有冲突」与「无冲突」打印的是同一句 **「✅ 无冲突，两侧内容可合。」**

- **失败形态是静默且更响亮的**：判据错的时候，报告给出的结论不但不消失，反而更像结论。
  这次是「每小时红一次、每次都说两边无冲突」，而根因（推不上去）被另一行日志盖住。
- **判据**：`python scripts/guard_ask_git_once.py`（并入 `ci.yml` 的 `scripts_test`，阻断）。
  同一函数内同一个 `_git` **参数形状**出现两次、且第二遍丢掉退出码 ⇒ 红。
  回归网 `scripts/tests/test_ask_git_once_guard.py` 里最重的一条拿 `origin/dev` 上
  **修复前的真实代码**喂守卫，确认它真会红（守卫绿 ≠ 守卫有效）。
- **写「自己回退验证」时也要小心同款**：为了确认守门咬得住，我用脚本把 bug 重新注入再跑测试；
  **第一次我把守卫里那句 `if not conflicts:` 本身删掉了**，于是「读不懂就报不可信」的保护一起没了，
  用例红在一个我没预期的地方。**探针是在改生产代码，不是在改测试数据**——改完要看它红
  *在哪一条*、*因为什么*，而不是只看「红了」。

> 推而广之：**任何「先探测、再执行、再读第二次结果」的结构都要问一句「两次之间变了会怎样」。**
> 能一次调用同时拿码与输出，就别分两次问。

### 四、正则/字符串类判据的两个常见错

- **按缩进截取函数体会截错**：`async function f() { if (x) { … } … }` 里第一个 `\n  }` 闭的是
  `if` 不是函数。要**数花括号配对**（`extractAsyncFunctionBody` 那段）。
- **先 `stripComments` 再匹配**：文档里写「旧写法是 `ref("")`」会被当成代码，仓库里
  `unsaved_guard_baseline.test.js` 的注释已经明说「今天已被咬第三次」。

### 五、扫描优先于抽查

一轮扫 18 个候选，最后只有 1 个是真问题（#1896）。**抽查会漏掉同型漏点**——
#1845 / #1883 / #1884 三轮都在修组件内部语义，而 #1891 那一页始终漏着，因为三轮都没扫过宿主。
机械化扫一遍的成本是几分钟，漏一个的代价是一整轮返工。

判定「不需要修」时，**把三问的答案写进卡或守门注释**，否则下一个人看到「没守卫」就会去补。
`#1897` 就是反面教材：建卡时只看到「在向导内、没守卫」，没查数据归属，卡建错了又关掉。

---

## 依赖复用与 Worktree 规范

> 多 worktree 并行开发时，每个 worktree 重复 `pnpm install` / `pdm install` 既耗时又占盘。本节规定复用策略，所有 AI / 开发者开新 worktree 后**必须**按此执行。

### 主仓库只跑 dev server，不在其中切分支（强制，2026-09-11）

- **主仓库 `D:\codes\fundmate` 常驻 `dev`，只用于运行 dev server。一切代码改动都在独立 worktree 里做**
  （`git worktree add ../<repo>-<issue#> -b <type>/<issue#>-<slug> origin/dev`），改完走 PR 合入 `dev`；
  主工作区**始终不切分支、不 stash、不被 pull 覆盖**。CLI 的 cwd 可以是主仓库（读操作、`gh`、`git log`
  之类都无所谓），但只要要**改文件**，就换到 worktree。
- **禁止在主仓库执行会改写工作区的命令**：`git checkout <分支>` / `git switch` / `git stash pop|apply` /
  `git reset --hard` / 有本地改动时的 `git pull` 等。确需切换分支时**先停掉 dev server**。
  **同样禁止**（2026-10-05 补充，见下节）：`git add` / `git commit` / `git checkout -- <file>` /
  `git restore` / `git rebase` / `git reset --soft` / `Remove-Item` / `rm`。
  判据不是命令名，而是**是否改写主仓库工作区或 `.git` 状态**——`git add` 只是写 index，
  但它让主仓库进入「有本地改动」状态，从此 `git checkout dev` 开始报
  "local changes would be overwritten"，把主仓库锁死。
- **为什么**（#1421 事故复盘，2026-09-11 实测）：主仓库跑着 Vite 时切分支，git 是**逐个文件**改写工作区的——
  它先 unlink 了 `frontend/build/dep-drift-guard.ts`，而仍然 import 它的 `frontend/build/plugins.ts`
  尚未被改写；Vite 监听着「配置依赖」的变化，立刻重载配置 bundle，重新读到的仍是新版 `plugins.ts`，于是报
  `Could not resolve "./dep-drift-guard"` → `server restart failed`。dev server 与磁盘状态随即错位，
  而报错指向一个「明明存在」的文件，极易被误判成代码缺陷。**这是工作流问题，不是代码缺陷。**
- 同理：跑着 dev server 的工作区不要被 `git worktree remove`、外部脚本或编辑器插件批量改写文件。
- **机械拦截层（2026-12-26）**：上述约束此前只写在文档里，Agent 不读或不遵守时拦不住。现由项目级
  `.workbuddy/settings.json` 的 `PreToolUse` hook 调 `scripts/guard_main_worktree.mjs`，在工具执行前
  阻断任何改写主仓工作区的 `Edit`/`Write`/Shell/`git` 写命令，并**直接给出原因、AGENTS.md 出处、
  三步正确做法与解锁条件**（不让被拦者自行排查）。**放行**：`git fetch` / `git pull` /
  `git ls-remote` 等远端同步与只读查询、`git worktree add`、`gh`、所有 worktree 内改动、
  主仓 `.workbuddy/` 与忽略产物目录。用户明确授权在主仓破例清理时，须先物理备份，再设
  `FUNDMATE_MAIN_WRITE_UNLOCK=1` 与 `FUNDMATE_MAIN_WRITE_BACKUP=<备份目录>` 后重试。
  回归网 `scripts/tests/guard_main_worktree.test.js`（含变异探针）挂在 CI `scripts_test`。

### 抢救主仓库里的未提交改动（强制，2026-10-05）

> 上一节的条文假设主仓库工作区是**干净**的。现实是主仓库里常会躺着别的人 / 前序会话的
> 未提交工作——可能是 detached HEAD 上做了一半的活，也可能是「dev 分支切不过去」的原因。
> **这类场景最容易让人在主仓库里「顺手救一下」，那正是上一条禁止的事。**

- **正确姿势（三步，主仓库零改动）**：

  ```powershell
  # ① 只读导出，把「未提交改动」变成一个文件
  git diff > D:\codes\_bk\work.patch

  # ② git worktree add 是**唯一**允许在主仓库执行的命令（纯元数据，不碰工作区）
  git worktree add D:\codes\fm-<issue#> -b <type>/<issue#>-<slug> origin/dev

  # ③ 在新 worktree 里重放并验证
  cd D:\codes\fm-<issue#>
  git apply D:\codes\_bk\work.patch
  ```

- **禁止在主仓库「救」**：不建分支、不 `add`、不 `commit`、不 `checkout --`、不 `rebase`。
  哪怕「只是导出一下」「只是建个分支」也不行——主仓库一旦进入有本地改动的状态，
  就同时挡住了别人和后续的 `checkout dev`。
- **为什么要开新 worktree 而不是原地救**（2026-10-05 实测复盘）：
  - 原地救会**改写主仓库 HEAD**（detached → 自分支），并发会话一旦同时操作同一个 `.git`，
    双方互相覆盖，`.git/refs/remotes/` 被清空、reflog 归零这类元数据损坏随之而来；
  - 原地救**必然 rebase**，而 rebase 撞上 dev 已前进的同名改动就会冲突，
    逼你逐处重新核对——本该 10 分钟的抢救拖成两轮返工，还差点把工作判成冗余而丢弃；
  - 抢救时最危险的判断是「这份改动 dev 上已经有了，丢掉吧」。
    在 worktree 里对着最新 `origin/dev` 核对，判错的后果只是**不提交**；
    在主仓库原地判错，删掉就**不可逆**。
- **抢救前先备份**：动任何文件之前，把 `git diff` 与工作区里那些**未跟踪**文件
  （`git status --porcelain` 里的 `??`）一并复制到仓库外。
  未跟踪文件在 diff 里不存在，而它们往往是这次工作的**主体**。

### 原理（为什么不能"直接复用主仓库依赖"）

- pnpm / PDM 均使用**全局 content-addressable store/cache** 去重：包体只下载一次（pnpm 默认 `%LOCALAPPDATA%\pnpm\store`；PDM 默认 `~/.cache/pdm`）。
- 各 worktree 内的 `node_modules` / `.venv` 不是副本，而是**符号链接 / junction 指回全局 store**，磁盘占用极小（仅链接层，非包本体）。
- **硬约束**：Node 模块解析要求 `node_modules` 必须位于工作树自身目录内（相对 `import`、`.bin`、`pnpm` 虚拟仓库 `.pnpm` 均依赖此位置），故不能把新 worktree 的 `node_modules` 直接指向主仓库，否则 `import` 失败。重复 `install` 的本质是"重建链接结构"，不是"重新下载安装"（数十秒属建链接，非重装）。

### 标准流程（开新 worktree 后）

1. **先比对锁文件一致性**：运行以下命令确认锁文件未变。

   ```powershell
   git diff <base-branch> -- frontend/pnpm-lock.yaml frontend/package.json backend/pyproject.toml
   ```

2. **锁文件一致**（同一条 dev 分支派生，最常见）→ 用目录联结（junction）复用主 worktree 的依赖，零下载、秒级、零额外磁盘：

   ```powershell
   # 前端：删掉新 worktree 自带（或空的）node_modules，挂接主仓库那份
   Remove-Item "D:\codes\<new-worktree>\frontend\node_modules" -Recurse -Force -ErrorAction SilentlyContinue
   cmd /c mklink /J "D:\codes\<new-worktree>\frontend\node_modules" "D:\codes\fundmate\frontend\node_modules"
   ```

   - junction 不需要管理员权限；主 worktree 的 `node_modules` 须保持稳定（不要在其中改动依赖）。
   - **仅前端 `node_modules` 可 junction**：它装的是第三方依赖、不含本仓源码，多 worktree 共享安全。

4. **后端 `.venv` 禁止 junction 复用**（2026-08-30 实测踩坑）：PDM 以 **editable 方式**把 `app` 包装进 venv，
   `.pth` 里写的是**创建该 venv 时的绝对源码路径**。junction 复用主 worktree 的 `.venv` 后，
   在新 worktree 执行 `import app.core.constants` 仍会解析到**主 worktree** 的源码。实测症状：

   - `ImportError: cannot import name 'ValuationMode' from 'app.core.constants'
     (D:\codes\fundmate\backend\app\core\constants.py)` —— 新写的代码明明在，却导入不到；
   - 主 worktree 分支落后于 dev 时，还会连带报 `ModuleNotFoundError: No module named 'app.core.config'`
     一类「文件明明在却找不到」的假象（那些是 dev 上才有的新模块）。

   正确做法：新 worktree 里**独立安装**（走 PDM 全局缓存，是建链接不是重新下载，约 1~2 分钟）：

   ```powershell
   cd <new-worktree>/backend && pdm install -G dev
   pdm run python -c "import app.core.constants as c; print(c.__file__)"   # 必须指向当前 worktree
   ```

   **自检铁律**：装完必须打印 `app` 模块路径确认指向**当前 worktree**，否则测试跑的是别人的代码，
   而失败信息会指向错误的方向。

   **风险提示：pdm 2.26 走 uv 后端时有副作用（2026-09-11 实测）**。`pdm install` 会用临时文件
   `backend/pyproject.toml.<随机后缀>` 重写 `pyproject.toml` 再 rename 覆盖，并额外生成 `uv.lock`。
   两个后果：

   - **不要在 install 执行期间删除或移动那个临时文件**：rename 会因源文件缺失报 `FileNotFoundError`，
     结果是 `pyproject.toml` 直接从工作区**消失**。连带伤害很隐蔽——`ruff` 读不到
     `[tool.ruff.format] quote-style = "single"` 就退回默认双引号，一次 `ruff format` 能把整文件
     单引号改成双引号，diff 从数行膨胀到数百行（先查行尾会白费功夫）。
     丢失后用 `git checkout -- backend/pyproject.toml` 恢复，重跑 format 即收敛。
   - **若该次 install 报错**（如 `pywin32` 拒绝访问），产出的 `.venv` 是**不完整**的（典型症状
     `No module named 'pluggy'`），不要在此基础上跑测试。应急可借主 worktree 的 `.venv`，
     但须把 cwd 设为本 worktree 的 `backend/`，并先打印 `app.__file__` 确认指向正确。

3. **锁文件不一致**（某分支升级了依赖）→ 禁止 junction，走正规安装：

   ```powershell
   cd <new-worktree>/frontend && pnpm install --offline
   cd <new-worktree>/backend && pdm install
   ```

### 风险闸门

- 仅当锁文件逐字节一致才可 junction；一旦某 worktree 的 `package.json` / `pnpm-lock.yaml` / `pyproject.toml` 与主仓库不同，复用旧 `node_modules` 会**版本错配**导致诡异运行时错误。此时必须走第 3 步。
- 同一时刻只在一个 worktree 跑 `pnpm install` / `pdm install`，避免两 worktree 同时改写共享 store 的链接层。

### 本机依赖源配置（#2031，2026-10-11）

- **仓库不再声明依赖源**：`backend/pyproject.toml` 不含 `[[tool.pdm.source]]`（#1628 时代写死阿里云的做法已废除）——CI 不声明源即天然走官方 PyPI（海外 runner 快），`ci.yml` 里的「改写工作区文件切源」步骤已删除。
- **本机（国内）声明机器级源**，只配一次、与仓库文件解耦：

  ```powershell
  pdm config pypi.url https://mirrors.aliyun.com/pypi/simple/   # 本机默认（快）
  pdm config pypi.url https://pypi.org/simple/                  # 一键切官方（镜像滞后时用）
  ```

- **镜像滞后时**（索引列出版本、对应文件 URL 却 404，如 2026-10-10 的 `python-dotenv 1.2.3` / `mcp 2.0.0`）：先 `pdm config pypi.url https://pypi.org/simple/` 再装，装完**无需还原任何仓库文件**（机器级配置不进 `git status`）；想切回阿里云再跑一次第一条命令即可。
- 实测记录（PDM 2.26.8，空项目坏地址探针，2026-10-11）：无项目源时 **user 级 `pypi.url` 生效**、**`PDM_PYPI_URL` 环境变量同样生效**（指向 `127.0.0.1:9` 均 ConnectError）；`pdm.lock` 只记文件名+哈希、**不记录 index URL**，删源声明无需重锁。
- **临时改共享配置的纪律不变**：为让本地跑通而对**共享 / 版本化配置**（`pyproject.toml`、`pnpm-lock.yaml`、`uv.lock`、`tsconfig.json` …）的任何临时改写，**必须放进 `try/finally`、装完立刻还原**，并紧接着用 `git status --porcelain` 自证只剩预期改动：

  ```powershell
  try { <临时改配置> ; pdm sync -G dev }
  finally { git -C <worktree> checkout -- backend/pyproject.toml
            git -C <worktree> status --porcelain -- backend/pyproject.toml }
  ```

- **禁止**：把临时改动留在工作区「等会儿再还原」。#2029 修复过程中曾临时改源且顺序反了，让用户在 `git status` 里看见源被换掉、一度误判为「仓库配置回归」——配置类改动只要出现在 `git status` 里，就会消耗掉别人对仓库的信任。**装依赖卡住想换源时，正确的做法是 `pdm config`（机器级），不是改 pyproject.toml。**

---

## 文档站与落地页

- **文档站**：根目录执行 `pnpm run docs:dev` / `docs:build`。
- **内部备忘**：一律放 `docs/working-notes/`（全局屏蔽），文件名必须英文 kebab-case + 日期后缀，如 `deployment-2026-08-04.md`，正文标题可用中文。新增备忘须同步登记进 `working-notes/README.md` 索引表。
- **落地页**：已移交主站仓库 `duoduobei-web`（`duoduobei.com`），本仓**不再构建落地页**——四条 `build:landing/about/story/pages` 脚本与 `scripts/build-landing.mjs` 均已移除。根 `vercel.json` 现指向**应用站**（`frontend/` 构建 → `frontend/dist` + SPA 回退），Cloudflare Pages 侧见根 `wrangler.toml`，详见 `docs/ops/deployment.md` §3。
- **Markdown lint**：`pnpm run docs:lint-md`（**只读报告**，不改文件）。确实需要自动修复时显式跑 `pnpm run docs:lint-md:fix`（带 `-f`），但必须先看 `git diff` 再提交——`lint-md@0.2.0` 的 fixer 对**缩进代码块**有非幂等 bug：它把缩进代码块首行当成围栏行，每跑一轮就往行尾追加一个 `plain`，与内容无关（`npm install foo` 这类普通行同样中招），永不收敛。另注：CI workflows 目前**未接入** markdown lint，仅本地执行（此前文档里「CI 用 npx lint-md docs」的说法已不准确）。

---

## 核心约束

### API 契约

- 错误统一信封：`{data, message, error_code}`（**三字段**，`error_code` 取 `ErrorCode` 的 int，见 `conventions.md` §2.4；守卫 `scripts/guard_error_envelope.py`）。
- API-First 契约冻结，禁止私改字段、状态码、分页结构。
- 端点一律尾斜杠（**例外**：`/api/health` 与 `/api/temperature/{overview,history,multi,crowding-history}` 无尾斜杠，前端按此调用，勿“修复”；例外清单以 `scripts/check_api_conventions.py` 的 `NO_TRAILING_SLASH_ALLOWLIST` 为准）。
- 全量端点清单见 `docs/spec/api.md` 的自动段（`scripts/check_api_conventions.py --write` 生成，改路由后须重跑）。

### 金额与精度

- 金额：整数分（×100）。
- 份额：最小单位（份×10000）。
- 净值：`DECIMAL(18,6)`。
- 换算必须走 `app/core/money.py` 的 `Money`（`yuan_to_cents`/`shares_to_min_unit`），业务代码禁止直接乘除 float。
- **前端价格 / 净值的位数一律走 `@/utils/pricePrecision`**，展示与录入是两个轴，别互相顶替：展示侧（基金 / ETF / 货币基金 4 位、可转债 3 位、其余 2 位）组件用 `:precision="pricePrecision(assetType)"`，echarts 轴标签 / tooltip / 标注这类非组件出口用 `formatPrice(v, assetType)`；录入侧（股票 2 位、可转债·ETF 3 位、净值 4 位、未知 4 位）用 `priceInputMeta(assetType)` 的 `precision` + `step`。禁止各处手写 `.toFixed(n)`，也禁止给价格语义的 `el-input-number` 写死 `:precision`——展示侧曾因只有表格类组件遵守而让走势图 y 轴只剩 1 位（净值 4.8124 显示成 4.8）；录入侧写死 2 位则更贵，`el-input-number` 的 precision 是**边输边四舍五入**，可转债 116.036 一进框就变 116.04、金额跟着算错且没有提示（#3120）。判据：`scripts/guard_price_precision.mjs`（展示存量冻结为基线、录入零基线，两个出口都只拦新增）。

### 资产正负

- 用户录入正数，后端按大类自动转换（资产正 / 负债负）。
- 接口统一输出 `signed_amount` 为唯一计算字段，前端禁止二次运算正负。
- **净资产一律取 `/api/summary/` 的 `net_assets_cny` 直出，页面层禁止现算**（#119 / #2883，判据 `scripts/guard_net_assets_source.py`）：不许写
  `totalAssets - totalLiabilities` 这类「总资产 − 总负债」。后端 `net_worth` 当前就等于这个差，
  两条路径现值相同，但口径一旦纳入不可估值资产调整 / 汇率折算 / 取整策略，页面层减法不经过任何
  契约测试、也不会跟着变；同一指标两条来源，后人改口径必然只改一处。对照范式
  `frontend/src/views/welcome/components/WelcomeAssetBoard.vue`（`props.summary?.net_assets_cny`）。
  守卫扫 `frontend/src` 全量（R1 命名族 + R2 词根族）；注释举例与「两值分别作占比分母」放行，
  回归网含真实文件回退探针。

### 持仓与资产

- 可交易持仓（股票/基金/ETF/可转债）入 `positions` 表。
- 投顾组合（`portfolio`）入 `positions` 表，且 **`valuation_mode` 必须为 `balance`**（D70 / #2740；判据：`scripts/guard_portfolio_balance_mode.py`），
  因为组合没有份额也没有净值，落成默认的 `nav` 模式会让市值恒为 0，而页面照常渲染一张「持仓 0 元」的卡。
  写入侧 `process_buy_or_deposit` 显式拒绝非 balance，`manager` / `index` 仍不进 `positions`。
- 静态资产（现金/房产等）入 `assets` 表。

### 数据分级与登录门禁

- 身份认证与家庭核心账本经 Supabase 云端权威 + 本地 SQLite 缓存（RLS 兜底，须用户授权，可一键关闭）。
- `user_preferences` 等按 `user_id` 私有。
- **探市（`/explore`、`/api/temperature/*`）与 `health` 免登录**，其余功能需登录（后端白名单 + 前端 `requiresAuth` 双轨一致）。
- 抓取合规：仅允许公开市场数据（基金净值 / 市场情绪），**严禁**用户券商持仓的自动登录 / 爬取 / 同步。

### 授权与可见性

- **本仓库当前公开可见（public），但不是开源软件**：自有代码适用根 `LICENSE` = **PolyForm Noncommercial 1.0.0**（SPDX：`PolyForm-Noncommercial-1.0.0`），**禁止任何商业使用**；商业使用须另行取得书面授权。
- **禁止把仓库描述为「开源」**：代码注释、文档、提交信息、PR / issue 描述、包元数据里一律不得出现「开源」「open source」「免费商用」等表述；需要指代时用「公开可见 / source-available（非商业许可）」。
- **不得把 public / private 状态写死为规则前提**：可见状态可随时变更（含切回 private），而**授权不随可见性变化**——公开只代表可见、不构成使用许可，切回私有也不会放宽授权。凡结论依赖于当前可见性的，须写成**带条件的判断**，不得写成永久事实。
- **第三方署名不可删**：`frontend/LICENSE` 是上游模板 [pure-admin](https://github.com/pure-admin) 的 MIT 声明，必须保留；本项目自有代码不因该文件而适用 MIT。
- 对外授权口径以 `README.md`「授权与使用限制」与根 `LICENSE` 为准。

### 注释与文档

- 代码在必要处加注释讲“为什么”。
- 样式/设计类改动必须同步 `frontend/design.md` / `design.dark.md`。
- 注释过期须自主更新，注释用中文。

### 字体与字符集（MiSans 子集）

- **入库子集的字符集目标是 GBK 汉字全集（20,902），不是 GB2312 一级**。GB2312 二级的
  3008 字按**笔画**排序，装的全是姓氏 / 人名 / 地名用字（亓、仉、芮、覃、邬、睢…），
  恰好是**用户昵称 / 自选备注 / 账户名 / 导入文件名**每天碰到的那一批——它不是低频长尾。
  用户举的「犇 喆 堃 赟 燚 彧 玊」七字连二级都不在（属 GBK 扩展区），只补二级交不了差。
- `docs/design/font-design.md` §5.2 里「生僻字回退系统字体，属可接受长尾」**这句已作废**，
  修改该文档时一并修正；现行口径以本节与 `backend/scripts/subset_misans.py` 的 docstring 为准。
- 判据：`scripts/guard_font_glyph_coverage.py`（GB2312 一级必须 100%、GBK ≥ 98%，
  并入 `ci.yml` 的 `scripts_test`）。改字表后**必须重生成 4 个字重产物**——只改脚本不改
  产物，守卫照样红，因为产物才是浏览器真正加载的东西。
- 母本路径写死在本机（`D:\MiSans\MiSans\woff2`），CI 跑不出字来 ⇒ **子集产物是
  「本机生成、入库提交」**。任何人改字表都得先在 Windows 上备好母本，这条不是疏漏
  而是现状，改之前请先看脚本 docstring。
- **不要手写 woff2 / cmap 二进制解析**：首版守卫自研 format 4 解析，在 `idRangeOffset`
  段算错偏移、把 3823 个码位读成 2667 个，且**不抛异常**——输出照样"成功"、数字全假
  （同「缓存被当成判据」一族）。解字体交给 `fontTools`，守卫只负责判据。
- 回退栈 `--font-cjk-list`（`frontend/src/style/colors.css`）按平台排全
  `PingFang SC` / `Microsoft YaHei` / `Noto Sans CJK SC`。少一个就掉到 `system-ui`
  默认字形，与 MiSans 混排是肉眼可见的两种字（目前靠 review 看，无机器判据：
  按字体名做白名单只能拦「删字」，拦不住「换成一个同样存在的坏字体」）。
- **体积是伴生账，不许默默合并**：字表扩到 GBK 后单字重约 2.8 MB（实测 ~150 B/字），
  首屏 preload 的 400 直接翻数倍。真要压回去得靠 `cn-font-split` 分片
  （`font-design.md` §11.2），那是独立工程量，不在补字这一张卡里做。

### 东方财富 WAF 与 akshare

- 已由 `core/requests_patch.py` 全局修复（`impersonate chrome`），**不要**靠加 UA/Referer 头硬修。
- akshare 已设 `request_interval=3`、`use_thread=False`。
- pypinyin 重型依赖（3.2MB 词典）必须保持延迟导入（见 `fund_detail_enrich_job.py`）。

### 温度计基线数据

- `backend/app/services/thermometer/data/all_pb.csv`（全 A 中位 PB 历史）**必须入库，禁止删除、禁止 `.gitignore`**。
- pre-commit 守卫 `scripts/guard_all_pb.py` 会在行数骤降（< 1000）时拒绝提交，禁止 `--no-verify` 绕过。

### 提交前检查

- 后端：`pytest` 全量单进程通过。
- 前端：`vue-tsc` 零错误（需手动运行，因 husky 未安装）。
- 前端 E2E：**不是每次提交都要跑**，但改动**路由守卫 / 布局 / permission store / 侧边栏**时
  必须跑 `pnpm test:e2e`（`ci.yml` 只做静态检查；E2E 由 `e2e.yml` 每夜或手动触发）。

---

## 数据域架构（双引擎硬规则）

**背景**：项目正从单 SQLite 演进为 **Turso（市场域）+ Supabase（用户域）+ Neon（灾备，延后）**。**默认单库**：本地未显式配置独立 user 库时，user 域与 market 域共用同一本地 SQLite（既有数据零迁移）；显式配 `DEV_USER_DATABASE_URL` / `SUPABASE_DATABASE_URL` 才拆双库。权威事实标准见 `docs/dev/db-data-domain.md` §9。

### 语义定义

- **市场域（`market`）**：公开、读多写少、随时间无限膨胀的数据（净值、行情、温度、指数、基金基础资料、基金管理人、系统同步审计）。开发期用本地 `invest.db`，生产用 Turso。
- **用户域（`user`）**：含 `family_id`/`user_id` 的用户私有数据（账户、持仓、交易、组合、自选关系、家庭、用户、销售机构、用户操作审计）。开发期默认与 market 同库（显式设 `DEV_USER_DATABASE_URL` 才独立），生产用 Supabase。

### 强制规则

1. **数据域归属以 `app/core/db_factory.DATA_DOMAIN_REGISTRY` 中央注册表为准**（表名 → `market`/`user`），新增表必须先登记注册表，未登记会被启动校验拦截；模型文件**不声明**域属性（原「模型声明 `__data_domain__` 类属性」条文作废——实现从未采用该机制，2026-08-24 修正，归属清单见 `docs/dev/db-data-domain.md`）。
2. **跨域零外键、零 SQL join**：两域独立引擎，无法 SQL JOIN。关联只存冗余业务键（如 `fund_code`）。
3. **跨域读取只允许“应用层两步法”**：先取键列表，再用 `in_` 批量去另一域取数据。集中到统一 service，禁止各 service 手写 N+1。
4. **归属决策树**：
   - 含 `user_id`/`family_id` → `user` 域；
   - 被 `user` 域表外键引用的小体积名录（如销售机构）→ `user` 域；
   - 被 `market` 域表外键引用（基金管理人）→ `market` 域；
   - 公开、读多写少、无限膨胀 → `market` 域。
5. **`init_db` 按域分别 `create_all`**，启动断言声明域与实际建库一致，不一致直接 fail。
6. **会话入口只有 `market_session()` 和 `user_session()`**，禁止混用。
7. **单库/双库统一可用（默认单库）**：未显式配置独立 user 库（`DEV_USER_DATABASE_URL` / `SUPABASE_DATABASE_URL`）时，user 域与 market 域同库；显式配置才拆，业务代码零改动。
8. **Neon 灾备仅替换连接串**，业务代码不变；但 auth 需单独处理（延后）。

---

## 数据策略（按需存、禁止全量堆砌）

> 权威细则：`docs/spec/data-strategy.md`；决策依据：`docs/spec/decisions.md` D21（2026-09-10）；上位规范：`conventions.md` §16.2。
> 本节是**流程闸门**：新增数据实体不通过准入检查，PR 不得合入。

### 第一原则

**数据策略由产品场景驱动，不由工程完整性驱动。** 记账软件的核心价值是「算得准」（L1 用户数据 + L2 派生计算）；参考展示类（L3，如基金公司 / 经理 / 全称 / 指数估值）与关联关系类（L4，如 ETF↔联接、A/C 份额）数据**按需取 + 缓存 + 可降级 `—`**，缺了不影响产品可用性。**「工程上重要」不等于「产品上重要」。**

> 教训来源：项目早已有 `conventions.md` §16.2「禁止过度工程」，但该节只约束**代码**，从未约束**数据**——「按需开发」被读成「不写多余代码」而非「不存多余数据」，导致本地库 1.22 GB，`funds` 26,938 行中用户实际触达仅 117 只（0.43%）。

### 数据准入四问（强制，写进 PR 描述）

新增 **表 / 列 / job / 抓取目标池** 时，必须逐条回答：

1. **谁在用？**（具体到功能 / 接口 / 界面元素，不接受「以后可能用到」）
2. **什么场景用？**（用户在什么操作路径下看到它）
3. **缺了会怎样？**（降级影响是否可接受——可接受即不必存）
4. **成本多大？**（新增存储量 / 外部请求数 / 限流风险）

**前三问答不出具体答案 → 判定为伪需求，禁止开发。** 回答与结论须留痕在 PR 描述或对应 issue 评论中，不得只在口头讨论。

### 硬约束

1. **新列必须当场指定读者**——API 序列化字段 / 计算输入 / 界面展示三者之一；禁止「先存着，以后可能有用」。新列的预期填充率与写者须在 PR 中说明。
2. **新表必须有读路径**——只写不读的表禁止建立（反面先例：已删除的 `fund_management_companies`）。
3. **抓取目标池必须显式**——只能来自用户触达范围（`positions ∪ watchlist`，经 `orchestrator.resolve_targets()`）或代码内明确配置的核心池常量。**禁止 `targets if targets else 全库` 这类静默退化**（反例 `fund_manager_job.py:37`）；空 targets 的正确语义是「跳过」。
4. **`__full__` 使用有前提**——仅当该 job 单次调用**不产生逐条外部请求**时可用全量；逐只抓取类 job 一律按目标池限量，且须设批量上限与节流。
5. **job 名称 / docstring 必须与行为一致**——禁止「名为全量、实为只增不改」这类契约谎报。
6. **请求路径禁止全表扫描**——接口 / 页面渲染路径中禁止无条件 `db.query(Model).all()`；跨域读走 `services/common/cross_domain.py` 两步法。
7. **同一实体只能有一张可写表，每个字段只有一个 job 有写权**（沿用既有防漂移原则）。
8. **孤儿表 / 死列不得私自删除**（`conventions.md` §16.3）——发现后登记 `docs/spec/tech-debt.md` 并报用户拍板；库内游离于 `DATA_DOMAIN_REGISTRY` 之外的表须登记或清理，不得长期沉默。
9. **验收口径纪律**——issue 验收标准不得未经第 1~3 问验证就写「全库覆盖率 ≥X%」；参考展示类数据优先采用「用户触达口径」。
10. **新增表仍须先登记 `core/db_factory.DATA_DOMAIN_REGISTRY`**（见「数据域架构」硬规则 §1）——数据策略准入与数据域登记并行，不可互相替代。

---

## 双端协作（CNB ↔ GitHub）

> **CNB 侧只读**：`cnb.cool/duoduobei/fundmate` 是 `imoyao/fundmate` 的镜像仓，不做 PR 流程。
> 讨论与状态变更都回 GitHub；CNB 的 issue/评论由流水线单向镜像过来（只增不覆盖、不同步关闭态）。
> 本节是 CNB 侧踩过的坑，**每条都是实测撞出来的**，不是风格建议。

### 引用编号必须挂源：GitHub 的 issue / PR 一律写完整链接

**CNB 的正文与评论里，裸 `#123` 一律被解析成本仓库（CNB）的编号并渲染成链接。** 于是：

- 写「见 GitHub 的 #2050」→ 点进去落到 `cnb.cool/.../-/issues/2050`，**本站根本没这张卡**（用户 2026-10-11 实测撞到）；<!-- cross-repo-ref-allow -->
- 更隐蔽的是**同号撞车**：CNB 侧确实存在同号卡时链接能打开、但打开的是**另一张卡**。
  双端编号是**两个独立空间**，「点得开却是错的」比 404 更难发现。

**规则**：提到 GitHub 的 issue / PR，编号必须挂源，三选一。

| 写法 | 例 | 说明 |
|---|---|---|
| **完整链接（首选）** | `https://github.com/imoyao/fundmate/issues/2050` | 跨仓一律用这个 |
| 限定形态 | `GitHub #2050` / `GH #2050` / `imoyao/fundmate#2050` | 短，但读者已知在说哪一侧 |
| 行内代码 | `` `#2050` `` | 仅限「上下文已明确指 GitHub」的正文 |

**反例**：`见 GitHub 的 #2050` / `另见 #1996` / `PR #1757 已合并`（在讲 GitHub 侧 PR 时）。
后者在 CNB 上点开是 CNB 的 #1757，**换一侧看编号，完全不相干**。

- **裸 `#N` 只留给本仓（CNB）自己**的编号，例如「里程碑 #14」这类 CNB 概念。
- 机器兜底：`scripts/guard_cross_repo_refs.mjs`（并入 CI 的 `scripts_test` job，即 `gate` 的 needs）。
  逐行扫，命中「行里在说 GitHub、行里还有没挂源的裸 `#N`」即报红；行尾加 `cross-repo-ref-allow` 可豁免
  （仅限讲机制本身、代码里的正则、反例清单三类）。回归网与 **6 个证伪探针**见
  `scripts/tests/guard_cross_repo_refs.test.js`。
- **存量取「行级冻结基线 + 只管新增」**（`scripts/guard_cross_repo_refs.baseline.mjs`）：
  上线时全仓 89 处命中（历史文档、上游项目名 `pytest #3221`、`Project #3` 等，多为误报形态），
  一次改完会把修复摊成 90 处无关 diff。基线键是 **`文件|行指纹` 而非文件名**——按文件名冻会
  让「已脏文件里新增的裸引用」跟着蒙混过关。改到某行时顺手挂源，行文本一变指纹即失效、该行转红；
  守卫会列出已失效条目催删档，避免基线长成「永远豁免」的垃圾桶。重新生成：`--freeze`。
- **边界**：判据是**行级**的（同一文件里 CNB 编号与 GitHub 编号混排时，只会有问题的那些行红），
  因此「一句不带任何 GitHub 词的『另见 #999』」是它的**已知假阴性**<!-- cross-repo-ref-allow -->——脚本尾部会打印
  「裸露高发文件」提示人工复核，那部分是**报告不是判据**。

### 分支 Hygiene 与自动合入机制（2026-10-15，#450）

> 背景：#450 系列 4 个 PR 并行造轮子、基于陈旧 dev 开出，合并时冲突爆炸且过不了质量门禁。
> 以下约定+自动化用于**从机制上消灭「分支又旧又冲突又过不了门禁」这个反复现象**，而非逐个 PR 救火。

**分支纪律（所有 AI / agent / CNB 分支必须遵守）**：

1. **必须基于最新 `dev` 开出**：开分支前先 `git fetch origin dev` 并 `git rebase origin/dev`，禁止基于数周前的旧 base。这正是「落后 51 提交」巨无霸分支的根因。
2. **单目标**：一个分支只做一件事，禁止把无关的前端路由 / 后端视图 / 文档改动打包进来。
3. **不重复治理脚本**：`scripts/bridge/`、`scripts/check_*.py`、`.cnb.yml`、`AGENTS.md` 是全局共享文件，多分支同时改会互相污染基线。**确需改这些文件时，先查是否已有 open PR 在改（见下方重叠守卫），优先接力而非另开一份**。

**三层自动机制（已在 `.github/workflows/` 落地）**：

| 层 | 工作流 | 作用 |
|---|---|---|
| ① 自动变基（保新） | `pr-auto-rebase.yml` | PR 有新推送 / 每日定时时，把分支 rebase 到最新 `dev` 并 `--force-with-lease` 推送。冲突即 abort 并留言，绝不半成品强推。 |
| ② 绿灯自动合并 | `pr-auto-merge.yml` | PR 挂 `automerge` 标签且 base=`dev` 时，门禁「质量门禁汇总」转绿即自动合入。**保护一直开着（质量不丢），合是自动的**，不再需人工点合或临时放松保护。 |
| ③ 重叠守卫 | `pr-overlap-guard.yml` | PR 打开/同步时，若与其他 open PR 触碰同一批治理文件，提前评论预警，让人先协调。 |

**控制标签**：

- `automerge`：贴到 base=`dev` 的 PR 上即启用 ② 自动合并（opt-in，防误合）。
- `no-bot-rebase`：贴到 PR 上即禁用 ① 自动变基（人工接管时用）。

> 唯一无法由系统代劳的，仍是「写出能过 CI 的代码」。三层机制把「救火旧分支」的人工动作降到只剩这一件。

#### ⚠️ ② 自动合并必须用**用户 PAT**，且触发器不得用 `pull_request_target`（#2799）

**合并归因 = 启用 auto-merge 的那个凭据；归因决定后续事件是否被投递。**
GitHub 规则：除 `workflow_dispatch` / `repository_dispatch` 外，**GITHUB_TOKEN 触发的事件
不创建 workflow run**。native auto-merge 是「排队 → 门禁转绿后由 GitHub 执行合并」，
**合并时携带的是最后启用 auto-merge 的那个凭据的归因**——用 GITHUB_TOKEN 启用出来的合并，
其 `pull_request: closed` 与 `push` 事件**全部被抑制**。

2026-11-01 实测（PR #2797，本仓史上第一次 native auto-merge 合并）：

| 合并归因 | `pull_request: closed` | `push` 到 dev | 后果 |
|---|---|---|---|
| `github-actions`（GITHUB_TOKEN） | 不产生 run | 不产生 run | issue 不自动关闭；乱码守卫 / lockfile 守卫被静默跳过 |
| `imoyao`（用户凭据） | 产生 run | 产生 run | 正常 |

**门禁本身照常 success（`质量门禁汇总` 是绿的），但门禁下游的守卫在这条路径上是哑的**
——这正是「假绿」最典型的形态。外部独立实证（ebi-agent-chat-relay，2026-09-22，16 次合并
1:1 相关无例外）同结论："A merge attributed to GITHUB_TOKEN fires no push or pull_request
event. A merge attributed to a real user does."

##### ⚠️ 还有**第二层根因**：触发器一旦写成 `pull_request_target`，上面这些修复**根本不会被执行**

2025-12-08 生效的平台行为变更（官方 changelog「Actions pull_request_target and
environment branch protections changes」）原文：

> The `pull_request_target` event now always uses the default branch for workflow source
> and reference: The workflow file and checkout commit will always be taken from the
> repository's **default branch, regardless of the pull request's base branch**.

本仓默认分支是 `main`，而功能 PR 一律 base=`dev`。⇒ 走 `pull_request_target` 时，
**跑的是 `main` 上那份定义**（本仓 `main` 落后 `dev` 数百个提交）⇒
**「在 dev 上改了 workflow」这件事对这条路径完全不可见**：改了什么、守卫加在哪、
PAT 换成没有，跑的都还是 `main` 上那份旧的。

2026-11-01 实测（PR #2801，PR 的 base=dev 且 dev 上已含新版定义）：新版那行
`启用 auto-merge 的凭据身份：$actor` 的 echo **没有出现在日志里**，
取而代之的是 `main` 旧版逐字一致的文案 ⇒ 实证「定义来自默认分支」，而非 base 分支。

| 触发器 | workflow 定义来源 | dev 上的改动何时生效 |
|---|---|---|
| `pull_request_target` | **默认分支 `main`** | ❌ 永远不生效 |
| `pull_request` | **merge commit**（dev tip + PR head） | ✅ 立刻生效 |

`pull_request` 事件对**同仓分支**的 PR 同样有写权限与 secrets（官方文档：fork 才受限），
本仓所有功能分支都在本仓内 ⇒ **不损失任何能力**。

**因此**：

1. `pr-auto-merge.yml` 用 secret **`AUTO_MERGE_PAT`**（用户 PAT），**不得**改回
   `secrets.GITHUB_TOKEN`，**也不得**写成 `AUTO_MERGE_PAT || secrets.GITHUB_TOKEN`
   ——后者在 PAT 缺失时静默退化 ⇒ 假绿原样装回来。PAT 缺失必须**显式失败**。
2. **触发器用 `pull_request`，不得用 `pull_request_target`**（理由见上）。换成
   `pull_request` 后必须**显式跳过 fork PR**：fork 拿不到 secrets，不跳过就会把
   「fork 没有 secret」误报成「仓库没配 PAT」而误红。
   另两条边界：本工作流**不 checkout PR 代码**（只用 `gh` 调 API ⇒ 无 pwn request 面）、
   同仓 PR 才继续（`head.repo.full_name == github.repository`）。
3. 守卫 `scripts/guard_auto_merge_user_attribution.py`（并入 `ci.yml` 的 `scripts_test`，阻断）
   把这两条一起钉住；回归网 `scripts/tests/test_auto_merge_user_attribution.py`
   （**13 个变异探针**，含「触发器改回 `pull_request_target`」「删掉 fork 跳过分支」等）。
4. **PAT 是人工配置的 secret，Actions 里不会自动有**：
   `Settings → Secrets and variables → Actions → New repository secret → AUTO_MERGE_PAT`，
   值为用户 PAT（权限够用即可：`contents:write` + `pull-requests:write`）。
   配好后 `gh secret list` 应能看到它。**没配 ⇒ ② 自动合并这一步会红**（这是有意的，
   不能让它静默退化）。
5. 仓库里另 4 处 `secrets.GH_PAT || secrets.GITHUB_TOKEN`（`claim-sync.yml` /
   `cnb-github-backfill.yml` / `bridge-*.yml`）与本条**无关**：那是 CNB 侧凭据的既有惯例，
   仓库 Actions secrets 里**并没有** `GH_PAT`，那几处一直在走 GITHUB_TOKEN 回落。
   刻意不共用名字，避免动到它们的推送归因。
6. **本仓另有 6 个工作流曾用 `pull_request_target`**（`dependabot-auto-merge` /
   `dependabot-lockfile-regen` / `issue-claim-sync` / `pr-auto-rebase` /
   `pr-four-questions-guard` / `pr-overlap-guard`）⇒ **它们同样只跑 `main` 上的定义**。
   已由 `#2803` 处置：其中 4 个迁到 `pull_request`，2 个（依赖 bot 触发的）**合法保留**
   `pull_request_target`（见下一节）。守卫
   `scripts/guard_workflow_definition_source.py`（并入 `ci.yml` 的 `scripts_test`，阻断）
   把这条钉住，回归网 `scripts/tests/test_workflow_definition_source.py`（23 个用例）。

#### ⚠️ ③ 依赖 bot 触发的路径**不能**迁 `pull_request`（#2803）

上一节说「`pull_request` 对同仓分支的 PR 同样有写权限与 secrets」——**这句话对
Dependabot 不成立**。GitHub 官方文档原文：

> Workflows triggered by Dependabot pull requests are treated as though they are from a
> forked repository, and are also subject to these restrictions.
> The `GITHUB_TOKEN` has read-only permissions in pull requests from forked repositories.

⇒ **Dependabot 的 PR 即使 head 仓库就是本仓**（实测 `#2645`–`#2649` 的 head_repo
都是 `imoyao/fundmate`），在 `pull_request` 事件下 token 仍是**只读**、secrets 也不注入
⇒ 这类工作流里的 `git push` / `gh pr merge --auto` **必然失败**（`#578` 同族事故）。

> **「head 仓库相同」≠「权限相同」。** Dependabot 被平台特殊对待。
> 这是「迁移前先查文档」而不是「迁移后跑一下看」才能发现的——迁过去 CI 全绿，
> 真正跑起来才炸。

因此本仓这 2 个工作流**合法保留** `pull_request_target`：

| 工作流 | 它要做什么 | 为什么离不开 `pull_request_target` |
|---|---|---|
| `dependabot-auto-merge.yml` | `gh pr merge --auto` 合并依赖 PR | `pull_request` 下 token 只读 ⇒ 合并失败 |
| `dependabot-lockfile-regen.yml` | `git push` 把重生成的锁推回 dependabot 分支 | 同上 |

**代价（明确接受）**：它们的定义仍锁在默认分支 `main` 上，dev 上的改动要等
`dev → main` 发版才生效（实测该文件在 main 与 dev 上曾差 227 行 ⇒ **撞锁形态在 main 侧
无法自动修复**）。这是「`schedule` / `pull_request_target` 类漂移只能随发版解决」的一个
实例——`schedule` 事件没有替代的定义来源选项，只能等同步。

守卫 `scripts/guard_workflow_definition_source.py` 对这两个**显式豁免**
（`_PRT_EXEMPT`），且豁免项必须同时在 `_GUARD_WORKFLOWS` 清单里（这样它的 checkout
仍受「必须显式 `ref: dev`」约束）——**豁免清单本身也被守卫**，防止它变成藏污纳垢的地方。

#### ⚠️ ④ 迁到 `pull_request` 后，**checkout 必须显式写 `ref: dev`**

`pull_request_target` 下 `actions/checkout` 默认检出 **base 分支**（受信）；
`pull_request` 下默认检出 **merge commit（含 PR 代码）**。

⇒ 迁移时若忘了补 `ref`，等于给 PR 作者一个「改掉自己的守卫」的入口：
把 `guard_pr_four_questions.mjs` 的判据改成恒真、把 `pr-overlap-guard.yml` 的
`GOV_GLOB` 改空——**改的是守卫自己**。本仓这次有 3 个工作流的 checkout 原本没写 ref
（`issue-claim-sync` / `pr-four-questions-guard` / `pr-overlap-guard`），迁移时都补上了。

**例外**：`ci.yml` / `docker-build.yml` / `ai-review.yml` 这类 **CI 工作流检出 PR 代码是
职责所在**（CI 就是用来测 PR 的代码的），要求它们写 `ref: dev` 反而会让 CI 测错东西。
⇒ 守卫的判据用**显式清单**区分这两类，不靠猜。

#### ⚠️ ⑤ 迁到 `pull_request` 后，`concurrency.group` 必须加**过渡期后缀**

这是迁移里**最容易漏、且失败形态最阴**的一处：漏了它，CI 不会报错，
只会看到「守卫明明是绿的，却被静默取消了」。

**机制**：迁到 `pull_request` 后，**过渡期内新旧两版会同时被触发**——
`main` 上的旧版（`pull_request_target`）与 `dev` 上的新版（`pull_request`）。
若两者的 `concurrency.group` **算出的名字相同**，就落进同一个组 ⇒
**`cancel-in-progress: true` 的一方会把另一方取消**。

实测（PR `#2807`，2026-11-01）：

```
pull_request_target（main 旧版，cancel-in-progress: true）→ success
pull_request       （dev 新版）                          → cancelled
```

⇒ 新版那条挂在 PR head 上的 check 被取消 ⇒ GitHub 把 cancelled 记成
**check 失败** ⇒ PR 假红。而且这个红**不是「守卫判定不通过」**，
是「守卫压根没跑完」——看日志会以为是守卫逻辑有问题，去查错方向。

> ⚠️ **只把新版改成 `cancel-in-progress: false` 是不够的**（这是本次实测撞到的）。
> **取消是「发起取消的那一方」的行为**——旧版是 `true`，它取消新版；
> 新版自己设成 `false` 也拦不住（实测：改了 `false` 之后新版仍被 cancelled）。
> **唯一可靠的修法是让两者的 group 名不同。**

**修法**：新版 group 名加**过渡期后缀**（本仓约定：含 `-pr-`），
让过渡期新旧两组并存、互不取消。发版后 `main` 上的旧版被替换 ⇒
两边 group 名一致 ⇒ 自然恢复单一序列 ⇒ **发版后不需要回改**。

本仓 `main` 旧版的实际形态（2026-11-01 逐个核过）：

| 工作流 | `main` 旧版 | 故障形态 |
|---|---|---|
| `pr-four-questions-guard` | group `pr-four-questions-guard-<n>`，`cancel-in-progress: true` | **会取消新版**（实测命中） |
| `issue-claim-sync` | group `claim-in-progress-<n>`，`cancel-in-progress: false` | 不取消，但同组排队 |
| `pr-overlap-guard` | **无 concurrency** | 无互斥；但新旧各跑一次 ⇒ 可能重复评论 |
| `pr-auto-rebase` | **无 concurrency** | 无互斥；但新旧各跑一次 ⇒ 可能重复 force-push |
| `pr-auto-merge` | **无 concurrency** | 无互斥；但新旧各跑一次 ⇒ 可能重复尝试合并 |

⇒ 前两个已加后缀（`pr-four-questions-guard-pr-<n>` / `claim-in-progress-pr-<n>`）。
后三个**没有 group 可改** ⇒ 过渡期副作用会重复（重复评论 / 重复 force-push），
**这不是 group 名能解决的**（后缀只能分开新版彼此，不能让旧版消失），
只能等发版自然消失——已作为「过渡期已知残留」记在 `#2803`。

> 守卫判据 4 盯的是**group 名是否与旧版撞车**，不是 `cancel-in-progress` 的取值：
> 撞车了才需要后缀；不撞车时 `cancel-in-progress: true` 是正常的去重语义。
> 判据同时覆盖 YAML 的字符串简写（`concurrency: 名字`），
> 否则那种写法会被**静默放行**——那正是守卫最危险的失败模式。

### 「永久记忆」存在哪、什么时候读

NPC 没有跨会话记忆，**每一次开工都是新进程**。所谓「记住」= 写进**版本控制的仓库文本**，
靠「开工必读」而不是靠记忆生效：

| 载体 | 读者 | 何时读 |
|---|---|---|
| 根 `AGENTS.md`（本节所在） | 所有人 / AI | **每次任务开始** |
| `docs/spec/decisions.md` | 需要决策依据时 | 动规范 / 架构前 |
| `docs/spec/conventions.md` | 冻结区，不可擅改 | 改契约 / 数据模型前 |
| `docs/dev/*.md` | 专项作业 | 做对应作业时 |
| `scripts/guard_*.py\|mjs` | CI | 每次 PR |

所以**想让 AI 长期遵守某条规则，唯一有效的做法就是把它写进 `AGENTS.md`**
（或对应 spec），并尽量配一条机器守卫——只写在评论里的话，下一个会话就没了。

### 规则的生命周期：**写进 AGENTS.md 不等于会被执行**（2026-10-16）

> 用户的质疑值得记下来：「我们写进 AGENTS.md 里面的文档，我感觉好像其他的 Agent 有时候
> 并不遵守，导致我们发生了这种规则的漂移。」这句话是对的，而且**有数**。

#### 现状（实测普查，2026-10-16）

`AGENTS.md` 里 91 条硬约束条目（列表项 / 表格行 / 引用行 + 「强制 / 必须 / 禁止 /
不得 / 一律 / 只能 / 严禁」），其中**只有 3 条挂了机器判据**，其余 88 条只靠「读到的人
愿意遵守」。所以「AI 不遵守」**不是偶发**，而是当前设计的**必然结果**：没有判据的规则，
只能靠当事人当场的自觉。

同一轮普查里更贵的一类：**写了守卫，却没接进会拦住合并的地方**——它比「没有守卫」
更像已治理，因为所有人（包括 AI）都以为有人在拦。

#### 判据机械化：`scripts/guard_rule_registry.py`

把「这条规矩归谁管」变成一张可校验的登记表（`RULE_REGISTRY`），逐条写清四件事：

| 字段 | 含义 |
|---|---|
| `rule` | 它对应哪条规矩 |
| `runner` | 靠谁跑：`ci`（可拦合并）/ `both`（本地钩子 + CI 兜底，最常见）/ `pre-commit`（只本地）/ `cnb` / `ci_only`（两者都是**观测，不拦人**） |
| `tests` | 回归网在哪（守卫要自带一条具备红灯语义的用例） |
| `covered` | **已知不覆盖**什么（写「无」也算一次思考） |

四条硬判据（任一不满足即红，并入 `ci.yml` 的 `scripts_test`，阻断合并）：

1. `AGENTS.md` 里用反引号挂的脚本必须都登记（且文件存在）；
2. 登记的 `runner` 必须与**实际执行点**一致——`ci.yml` 里找不到就红；登记成
   `pre-commit` 而 `ci.yml` 里也有一份同样红（归属没人说得清，等于没人管）；
3. 挂在 `commit-msg` / `pre-push` 这类**`git commit` 时不跑**的钩子上，必须另有一处
   CI 兜底（`guard-mojibake-commit-msg` 的兜底就是 `mojibake_guard` job）；
4. 本文件里没有判据的硬约束条目数不得超过 `PURE_RULE_BUDGET`（现值 88）。

它的计数口径与边界（**只减不增**、以及为什么不追求「把 91 条都挂上判据」）
写在 `scripts/guard_rule_registry.py` 的 `PURE_RULE_BUDGET` 注释与下方「明确不做的事」里。

#### 明确不做的事（别把预算读成 KPI）

- **不追求「把 91 条都挂上判据」**：像「删除前先读内容」「不要武断执行」这类规矩，
  本质上只能由人判断。硬凑判据只会造出一堆假绿。
- **不把预算当成 KPI 往下压**：预算的唯一作用是「不许悄悄变多」。
  哪天某条规矩真的被机器化了，顺手调低它即可；为降数字而写的守卫一定是假绿。
- **不做中文语义分类**：首版按「行内有情态词」筛出 168 条，其中三成是叙述规则本身的
  句子（如本节的「唯一有效的做法就是写进本文件」）。判据宁可窄，**数错等于钉错**。
- **登记表不替代 review**：它只保证「这条规矩有一个真的在跑的判据」，判据够不够严，
  仍要人看。

#### 给「别的 Agent」的可执行口径

你要新增 / 修改一条规矩时，按这个顺序：

1. 能用脚本判吗？能 ⇒ 写 `scripts/guard_*.py`，登记进 `RULE_REGISTRY`，接进 `ci.yml`
   （并入已有 job，**不新增 job**，避免动 `gate.needs`）；
2. 不能 ⇒ 写进 `AGENTS.md` 的硬约束，并**同步调低/说明**为什么它只能靠自觉；
3. 两边都不做、只想「提醒一下」⇒ 那它不是规则，是建议。别写成「必须」。

判据边界（`guard_rule_registry.py` 只判「登记 / 归属 / 生命周期 / 预算」四件事，
不判规则内容对不对）与回归网见 `scripts/tests/test_rule_registry_guard.py`（含 4 个
变异探针，其中 2 个是 MISSED 后改写出来的——见文件内注释）。

### 什么能到 GitHub、什么不能（一张表说清，2026-10-14 / 源 CNB #172）  <!-- cross-repo-ref-allow -->

用户 2026-10-14 问「只对 CNB 生效的改动会不会永远留在 CNB」。**按类型分，答案不同**：

| 类型 | 能到 GitHub | 走哪条路 |
|---|---|---|
| 代码改动（含 CNB 侧改的脚本、`.cnb.yml`） | **能** | `dev` 分支的 `push:` 段；功能分支走 `"**/!(main|dev)"` 段 |
| issue / 评论（镜**像**卡上的） | **能** | `cnb-github-backfill.yml` 每日拉取 |
| **CNB 本地卡上的讨论** | **按需能** | 需人工触发 `local_card_promote.py` 推广（见上） |
| `main` 分支 | **只出不进** | 只由 GitHub 的发版 PR（`dev → main`）推进；CNB 不推 `main` |

一句话：**代码双向流动、issue 单向可回流（有边界）、本地卡的结论需要人工开闸**。
把「有出口」读成「会自己同步」是最容易犯的误读。

**功能分支上的新卡当天可见**（D56）：`.cnb.yml` 的 `$` 段挂了一段 `push:`，
任何分支的 push 都跑一轮**幂等**建卡 + 状态回流——补的是「有人在 `feat/*` 上开卡、
却永远扫不到」这个缺口（原作业只挂 `main` 的 cron）。两个作业都幂等，故重复跑无副作用。

### Issue 分诊与派活：判据机械化，合入永远是人（D58，源 CNB #564）  <!-- cross-repo-ref-allow -->

> 📍 用户 2026-10-18 拍板四件事（先回流已关的 → 分诊/打标签/写评论 → 派活每轮 3 张、
> 每天两轮 → 合入不打 automerge，人工验证后合并）。本节把这四条写成可执行判据。

**为什么先做回流而不是先派活**：实测 2026-10-18，CNB 侧 open 卡 **198 张**，其中
约 **197 张**的 GitHub 原卡早已关闭——看板脏的时候，任何「扫全部 open 卡」的作业读到的
都是假库存。**脏看板上做出的判断不值钱**，所以顺序不能反。

#### 一、回流（`scripts/bridge/mirror_state_sync.py`）

- 判据是**单向**的：GitHub 已关 + CNB 还开 ⇒ 回流并关闭（B 口径，CNB `#171` 拍板）；
- **镜像卡不能只靠状态文件识别**：状态文件是缓存，只在建卡成功的路径写入。实测
  **48 张** `GitHub 同步` 卡不在里面，它们永远进不了 `plan()`——一条永远不执行的代码
  被读成「已经对齐」（与 CNB `#450` 的 224 张重复卡同因）。现改为**缓存优先、卡面正文兜底**；
- 认不出 GitHub 编号的卡**不静默跳过**：open 的逐张列出来，已关的只计数。

#### 二、分诊（`scripts/triage/issue_triage.py`）

一卡一次，产出**固定枚举**，只贴标签 + 写一条评论，**绝不改代码**：

| 字段 | 取值 | 判据（全机械，不调 LLM） |
|---|---|---|
| `kind` | `stale` | 归档标签 / 正文写着「不再做 / 已被替代」 |
| | `tracker` | 引用了 **≥2 张其他卡** / 标题含「系列」/ 卡面整段加粗（议题式写法） |
| | `decision` | 卡面**明写**「需拍板 / 待决策」 |
| | `task` | 有可逐条对照的验收标准（checkbox / 「验收」小标题） |
| | `discuss` | 以上都不是 —— **先讨论清楚范围，别动手** |
| `size` | `S`/`M`/`L` | S = 卡面自述「单点 / 一处 / typo」；L = 引用多卡或正文超 4000 字 |
| `risk` | `low`/`medium`/`high` | high = 卡面出现钱 / 契约 / 数据域 / 守卫文件名 |
| `next` | `close`/`archive`/`product_gate`/`dispatch_npc`/`human_review` | 见下 |

- **判据顺序有意义**：过时 > 系列卡 > 需决策 > 可执行/讨论。顺序变了结论就变。
- **镜像溯源块不参与判据**（`strip_mirror_header`）：它是建卡脚本写的模板，内含
  `AGENTS.md` / `scripts/bridge/…`，不切掉会让 10+ 张无关的卡一起判成 high（实测踩过）。
- 结论变了（指纹变）或标签被摘掉才重新写；同结论不刷屏。

#### 三、派活闸门（`dispatch_rejects`，不掺感觉）

四问**全过**才允许交给 NPC 自动推进：`kind=task` + `size` ∈ **准入档** + `risk=low` + 卡面不出现
`money.py` / `db_factory.py` / `conventions.md` / `AGENTS.md` / `.cnb.yml` / `scripts/guard_*` /
`migrations/`。**改文案 / 改视觉另有一条**：要同步 `design.md`，属于产品口径 ⇒ 一律转人工。

**规模档是参数，不是判据里的字面量**（2026-10-18 用户拍板放开，判据见 `test_issue_triage.py`）：

| 档 | 含义 | 谁决定 |
|---|---|---|
| 默认 `('S',)` | 只有「卡面自述改一处」的卡可派 | 代码默认值；改宽它等于偷偷放宽判据，`test_default_stays_strict` 会红 |
| `.cnb.yml` 传 `--sizes S/M` | `M` 也进候场 | **用户 2026-10-18 明确放开**（见下） |
| `L` | 永不随仓放开 | 几乎只意味着「正文超长 = 一件事写不清」，派 AI 去做等于替人补写范围；要派得由人在卡面写清验收标准 |

**为什么放开 M**：实测 198 张卡可派 **0** 张，而「低风险 + 有验收」的 17 张**全部卡在 M**——
按原标准，派活吞吐恒为 0，而「每轮 3 张」的额度从未被用上过。用户的原话是
「放开这个限制」——**放开的是准入资格，不是同时能跑的量**：额度仍 3 张/轮，
风险面 / 护栏文件 / 产品口径三条**一条没松**，PR 仍要人 review。

⚠️ 两条踩过的坑，都由回归网钉住：

- **准入档名要取 `size_of()` 真会返回的值**（`S`/`M`/`L`）。首版写成 `('S','SM')`，
  而判据比较的是 `'M'` ⇒ **一张都没多派**，看板上却表现为「已放开、可派仍是 0」。
  这是「放宽 ≠ 生效」型的假信号，与 #171 同族。
- **被闸门挡掉 ≠ 被额度挡掉**，分开报（`🚧 另有 N 张被派活闸门挡下（非额度）`）。
  混在一起时，「可派 0」读起来像「没有活」，而这 17 张正是被同一个条件挡着的活。

#### 四、额度与合入（用户拍板，别再问第二遍）

- **分诊写入**与**派活件数**是**两条上限**，不许合并：分诊只贴标签写评论、无副作用
  （默认每轮 50 张）；派活要开分支写码、每张 PR 都要人 review（**每轮 ≤3 张、每天 ≤2 轮**）。
  合并成一个数的话，130+ 张待分诊的卡要跑三周，期间看板一直是脏的。
- 被额度挡掉的卡要**报出来**（`⏸️ 另有 N 张因额度未处理`），不许冒充「已分诊完」
  ——这条由 `test_issue_triage.py` 的额度用例钉住（见下方护栏）。
- **不贴 `automerge`**。绿灯 ≠ 审查通过：`.ai-review-deep.yaml` 在 `upstream_unavailable`
  时把判定 job 判成 skipped（不是 pass），门禁分不清「通过」与「没跑」。**合入永远是人**。

#### 五、护栏

- **挂上 cron**（2026-10-18）：此前 `issue_triage.py` 只在本地手工跑过，于是「可派 0」
  只出现在一次性终端输出里。现挂在 **`dev`** 的 `crontab: 0 18 * * *` 里、
  **排在「状态回流」之后**（先关掉 GitHub 已关的卡，再对剩下的贴结论，
  否则会去给一张马上要关的卡写标签），`--apply --sizes S/M --batch 3`，退出码回声不吞（#171）。
- 回归网 `scripts/tests/test_issue_triage.py`（46 条，含 **4 个变异探针**：模板当判据 /
  规模检查被删 / 准入档被硬写 / 两条额度混一），并入 `ci.yml` 的 `scripts_test` job，
  **不新增 job**（不新增就不必动 `gate.needs`）；
- 守卫登记在 `guard_rule_registry.py` 的 `RULE_REGISTRY`；
- 写 GitHub（标签 / 评论）仍只走 `claim_detect.py` / `mirror_correction.py`，**本脚本不写 GitHub**
  ——双端写入的闸门不重开第二份。

### 认领同步：两边不要同时改同一张卡（D57，源 CNB #179）  <!-- cross-repo-ref-allow -->

> 📍 这一节回答的是：「我们在 CNB 上修某张卡，GitHub 那边怎么知道？应该有一套约束。」

**先把问题说准**：这不是「同步」（同一事实的两份副本对齐），是**「一件工作被两边同时领走」**。
实测已发生一次，就在这张卡自己身上——CNB 的 PR #180 与 PR #181 是同一张卡（CNB #179）的
**两套并行解法**，base 都是 `dev`、改同一批文件，冲突要人工逐处消解（`724e5add`）。

#### 「实时」的诚实口径

用户要的是「**实时感知，不能靠每小时拉或推**」。这个诉求被**事件拓扑**挡住，
不是「还没做」而是**结构上做不到**：

| 方向 | 通不通 | 结论 |
|---|---|---|
| GitHub 事件 → **叫醒** CNB 流水线 | ❌ 没装 GitHub App、无 webhook 中继 | CNB **收不到**「GitHub 有人动了那张卡」 |
| GitHub Actions → 读 CNB | ✅ `GITHUB_TOKEN` 注入；CNB 公开仓匿名也可读 | **这条通** |
| CNB 构建 → 写 GitHub | ✅ 走插件任务 + Secret `imports` | **有能力**（见上方纠错） |

**故把方向掰过来：自己那一侧的事件由自己订阅。** 没有任何一方在轮询对方：

| 方向 | 谁驱动 | 延迟 |
|---|---|---|
| GitHub 有人动手 → CNB 镜像卡评论区 | `.github/workflows/claim-sync.yml`（订 `issues` / `pull_request` 事件） | **秒级** |
| CNB 有人动手 → GitHub 原卡挂 `CNB 处理中` | `.cnb.yml` 的 `$` 段 `push`（`claim_detect.py`） | 分钟级（跟着 push 走） |

#### 认领判据：只看事实，不看声明

- CNB 侧有 **open PR** 且其引用这张卡（**只信标题里的编号**，见下）+ CNB 镜像卡 **open**
  + 它是**镜像卡而非本地卡**（本地卡不进 GitHub，D52）；
- **刻意不看** assignee（意图不是事实）与「评论里有人说在改」（那句话下次就不算数了）。

#### ⚠️ 从 PR 里认卡号：**只信标题**（实测推翻的初版）

初版收正文裸 `#N`，在 5 个真实 PR 上逐行核对后，**抽出的 7 个裸号里 4 个是别的东西**：
``PR #210``（**PR** 编号）、``#1403`` / ``#2034``（**GitHub** 侧卡号）。  <!-- cross-repo-ref-allow -->
而 CNB 编号连续、镜像卡从 #5 起 ⇒ **这些号在 CNB 侧确实存在同号卡** ⇒ 标签挂到不相干的卡上。

**试过四条行级启发式（行内 `PR #N` / GitHub 字样 / 行内代码 / 加粗）全部不够**
——真实行文里加粗没闭合、纯散文提一句都躲得过去，继续加就是在拟合样本。
**改用结构性判据：标题 = 这件事是什么，正文 = 怎么做的。**

| 形态 | 收不收 |
|---|---|
| 完整 URL / `CNB #N`（限定写法） | ✅ 标题与正文都收（人主动挂的源） |
| **标题**里的裸 `#N` | ✅（标题里的编号必然是本次在做的卡） |
| **正文**里的裸 `#N` | ❌（多数是在引用别的东西） |

已知假阴性：正文写裸号、标题没写卡的 PR 会被漏 ⇒ **少挂一个标签**，可接受。**宁可漏，不可错。**

#### 标签会自己消失

| 形态 | 动作 |
|---|---|
| CNB 侧有 open PR 引用 | 挂 `CNB 处理中` + 写认领评论（只发一次） |
| 认领的 PR **集合变了** | 补一条说明评论（标签说不出「哪些 PR 在动」） |
| CNB 侧**没有** open PR 引用了 | **摘掉标签**（评论不删） |
| 数据不完整 | **什么都不做**，且不得宣称「已对齐」 |

后两行**刻意相反**：**摘多了比留多了贵**（误摘一张其实有人动的卡，下一个人就会去动它）。

#### 边界（不要读成「两边再也不会撞了」）

- **只识别「CNB 有人在动」**：GitHub 侧两人同时动手由 GitHub 自己管；
- **标签是信号不是锁**：不阻止任何人，只让人看得见。要「锁」得靠 assignment + 分支保护
  （本仓不做——会拖慢单人开发）；
- **CNB 侧延迟 = 距离上一次 push**；**摘标签**依赖 GitHub 事件或 2 小时兜底 cron；
- 细节与实测推导见 `docs/dev/github-cnb-mirror.md` §15；决策见 D57。

### ⚠️ 「配置对了」≠「同步成功了」：跨仓 `dev` 分叉会静默锁死（2026-10-14，源 CNB #269）  <!-- cross-repo-ref-allow -->

**这是最容易白干两天的一类**：把 `.cnb.yml` 的形状一路修对（凭据挂载层级、命名 stage 防假绿、
事件挂分支下、`main` 收窄……见下几节），**每一处都真修对了，但两侧 `dev` 依然推不动**——
因为**形状对了，分叉这个事实还在**。判据修的是「水管长什么样」，没人去清「管里堵的那个东西」。

**判据一句话：`dev` 必须两侧一致；`main` 允许不一致**（§13.5 口径）。实测
（2026-10-14，`git ls-remote` + `fetch` 两侧真实 ref）：

```
CNB dev = af8750e0   GitHub dev = eb9c9bba   最后成功同步 = 2026-10-11 13:34
git cherry 双向        → CNB 独有 30 笔 / GitHub 独有 89 笔
```

**根因不是配置错**：push 任务 `branch: dev` 且**刻意不开 `force`**（反向上是护栏），
→ GitHub `dev` 有 CNB 没有的提交 → 非快进 → **永远被拒，只会一直红**；
pull 又只拉 `dev`，**哪边都拉不动对方** ⇒ **死锁，两边都不动，且零信号**。

- **保护 `dev` 的正确形态是「合并」，不是「隔绝」**：用户「怕 pull force 冲掉 CNB dev」
  的担心是对的（§13.3 实测 pull 会 `git push origin <b> --force`），但拒绝同步只让差异滚大。
- **缺口在判据的作用域**：`check_branch_divergence.py`（§11）只比**仓内** `main ← dev`，
  **问不出**跨仓分叉——因为另一半在另一个仓库。三天零信号正是这个原因。
- **判据机器化**：`python scripts/bridge/check_cross_repo_dev_divergence.py --report`
  （只用 `git cherry` 补丁等价、双向各一次；**两侧都有 `+`** ⇒ 退 1；单向领先 ⇒ 退 0；
  拿不到输入 ⇒ 退 2 且声明结论不可信）。挂在 `.cnb.yml` 收尾自检（只报告、退出码回显）；
  **不挂 `ci.yml`**——它是联网判据，PR 门禁不该依赖外网与 GitHub 凭据。
  回归网 `backend/tests/test_cross_repo_dev_divergence.py`（含 2 个变异探针）。
- **`main` 保持现状不是 bug**：实测 CNB `main` 只领先 `dev` 3 个发版 merge、
  GitHub `main` 只领先 GitHub `dev` 1 个合并——**都合规，不要去「同步 main」**。
- **收敛必须先定方向再合**（以哪一侧为基线），且要一次人工合并解冲突；
  **继续放着不动不是中立选项**，每天多欠一笔。细节与推导见 `docs/dev/github-cnb-mirror.md` §17。
- **「CNB 能不能自动向 GitHub 提 PR」= 能，但本仓不需要，判据如下**（2026-10-14，源 `CNB #269`）：<!-- cross-repo-ref-allow -->
  - **能做**：CNB 构建里走「插件/脚本任务 + Secret `imports` 取 `GITHUB_PAT`」通道，
    `POST /repos/{repo}/pulls` 与挂标签/发评论同一条路（`claim_detect.py --apply` 已在生产跑）。
    「CNB 提不了 PR」是**过时判断**，不要沿用。
  - **不做**，两个理由：① 本仓跨仓那一步是「**搬运**」不是「**变更**」——内容是同一批
    已 review 过的提交，再开一层 PR 只会多出无人 review 的噪声（见 §18.4 对照表）；
    ② 造 `CNBDEV` 之类的中转分支**不解决分叉**（§18.2）——只是把同一场冲突换个分支名再演一次，
    且违反「禁止新建长期分支」。
  - **口径**：跨仓 = `dev → dev` 整条线；仓内 = 功能分支 → `dev` 走 PR。**两者不要混用机制。**
  - 收敛工具：`python scripts/bridge/dev_converge.py --apply`（建 rescue 分支 + 合 + 列冲突；
    **不**动 `dev`、**不**自动解冲突、**不** push）。回归网
    `backend/tests/test_dev_converge.py`（含 1 个变异探针）。详见 §18。
- ⚠️ **有冲突不自动「以谁为准」，派给 NPC 智能体逐处判**（源 CNB #1774，2026-12-20 用户拍板；守卫 `scripts/guard_conflict_dispatch.py`）。
  中途上线过 `machine_branch.py --resolve-conflicts ours`（整份取 CNB 侧），用户当天否掉：
  「不能以谁的为准，这样肯定会出问题……得有一个智能体去把这个任务完成了之后再去合并」。
  现口径：`machine_branch.py` 有冲突 ⇒ 打 `CONFLICTS=` 清单退 1 ⇒ `.cnb.yml` 的 merge-sync
  stage 调 `scripts/bridge/ai_resolve_conflicts.py --apply` **建 CNB 本地卡 + `@` NPC**
  （`work_mode: true`，替智能体开写权限）⇒ 智能体逐冲突块看两侧内容、判断留哪边 / 合起来、
  开 PR 到 GitHub `dev`。幂等键 = 冲突文件清单 + 两侧 sha（同组合不重复召唤；组合变了只在原卡补评论）。
  `@` 提及必须**行首顶格、独立成段**（列表 / 引用 / 代码块里的 `@` 不触发 NPC 事件）。
  回归网 `scripts/tests/test_ai_resolve_conflicts.py`（13 条）。详见 `docs/dev/github-cnb-mirror.md` §32。
- ⚠️ **`bridge/github-dev` 只能有一个写者：GitHub reconcile 写，CNB 只读探针**（2026-10-19，源 CNB #574；守卫 `scripts/guard_bridge_machine_branch_single_writer.py`）。<!-- cross-repo-ref-allow -->
  这张卡来自一张构建日志：两条 pipeline 同一天都红在 `! [rejected] … (fetch first)`，
  而它们撞的是**同一条分支被两个写者各写一份**：

  | 写者 | 触发 | 写法 | 开 PR 吗 |
  |---|---|---|---|
  | GitHub `.github/workflows/dev-reconcile.yml` | 每日 cron | `push --force-with-lease` + `merge -X ours` | **开**（挂 automerge） |
  | CNB `.cnb.yml`「跨仓同步」stage | 每次推 `dev` | 每轮换 base 重合、普通 push | 不开 |

  CNB 这侧每轮都必然徒劳：归一化 base 变了 ⇒ 非快进被拒；侥幸快进也会**改写** reconcile
  刚铺好的合并结果，而**它开的那张 PR 还开着** ⇒ 内容与分支不符（外观正常，比红灯危险）。
  ⇒ 写权归 GitHub reconcile（唯一写者），CNB 降级为**只读探针**：
  合并照跑、结论照报（「两侧能不能无冲突合并」每轮都算得出来），但**一次 push 都不发**。
  要接管时设 `MACHINE_BRANCH_WRITER=cnb`，并**同时停掉** reconcile 的推送步骤 ——
  两个写者不能并存，且写者身份必须是**配置**不是**时序**（`--force-with-lease` 是原子检验，
  「先比 SHA 再推」永远是竞态）。
  判据：`scripts/guard_bridge_machine_branch_single_writer.py`（并入 `ci.yml` 的 `layout_guard`，
  回归网 `scripts/tests/test_bridge_single_writer.py`，3 个变异探针均实测转红）。
  推导见 `docs/dev/github-cnb-mirror.md` §23。
- ⚠️ **「收敛」是动作不是状态：合完不等于成功，且会反复岔开**（2026-10-14 实测，源 CNB #269）。<!-- cross-repo-ref-allow -->
  跨仓分叉**不是一次性故障**。只要「GitHub 侧会推进 `dev`」+「CNB push 刻意不开 `force`」
  两条同时成立，分叉就会复发；#425 收敛完成、#448 再合一次，**30 分钟内又岔开一笔**
  （GitHub `d1b5780b` / CNB `866e2043`，差的是 GitHub #2140 数据新鲜度那一笔）。
  - **验收标准是「push 构建 success **且** GitHub 侧 `ls-remote` ref 对上 SHA」**，
    **不是**「merge 进去了」。只要 push 还没成功，包含关系就是敞的 ——
    GitHub 再动一次 `dev` 即作废。
  - ⇒ **别把「#425 已收敛」当成稳态叙述**；正确说法是「截至那次合并，CNB `dev` 包含
    GitHub `dev`，直到 push 成功一次为止」。
  - **判据不会漏**：`check_cross_repo_dev_divergence.py` 已实测咬住复发（`EXIT=1`，真分叉
    非假阳性）。但它是**构建收尾**触发 ⇒ 信号延迟 = 「距离下一次 push」，**是小时级，
    不得叙述成实时**。
  - **冲突成本主要在第一次**：#425 解了 25 个文件；这次复发只有 1 笔纯新增，**零冲突**。
    这正是「当天看见就便宜、拖三天就贵」的量化版本。
  - 推导与实测命令见 `docs/dev/github-cnb-mirror.md` §19。

### ⚠️ 镜像建卡重复了 224 张：「缓存」被当成「判据」，三天零信号（2026-10-14，源 CNB #450）  <!-- cross-repo-ref-allow -->

用户报的是「issues 重复同步，把 github 上面的又同步了一遍」；实测比这严重得多：

| 指标 | 实测 |
|---|---|
| 受影响 GitHub 卡 | **140 张** |
| 多出来的重复卡 | **224 张**（单卡最多 **11 张**） |

重复卡每约一小时多一张（跟建卡作业同频），已连续三天。根因只有一行：

```python
known = {int(k) for k in mirrored if str(k).isdigit()}
if known:            # ← 缓存非空就直接 return，CNB 侧一个字都不查
    return known
```

**这条读起来像完全合理的缓存优化，所以它在 review 里毫不起眼 —— 它就是漏过去的那一版。**
但状态文件**是不全的缓存**：只在建卡成功的路径写入，中断 / 手建 / 抛错都不补记。
实测它冻结在 107 条（CNB #5~#112），而 CNB 侧已有 365 张镜像卡 ⇒ #112 之后的每张
在判定时都「不存在」⇒ **每轮重建**。判重是幂等的，判重依据却停在不自更新的缓存上。

**三条纪律（本节是全局的，不只对镜像建卡）：**

1. **缓存只能做索引，不能做边界。** `if <有缓存>: return` 是把加速器当成了真相来源。
   写这类判重时先问：**「缓存不全时会怎样？」** —— 它的失败形态是**静默**的
   （判重失效 → 重复建 → 每轮成功 → 全绿）。同族气味：`if not data: return []`（#171）。
2. **「作业成功」证明不了「作业做对了」。** 判据错的时候，日志只会更响亮地复述错结论
   （每轮都打印「✅ CNB #N ← GitHub #M」）。必须**另有一条作业问「结果对不对」**，
   不能只问「跑没跑成」。
3. **修根因只解决未来，存量要单独发现。** 改完代码，那 224 张**还在那儿**。

**机械化（三道）**：

- **阻断**：`python scripts/bridge/harvest_scan_guard.py`（并入 `ci.yml` 的 `scripts_test` job）
  —— `harvest_existing()` 必须在函数体里真的调用 `list_cnb_issues()`，且**扫描前不得有 `return`**；
  判据是「**有没有短路**」，不拟合写法（`if known:` / `if len(known) > 10:` 一视同仁）。
- **观测**：`python scripts/bridge/check_duplicate_mirrors.py --report`（挂 `.cnb.yml` 收尾，只报告）
  —— 同一幂等键 >1 张卡 ⇒ 退 1；**有卡读不到 ⇒ 退 2 且声明「结论不可信」**（不得退化成「无重复」）。
  清理是**人的决定**，脚本只读、不猜留哪张。
- **并集口径**：修好后取 `缓存 ∪ CNB 实况`，不取 CNB 实况单值 ——
  **宁可漏建，不可重复建**（漏建下轮补得上，重复建**不可逆**）。

回归网 `scripts/tests/test_dup_mirror_guard.py`（16 条，含 **3 个变异探针**，
其中一个是拿 `git show origin/dev:` 上**修复前的真实代码**喂给守卫，确认它真的转红）。
推导与实测命令见 `docs/dev/github-cnb-mirror.md` §20。

### ⚠️ 判重被 CNB 429 打断：1523 张镜像卡只读到 2 张，52 天攒出 748 张重复卡（2026-12-18，源 CNB #1685）  <!-- cross-repo-ref-allow -->

上一节（#450）治的是「缓存短路」。这里是**同一族的下一个形态**：代码里没有任何短路、
扫描也在跑，**但扫到的东西全是失败** —— 逐张读 CNB 单卡详情抠 `GitHub 编号：#N`，
而该接口限流 **60 次/分钟**（实测 1523 张读到第 2 张就开始 429）。旧代码对失败是 `continue`
跳过，于是「已镜像集合」退化成缓存那 107 条 ⇒ 每轮把同一批 GitHub 卡**再建一遍**。

| 形态 | 代码看起来 | 汇总数看起来 | 靠什么发现 |
|---|---|---|---|
| #450 缓存短路 | `if cached: return` | 每轮「✅ 新建 N 张」 | 人工盘点卡片数 |
| #1685 扫描全失败 | **完全正确**（真在扫） | 「读到 2 张」**像正常完成** | 逐条看 `⚠️` 行才看得见 |

**失败是逐条的，结论是汇总的**：汇总把 1521 条失败压成「已镜像 107 张」这个自洽数字。
所以这条纪律是给所有「批量读取 + 汇总判定」的作业的：

- **汇总口径要带上「读失败数」这一项，它非零时整个结论就不成立**（不是打印一行跳过就完了）；
- **「读不完」的正确处置是「这一轮什么都不做」**（拒绝建卡、退非 0），不是照常动手 ——
  缺口变成动作就**不可逆**（CNB 不支持删 issue，只能逐张关）；
- **先问「这批数据能不能更便宜地拿到」**：逐张读详情 = 1523 次请求 / 25 分钟起；列表接口
  （100/页）**就带 labels** ⇒ 把幂等键放一份在标签上（`gh:<N>`），16 次请求判完；
- **外层 `exit 0` 会把判据吃掉**：`.cnb.yml` 的建卡 stage 之前最后一句是 `exit 0`，
  脚本退 1 也照样报绿（52 天没人发现）。判据写好了还要问一句「退出码透出来了吗」。

机械化：`scripts/tests/test_mirror_harvest_resilience.py`（21 条，含 4 个变异探针：
读失败仍建卡 / 429 不重试 / 幂等键标签被挤掉 / 外层改回 `exit 0`，均实测转红）；
存量补标签 `python scripts/bridge/github_cnb_issues.py --backfill-key-labels --apply`
（幂等；标签已满 10 个的卡跳过 —— 满额加标签会**静默挤掉**一个原有标签）。
推导与实测见 `docs/dev/github-cnb-mirror.md` §31。

### ⚠️ 「写了代码」≠「会跑」：分诊三周没落一张标签（源 CNB #564，2026-10-19）  <!-- cross-repo-ref-allow -->

用户问过两次「到底做了没有」，两次答案都是**没做**。而两次之间，脚本合进了 `dev`、
单测全绿、PR 描述里写着「已实现」。**看板上一张标签都没落。**

逐层拆开，每一层单看都「跑成功了」：

| 断点 | 后果 | 报错形态 |
|---|---|---|
| 分诊 stage 不在 cron 里（PR #584 搬迁时只搬了建卡） | 代码在仓库、有测试，**从不执行** | 无（构建照样绿） |
| `python:3.12-slim` 没有 git | 三条自检每轮崩溃 | `FileNotFoundError: 'git'`，被 `exit 0` 吞成 success |
| 分诊额度按「挑了几张」计 | 第二批起又回头挑已写过的卡 | `写入 0 张` + `另有 103 张因额度未处理`，**每个字都真、结论全错** |

#### 判据：问「谁会在什么时候调用它」，别问「它写好了吗」

- **`scripts/guard_triage_reachable.py`**（并入 `ci.yml` 的 `scripts_test`，阻断）：
  活跃分支（`dev`）的 cron 里必须**真的有 job 调用** `scripts/triage/issue_triage.py`，
  且每个 stage 带 `name`（#167 实测：查不到 stage 的作业「挂旧 sha、实际没跑、却报绿」），
  且 GitHub 兜底通道有 `schedule`。判据要**顺着 YAML 锚点**（`<<: *anchor`）看进 `script`，
  只认字面 `script` 会漏掉真正在跑的那一份。
- 与它同组的另三条各管一段：`guard_cron_covers_active_branch`（挂哪条分支）、
  `guard_cron_job_reachability`（目标分支在不在检出里）、`guard_schedule_checkout_ref`
  （checkout 哪条分支）。**四条合起来才等于「会跑」**，缺一条就是这次的形态。

#### 额度必须按**写入**计，不能按**挑选**计

首版 `plan()` 用 `len(picked) >= per_run` 计额度。第二批跑起来时又从编号最小的 50 张挑起，
它们全部「结论未变，跳过」⇒ `picked` 已满 ⇒ 后面全部判「因额度未处理」，**实际写入 0**。
修法：先扫一遍卡面已有结论（指纹 + 标签齐全）的卡，额度只花在**还没写**的卡上；
且「已写过」与「被额度挡下」分开报数（`✅ 另有 N 张结论已在卡上` / `⏸️ 另有 N 张因额度`）——
混在一起就分不清「该加额度」还是「该修判据」。

> 同族气味：**任何「先挑选、再判定要不要做」的循环，都要问一句「挑中的那些如果不用做，
> 名额是不是白占了」。** 这是 CNB #450「缓存当判据」的变体：失败形态同样静默，
> 输出同样响亮。

#### 卡号空间：CNB 编号 ≠ GitHub 编号

镜像卡的正文是 GitHub 卡的**副本**，里面的 `#N` 指 **GitHub** 卡；CNB 卡里的 `#N` 指 CNB 卡。
同一份判据跑在两侧时，用错空间会让同一张卡在 CNB 侧判成 `tracker/L`、在 GitHub 侧判成
`task/M`——**两套真话**。故 `count_refs` / `size_of` 的 `own` 参数按 `Card.github_number`
取（镜像卡）/ `Card.number`（CNB 卡）。实测 94 张两侧对齐后 **0 张结论不同**。

顺带一个认不出的坑：镜像卡正文写的是 ``GitHub 编号：`#2348` ``（**编号套反引号**），
首版正则漏了反引号 ⇒ **0/106 认不出来**，而认不出的后果全是静默的（`is_mirror` 退化成看标签、
卡号空间拿错、回流与重复卡自检一起失效）。**正则在真实数据上跑过一遍再上线。**

#### GitHub 侧兜底通道

`schedule` 只读默认分支上的 workflow 定义，而 CNB 的 cron 只有一条链路、断一次全停。
故 `.github/workflows/issue-triage.yml` 用 `--backend github` 把**同一份判据**落到
GitHub 原卡（`env: TRIAGE_REF: dev` + `with: ref:`，理由同 GitHub 的 `#1434`）。
边界一条不松：**只贴标签 + 写一条评论，不改代码、不建分支、不贴 automerge**。

### 定时作业：**挂在哪，就只能推哪**（源 CNB #578，2026-10-18）  <!-- cross-repo-ref-allow -->

`.cnb.yml` 里「作业挂在哪个分支键下」与「它推哪条分支」是**同一件事的两面**，
runner 的检出口径写死了这一点（构建日志原文）：

```text
git fetch -v --force --refmap=+refs/heads/*:refs/remotes/origin/* origin "refs/heads/<分支键>"
git checkout -f -B "<分支键>" <sha>          # 工作区里只有 `<分支键>` 这一条
```

于是「挂在 `main` 下、却 `settings.branch: dev`」会落在两种坏结局之一，**两个都栽过**：

| 结局 | 长相 | 出处 |
|---|---|---|
| **静默跳过**（假绿） | `Warning: Branch dev does not exist locally, skipping push` ⇒ 构建仍 **success** | #269 |
| **注定失败**（恒红） | `! [rejected] dev -> dev (fetch first)` ⇒ 每小时红一次，一个字节都没推出去 | **#578** |

**判据没说「分叉了才红」——它说的是「位置错了，无论分叉与否都不可能成功」。**
所以两条处置是分开的：

- **位置**：定时作业的目标分支须等于它所在的分支键 —— 判据
  `scripts/guard_cron_job_reachability.py`（并入 `ci.yml` 的 `scripts_test`，阻断）。
- **内容**：两侧 `dev` 是否互相分叉，由
  `python scripts/bridge/check_cross_repo_dev_divergence.py --report` 回答（联网、只报告）。
  **不要拿构建颜色代替它**：那条 cron 的红只说明「这一轮没推上去」，
  而它绿也**不**说明两侧已对齐（#269 就是这样绿了三天）。

排查口诀：**先看 `git fetch` 那行拉的是 `refs/heads/` 哪条**，再谈其它。
拉的分支与 `settings.branch` 不一致 ⇒ 不用往下看了，改挂载位置。

### 搬运到共享分支：**能快进 ≠ 能被接受**（源 CNB #586，2026-10-19）  <!-- cross-repo-ref-allow -->

`dev` 是**共享事实**、且挂了 required status check，所以「把合并结果推过去」这条路
**不可能靠推送成功**——`质量门禁汇总` 只在 PR 上产生（`ci.yml` 的
`if: github.event_name == 'pull_request'`），直推时它根本不跑，GitHub 于是判
`Expected but missing`：

```text
GitHub: GH006: Protected branch update failed for refs/heads/dev.
GitHub: - Required status check "质量门禁汇总" is expected.
 ! [remote rejected]   HEAD -> dev (protected branch hook declined)
```

- **判据**：看到 `GH006` / `Protected branch update failed` / `Required status check`，
  先问「这条检查是不是只在某类事件上产生」，**别去查凭据、别去查分叉**。
  它与 `(fetch first)`（非快进）和 `Authentication failed`（凭据）是三种事，处置完全不同。
- **处置**：落到一次性分支 `fix/cnb-dev-merge`（**一次性、固定名、PR 合完即删**）→
  `scripts/bridge/branch_protection_pr.py --head … --base dev --apply` 开 PR（幂等：
  同 head 有 open PR 就复用）→ 门禁**照跑**、绿了 automerge 合入。
  `machine_branch.py` 这一支**退 3**（结论有效、通道不对），2 仍只表示「结论不可信」。
- **`dev` 仍永不开 force**：「换通道」发生在**被拒之后**，不是把推变成覆盖。
- **别把「推失败就开 PR」写成无条件分支**：那会让每一轮非快进都往看板添一张重复卡。
  判据 `test_non_protection_failure_still_exits_2` 钉着。
- 细节与推导见 `docs/dev/github-cnb-mirror.md` §28。

### 回向通道：CNB 的 `dev` 靠「只 FF」追上 GitHub（2026-10-19，源 CNB #601）  <!-- cross-repo-ref-allow -->

搬运此前只有单向（CNB 改动 → merge-sync → GitHub `dev`），GitHub 侧新合入要等下一次 CNB push 才被带回来，
于是「CNB 落后多少」两侧都没有信号。现在补了回向：`dev:` 每次 push、每日 18:00 UTC 的 cron、
以及 `$:` 的 web_trigger（手动）都跑 `scripts/bridge/ffback_cnb_dev.py`，它只做快进、永不 force。
真双向分叉退 1 并指向 `scripts/bridge/dev_converge.py`；推送被拒退 3（构建身份无写权限 / 分支保护）；
拿不到输入退 2（把它读成「已对齐」就是假绿）。首次运行能否推开**尚未实测**，rc=3 的处置写在 `.cnb.yml` 注释里。
同一批判据也提前到了 CNB 侧的 push 构建上（与 `ci.yml` 的 scripts_test 同一批，共 15 条），
作者在 CNB 侧就能看见 GitHub 门禁会报的红，而不是等桥 PR 上才发现。推导、退出码表与两个变异探针见
`docs/dev/github-cnb-mirror.md` §30。

### 在 CNB 侧的其它已知边界（实测）

- ⚠️ **「CNB 构建环境没有 GitHub 凭据」是错话，2026-10-14 已纠正**（源 CNB #179）。  <!-- cross-repo-ref-allow -->
  准确的说法分两条路：
  - **手工 `git push https://github.com/...`** 确实不通（`env` 里只有 `CNB_*`，
    报 `could not read Username`；`api.github.com` 匿名 POST 返 **401**）；
  - **走插件任务 + Secret 仓库的 `imports`** 是**通的**——凭据来自 `fundmate-secret`
    的 `GITHUB_PAT`，三个 git-sync 方向全在跑、`claim_detect.py --apply` 也走这条路。

  所以 CNB 侧**不是**「只能只读」。要不要在 CNB 存 GitHub PAT，是**取舍**不是**限制**：
  现在只有 `GITHUB_PAT` 一个（与 git-sync 共用），**不要再存第二份**。
- **别在 `dev` / `main` 上直接 push**：CNB 的代码镜像（`sync/mirror` 分支的定时任务）是
  **fast-forward only**——CNB 侧一有独有提交，下一轮就「无法快进」判否、**整条镜像链停摆**
  （2026-10-11 实测停摆，救援分支 `rescue/2-cnb-commits`）。
- **`git push --dry-run` 对 cnb.cool 是假信号**：它不真正建 ref，也不代表正式 push 会成功。
- **CNB API 不在 `cnb.cool`** 而在 `https://api.cnb.cool`，路径是 `/-/` 风格，
  鉴权 `Authorization: Bearer`，且 `Accept` 必须是 `application/vnd.cnb.api+json`
  （否则拿到 HTML）；分页参数是**下划线** `page_size`，写成 `page-size` 会被静默忽略。
- **CNB `create-issue --labels` 会被静默忽略**（HTTP 201 但标签为空）：必须**先建卡、再单独挂标签**。
  标签名只允许中英文 / 数字 / `._:-/\` 与内部空格，长度 ≤50，`&`、`（）`、`#` 一律 400 拒收。
- ⚠️ **脚本任务的镜像里到底有什么，要逐条问，问到脚本真正用过的东西为止**
  （源 CNB #517，2026-10-16）。#461 给「跨仓同步（机器分支）」补了  <!-- cross-repo-ref-allow -->
  `docker.image: python:3.12-slim`，回答了「有没有 python」；但**官方 slim 镜像一律不带 git**，
  而该 job 跑的 `machine_branch.py` 是 `subprocess.run(['git', …])` 驱动的 ⇒ 报
  `FileNotFoundError: … 'git'`，**报错指向脚本内部某行、不指向容器**。同一个 job、
  同一类「执行环境缺失」，两次都以为修完了。
  - **处置**：凡在 `python:3.12-slim` 上跑 `scripts/**/*.py` 的 stage，脚本开头先自证：
    `command -v git >/dev/null 2>&1 || { apt-get update -qq && apt-get install -y -qq --no-install-recommends git; }`
    再 `git --version >/dev/null`（**装失败不吞**）。**不要**改换镜像——会把「python 在哪」
    这个刚解决的不确定项重新打开。
  - ⚠️ **同一根因的另一面是「假绿」**：镜像 job 的「分支分叉自检」跑
    `check_branch_divergence.py`，同样缺 git、**每一轮都崩**，却因 `|| true` + 末尾 `exit 0`
    而**报绿**——自检**从未真正跑过**（实测 stage 只花 0.4s 即 success）。
    一处红、一处绿，根因同一个；**只修红的那个，绿的会永远绿着不干活**。
  - **判据机器化**：`scripts/guard_cnb_script_task_git.py`（并入 `ci.yml` 的 `scripts_test`，阻断）
    先**从源码推导**「哪些 `scripts/**/*.py` 真调 git」，再要求调用它们的 stage 在同一段
    script 里供给 git（不手写名单——手写的会随新脚本失效）。回归网
    `scripts/tests/test_cnb_script_task_git.py`（8 例，含推导假设钉桩 + 重复键遮蔽探针 +
    真实故障前文件 `7b833c4c` 回退探针）。详见 `docs/dev/github-cnb-mirror.md` §21。

---

## Issue 全局治理（里程碑强制）

> 全局硬性规定：**任何 issue（含 AI 自动创建 / ClawBot 生成的元 issue）创建后必须挂里程碑，禁止处于无里程碑（No milestone）状态。**
> 参考 #1287 看板整理教训：2026-09-02 曾出现 31 个开放 issue 完全未挂里程碑、M6 Backlog 被当垃圾桶，经系统整理后已清零；此后以本全局规则 + CI 守卫防止回潮。

### 提卡模板（`.github/ISSUE_TEMPLATE/`）

三张模板 + 禁空白 issue（`config.yml` 的 `blank_issues_enabled: false`）：

| 模板 | 用于 | 必填字段 |
|---|---|---|
| `bug.yml` | 功能与预期不符、报错、线上故障 | 谁的什么问题 / 不修会怎样 |
| `feature.yml` | 新功能、体验改进、重构 | 谁的什么问题 / 不修会怎样 |
| `governance.yml` | 流程、规则、自动化、路线图 | 上述两项 + **靠什么生效** + **怎么算收口** |

**模板的定位要清楚**（否则会误用成审批闸门）：

- 它**不是**在提卡时审批「这个需求该不该做」，那个判断 AI 不做、模板也做不了；
- 它做的是「**趁还记得的时候逼自己写一句**」——提卡那一刻信息最完整（刚发现，知道阻塞了谁），
  到 PR 那一刻需要回忆「当时为什么觉得它重要」。**Q1 标签漂移的根因正是这个判断没留下痕迹**；
- 所以模板**只有两个必填字段**，其余全可选。**填不出来就说明这个卡还没想清楚，那就先别提**——
  真正「只是记个念头」的合法用法是填「不修会怎样 = 暂时没有，攒着看」。

三张模板**都没有「优先级」下拉**。刻意为之：Q1-RED 的准入标准是「不做就阻塞当前阶段目标」，
这是需要判断的题；放进下拉框会退化成无脑选一个值。要挂 Q1-RED 请写「不修会怎样」，由 owner 巡检确认档位。

`governance.yml` 的两个额外必填项（靠什么生效 / 怎么算收口）针对的是**项目本身**的改动，
它们对应本轮治理诊断出的两个真实病根：「机制上线但缺少执行手段」与「提了没有收口判据」。

### 归属原则

- 主题明确 → 归入对应产品里程碑。**全量清单与各里程碑当前档位见下方「里程碑全量清单与归属规则」**，不要凭记忆写里程碑名。
- 确属远期 / 待定 / backlog → 归入 `M6 待办积压 Backlog`，需归入里程碑，避免 No milestone 状态。⚠️ 但 M6 只接收「永不承诺」的远期卡——战略卡（「债务:」前缀的数据工程卡、Q4-GRAY 之外的付费主线）**迁出**，详见下方归属规则。
- 双库架构 / 数据域 / 数据库相关 issue 的强制归属见下方「双库架构 Issue 治理（里程碑 #14）」（该专项规则是本条全局规则的子集，二者不冲突）。

### 里程碑全量清单与归属规则（2026-10-19 治理修订）

> 背景：14 个开放里程碑曾同时 open、且「内部编号 ≠ 标题 M 编号」导致引用错位。2026-10-19 盘点后收敛（提案见 `imoyao/fundmate#2407`）。
> 执行：2026-10-24 按 `#2407` 落地——先分流关闭 `#6` / `#8` / `#12` / `#15`（14 → 10），再把 `#13` / `#16` 的剩余卡暂缓挂起并归档（10 → 8），**开放里程碑 14 → 8，目标达成**。
> **档位以 GitHub 里程碑描述为准**（每个描述首行都写了 NOW / NEXT / LATER），下表只是索引。

#### ⚠️ 命名陷阱：标题 M 编号 ≠ 内部编号

引用里程碑使用**内部编号**，标题里的 M 编号是历史错位的产物：

| 内部编号 | 标题 | 档位 | 备注 |
|---|---|---|---|
| `#5` | M2 免费核心 Free Core | **NOW** | 标题 M2 ↔ 内部 5；当前阶段里程碑（免费层缺陷清零）**，也是 NOW 档唯一在办的执行级里程碑** |
| `#4` | M1 付费验证 Paid Validation | **LATER（冻结）** | 标题 M1 ↔ 内部 4；解冻三条件见 §3.2 与里程碑描述 |
| `#17` | 账本能力对齐 | **NOW → NEXT** | 主题容器（#2018 拆分）；先收口径再算数 |
| `#18` | M7 策略与纪律 Strategy & Discipline | **NEXT** | 2026-10-15 新立；P0 只读诊断对免费用户也有价值 |
| `#19` | 高级洞察 Pro 面板 Pro Insight Panel | **NEXT → LATER** | 仅 Phase 0 数据底座；付费化模块 LATER |
| `#14` | 双库架构 DB Multi-Engine | **NOW** | 数据可靠性常设容器；有专项治理规则 |
| `#2` | 基础数据 Base Data | **NOW → NEXT** | 数据可靠性常设容器 |
| `#9` | M6 待办积压 Backlog | **LATER** | 远期兜底（不再当垃圾桶）；2026-10-24 起兼收**配置运维暂缓卡** |
| ~~`#16`~~ | 反馈与更新日志闭环 Feedback & Changelog | 已关闭 | 2026-10-24 归档；#1998 暂缓 → `#9`（#2001 / #1997 此前已关闭） |
| ~~`#13`~~ | M0 上线 Launch | 已关闭 | 2026-10-24 归档；#1430 / #1029 / #1310 暂缓 → `#9` |
| ~~`#6`~~ | M3 量化分析 Quant Analysis | 已关闭 | 2026-10-24 归档；卡分流至 `#18`（分析能力）/ `#9`（远期） |
| ~~`#8`~~ | M5 安全与体验 Security UX | 已关闭 | 2026-10-24 归档；卡分流至 `#17` / `#19` / `#2` / `#9` |
| ~~`#12`~~ | 自选增强 Watchlist Enhancement | 已关闭 | 2026-10-24 归档；卡并入 `#2`（数据类） |
| ~~`#15`~~ | 产品详情页 Product Detail（#1909） | 已关闭 | 2026-10-24 归档；卡并入 `#19` |

#### 归属规则（当前阶段目标：基础可用 + 免费功能跑起来）

> 当前阶段目标由 owner 于 2026-10-19 确认：**先把基础功能与免费功能上线、让日常跑起来**，不着急上线付费版本。此前「付费验证优先」的 R0 口径已被推翻。

- **执行级 · 当前阶段**：`#5` M2 免费核心（NOW 档唯一在办的执行级里程碑，承载免费功能缺陷清零与功能开发）；
- **主题容器**：`#17` M17 账本对齐、`#18` M18 策略引擎、`#19` M19 Pro 面板（**仅 Phase 0 数据底座**，付费化模块不做）、`#14` 双库架构、`#2` 基础数据；
- **冻结**：`#4` M1 付费验证**整块冻结**至免费层稳定。冻结 = 卡保持原样、**不清零不关闭**，只是不进 NOW/NEXT 档。
  **解冻条件（三条同时满足，写在里程碑描述里）**：① 免费层连续 2 个月无 P0/P1 缺陷；② NOW 档里程碑全部关闭归档（当前只剩 `#5`）；③ owner 明确决定启动付费验证；
- **远期兜底**：`#9` M6 收三类卡——① 永不承诺的远期卡；② LATER 档体验打磨 / 增长实验；③ **配置运维暂缓卡**（2026-10-24 起）。每张须写清「为什么现在不做」。「债务:」前缀卡迁 `#2` 基础数据并去掉前缀，付费主线卡迁 `#4` 冻结（分流提案见 `imoyao/fundmate#2408`）；
- **配置 / 运维类工作后置（owner 2026-10-24 决定）**：部署配置、单点登录、演示账户、运营外链等「运维配置」类工作**暂缓**，先推进功能开发；此类卡挂 `#9` 并在卡面写暂缓说明与恢复条件，不占 NOW 档；
- **已关闭归档（2026-10-24）**：`#6` M3 → 卡分 `#18` / `#9`；`#8` M5 → 卡分 `#17` / `#19` / `#2` / `#9`；`#12` M12 → 卡并入 `#2`；`#15` M15 → 卡并入 `#19`；`#13` M0 → 3 张收尾卡暂缓进 `#9`；`#16` M16 → #1998 暂缓进 `#9`。
  **归档不复活**：这些主题不再新开里程碑，新卡按主题就近挂到上表保留的容器（分析能力 → `#18`，数据 → `#2`，账本 → `#17`，体验打磨 / 远期 / 运维暂缓 → `#9`）。

> 排期细节（NOW / NEXT / LATER 三档与启动条件）**不在本文件**、也不在 `docs/spec/roadmap.md`，唯一真源是 `imoyao/fundmate#2409`。

### 优先级标签（Q1-RED）：登记零摩擦 + 容量记账

> 机制上线不等于会被执行——M6 垃圾桶化（2026-09-02 已治理过一次，2026-10 回潮）与 Q1 标签漂移是同一类失败：**CI 守卫能拦「无里程碑」，拦不住「里程碑本身失真」**。
>
> 但结论不是「加一个日历复查」——2026-10-19 复盘把那条方案撤了：靠自觉的月度复查与靠自觉的 AGENTS.md 是同一种东西，只是换了个日期。**软约束能被绕开，因此不算机制。**

#### 登记（发现紧急问题怎么做）

**直接提卡、挂 `Q1-RED`，不用先还任何债。** 唯一要求：正文写明「**谁被阻塞 + 不修的代价**」，一行。

这条是硬承诺，不是建议。理由：

- **紧急性不是可以用配额排队的东西。** 真出现生产事故时，不该有人说「Q1 满了，改天再说」。
- 容量上限若挂在登记环节，**惩罚的是做正确动作的人**——而现场唯一能"让位"的那张卡，往往是另一张同样紧急的。
- 拦了就会诱发绕行：先提普通卡、事后补标签，或拆成两张卡 ⇒ **数据变脏而闸门形同虚设**。

配套的准入标准（是**登记时自检**，不是事后审批）：

- Q1-RED = 「不做就阻塞当前阶段目标」。阶段目标会变，标准跟着变（当前 = 基础可用 + 免费功能跑起来）；
- 挂 Q1-RED 却写不出「阻塞哪件事」⇒ 说明它其实是 Q2，降级；
- **付费相关卡不得挂 Q1-RED**（唯一例外 `#2324` Pro 端点无后端权益校验——它是「Pro 面板对外可见前已完成」的安全前置）——判据 `scripts/guard_paid_q1.mjs`（扫 open Q1-RED 卡，命中付费里程碑即报；当前为报告模式，见 `imoyao/fundmate#2416`）；
- `Q3-GREEN` 与标题 `债务:` 前缀语义合并，都归数据可靠性。

#### 记账（超容状态怎么保持可见）

工作流 `.github/workflows/now-capacity-ledger.yml`（每日 04:17 UTC + issue 标签变动时触发）：

- `open` 且带 `Q1-RED` 的卡 **> 5 张**（上限 = 漂移阈值）⇒ 给**每张** open Q1-RED 卡自动挂 `NOW-超额` 标签；
- 容量回落到 ≤ 5 ⇒ **自动撤销**该标签，不需要谁记得去清。

性质：**零摩擦登记 / 超容绑定到具体卡 / 自动结清**。判据由 `scripts/guard_now_capacity.mjs` 承担（纯判据 + 增删标签），回归网 `scripts/tests/guard_now_capacity.test.js`。

**该工作流不拦截任何事**（无红灯、无评论催办、不阻断 PR）。它只保证超容状态不会「悄悄存在」——这正是 2026-09-02 那次治理失败的地方。

**上限为何是 5（owner 2026-10-19 确认；改之前先读这段）**：

- 上限的作用**不是限制新增**（那已明确不做，见下），而是「让欠债持续可见」；
- 因此上限唯一需要满足的性质是：**超过它时，Q1 不再是一个可信的「本阶段必修」清单**。
  单人开发同时在制品本就 ≥2（一条主线 + 一条插队），所以 **1 或 2 会把标记变成天天亮的形式主义**——
  红灯（标记）天天亮就等于没亮，这是 #1434「连续 7 天失败无人知」的同构失效；
- 取 5 是**够用即可**：它比「单人同时在制的真实条数」宽一档，
  于是只有真的漂移了（而不是每次正常推进）才会被标记；
- **若将来 Q1 长期稳定在 6~7 张且都是真卡**，说明单人产能已超过 5，
  此时该调的是上限（`DEFAULT_LIMIT`，须同步改本节），**不是把真卡降级**。
  反向：若长期挂着一堆 `NOW-超额` 却没人还，那是记账没起作用，不是上限太严。

#### 为什么曾经做成 PR 拦截，又废掉了

2026-10-19 曾实现「PR 新增 Q1 且超上限 → 红灯」（`scripts/guard_q1_added_by_pr.mjs`），已删除。两条理由：

1. **判据错位**：判据是「Q1 标签挂载时间晚于 PR 创建时间」，实际只拦「PR 开着时给卡提优先级」，**完全拦不到「新提一张紧急卡」**。一个看起来像闸门、实际不设防的东西比没有闸门更糟——owner 会以为这里有闸门。
2. **设计错位**：即使做对了也是把资源排序决策强加在紧急时刻。

**教训写在这里，别再走一遍**：治理闸门先问「这拦的是不是我想拦的那个动作」，再问「这个动作该不该拦」。顺序颠倒就会造出一个看起来像闸门、实际不设防的东西。

#### 什么时候还债

还债不由**发现紧急问题的人**当场做，而由**一次看板巡检**决定降级谁。扫描频率维持每周（`issue-health-scan.yml`），Q1 变动了当次即算——不必另外记一个「月度复查日」。

**处置顺序（owner 2026-10-19 确认）**：按**是否阻塞 M2 免费核心 `#5`** 分三档，而不是按「谁挂得早」。

| 档 | 判据 | 处置 | 当前卡 |
|---|---|---|---|
| **A 保留 Q1** | 挂在 `#5`，且不做则免费核心跑不起来 | 保持 Q1，先动 | `#2372` 转换记账 bug、`#2409` 路线图 R1 |
| **B 重新裁定** | 不在 `#5`，且**上线前不做也能跑** | 摘 `Q1-RED`，按里程碑自然排期 | `#1996` 补发 Release、`#1997` FeedLog widget |
| **C 违规，需 owner 处置** | **付费卡却挂了 Q1-RED** | 应摘标签；已找 owner 确认例外 | `#1288` 付费前端软拦截（挂 `M1 付费验证 #4`） |

两处需要说明：

- **C 档是规则冲突，不是执行问题**。本节上方那条「付费相关卡禁挂 Q1-RED」规则（唯一例外 `#2324`），
  而 `#1288` 是付费卡且带 Q1-RED。规则与既有卡状态不一致时，**AI 不自行改标签**——
  改标签等于替 owner 做「这卡到底重不重要」的判断。已提请 owner 裁定。
- **B 档不是「这卡不重要」**。摘 Q1 只表示它不属于「阻塞当前阶段」，
  它在自己的里程碑里仍是正常待办。**降档 ≠ 降优先级**，这点最容易误解。

### CI 守卫（拦住新建漏挂）

- 工作流 `.github/workflows/issue-milestone-guard.yml` 在 issue 被 `opened / edited / reopened / milestoned / demilestoned` 时检查其 `milestone` 字段（后两个为 GitHub #1515 补充：**补挂里程碑时 GitHub 发出的事件是 `milestoned` 而非 `edited`**，旧版只订阅前三个会「补挂后不自愈」——整改完成了 run 仍是红的，红灯可信度随之崩塌；`demilestoned` 用于反向校验「已挂又被摘掉」）：
  - 有里程碑 → 通过；
  - 无里程碑 → 在 issue 下**评论提醒责任人补挂**，并使该 workflow run **失败（红）**作为止损信号（issue 本身无法被 Action 自动关闭/拦截，故以失败 run + 评论提醒）。
- 该守卫只针对 issue（`pull_request` 事件不触发），不影响正常 PR 流程。
- 维护者补挂里程碑后守卫会自动复检通过、自愈：**补挂**发的是 `milestoned`（不是 `edited`，见上），**摘掉**发的是 `demilestoned`。

### CI 守卫（PR 四问格式）

**阻断那道在 `ci.yml` 的 `scripts_test`**（步骤名「PR 四问格式（阻断）」），经 `gate` 的 `质量门禁汇总` 生效；独立 workflow `.github/workflows/pr-four-questions-guard.yml`（`pull_request` + 显式 `ref: dev`，不检 PR 的代码，见 `#2803`）只做**秒级快速反馈**，不决定能否合。为什么必须搬进 gate：独立 workflow 不在 required check 里，`#3174` 正文全空、连红两次照样合入（2026-11-18 实测）。

- ⚠️ **`ci.yml` 刻意不订阅 `pull_request.edited`**：订阅它会让 `cancel-in-progress: true` 取消正在跑的后端测试，而重跑里 `changes` 又把重活判跳过 ⇒ 可能「gate 绿、后端根本没跑」（假绿比红灯贵）。故改完正文要 `gh run rerun <run-id>` 或推一个提交；此时独立 workflow 会立刻刷新它自己的红绿，但那只是信号。
- **正文有预填充模板**：`.github/PULL_REQUEST_TEMPLATE.md`（2026-11-18 加）。网页开 PR 自动带上；命令行要走 `gh pr create -T .github/PULL_REQUEST_TEMPLATE.md`（或按同一骨架写 `--body-file`）——**`--fill` 不读模板**，它只取提交信息。此前没有模板，于是每个 PR 都手抄四问，手抄漏一节就被守卫判红（`#3174` 正文全空即是此形态）。
- 模板里的填写提示写成 HTML 注释，守卫**先剥注释再判定**（第三层判据）⇒ 一份没人动过的模板照样判红。**预填充省的是抄结构，不是省思考**：若让注释算内容，模板就等于给所有 PR 预置了通过样本，那是把闸门关掉还留着灯。
- 判据脚本 `scripts/guard_pr_four_questions.mjs`：PR 描述须含四问小节——**谁的什么问题 / 验收标准 / 风险 / 替代方案**；
- **验收标准每条须带判据引用**（`scripts/guard_pr_four_questions.mjs` 第二层判据）：反引号里的测试名 / 文件 / 命令，或 `测试：` / `判据：` / `走查：` / `验证：` 等冒号前缀标记；真机走查类验收没有测试名，写「走查：dev 环境点击截图」即合格。这拦的是「验收标准写成愿望清单」——条目既无测试名也无走查点，收口时只能靠回忆判断过没过（#2449）；
- **只检查「有没有写」，不判断「写得对不对」**。这是有意的降级：「需求是否合理」是主观判断（写进文档就会被绕开），「有没有写这四行」是客观存在性（CI 拦得住）。守卫保证的是**判断发生过并留下痕迹**，四问内容是否成立仍由 owner 评审时判断；
- 「风险」写「无风险」算通过，**留空标题不算**（有标题没思考是最常见的假通过）；
- 豁免：机器人作者（dependabot / github-actions / claude …）/ draft PR / 描述含 `four-questions-skip`（豁免留痕）。**豁免面收得越紧，守卫活得越久**——天天误伤真实工作就没人看它了；
- 回归网 `scripts/tests/guard_pr_four_questions.test.js`（含证伪探针：删掉豁免、把「空标题算通过」写松，都必须被抓住）。

### 自动关闭关联 issue（dev 合入即关）

- 工作流 `.github/workflows/close-linked-issues.yml` 在 **PR 合入 `dev`** 时解析 PR 正文里的 closing keyword（`Closes` / `Fixes` / `Resolves #N`），关闭对应 issue。
- **为什么需要它**：GitHub **只在 PR 目标为仓库默认分支时**解释 closing keyword；本仓默认分支是 `main`，而功能 PR 一律 base=`dev` ⇒ 关键字**被完全忽略（连 link 都不建）**。实测（2026-09-24）最近 100 个已关闭 PR 里 **15 个**正文写了 `Closes #NNNN`，**全部无效**，issue 每次靠人肉关。
- **发版 PR（`dev → main`）不需要它**：那个方向的目标就是默认分支，GitHub 原生就会关；本 workflow 显式只处理 `base.ref == 'dev'`。
- 解析器**单一来源** `scripts/close_linked_issues.js`（不内联进 YAML），纯函数部分由 `scripts/tests/close_linked_issues.test.js` 钉住，随「守卫:脚本单测 (scripts)」job 跑。
- **边界**：围栏代码块 / 行内代码内的关键字**不匹配**（正文里讲解该机制时不误伤）；跨仓 `owner/repo#N` **不操作**；引用 PR 自身编号不关；已关闭的跳过（幂等）；引用的是 PR 而非 issue 时跳过。
- **红绿语义**：单个目标失败只告警；**全部**目标失败才红 —— 避免「本该关却没关」以绿灯静默溜过。
- 手动复检：`workflow_dispatch` 传 `pr_number`；`dry_run=true` 只报告不实际关闭。
- ⚠️ **判断卡是否「被自动关」看 actor，别再看时间差**：issue 时间线里 `closed` 的 `actor` 是 **`github-actions[bot]`** ⇒ 本 workflow 关的；是**人** ⇒ 人肉关。
  （旧的「`closed` 距 merge ≈ 1 秒 = 自动关」判据**只适用于 GitHub 原生路径**，即 base=`main` 的合并；base=`dev` 现在走本 workflow，多了 job 排队与执行时间，几秒到几十秒都正常。）
  推论不变：**不要依赖 PR 正文的 `Closes #` 判断卡是否已关**，去 issue 时间线看。
- ✅ **已端到端验证**（2026-09-24，PR #1684）：自动路径 run `36013544058` 在合并后 **3 秒**起跑、job 未被跳过；
  手动路径 run `36013935960`（`workflow_dispatch` + `pr_number=1684`）成功关闭 #1683 —— 日志为
  `已关闭 #1683「…」—— 由 #1684 合入 dev 触发。`，issue 时间线里 `closed` 的 actor 即 `github-actions[bot]`。
- ⚠️ **两种「静默空跑」形态**（run 变绿但什么都没关，**只有看日志里的 `##[notice]` 才发现**）：
  ① 正文**只在行内代码 / 代码块里**提到关键字（讲解本机制时举 `` `Closes #123` `` 为例）—— `stripCode` 会剔除，这是**有意**的；
  ② 正文**只是用文字描述**「本 PR 带关键字」而**没有真的写下那一行** —— 实测踩过（#1684 的第一次自动运行正是此因）。
  ⇒ 作者自查：`grep -nE '\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\b *:? *(#[0-9]+|https://github\.com/)'` 有命中、且**不在代码里**，才算真写了。
- ⚠️ **第三种静默空跑：`Closes` 后写完整链接**（2026-12-20 实测，源 GitHub `#3801`）。本仓跨仓引用规则要求 GitHub 编号写完整链接，于是 PR 正文自然写成 `Closes https://github.com/imoyao/fundmate/issues/3801`；旧解析器只认 `#N` ⇒ 正文里「没有关键字」⇒ run 1405 报绿空跑、卡一直没自动关。解析器已收 `https://github.com/<owner>/<repo>/issues/<N>`（`/pull/<N>` 同收，指向 PR 时按自身编号排除），四处同口径：`scripts/close_linked_issues.js` / `scripts/release_readiness.py`（`closers_in` / `cross_repo_closers`） / `scripts/issue_health_scan.py`（`CLOSER_KW`）。（另含认领用的 `parseLinkedIssues`，它要把 `repo` 传给 `parseClosingKeywords`，不传时本仓完整链接被判成跨仓而丢掉——同一天实测踩到）；回归网在三份 `scripts/tests/*.test.js` 各加了一条。

### 失实信息修正纪律

- 既有 issue 的正文若被发现失实（如快照数字、状态描述与真实不符），**用评论（`gh issue comment`）追加更正，禁止用 `gh issue edit` 覆盖原正文**（遵循 AGENTS.md「追加请续帖」）。误关须 `gh issue reopen` 并留痕。
- 确需修正正文的极特殊场景，先在原 issue 评论说明、再 edit，且保留历史可追溯到评论。
- **CNB 镜像卡同样适用本条**（#120）：镜像卡的问题不是「正文被改乱」，而是**永远停在建卡快照**——GitHub 侧后来的更正传不过来，而镜像卡是只读的、下一个人不知道要去 GitHub 看。故：
  - 镜像卡正文顶部（`build_body` 生成的溯源块）已写明「**建卡时快照**（截至建卡日期）、正文行号可能与当前代码不一致、**以 GitHub 为准**」，并提供更正路径；
  - 更正**写在镜像卡的评论区**（正文仍只增不覆盖），格式固定：

    ```text
    ## 更正（YYYY-MM-DD）
    - ❌ 正文「…」→ ✅ 实际「…」（依据：PR #xxx / commit 短号）
    ```

  - 用 `python scripts/bridge/mirror_correction.py add --cnb <编号> --date <日期> --correction '<一条更正>'` 生成（默认 dry-run，加 `--apply` 真正发布；幂等，重复执行只发一次，返工用 `--force`）；`list --cnb <编号>` 看某张卡已记的更正。
  - 边界：**只往 CNB 写，绝不回写 GitHub**；不动镜像卡正文、标签与状态；脚本会拒绝往非镜像卡（人工卡）写更正。
- **CNB 本地卡**（只对 CNB 有效、**不进 GitHub** 的卡，D49 / CNB #117）：  <!-- cross-repo-ref-allow -->
  - 判据是「这张卡的存在意义是否依赖 CNB 这个环境」——`CNB_TOKEN` 构建内注入、`cnb` CLI、
    `.cnb.yml` cron 语义、CNB 自身镜像链路取舍等，镜像到 GitHub 读起来会莫名其妙；
  - **开卡时就声明**，两种任选（都认）：正文顶部写 `> 📍 **CNB 本地卡**`，或挂 `CNB 本地` 标签；
  - **忘了声明也不会丢**：`python scripts/bridge/github_cnb_issues.py --report-local` 会把
    「无 `GitHub 同步` 标签 + 无幂等键」的卡兜底认成本地卡并报出来——但兜底是**猜**
    （报告里记为 `fallback`），所以**声明仍是正道**；
  - 若某张卡正文引用了 GitHub 侧卡，**写完整 URL** `https://github.com/imoyao/fundmate/issues/N`：
    回写作业（`cnb_github_backfill.py`）只认完整 URL，裸引用 `imoyao/fundmate#N` 会被
    **静默跳过**（该取舍是对的——写路径认错会把评论贴到别人卡上；`--report-local` 会把
    这类卡单独标出来供人判断）。
  - **结论需要 GitHub 侧看见时，用推广通道**（D56，源 CNB #172）：  <!-- cross-repo-ref-allow -->
    `python scripts/bridge/local_card_promote.py --list` 列候选，
    `--cnb <编号> --title '<标题>' --body-file <utf8正文> --apply` 执行。它做三步且顺序固定
    （GitHub 建卡 → **CNB 原卡评论区留一条完整 URL 的链** → 刷新镜像），缺一条就等于没推成。
    **这是人工决定的动作，不是自动镜像**——推广后原卡与 GitHub 新卡是两张卡，靠那条链接互相指认。

---

## 双库架构 Issue 治理（里程碑 #14）

> 统一管理里程碑：**双库架构 / DB Multi-Engine（#14）**。目的：防止双库/数据域相关工作再度陷入 issue 散落、重复、噪音失控（参考 #1287 看板整理）。所有相关 issue 创建后**必须**归入本里程碑，并在本节登记映射。权威标准仍是 `docs/dev/db-data-domain.md` 与本节「数据域架构（双引擎硬规则）」。

### 本次工作记录（2026-09-02）

- **确认「表→域」归属逻辑已存在**：`backend/app/core/db_factory.py` 的 `DATA_DOMAIN_REGISTRY`（`tables_by_domain` / `validate_domain_labels` 做分组与启动校验），权威文档 `docs/dev/db-data-domain.md`（v1，2026-08-18）。新增表必须先登记注册表，未登记会被启动校验拦截（硬规则 §1）。本次双库路由**复用该注册表**，不另起炉灶。
- **完成 #1085 双库模式就绪**：业务层按表路由——user 域请求落到 user 引擎、market 域落到 app 引擎，调用点零改动。
- **修复并关闭 #1219**：双库模式 `_seed_default_identity` 跨域写入 market 引擎（此前 `tests/core/test_db_data_domain.py` 2 项失败），复跑 `10 passed`。
- **关联图**已发布于 #1085 评论（依赖链：#894/#1028 奠定引擎 → #1085 路由 → #1232 对账框架）。

### Issue ↔ 里程碑 #14 映射

| Issue | 角色 | 状态 |
|-------|------|------|
| #894  | 引擎地基：部署形态、Turso 双备份、日志追踪选型（Q1-RED） | OPEN   |
| #1028 | 独立 dev Supabase 项目 + 前端隔离切换（Q1-RED） | OPEN   |
| #1085 | 双库模式就绪：user 域路由到 user 引擎（hub） | OPEN   |
| #809  | 数据库存储选型调研（早期） | OPEN   |
| #896  | 数据库成本决策（Supabase vs 腾讯云） | OPEN   |
| #979  | Supabase vs Neon 选择建议（灾备延后） | OPEN   |
| #825  | DB 下载导入层（快照导出/导入，full-sync 限范围） | OPEN   |
| #824  | 同步按需回填 + T 日不回填 + sync 入口职责 | OPEN   |
| #1036 | 启动期数据库结构校验守卫（已闭环） | CLOSED |
| #1219 | 双库模式跨域写入 bug（test_db_data_domain，已闭环） | CLOSED |
| #1232 | 统一对账工作台（三域统一，依赖 #1085 路由） | OPEN   |
| #1435 | 线上 SaaS 数据分层与多库选型：热 / 温 / 冷（决策卡，不排期实现） | OPEN   |
| #1513 | 技术债：`app/core/database.py` 导入期即建双域 engine（缺一个驱动就让整个后端不可导入） | OPEN   |

### 防 issue 失控 / 噪音规则

1. **归入里程碑**：任何双引擎 / 数据域 / 数据库架构类 issue 创建后**必须**指派到里程碑 #14，禁止散落（避免 #1287 式「未挂里程碑清零」重演）。
2. **单 issue 单事项**：遵循「Issue 原子化约束」；双库相关的新表登记、护栏补充、迁移脚本等若属同一主题，尽量在既有 issue / 评论续帖，不为每个小改动另开新卡。
3. **新增表走注册表，不另开 issue**：加表时改 `DATA_DOMAIN_REGISTRY` + `docs/dev/db-data-domain.md` + 启动校验即可；仅在发现注册表/文档漂移（孤儿项、缺登记）时才开 issue，并立即归入 #14。
4. **关联不靠重复卡片**：跨域/引擎讨论集中在 hub issue（#1085 / #894 / #1232）评论区互链，用 `#xxx` 引用，避免复制多张相似卡。
5. **闭环即清理**：完成并验收后及时关闭（遵循「Issue 关闭纪律」），关闭前把遗留项拆新卡并互相关联。
6. **定期巡检**：结合 #1287 的里程碑复核节奏，确认无 issue 长期游离于里程碑之外。

---

## 自动化工具

### 临时文件清理（`backend/scripts/cleanup_temp.py`）

- **WHY**：规避 IDE 删除工具被拦截或静默失败，统一收口删除操作。
- **默认 DRY-RUN**：只列出待删文件，不真正删除。
- **必须显式传 `--apply`** 才执行删除。
- **安全闸门**：每个待删文件经 `git ls-files` 核验，未跟踪（或被 `.gitignore` 忽略）才允许删除，已跟踪文件跳过。
- **用法**：

  ```bash
  cd backend
  pdm run python backend/scripts/cleanup_temp.py --file ../x.ps1 --file ../y.txt  # dry-run
  pdm run python backend/scripts/cleanup_temp.py --file ../x.ps1 --apply          # 真正删除
  ```

- **适用模式**：默认匹配 `.tmp_*`、`_commit_*`、`_commit_msg_*`、`_cleanup_*`，可用 `--pattern` 追加。

### 代码提交工具（`scripts/commit_changes.py`）

- **WHY**：绕过 IDE 提交审批卡点，实现无人值守提交。
- **默认 DRY-RUN**：展示提交文件清单和提交信息全文。
- **必须显式传 `--apply`** 才执行 `git commit`，可选 `--push`。
- **提交信息走文件**：`--message-file` 指定 UTF-8 文件，禁止内联中文。
- **永不 `--no-verify`**：pre-commit 守卫始终生效。
- **用法**：

  ```bash
  python scripts/commit_changes.py --files a.py b.py --message-file .git/COMMIT_MSG  # dry-run
  python scripts/commit_changes.py --files a.py b.py --message-file .git/COMMIT_MSG --apply --push
  ```



---

## Agent 操作套路（流程层）

本文件是**规范层**：必须遵守什么。**流程层**（遇到 X 时一步步怎么做、踩过哪些坑）独立维护在私有仓
[`ddb-skills`](https://github.com/imoyao/ddb-skills)，索引只在**该仓 `README.md` 的一张表**里。

- 覆盖场景：PR 冲突 / CI 飘红、发版判定、卡片进度核实、一次性数据清洗、后端结构审查开卡、接口慢、批跑失败、新数据源落库前打点、浏览器走查。
- **只留指针，不复制正文，也不复制索引表** —— 两份索引必然漂移，读者会不知道该信哪份。
- 本机安装（Windows 目录 junction，改仓库即刻生效，无需重新复制）：

  ```bash
  pwsh -File <ddb-skills>/scripts/link-skills.ps1 -Apply -Relink
  ```

- 新增 / 修改 skill 后跑该仓 pre-commit 守卫：索引集合相等 + 无本机路径残留（`scripts/check_index.py`、`scripts/desensitize.py --check`）。
- 与 fundmate 无关的方法论（本地绿 / CI 红归因、worktree 脏改动定性、Actions 慢、批量 issue）也在该仓 `general/` 下。

---

## 协作规范

### GitHub Issue / Discussion / PR 创建（自动化通道）

- **环境**：必须 UTF-8（`export LANG=C.UTF-8; export LC_ALL=C.UTF-8`；Python 设 `PYTHONUTF8=1`）。
- **中文内容**：正文一律用 `--body-file` / `-F` 传入 UTF-8 无 BOM 文件，禁止内联中文变量。**`gh issue create` 没有 `--title-file`**（gh 2.97.0 实测 `unknown flag`，2026-10-12；此前本行记载有误）：issue 标题与 PR 标题同理禁止内联中文，正确做法是先用 ASCII 占位标题建卡，再用 UTF-8 JSON 文件 `gh api -X PATCH repos/<owner/repo>/issues/<n> --input title.json` 修正（`title.json` 形如 `{"title": "中文标题"}`，由写文件工具生成，禁止内联中文），随后按下方「回读校验」确认。
- **PR 标题（高频踩坑点）**：`gh pr create` **不支持 `--title-file`**，故严禁 `gh pr create --title "中文…"` 内联传标题——Windows GBK 控制台会把中文按代码页 936 编码，gh 收到 GBK 字节却当 UTF-8 发给 GitHub，标题被永久存成乱码（正文 body 走 `--body-file`/`-F` 不受影响）。正确做法二选一：
  1. **首选 `gh pr create --fill`**：标题与正文直接取自最新提交信息（git 内为干净 UTF-8），完全绕开内联中文；
  2. 确需显式标题时：先 `gh pr create` 建空标题 PR，再用 UTF-8 JSON 文件 `gh api -X PATCH repos/<owner>/<repo>/pulls/<n> --input title.json` 修正（`title.json` 用 `write_to_file` 生成，禁止内联）。
- **守卫盲区**：mojibake 守卫只扫「仓库内文件 + git 提交信息」，PR 标题存在 GitHub、不在仓库内，守卫无法覆盖。因此 PR 标题的干净只能靠创建时走 UTF-8 安全通道，无 CI 兜底。
- **回读校验**：创建后立即 `gh issue view <n> --json title`（或 `gh api .../pulls/<n> --jq .title`）确认中文无乱码；发现乱码用上面 PATCH 方式修正，不要删除重建。

### Issue 原子化约束

- **一个 issue 只承载一件事**，不相关的内容拆分为多个 issue，用引用（`#xxx`）串联。
- **追加请续帖**：在已有 issue 上补充新结论时用评论（comment），禁止用 `gh issue edit` 覆盖原正文。
- **超长即拆分信号**：当 issue 混入第二、第三件事时，新建独立 issue 并引用回原 issue。
- **关闭即终点**：仅当该 issue 对应的事项真正完成才可关闭。

#### 「同主题」还是「跨主题」——可操作判据（2026-10-11 补，源 CNB #118）

上面那条「跨主题必须拆卡」缺一个判断标准，于是**每张卡都能被解释成「同主题」**。逐条问这四句，
**任一命中即跨主题，必须拆卡**：

1. **验收标准是同一套吗？** 拆开后能否各自独立通过 / 独立失败？能 → 跨主题。
   反例（CNB #106 / GitHub #2034 原文）：  <!-- cross-repo-ref-allow -->UI 措辞、产品布局、跨卡耦合（#2033）、未定产品决策
   四件事装一张卡，验收标准、决策人、动手时机**各不相同**。
2. **动手时机相同吗？** 一件「现在就改 1 行」、另一件「等产品拍板」→ 跨主题。
   同主题的典型长相：**同一处代码、同一次改动、同一个验收口**。
3. **决策人 / 前置依赖相同吗？** 一件等 A 拍板、另一件等 B 拍板 → 跨主题。
4. **「部分完成」时你关得掉这张卡吗？** 关不掉（因为剩下那半是另一件事）→ 跨主题。
   这条最实用：**一张卡「部分完成」就关不掉，本身就是拆卡信号**。

反过来，**同主题必须续帖**的情形：同一处代码的后续发现、同一问题的补充证据、
同一结论的修正。判据是「**删掉先发那条，后发还看得懂吗**」——看不懂就是新主题。

> 症状诊断（源 #118 的实测）：为一张卡做 **4 轮代码核对、改 2 次结论**，
> 说明卡面承载的信息量已超过「一件事」的量级。核对成本高不是罪，**结论反复变化**才是。

#### 卡面引用具体行号时：必须带 `@ref`，核对前先 `git show`（2026-10-11 补，源 CNB #118）

- **写卡时**：引用 `path/to/File.vue:119-130` 一律写成 `path/to/File.vue@origin/dev:119-130`。
  不写 `@ref`，核对者不知道拿哪个版本比——**卡面描述的可能是两个版本之前的代码**。
- **动手前**：先 `git show <ref>:<file>` 确认该行仍在，再改代码。
- **机械化核对**（不要再靠肉眼）：

  ```bash
  # 单张卡面 / 本地文件
  python scripts/bridge/check_issue_refs.py --issue 2034 --ref origin/dev
  python scripts/bridge/check_issue_refs.py --file card.md --strict-ref
  # 全部 CNB 镜像卡（只报告，不改卡）
  python scripts/bridge/check_mirror_refs.py --report
  ```

  首轮实测（2026-10-11，110 张镜像卡）报出 **3 张卡 / 4 条失效引用**，逐条核实为真——
  例如 CNB #56（GitHub imoyao/fundmate#1095）引用  <!-- cross-repo-ref-allow --> `portfolios/views.py:214-215`，该文件**只有 166 行**。

#### 核对结论写在哪（2026-10-11 补，源 CNB #118）

**写在被核对的那张卡上**，不要只写在工具注释 / 分支 / 新开的卡里——
下一轮核对的人**仍然要重做一遍**，因为结论不在他读的地方。

优先级：① 被核对卡片的**新增评论**（禁止改原正文，遵循「失实信息修正纪律」）→
② 若结论改变了原卡范围，同时在被引用卡上链回。**镜像卡同理**：卡面失实就在镜像卡评论区
追加更正（CNB #120），不要另开一张卡与原文并存且互不指向。

### Issue 关闭纪律（禁止以 PR 状态代替验收）

- **关闭前必须逐条核对验收**：关闭 issue 前，必须逐条核对本 issue 的「要做的事」与「验收标准」，逐项确认已达成，或明确记录未达成项及其归属后方可关闭。**禁止以「PR 已合并 / merged」代替验收**——PR 合并仅代表代码合入，不代表验收标准达成，PR 范围可能小于 issue 范围（#1177 的 PR #1188 只覆盖导入路径，却据此关闭了整张卡）。
- **PR 声明「另立单跟进」必须当场开单**：PR 正文出现「后续处理 / 另立单跟进 / 不在本次范围」等表述时，必须在合并**同时**创建对应 issue 并在原 issue 评论中关联编号；否则原 issue 不得关闭，避免剩余项无 issue 承载（#1177 的 PR 写了「另立单跟进」却未开单）。
- **范围外发现项不得悬空**：实现中发现本 issue 范围外的问题（如其他页面同样存在假数据），要么本卡处理，要么新建 issue 并在本卡评论写明归属；**禁止仅在 PR 正文写「由 #xxx 接管」而不核实 #xxx 是否真覆盖**（#1171 的 PR 声明顶部汇总卡片假数据由 #1014 接管，核实后 #1014 并不覆盖，须补 #1195）。
- **误关须更正留痕**：发现误关立即 `gh issue reopen`，并追加评论说明「误关原因 / 已完成部分 / 未完成部分 / 后续处置」，不得静默重开或抹去痕迹。
- **部分完成时拆卡转移，不要长期挂起**：若 issue **主体已达成**、只剩范围外的遗留项，正确做法是——
  ① 把遗留项**拆成新 issue**；② 在**旧 issue 与新 issue 上互相评论关联**（旧→新「遗留项已转至 #x，本卡关闭」，
  新→旧「遗留自 #y」）；③ **关闭旧 issue**。遗留项有新卡承载即不再悬空，旧卡也不必为了等零碎剩余
  一直 OPEN。判断标准是「**主体验收是否达成**」，而不是「是否还剩一点没做」——
  后者会让几乎所有 issue 永远关不掉，看板随之失去信噪比。
  反例：#1177 导入路径已达成，却因两项遗留（手动记账入口白名单、OP_TYPE_LABEL）整卡重开，
  正确做法应为拆新卡承接遗留、互相关联后关闭 #1177。

### 禁止武断执行

- **删除/移除/覆盖/丢弃**等破坏性操作前必须核实内容价值：
  1. 读内容了吗？
  2. 是否有参考价值 / 是否已被代码实现？
  3. 删了能否恢复？
- 高价值内容（竞品调研、数据源清单、路线图、设计基线、历史笔记）即使 issue/讨论已关闭，也应**打 `归档` 标签 + Status=Done** 保留在看板，而非删除。
- 整理看板 ≠ 清空，双维度分组（活跃/归档）是目标。

### Issue 优先级与 Project 看板

- 内置字段 **`象阵`**（Q1:RED 重要紧急 / Q2:YELLOW 重要不紧急 / Q3:GREEN 紧急不重要 / Q4:GRAY 不重要不紧急）。
- 创建/处理 issue 时务必用 `象阵` 标优先级，**禁止另建 priority 字段**。
- **注意：该字段在 GitHub 上的实际名称是 `象阵`（U+8C61 U+9635），不是 `象限`** —— 2026-09-11 经 GraphQL 实测确认（`fields` 返回 `name: "象阵"`，id 与本文件所载 field id 一致）；此前本文件写作「象限」，会误导按名查字段的操作。
- 看板操作：`gh project item-add 3 --owner imoyao --url <issue-url>`，然后 GraphQL 更新 `singleSelectOptionId`（Q1=`84f4167a` / Q2=`2aead21d` / Q3=`3ea6e338` / Q4=`d3517118`，field id=`PVTSSF_lAHOAV6ff84AAot3zhaGpdo`）。
  - 实测补充（2026-09-11）：`gh project item-add` 在本机 token 下**可能静默不生效**（exit 0 但条目未入板）。可靠做法是直接调 GraphQL `addProjectV2ItemById(input: {projectId, contentId: <issue node_id>})`，再用 `updateProjectV2ItemFieldValue` 设置 `象阵` 与 `Status`。
- **治理纪律**：路线图/未来设想类 issue 打 `归档` 标签并关闭（不删除），引用到索引 #920。

### AI 自动提交标注

所有由 AI 工具（CodeBuddy / OpenCode / 远程 agent 等）主动提交或经用户指示提交的代码改动，必须：

- 在提交信息中追加 footer：
  - `[AI 自动提交]`
  - `AI-Committed-By: <实际提交者>`（如实填写具体工具名，禁止一律写“CodeBuddy AI”）
- 遵守 conventional commits 和所有守卫。

### AI 编码防乱码规则

- 所有含中文的文本文件（`.md`、`.py`、`.vue` 等）必须保存为合法 UTF-8，内容可读中文。
- 写入时确保整个链路 UTF-8 端到端，禁止 GBK/Latin-1 解码后再存为 UTF-8（二次编码导致 mojibake）。
- **提交信息同样受约束**：`pre-commit` 的 `guard-mojibake-commit-msg` 钩子会在 `commit-msg` 阶段拦截乱码提交信息；CI 的 `mojibake_guard` job 作为兜底，扫描 PR 变更文件，防止经 `--no-verify` 或 `gh api` / MCP 直推绕过本地钩子。
- **禁止 `git commit -m "中文..."` 内联写法**（PowerShell 等控制台会把中文按 GBK 传给 git 造成永久乱码历史）。一律用 `git commit -F <utf8文件>` 或 `scripts/commit_changes.py --message-file <...>`。
- 本地 `guard_mojibake.py`（文件）与 `guard-mojibake-commit-msg`（提交信息）会拦截疑似乱码，禁止 `--no-verify` 绕过。

### AI 编码防密钥硬编码（强制，2026-10-21）

- **Token / API Key / Cookie 一律禁止写进仓库文件**（文档、代码、注释、测试夹具、提交信息、PR 正文），只能读环境变量（如 `WIND_MCP_TOKEN` / `QIEMAN_API_KEY`）；示例一律写 `xxxx`。判据 `scripts/guard_no_hardcoded_secrets.py`（并入 `ci.yml` 的 `scripts_test`，阻断）。
- 白名单只认**语义**、不按路径开口子：占位值（含 `test` / `fake` / `xxxx` 等）与 Supabase `anon` key（JWT payload `role=anon`，公开是设计如此）放行，同形的 `service_role` key 必须报。判据同上（`scripts/guard_no_hardcoded_secrets.py`）。
- 边界（**不覆盖**提交信息 / PR 正文 / 历史提交 / 运行时拼接）见该守卫 docstring；凭据分层（系统 Token vs 用户 Token）与上位设计见 `docs/dev/mcp-integration.md` §1、§5。

---

## 常用命令速查

| 场景 | 命令 |
|------|------|
| 一键启动（根目录） | `./scripts/dev.sh`（macOS/Linux/WSL）或 `dev.cmd`（Windows） |
| 后端测试 | `cd backend && pdm run pytest -p no:xdist` |
| 后端 Lint | `cd backend && pdm run ruff check .` |
| 后端格式 | `cd backend && pdm run ruff format .` |
| 前端类型检查 | `cd frontend && pnpm typecheck` |
| 前端 Lint | `cd frontend && pnpm lint` |
| 文档站开发 | `pnpm run docs:dev`（根目录） |
| 落地页构建 | 已移交 duoduobei-web，本仓不再构建（见 #918 块3） |
| 临时文件清理（dry-run） | `cd backend && pdm run python backend/scripts/cleanup_temp.py --file <path>` |
| 代码提交（dry-run） | `python scripts/commit_changes.py --files <...> --message-file <...>` |

---

*本文件为所有 AI / 开发者的强制性行为准则，与 `docs/spec/` 下的权威规范共同构成项目治理基础。如有冲突，以 `docs/spec/` 为准，但本文件中的硬约束（如分支、数据域、工具使用）优先级等同。*
