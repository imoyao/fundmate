#!/usr/bin/env node
/**
 * 主仓只读保护的 PreToolUse 守卫（2026-12-26）。
 *
 * 背景：AGENTS.md:662-715 规定「主仓库 D:/codes/fundmate 常驻 dev，只跑 dev server；
 * 一切代码改动在独立 worktree 里做」。该约束此前只有文本，Agent 不读或不遵守时拦不住。
 * 本脚本由 .workbuddy/settings.json 的 PreToolUse hook 在工具执行前调用，
 * 命中「改写主仓工作区」时以退出码 2 + 详细理由阻断，让被拦者无需排查就知道原因与出路。
 *
 * 明确放行（用户 2026-12-26 拍板）：
 *   · git fetch / git pull / git ls-remote 等更新主仓远程分支与只读查询；
 *   · git worktree add（AGENTS.md:694 唯一允许在主仓执行的写元数据命令）；
 *   · gh 与所有读工具、worktree 内的全部改动、主仓 .workbuddy/ 与忽略产物目录；
 *   · 显式解锁：FUNDMATE_MAIN_WRITE_UNLOCK=1 且 FUNDMATE_MAIN_WRITE_BACKUP=<已备份路径>。
 *
 * 输入：stdin 为 WorkBuddy PreToolUse JSON（tool_name / tool_input / cwd）。
 * 输出：放行时静默 exit 0；阻断时 stdout 输出带 reason 的结构化 JSON 并 exit 2。
 */

import { pathToFileURL } from "node:url";

const DEFAULT_MAIN_ROOT = "D:/codes/fundmate";

const EDIT_TOOLS = new Set([
  "Edit",
  "Write",
  "NotebookEdit",
  "MultiEdit",
  "str_replace_editor",
]);
const SHELL_TOOLS = new Set(["Bash", "PowerShell", "Shell"]);

// 改写工作区 / .git 状态的 git 子命令（放行清单见 ALLOWED_GIT_SUBCOMMANDS）
const GIT_WRITE_SUBCOMMANDS = new Set([
  "checkout",
  "switch",
  "restore",
  "reset",
  "stash",
  "rebase",
  "add",
  "commit",
  "clean",
  "apply",
  "am",
  "cherry-pick",
  "merge",
  "revert",
  "bisect",
  "notes",
  "update-index",
  "update-ref",
]);

// 明确放行的 git 子命令（远端同步 + 只读查询）
const ALLOWED_GIT_SUBCOMMANDS = new Set([
  "fetch",
  "pull",
  "ls-remote",
  "log",
  "status",
  "diff",
  "show",
  "cat-file",
  "rev-parse",
  "rev-list",
  "merge-base",
  "remote",
  "describe",
  "blame",
  "grep",
  "shortlog",
  "count-objects",
  "for-each-ref",
  "worktree",
  "branch",
  "tag",
  "config",
  "version",
  "help",
]);

// 主仓内允许写入的本地目录（工具状态、依赖与构建产物）
const IGNORED_SEGMENTS = [
  "/.workbuddy/",
  "/.git/",
  "/node_modules/",
  "/.venv/",
  "/__pycache__/",
  "/.pytest_cache/",
  "/.ruff_cache/",
  "/frontend/dist/",
  "/frontend/.vite/",
  "/frontend/playwright-report/",
  "/frontend/test-results/",
  "/artifacts/",
  "/.perch/",
];

/** 归一化路径：统一斜杠、MSYS /d/... → D:/...、去尾斜杠。比较时忽略大小写。 */
export function normalizePath(raw) {
  if (typeof raw !== "string" || !raw.trim()) return "";
  let p = raw.trim().replace(/\\/g, "/").replace(/^"|"$/g, "");
  const msys = /^\/([a-zA-Z])\/(.*)$/.exec(p);
  if (msys) p = `${msys[1].toUpperCase()}:/${msys[2]}`;
  while (p.length > 3 && p.endsWith("/")) p = p.slice(0, -1);
  return p;
}

function eqPath(a, b) {
  return normalizePath(a).toLowerCase() === normalizePath(b).toLowerCase();
}

function stripTrailingSlash(p) {
  return p.length > 3 && p.endsWith("/") ? p.slice(0, -1) : p;
}

/** 是否位于主仓工作区内（含主仓本身）。 */
export function isInsideMain(raw, mainRoot = DEFAULT_MAIN_ROOT) {
  const main = normalizePath(mainRoot).toLowerCase();
  const p = normalizePath(raw).toLowerCase();
  return Boolean(p) && (p === main || p.startsWith(`${main}/`));
}

/** 主仓内允许写入的本地路径（.workbuddy/ 与忽略产物）。 */
export function isAllowedMainPath(raw, mainRoot = DEFAULT_MAIN_ROOT) {
  const main = stripTrailingSlash(normalizePath(mainRoot)).toLowerCase();
  const p = normalizePath(raw).toLowerCase();
  if (!isInsideMain(p, main)) return true;
  const rel = p === main ? "" : p.slice(main.length);
  return IGNORED_SEGMENTS.some((seg) => rel.startsWith(seg) || rel.includes(seg));
}

/** 按 shell 连接符切段，做基本引号保护，避免复合命令夹带绕过。 */
export function splitCommands(command) {
  if (typeof command !== "string") return [];
  const out = [];
  let buf = "";
  let quote = "";
  for (let i = 0; i < command.length; i += 1) {
    const ch = command[i];
    if (quote) {
      buf += ch;
      if (ch === quote && command[i - 1] !== "\\") quote = "";
      continue;
    }
    if (ch === "'" || ch === '"') {
      quote = ch;
      buf += ch;
      continue;
    }
    if (ch === "\n" || ch === ";" || ch === "|" || ch === "&") {
      if (buf.trim()) out.push(buf.trim());
      buf = "";
      continue;
    }
    buf += ch;
  }
  if (buf.trim()) out.push(buf.trim());
  return out;
}

/** 剥离 git 全局选项，返回子命令与 -C 指定的目录。 */
export function parseGitSegment(seg) {
  const tokens = seg.match(/(?:[^\s"']+|"[^"]*"|'[^']*')+/g) || [];
  if (!tokens.length || tokens[0] !== "git") return null;
  const cPaths = [];
  let i = 1;
  for (; i < tokens.length; i += 1) {
    const t = tokens[i];
    if (t === "-C" || t === "--git-dir" || t === "--work-tree") {
      if (tokens[i + 1]) cPaths.push(tokens[i + 1]);
      i += 1;
      continue;
    }
    if (t.startsWith("-C") && t.length > 2) {
      cPaths.push(t.slice(2));
      continue;
    }
    if (t === "-c" || t === "--config-env") {
      i += 1; // 跳过 -c key=value 的参数
      continue;
    }
    if (t.startsWith("-")) continue;
    break;
  }
  return { sub: tokens[i] || "", cPaths, tokens: tokens.slice(i) };
}

/** 从命令段中提取可能与主仓相交的路径 token。 */
function extractPathTokens(seg, cwd) {
  const tokens = seg.match(/(?:[^\s"']+|"[^"]*"|'[^']*')+/g) || [];
  const candidates = [];
  for (const raw of tokens) {
    const clean = raw.replace(/^"|"$/g, "").replace(/^'|'$/g, "");
    if (/^[A-Za-z]:\//.test(clean) || /^\/[a-zA-Z]\//.test(clean) || clean.startsWith("/")) {
      candidates.push(clean);
      continue;
    }
    if (/^[A-Za-z]:\\/.test(clean)) {
      candidates.push(clean);
      continue;
    }
    if (
      cwd &&
      (clean.includes("/") || clean.includes("\\")) &&
      !clean.startsWith("-") &&
      !clean.includes("=") &&
      !/^(https?|ssh|git@)/.test(clean)
    ) {
      candidates.push(`${cwd.replace(/\\/g, "/")}/${clean}`);
    }
  }
  return candidates;
}

function hasShellWriteRedirection(seg) {
  return />>|(?<![0-9])>(?![0-9&=])|\btee\b/.test(seg);
}

function isShellFileCommand(first) {
  return new Set([
    "rm",
    "rmdir",
    "del",
    "erase",
    "remove-item",
    "mv",
    "move",
    "cp",
    "copy",
    "tee",
    "truncate",
    "touch",
    "install",
    "git-apply",
  ]).has(first.toLowerCase());
}

function buildDenyReason(hit, input, mainRoot) {
  const where = hit.target ? `\n涉及路径：${hit.target}` : "";
  const source = hit.source ? `\n命中动作：${hit.source}` : "";
  return [
    `[BLOCKED] 主仓只读保护：禁止在主仓 ${mainRoot} 内改写工作区文件。`,
    source,
    where,
    "",
    "为什么：AGENTS.md:662-715 规定主仓只跑 dev server / 同步远端，一切代码改动在独立 worktree 做；",
    "此前这条约束只写在文档里，Agent 不遵守时拦不住，故加了工具调用前的硬闸门。",
    "",
    "正确做法（主仓零改动）：",
    "  1) 只读导出：git -C D:/codes/fundmate diff > D:/codes/_bk/work.patch（未跟踪文件一并复制）",
    "  2) 开 worktree：git -C D:/codes/fundmate worktree add ../fundmate-<issue> -b <type>/<issue> origin/dev",
    "  3) 在 worktree 内重放并改：git apply D:/codes/_bk/work.patch",
    "",
    "不受影响：git fetch / git pull / git ls-remote / git worktree add / gh 与所有读操作。",
    "若用户已明确授权在主仓破例清理：先物理备份，再设",
    "  FUNDMATE_MAIN_WRITE_UNLOCK=1 与 FUNDMATE_MAIN_WRITE_BACKUP=<备份目录> 后重试。",
  ]
    .filter((line, idx, arr) => !(line === "" && arr[idx - 1] === ""))
    .join("\n");
}

/**
 * 核心判定：返回 { blocked: boolean, reason?: string, hit?: object }。
 * 导出以便回归探针直接驱动变异验证。
 */
export function decide(input, env = process.env, mainRoot = DEFAULT_MAIN_ROOT) {
  const toolName = input?.tool_name || "";
  const toolInput = input?.tool_input || {};
  const cwd = normalizePath(input?.cwd || "");

  // 显式解锁：必须同时给出备份路径，避免「随手解锁」
  if (env?.FUNDMATE_MAIN_WRITE_UNLOCK === "1" && env?.FUNDMATE_MAIN_WRITE_BACKUP) {
    return { blocked: false, hit: null };
  }
  if (!EDIT_TOOLS.has(toolName) && !SHELL_TOOLS.has(toolName)) {
    return { blocked: false, hit: null };
  }

  if (EDIT_TOOLS.has(toolName)) {
    const file = toolInput.file_path || toolInput.path || toolInput.notebook_path || "";
    const norm = normalizePath(file);
    if (
      norm &&
      isInsideMain(norm, mainRoot) &&
      !isAllowedMainPath(norm, mainRoot)
    ) {
      const hit = { kind: "edit", target: norm, source: `${toolName} ${norm}` };
      return { blocked: true, hit, reason: buildDenyReason(hit, input, mainRoot) };
    }
    return { blocked: false, hit: null };
  }

  const command = toolInput.command || toolInput.script || "";
  let effectiveCwd = cwd;
  for (const seg of splitCommands(command)) {
    const cdMatch = /^cd\s+(.+)$/.exec(seg);
    if (cdMatch) {
      const dir = normalizePath(cdMatch[1].replace(/^"|"$/g, ""));
      if (dir) effectiveCwd = dir;
      continue;
    }
    const git = parseGitSegment(seg);
    if (git) {
      // worktree add 是 AGENTS.md:694 唯一允许的主仓写元数据命令
      if (git.sub === "worktree" && git.tokens[0] === "add") continue;
      const destructiveFlag = git.tokens
        .slice(1, 3)
        .some((t) => /^-(?:D|d|M|m|f)$/.test(t));
      const isWrite =
        GIT_WRITE_SUBCOMMANDS.has(git.sub) ||
        ((git.sub === "branch" || git.sub === "tag") && destructiveFlag);
      if (ALLOWED_GIT_SUBCOMMANDS.has(git.sub) && !isWrite) continue;
      if (isWrite) {
        const targets = git.cPaths.length ? git.cPaths : [effectiveCwd];
        const bad = targets.find(
          (t) => isInsideMain(t, mainRoot) && !isAllowedMainPath(t, mainRoot)
        );
        if (bad) {
          const hit = { kind: "git", target: bad, source: seg };
          return { blocked: true, hit, reason: buildDenyReason(hit, input, mainRoot) };
        }
      }
      continue;
    }

    const tokens = seg.match(/(?:[^\s"']+|"[^"]*"|'[^']*')+/g) || [];
    const first = (tokens[0] || "").replace(/^"|"$/g, "").toLowerCase();
    // gh 与只读命令不拦；但一旦重定向写主仓文件，仍按写操作判定
    if (!hasShellWriteRedirection(seg) && (first === "gh" || first === "echo" || first === "cat")) {
      continue;
    }
    if (isShellFileCommand(first) || hasShellWriteRedirection(seg)) {
      const paths = extractPathTokens(seg, effectiveCwd);
      const bad = paths.find(
        (p) => isInsideMain(p, mainRoot) && !isAllowedMainPath(p, mainRoot)
      );
      if (bad) {
        const hit = { kind: "shell", target: bad, source: seg };
        return { blocked: true, hit, reason: buildDenyReason(hit, input, mainRoot) };
      }
    }
  }
  return { blocked: false, hit: null };
}

async function main() {
  let raw = "";
  for await (const chunk of process.stdin) raw += chunk;
  let input = {};
  try {
    input = raw ? JSON.parse(raw) : {};
  } catch {
    // 无法解析入参时按放行处理，避免误伤非 WorkBuddy 调用
    process.exit(0);
  }
  const result = decide(input, process.env, process.env.FUNDMATE_MAIN_ROOT || DEFAULT_MAIN_ROOT);
  if (!result.blocked) process.exit(0);
  process.stdout.write(
    JSON.stringify({
      reason: result.reason,
      systemMessage: `[BLOCKED] 主仓只读保护拦截了 ${input.tool_name || "写操作"}：${result.hit?.source || ""}。原因与正确做法见详细提示。`,
      hookSpecificOutput: {
        hookEventName: "PreToolUse",
        permissionDecision: "deny",
        permissionDecisionReason: result.reason,
      },
    })
  );
  process.exit(2);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  await main();
}
