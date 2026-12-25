#!/usr/bin/env node
/**
 * 编辑交易唯一入口守卫的回归网。
 *
 * 证伪探针（每条都必须转红，否则守卫只是「输出长得像对的」）：
 * 1. 第二个文件调用 updateLedgerTransaction ⇒ 红；
 * 2. 新文件给 TransactionTable 传 show-edit ⇒ 红；
 * 3. 新文件渲染 <TransactionEditDialog> ⇒ 红；
 * 4. 唯一调用文件被删 ⇒ 红（失败态，不退化成「无调用 = 干净」）。
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import {
  CALL_FILE,
  scan
} from "../guard_transaction_edit_single_source.mjs";

function fixture(files) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "edit-single-source-"));
  for (const [relPath, content] of Object.entries(files)) {
    const full = path.join(root, relPath);
    fs.mkdirSync(path.dirname(full), { recursive: true });
    fs.writeFileSync(full, content, "utf8");
  }
  return root;
}

function withFixture(files, fn) {
  const root = fixture(files);
  try {
    return fn(root);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
}

test("唯一调用点 + 已知宿主 ⇒ 通过", () => {
  withFixture(
    {
      [CALL_FILE]: "updateLedgerTransaction(1, 2, {});\n"
    },
    root => {
      const { violations } = scan(root);
      assert.deepEqual(violations, []);
    }
  );
});

test("第二个文件直接调用 PATCH ⇒ 转红", () => {
  withFixture(
    {
      [CALL_FILE]: "updateLedgerTransaction(1, 2, {});\n",
      "frontend/src/views/asset/ledgers/components/RogueEdit.vue":
        "<script>updateLedgerTransaction(1, 2, {});</script>\n"
    },
    root => {
      const { violations } = scan(root);
      assert.ok(
        violations.some(item => item.includes("RogueEdit.vue")),
        violations.join("\n")
      );
      assert.ok(violations.some(item => item.includes("绕过了统一弹窗")));
    }
  );
});

test("新入口传 show-edit ⇒ 转红", () => {
  withFixture(
    {
      [CALL_FILE]: "updateLedgerTransaction(1, 2, {});\n",
      "frontend/src/views/asset/NewList.vue":
        "<TransactionTable :rows=\"rows\" show-edit />\n"
    },
    root => {
      const { violations } = scan(root);
      assert.ok(
        violations.some(item => item.includes("NewList.vue") && item.includes("show-edit")),
        violations.join("\n")
      );
    }
  );
});

test("宿主直接渲染裸 TransactionTable ⇒ 转红（产品详情页漏接的形态）", () => {
  withFixture(
    {
      [CALL_FILE]: "updateLedgerTransaction(1, 2, {});\n",
      "frontend/src/views/asset/ReadOnlyList.vue":
        "<TransactionTable :rows=\"rows\" mode=\"compact\" />\n"
    },
    root => {
      const { violations } = scan(root);
      assert.ok(
        violations.some(
          item => item.includes("ReadOnlyList.vue") && item.includes("裸 TransactionTable")
        ),
        violations.join("\n")
      );
    }
  );
});

test("新文件渲染 TransactionEditDialog ⇒ 宿主名单转红", () => {
  withFixture(
    {
      [CALL_FILE]: "updateLedgerTransaction(1, 2, {});\n",
      "frontend/src/views/asset/RogueHost.vue":
        "<TransactionEditDialog v-model=\"visible\" />\n"
    },
    root => {
      const { violations } = scan(root);
      assert.ok(
        violations.some(item => item.includes("RogueHost.vue")),
        violations.join("\n")
      );
    }
  );
});

test("唯一调用文件被删 ⇒ 失败态转红（不得读成「无调用 = 干净」）", () => {
  withFixture(
    {
      "frontend/src/api/ledger.ts":
        "export function updateLedgerTransaction() {}\n"
    },
    root => {
      const { violations } = scan(root);
      assert.ok(
        violations.some(item => item.includes("找不到唯一调用点")),
        violations.join("\n")
      );
    }
  );
});

test("/api/ledger.ts 的定义不算调用点", () => {
  withFixture(
    {
      [CALL_FILE]: "updateLedgerTransaction(1, 2, {});\n",
      "frontend/src/api/ledger.ts":
        "export function updateLedgerTransaction(a, b, c) {}\n"
    },
    root => {
      const { violations } = scan(root);
      assert.deepEqual(violations, []);
    }
  );
});
