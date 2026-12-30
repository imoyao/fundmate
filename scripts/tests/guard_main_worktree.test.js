/**
 * guard_main_worktree 回归网（2026-12-26 主仓只读硬闸门）。
 *
 * 三组样本缺一不可：
 *   · 必拦样本 —— 主仓源文件 Edit/Write、git 写命令、rm/Remove-Item/重定向，
 *     以及 cd 进主仓后的相对路径破坏，全部必须 exit 2 并给出理由；
 *   · 必放样本 —— 远端同步（fetch/pull/ls-remote）、只读查询、worktree add、
 *     gh、worktree 内改动、主仓 .workbuddy/ 与忽略产物、显式解锁+备份，不得误报；
 *   · 理由与变异探针 —— 被拦输出必须含 AGENTS.md 出处、三步正确做法与解锁条件；
 *     注入「恒放行」「清空理由」两种变异，确认样本不是假绿。
 */
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import assert from "node:assert/strict";
import test from "node:test";
import { pythonOrFail } from "./_python-interpreter.mjs";

// 仓库统一防假绿契约：无 Python 解释器时模块加载期即显式报错，
// 不让放行断言在「什么都没跑」的情况下静默通过（_python-interpreter.mjs）。
const PY = pythonOrFail();

const ROOT = process.cwd();
const SCRIPT = join(ROOT, "scripts", "guard_main_worktree.mjs");
const SETTINGS = join(ROOT, ".workbuddy", "settings.json");
const MAIN = "D:/codes/fundmate";
const WT = "D:/codes/fundmate-scale-fallback";

function runGuard(input, env = {}, scriptPath = SCRIPT) {
  return spawnSync(process.execPath, [scriptPath], {
    cwd: ROOT,
    input: JSON.stringify(input),
    encoding: "utf8",
    env: { ...process.env, FUNDMATE_MAIN_WRITE_UNLOCK: "", FUNDMATE_MAIN_WRITE_BACKUP: "", ...env },
  });
}

function ev(tool_name, command, cwd = MAIN, extra = {}) {
  return {
    tool_name,
    tool_input: typeof command === "string" ? { command } : command,
    cwd,
    ...extra,
  };
}

const BLOCK_CASES = [
  ["Edit 主仓源文件", ev("Edit", { file_path: `${MAIN}/backend/app/services/fund/fund_profile.py` })],
  ["Write 主仓源文件", ev("Write", { file_path: `${MAIN}/frontend/src/views/compare/index.vue` })],
  ["MSYS 路径写主仓", ev("Write", { file_path: "/d/codes/fundmate/AGENTS.md" })],
  ["主仓 cwd 下 git checkout --", ev("Bash", "git checkout -- backend/app/services/fund/fund_profile.py")],
  ["git -C 主仓 add", ev("Bash", "git -C D:/codes/fundmate add backend/app/services/fund/fund_profile.py", WT)],
  ["git -c 选项后 -C 主仓 rebase", ev("Bash", "git -c core.pager=cat -C D:/codes/fundmate rebase origin/dev", WT)],
  ["git -C 主仓 restore", ev("Bash", "git -C D:/codes/fundmate restore .", WT)],
  ["git -C 主仓 branch -D", ev("Bash", "git -C D:/codes/fundmate branch -D fix/old", WT)],
  ["rm 主仓文件", ev("Bash", "rm -rf D:/codes/fundmate/backend/app/services/fund/fund_profile.py", WT)],
  ["cd 主仓后相对路径 rm", ev("Bash", "cd D:/codes/fundmate && rm -rf backend/app/services/fund/fund_profile.py", WT)],
  ["PowerShell Remove-Item", ev("PowerShell", "Remove-Item -Path D:\\codes\\fundmate\\AGENTS.md -Force", WT)],
  ["重定向写主仓文件", ev("Bash", "echo x > D:/codes/fundmate/AGENTS.md", WT)],
  ["复合命令夹带", ev("Bash", "git fetch origin dev && git checkout -- AGENTS.md")],
];

const ALLOW_CASES = [
  ["git fetch", ev("Bash", "git fetch origin dev")],
  ["git pull --ff-only", ev("Bash", "git pull --ff-only origin dev")],
  ["git -C 主仓 fetch", ev("Bash", "git -C D:/codes/fundmate fetch origin dev", WT)],
  ["git -C 主仓 pull", ev("Bash", "git -C D:/codes/fundmate pull --ff-only origin dev", WT)],
  ["git ls-remote", ev("Bash", "git ls-remote origin refs/heads/dev")],
  ["git log / status", ev("Bash", "git -C D:/codes/fundmate status --short && git log -3 --oneline")],
  ["git worktree add", ev("Bash", "git -C D:/codes/fundmate worktree add ../fm-1 -b chore/1 origin/dev", WT)],
  ["gh 操作", ev("Bash", "gh pr create --base dev --head chore/1 --title x", MAIN)],
  ["worktree Edit", ev("Edit", { file_path: `${WT}/backend/app/services/fund/fund_profile.py` })],
  ["worktree Bash git commit", ev("Bash", "git add backend/app/services/fund/fund_profile.py && git commit -m 'fix: x'", WT)],
  ["worktree rm", ev("Bash", "rm -rf frontend/src/views/old.vue", WT)],
  ["主仓 .workbuddy 写", ev("Write", { file_path: `${MAIN}/.workbuddy/memory/2026-12-26.md` })],
  ["主仓忽略产物写", ev("Write", { file_path: `${MAIN}/frontend/node_modules/.cache/x.json` })],
  ["读工具", ev("Read", { file_path: `${MAIN}/AGENTS.md` })],
];

test("必拦样本：命中主仓写操作一律 exit 2 + denial JSON", () => {
  for (const [name, input] of BLOCK_CASES) {
    const r = runGuard(input);
    assert.equal(r.status, 2, `${name} 应阻断，实际 exit=${r.status} stdout=${r.stdout}`);
    const payload = JSON.parse(r.stdout);
    assert.equal(payload.hookSpecificOutput.permissionDecision, "deny", name);
    assert.equal(payload.hookSpecificOutput.hookEventName, "PreToolUse", name);
    assert.ok(payload.reason.includes("[BLOCKED]"), `${name} 缺少阻塞标记`);
  }
});

test("必放样本：远端同步与 worktree 改动不被误拦", () => {
  for (const [name, input] of ALLOW_CASES) {
    const r = runGuard(input);
    assert.equal(r.status, 0, `${name} 应放行，实际 exit=${r.status} stdout=${r.stdout}`);
    assert.equal(r.stdout.trim(), "", `${name} 放行时应静默`);
  }
});

test("拒绝理由自解释：出处 + 正确做法 + 白名单 + 解锁条件齐全", () => {
  const r = runGuard(ev("Edit", { file_path: `${MAIN}/AGENTS.md` }));
  assert.equal(r.status, 2);
  const reason = JSON.parse(r.stdout).reason;
  for (const needle of [
    "AGENTS.md:662-715",
    "git -C D:/codes/fundmate diff >",
    "worktree add",
    "git fetch / git pull / git ls-remote",
    "FUNDMATE_MAIN_WRITE_UNLOCK=1",
    "FUNDMATE_MAIN_WRITE_BACKUP",
  ]) {
    assert.ok(reason.includes(needle), `拒绝理由缺少 ${needle}`);
  }
});

test("显式解锁带备份路径才放行；只给开关不给备份仍拦", () => {
  const input = ev("Edit", { file_path: `${MAIN}/AGENTS.md` });
  const noBackup = runGuard(input, { FUNDMATE_MAIN_WRITE_UNLOCK: "1" });
  assert.equal(noBackup.status, 2, "只有开关、无备份路径时必须仍拦");
  const withBackup = runGuard(input, {
    FUNDMATE_MAIN_WRITE_UNLOCK: "1",
    FUNDMATE_MAIN_WRITE_BACKUP: "D:/codes/.backup-main-wip-2026-12-26",
  });
  assert.equal(withBackup.status, 0);
});

test("settings.json 接线：PreToolUse matcher 覆盖写工具与 shell", () => {
  const settings = JSON.parse(readFileSync(SETTINGS, "utf8"));
  const hooks = settings.hooks?.PreToolUse;
  assert.ok(Array.isArray(hooks) && hooks.length === 1, "缺少 PreToolUse 接线");
  const matcher = hooks[0].matcher;
  for (const tool of ["Edit", "Write", "Bash", "PowerShell"]) {
    assert.ok(new RegExp(matcher).test(tool), `matcher 未覆盖 ${tool}`);
  }
  assert.match(hooks[0].hooks[0].command, /guard_main_worktree\.mjs/);
  assert.ok(Array.isArray(PY) && PY.length > 0, "共享解释器探测应返回非空命令");
});

test("变异探针：恒放行与空理由都会让回归网转红", () => {
  const tmp = mkdtempSync(join(tmpdir(), "fm-guard-mut-"));
  try {
    const src = readFileSync(SCRIPT, "utf8");
    const mutantAllow = join(tmp, "allow.mjs");
    writeFileSync(
      mutantAllow,
      src.replace("export function decide(input, env = process.env, mainRoot = DEFAULT_MAIN_ROOT) {", "export function decide(input, env = process.env, mainRoot = DEFAULT_MAIN_ROOT) {\n  return { blocked: false, hit: null };")
    );
    const rAllow = runGuard(ev("Edit", { file_path: `${MAIN}/AGENTS.md` }), {}, mutantAllow);
    assert.equal(rAllow.status, 0, "变异体应恒放行，证明原判定分支承担拦截");

    const mutantReason = join(tmp, "reason.mjs");
    writeFileSync(
      mutantReason,
      src.replace("function buildDenyReason(hit, input, mainRoot) {", "function buildDenyReason(hit, input, mainRoot) {\n  return 'denied';")
    );
    const rReason = runGuard(ev("Edit", { file_path: `${MAIN}/AGENTS.md` }), {}, mutantReason);
    assert.equal(rReason.status, 2);
    assert.ok(!JSON.parse(rReason.stdout).reason.includes("AGENTS.md:662-715"), "变异体应丢掉理由");
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});
