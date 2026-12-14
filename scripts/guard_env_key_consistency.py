#!/usr/bin/env python3
"""守门：`backend/` 与 `frontend/` 下每个 env 文件的键，都必须在其 `.env.example` 里登记。

WHY
---
本仓的 env 配置是「本地明文 + 多文件」：后端一个 `.env`，前端按 Vite 模式拆成
`.env` / `.env.development` / `.env.production` / `.env.staging` / `.env.local`。
真实值不入库是刻意选择（本地明文可接受），但**键必须只有一处全集**——
`.env.example`。否则 A 文件新增一个键、模板不知道，换台机器照模板配就缺一项；
更隐蔽的是静默降级（`SUPABASE_URL` 缺失时 auth.py 只写 debug 并跳过验签），
服务照常起来，功能却不对。

实证（2026-12-10）：`backend/.env` 有 35 个键，其中 20 个在 `.env.example` 里
**完全没有**（`SUPABASE_URL` / `AUTH_ENABLED` / `MCP_CREDENTIAL_KEY` / `ARK_TIMEOUT` 等）；
前端 `.env.production` 的 `VITE_SUPABASE_COOKIE_DOMAIN`、`.env.local` 的
`VITE_DEMO_MODE` / `VITE_DEMO_USER_ID` 同样漏登记。已有四个守卫全绿——因为它们
判据分别是调度开关、密钥字面量、Supabase 凭证完整性与 CNB 引用结构，
**没有一条管「键集合一致性」**。

判据（只做这一件事，别扩）
--------------------------
1. 扫描 `backend/**/.env*` 与 `frontend/**/.env*`（排除 node_modules 等）。
2. 每个文件按「同目录 `.env.example` 优先，否则组级 `backend/.env.example` /
   `frontend/.env.example`」找模板：文件里出现的**每一个键**（含 `# KEY=` 注释形式）
   都必须出现在模板的键集合里。注释也算，因为注释掉的键仍是人抄配置时会看到的键。
3. 模板自身是键的全集定义，不参与第 2 条检查。
4. 不检查「模板里的键是否都有文件在用」——可选键本来就未必出现在任何本地文件里；
   也不检查代码读取集（那是另一个守门的职责），避免两处判据重叠。

⚠️ 失败态（拿不到输入 ≠ 输入为空）
两个组级模板任一读不到、或解析出 0 个键 ⇒ 退出码 2，不得当成通过。
「某组没有真实 env 文件」是正常形态（本地 `.env` 本就不入库），不算失败；
但扫描器连模板自身都扫不到 ⇒ 2（扫描器失明）。

用法
----
    python scripts/guard_env_key_consistency.py             # 校验（CI）
    python scripts/guard_env_key_consistency.py --report    # 附带打印扫描面
    python scripts/guard_env_key_consistency.py --root DIR  # 指向别的仓库副本

退出码：0 = 通过；1 = 有未登记键；2 = 拿不到输入（结论不可信）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCAN_DIRS = ('backend', 'frontend')
GROUP_EXAMPLE = {
    'backend': Path('backend/.env.example'),
    'frontend': Path('frontend/.env.example'),
}
# 与 guard_scheduler_env_example.py 同一形态：允许注释、export、键两侧空格。
ENV_LINE_RE = re.compile(r'^\s*(?:#\s*)?(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=', re.MULTILINE)
SKIP_PARTS = {
    'node_modules', '.git', '.venv', '__pycache__', '.pytest_cache', '.ruff_cache',
    'dist', 'build',
}


def parse_env_keys(text: str) -> list[tuple[int, str]]:
    """返回 [(行号, 键名)]；注释形式也算，键名只认大写下划线形态。"""
    out: list[tuple[int, str]] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        match = ENV_LINE_RE.match(line)
        if match:
            out.append((lineno, match.group(1)))
    return out


def discover_env_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for directory in SCAN_DIRS:
        base = root / directory
        if not base.exists():
            continue
        for path in base.rglob('.env*'):
            if not path.is_file() or any(part in SKIP_PARTS for part in path.parts):
                continue
            # 备份 / 临时快照不是配置入口，不应制造漂移警报。
            if '.bak' in path.name or path.name.endswith('.tmp'):
                continue
            found.append(path)
    return sorted(found)


def resolve_template(root: Path, path: Path) -> Path | None:
    """同目录 `.env.example` 优先（如 scripts/jigu_migration/），否则用组级模板。"""
    local = path.parent / '.env.example'
    if local.exists():
        return local
    parts = path.relative_to(root).parts
    group = GROUP_EXAMPLE.get(parts[0]) if parts else None
    return root / group if group is not None else None


def check_file(rel_path: str, text: str, template_keys: set[str]) -> list[str]:
    """返回该文件的未登记键问题列表；含行号便于直接定位。"""
    return [
        f'{rel_path}:{lineno} 的键 {key} 未在 .env.example 登记'
        for lineno, key in parse_env_keys(text)
        if key not in template_keys
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='env 文件键集合一致性守门')
    ap.add_argument('--quiet', action='store_true', help='只在失败时输出')
    ap.add_argument('--report', action='store_true', help='打印扫描面与每个文件的键数')
    ap.add_argument('--root', help='仓库根目录（默认取脚本所在仓库）')
    args = ap.parse_args(argv)

    # Windows 控制台默认 GBK，中文输出会直接崩掉守门。
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, 'reconfigure', None)
        if reconfigure is not None:
            try:
                reconfigure(encoding='utf-8')
            except (AttributeError, ValueError, OSError):
                pass

    root = Path(args.root).resolve() if args.root else REPO_ROOT
    templates = [root / value for value in GROUP_EXAMPLE.values()]
    missing_templates = [path for path in templates if not path.exists()]
    if missing_templates:
        for path in missing_templates:
            print(f'[FAIL] 找不到模板：{path}', file=sys.stderr)
        print('[FAIL] 结论不可信（拿不到输入 ≠ 输入为空）。', file=sys.stderr)
        return 2

    files = discover_env_files(root)
    # 模板本身就在扫描范围内；一个都扫不到说明扫描器失明，不能报绿。
    if not files:
        print('[FAIL] 扫描器没扫到任何 env 文件（含模板），结论不可信。', file=sys.stderr)
        return 2

    problems: list[str] = []
    empty_templates: list[Path] = []
    scanned: list[tuple[str, int, int]] = []
    for path in files:
        template = resolve_template(root, path)
        if template is None or not template.exists():
            problems.append(f'找不到 {path} 对应的 .env.example')
            continue
        template_keys = {key for _, key in parse_env_keys(template.read_text(encoding='utf-8'))}
        if not template_keys:
            empty_templates.append(template)
            continue
        rel_path = path.relative_to(root).as_posix()
        keys = parse_env_keys(path.read_text(encoding='utf-8', errors='replace'))
        scanned.append((rel_path, len({key for _, key in keys}), len(template_keys)))
        if path.resolve() == template.resolve():
            continue
        problems.extend(check_file(rel_path, path.read_text(encoding='utf-8', errors='replace'), template_keys))

    if empty_templates:
        for path in empty_templates:
            print(f'[FAIL] 模板没解析出任何键：{path}', file=sys.stderr)
        print('[FAIL] 结论不可信（拿不到输入 ≠ 输入为空）。', file=sys.stderr)
        return 2

    if args.report:
        print(f'[REPORT] 扫描 {len(files)} 个 env 文件：')
        for rel_path, count, template_count in scanned:
            print(f'  {rel_path}: {count} 键（模板 {template_count} 键）')

    if problems:
        print(f'[FAIL] env 键一致性守门失败（{len(problems)} 项）：', file=sys.stderr)
        for problem in problems:
            print(f'  · {problem}', file=sys.stderr)
        return 1

    if not args.quiet:
        print(f'[OK] env 键一致性守门通过：{len(files)} 个文件，键均在对应 .env.example 中登记。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
