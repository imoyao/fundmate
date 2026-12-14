#!/usr/bin/env node
/**
 * 建 PR 的本地闸门：四问 body 校验通过后才调用 `gh pr create`。
 *
 * ## WHY（2026-12-11 四卡 CI 全红后的产物）
 *
 * CI 里已有 `guard_pr_four_questions.mjs` 阻断，但那是**推送之后**才报错。
 * 实测四个 PR 同时红在同一处：PR body 写成「## 风险与替代」合并标题，
 * 守卫的别名表只认独立的「## 替代方案」；文末 `Refs #xxxx` 又落在
 * 「## 验收标准」节内被当成无判据条目。两处都是写 body 时就能发现的形式问题，
 * 却各花了一轮 CI 往返。
 *
 * 写进 AGENTS.md 的「记得先校验」是软约束，已知会被绕开（见四问守卫文件头）。
 * 本脚本把校验与创建合并成**一个动作**：要么先过校验，要么根本没有 PR 被创建。
 *
 * ## 用法
 *
 *     node scripts/pr_create_checked.mjs \
 *       --body-file /tmp/pr.md --base dev --head fix/xxx --title "fix: ..."
 *
 * `--body-file` 必填，且**原样透传**给 `gh pr create`（gh 本身支持该参数）——
 * 2026-12-11 dogfooding 实测：若把它剥离，gh 收到没有 body 的创建命令，
 * 在非交互终端只打印帮助文本而不创建 PR。只有 `--author` 是本命令自用、不透传。
 * 退出码：2=本地校验未过（未调用 gh）、3=gh 启动失败，其余透传 gh 的退出码。
 *
 * 只校验形式，不判断内容质量——与 CI 守卫共用同一份 `checkFourQuestions`，
 * 避免本地绿灯、CI 红灯两套口径。
 */

import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { checkFourQuestions } from './guard_pr_four_questions.mjs';

/**
 * 准备 gh 参数；校验不通过时 ghArgs 为 null，调用方不得发起创建。
 *
 * @param {string[]} argv 本命令的参数（不含 node 与脚本路径）
 * @param {(path: string) => string} [readBody] 注入读取函数，便于离线测试
 * @returns {{ok: boolean, message: string, ghArgs: string[]|null, verdict?: object}}
 */
export function preparePrCreate(argv, readBody = (p) => readFileSync(p, 'utf8')) {
  const args = Array.isArray(argv) ? [...argv] : [];
  const i = args.indexOf('--body-file');
  if (i < 0 || !args[i + 1]) {
    return {
      ok: false,
      ghArgs: null,
      message:
        '缺少 --body-file <path>：请先把 PR 描述写到文件，校验通过后才创建 PR。',
    };
  }

  const bodyFile = args[i + 1];
  let body;
  try {
    body = readBody(bodyFile);
  } catch (e) {
    return {
      ok: false,
      ghArgs: null,
      message: `读不到 PR body 文件 ${bodyFile}：${e?.message || e}`,
    };
  }

  const authorIdx = args.indexOf('--author');
  const author = authorIdx >= 0 ? args[authorIdx + 1] || '' : '';
  const verdict = checkFourQuestions({
    body,
    author,
    draft: args.includes('--draft'),
  });
  if (!verdict.ok) {
    return { ok: false, ghArgs: null, message: verdict.message, verdict };
  }

  // 只剥掉本命令自用的 --author；--body-file 必须留给 gh（它原生支持）。
  // 索引一次性算好，避免 authorIdx=-1 时误删第 0 项。
  const drop = new Set();
  if (authorIdx >= 0) {
    drop.add(authorIdx);
    drop.add(authorIdx + 1);
  }
  const ghArgs = [
    'pr',
    'create',
    ...args.filter((_, k) => !drop.has(k)),
  ];
  return { ok: true, ghArgs, message: verdict.message, verdict };
}

function main() {
  const prepared = preparePrCreate(process.argv.slice(2));
  if (!prepared.ok) {
    console.error(prepared.message);
    process.exit(2);
  }
  console.log(prepared.message);
  const result = spawnSync('gh', prepared.ghArgs, {
    stdio: 'inherit',
    shell: false, // shell:true 会让 Windows cmd 解析参数里的引号与特殊字符
  });
  if (result.error) {
    console.error(`gh pr create 启动失败：${result.error.message}`);
    process.exit(3);
  }
  process.exit(result.status ?? 1);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main();
}
