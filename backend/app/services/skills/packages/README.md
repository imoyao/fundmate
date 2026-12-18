# Skill packages（入库快照）

本目录存放随代码入库的 Skill 包（vendored），**不做运行时自动下载**。

## 目录约定

```
packages/<source>/<skill-name>/
  SKILL.md        # YAML frontmatter + 改写后的正文（L1）
  SOURCE.md       # repo / commit / path / license / 改写说明
  LICENSE         # 原始许可（如适用）
  references/     # 可选：L2 引用（仅 .md/.txt）
```

## 准入规则

- `name` 必须与目录名一致（小写连字符）。
- 默认 `runtime: none`、`entrypoint: null`；包内禁止可执行脚本 / shebang / 符号链接。
- 正文禁止提示注入模式与合规禁用词（建议买入 / 目标价 / 稳赚 / 必涨 等）。
- 每个包必须有 `SOURCE.md`；第三方来源需保留许可与来源 commit。

机器闸门：`python scripts/guard_skill_packages.py`（CI `scripts_test` 接入后自动运行）。
