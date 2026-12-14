#!/usr/bin/env node
/**
 * 守门：演示模式（`VITE_DEMO_MODE`）不得进入生产，且判定逻辑只允许一个出口。
 *
 * ## WHY（2026-12-09，演示账户落地时同步写）
 *
 * 演示账户本地「免登录」靠两件事：前端 `isDemoMode` 放行路由守卫 + 请求带 `X-User-Id`。
 * 后端这个头只在 `APP_ENV=development` 生效，但**前端那道闸是编译期常量**：
 * 一旦有人把 `VITE_DEMO_MODE=1` 写进 `.env.production`，`import.meta.env.DEV` 在
 * production 构建里恒为 false，分支会被 tree-shake —— 也就是说「配置写错」在
 * 线上不会变成漏洞，但**开发者本地起 prod build 自测时会以为登录坏了**，
 * 排查成本远高于在这里红一次。同时真正危险的是：有人为了「让演示跑起来」
 * 把 `DEV` 判断删掉，那才是线上免密。
 *
 * 所以两条判据：
 *  A. **生产/预发配置里不得出现 `VITE_DEMO_MODE=1`**（含 `.env`、`.env.production`、
 *     `.env.staging`；`.env.development` / `.env.local` 允许——本地就是要开）；
 *  B. **`VITE_DEMO_MODE` 只能出现在 `src/utils/demoMode.ts`**，且该文件必须同时含
 *     `import.meta.env.DEV` 与 `VITE_DEMO_MODE`。散落各处的 `import.meta.env.VITE_DEMO_MODE`
 *     等于有 N 个闸，迟早有一个忘了 `DEV`。
 *
 * ## 判据为什么是「扫源码文本」而不是「跑构建」
 *
 * 跑一次 production 构建要 2~3 分钟，且产物里 `DEV` 已被编译掉——用它反证
 * 「分支不存在」只能靠字符串搜索产物，同样脆弱。这里选**结构判据**：
 * 配置键是否出现在不该出现的文件、开关是否只有单一出口。改错这两点的人，
 * 意图一定是明确的，报错文案能直接告诉他改哪。
 *
 * ## 自检
 *
 * `--self-check` 在临时目录造一个最小 frontend，依次跑「合法 / prod 配置开了开关 /
 * 开关散落在第二个文件 / demoMode.ts 丢了 DEV 门禁」四态，断言 0/1/1/1。
 * 它验的是「守卫真的会红」，而不是「守卫的输出看着像对的」。
 */

import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const FRONTEND = path.join(ROOT, "frontend");

/** 允许开演示模式的环境文件（本地开发）。其余 .env* 一旦开了就红。 */
const ALLOWED_ENV_FILES = new Set([".env.development", ".env.local"]);

/** 判定逻辑的唯一出口 */
const GATE_FILE = path.join("src", "utils", "demoMode.ts");

const KEY = "VITE_DEMO_MODE";

function readIfExists(file) {
  try {
    return fs.readFileSync(file, "utf8");
  } catch {
    return null;
  }
}

function envFiles(frontend) {
  let names = [];
  try {
    names = fs.readdirSync(frontend);
  } catch {
    return [];
  }
  return names
    .filter(name => name === ".env" || name.startsWith(".env."))
    .filter(name => !name.endsWith(".example"))
    .map(name => path.join(frontend, name));
}

function keyEnabled(text) {
  // 只认「真的赋了 1」；注释掉的行不算
  return text.split(/\r?\n/).some(line => {
    const trimmed = line.trim();
    if (trimmed.startsWith("#")) return false;
    return new RegExp(`^${KEY}\\s*=\\s*["']?1["']?\\s*$`).test(trimmed);
  });
}

function sourceFiles(frontend) {
  const results = [];
  const walk = dir => {
    let entries = [];
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      if (entry.name === "node_modules" || entry.name.startsWith(".")) continue;
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (/\.(ts|tsx|vue|js|mjs)$/.test(entry.name)) results.push(full);
    }
  };
  walk(path.join(frontend, "src"));
  return results;
}

export function runGuard({ frontend = FRONTEND } = {}) {
  const problems = [];

  for (const file of envFiles(frontend)) {
    const name = path.basename(file);
    if (ALLOWED_ENV_FILES.has(name)) continue;
    const text = readIfExists(file);
    if (text && keyEnabled(text)) {
      problems.push(`${name} 里出现了 ${KEY}=1：演示模式只允许在 .env.development / .env.local 开启`);
    }
  }

  const gate = path.join(frontend, GATE_FILE);
  const gateText = readIfExists(gate);
  if (!gateText) {
    problems.push(`缺少 ${GATE_FILE}：演示模式的判定必须有唯一出口`);
  } else {
    if (!gateText.includes("import.meta.env.DEV")) {
      problems.push(`${GATE_FILE} 丢了 import.meta.env.DEV 门禁：production 构建里这条分支必须被 tree-shake`);
    }
    if (!gateText.includes(KEY)) {
      problems.push(`${GATE_FILE} 里读不到 ${KEY}：唯一出口与配置键脱钩了`);
    }
  }

  for (const file of sourceFiles(frontend)) {
    if (path.resolve(file) === path.resolve(gate)) continue;
    const text = readIfExists(file) || "";
    if (text.includes(`env.${KEY}`)) {
      problems.push(
        `${path.relative(frontend, file)} 直接读了 ${KEY}：请改从 @/utils/demoMode 取 isDemoMode（单一出口）`
      );
    }
  }

  return problems;
}

function selfCheck() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "demo-guard-"));
  const make = (envName, envText, gateText, extraFile) => {
    const dir = fs.mkdtempSync(path.join(tmp, "case-"));
    const frontend = path.join(dir, "frontend");
    fs.mkdirSync(path.join(frontend, "src", "utils"), { recursive: true });
    fs.writeFileSync(path.join(frontend, envName), envText, "utf8");
    fs.writeFileSync(path.join(frontend, GATE_FILE), gateText, "utf8");
    if (extraFile) {
      const target = path.join(frontend, extraFile.path);
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.writeFileSync(target, extraFile.text, "utf8");
    }
    return frontend;
  };

  const goodGate = 'export const isDemoMode = import.meta.env.DEV && import.meta.env.VITE_DEMO_MODE === "1";\n';

  const cases = [
    ['合法配置', make(".env.development", `${KEY}=1\n`, goodGate), 0],
    ['生产配置开了开关', make(".env.production", `${KEY}=1\n`, goodGate), 1],
    [
      '开关散落到第二个文件',
      make(".env.development", `${KEY}=1\n`, goodGate, {
        path: "src/views/explore/index.ts",
        text: "const x = import.meta.env.VITE_DEMO_MODE;\n"
      }),
      1
    ],
    ['demoMode.ts 丢了 DEV 门禁', make(".env.development", `${KEY}=1\n`, `export const isDemoMode = import.meta.env.${KEY} === "1";\n`), 1]
  ];

  let failures = 0;
  for (const [label, frontend, expected] of cases) {
    const problems = runGuard({ frontend });
    const code = problems.length > 0 ? 1 : 0;
    const ok = code === expected;
    if (!ok) failures += 1;
    console.log(`  ${ok ? "OK  " : "FAIL"} ${label}: exit=${code}（期望 ${expected}）`);
  }
  fs.rmSync(tmp, { recursive: true, force: true });
  if (failures) {
    console.error(`[check_demo_mode_guard] 自检失败 ${failures} 项`);
    return 2;
  }
  console.log("[check_demo_mode_guard] 自检通过：四种形态全部符合预期");
  return 0;
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url));
if (isMain) {
  if (process.argv.includes("--self-check")) {
    process.exit(selfCheck());
  }
  const problems = runGuard();
  if (problems.length) {
    console.error("[check_demo_mode_guard] 演示模式门禁被破坏：");
    for (const problem of problems) console.error(`  - ${problem}`);
    process.exit(1);
  }
  console.log("[check_demo_mode_guard] 通过：演示模式只在本地生效，且判定只有一个出口");
}
