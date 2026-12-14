/**
 * 草稿层「按域分槽」与旧草稿迁移（2026-12-08）。
 *
 * 为什么要有这组测试：旧版是**全局单槽** `recon-draft`，domain 只在 payload 里、不进 key，
 * 而交易导入（域 C）与持仓导入（域 A）两处 `persistDraft` 写的是同一个 key，读取时各自
 * 按 `draft.domain !== draftDomain` 过滤 ⇒ **后保存的覆盖先保存的，被覆盖那份既看不见、
 * 也不能恢复、且零提示**。按域分槽就是为了消掉这个窗口。
 *
 * 判据只盯三件真正会出错的事：
 * 1. 跨域互不覆盖（写 A 不扫掉 C，反之亦然）；
 * 2. 迁移**写成功才删源**——localForage 无事务，删早了就是把用户未提交的行丢掉；
 * 3. 目标域槽已有更新的一份时，旧槽作废不覆盖（新版本里存过 ⇒ 旧的那份已被取代）。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const { store, ctl } = vi.hoisted(() => ({
  store: new Map<string, unknown>(),
  ctl: { failSetItem: false }
}));

vi.mock("@/utils/localforage", () => ({
  localForage: () => ({
    setItem: async (k: string, v: unknown) => {
      if (ctl.failSetItem) throw new Error("QuotaExceededError");
      store.set(k, v);
      return v;
    },
    getItem: async (k: string) => store.get(k) ?? null,
    removeItem: async (k: string) => {
      store.delete(k);
    }
  })
}));

import { useReconDraft } from "../useReconDraft";

const LEGACY_MAIN = "recon-draft";
const LEGACY_RECOGNIZER = "recon-draft:recognizer";
const SLOT_C = "recon-draft:C";

/** 合法 savedAt：过期判定按 payload.savedAt 走，测试数据必须是「刚刚保存」 */
const NOW = () => new Date().toISOString();

function seedMainDraft(domain: "A" | "C", marker: string) {
  store.set(LEGACY_MAIN, {
    domain,
    ledgerId: domain === "C" ? 7 : null,
    savedAt: NOW(),
    currentStep: domain === "C" ? 2 : 0,
    rows: [{ symbol: marker }]
  });
}

describe("草稿按域分槽", () => {
  beforeEach(() => {
    store.clear();
    ctl.failSetItem = false;
  });

  it("写域 A 不覆盖域 C（旧版全局单槽的核心缺陷）", async () => {
    const draft = useReconDraft();

    await draft.saveDraft({
      domain: "C",
      ledgerId: 7,
      currentStep: 2,
      rows: [{ symbol: "C1" }],
      selectedKeys: new Set(["row_0"])
    });
    await draft.saveDraft({
      domain: "A",
      ledgerId: null,
      currentStep: 0,
      rows: [{ symbol: "A1" }]
    });

    const c = await draft.getDraft("C");
    const a = await draft.getDraft("A");

    expect(c?.rows[0].symbol).toBe("C1");
    expect(a?.rows[0].symbol).toBe("A1");
    // 域 C 的勾选态没有被域 A 的写入扫掉
    expect(c?.selectedKeys).toEqual(["row_0"]);
  });

  it("丢弃域 A 不动域 C", async () => {
    const draft = useReconDraft();
    await draft.saveDraft({
      domain: "C",
      ledgerId: 7,
      currentStep: 2,
      rows: [{ symbol: "C1" }]
    });
    await draft.saveDraft({
      domain: "A",
      ledgerId: null,
      currentStep: 0,
      rows: [{ symbol: "A1" }]
    });

    await draft.discardDraft("A");

    expect(await draft.getDraft("A")).toBeNull();
    expect((await draft.getDraft("C"))?.rows[0].symbol).toBe("C1");
  });
});

describe("旧草稿迁移", () => {
  beforeEach(() => {
    store.clear();
    ctl.failSetItem = false;
  });

  it("旧全局单槽按 payload.domain 迁进域槽，迁完删旧键", async () => {
    seedMainDraft("C", "旧交易行");

    await useReconDraft().migrateLegacyDrafts();

    expect((await useReconDraft().getDraft("C"))?.rows[0].symbol).toBe(
      "旧交易行"
    );
    expect(store.has(LEGACY_MAIN)).toBe(false);
  });

  it("迁移幂等：连跑两次结果一致，不重复也不丢", async () => {
    seedMainDraft("C", "旧交易行");
    const draft = useReconDraft();

    await draft.migrateLegacyDrafts();
    await draft.migrateLegacyDrafts();

    const c = await draft.getDraft("C");
    expect(c?.rows).toHaveLength(1);
    expect(c?.rows[0].symbol).toBe("旧交易行");
  });

  it("目标域槽已有更新的一份时，旧槽作废而不覆盖", async () => {
    // 用户先在新版本里存了一份，浏览器里还留着旧槽的残影
    const draft = useReconDraft();
    await draft.saveDraft({
      domain: "C",
      ledgerId: 7,
      currentStep: 2,
      rows: [{ symbol: "新的一份" }]
    });
    seedMainDraft("C", "旧的一份");

    await draft.migrateLegacyDrafts();

    expect((await draft.getDraft("C"))?.rows[0].symbol).toBe("新的一份");
    expect(store.has(LEGACY_MAIN)).toBe(false);
  });

  it("写新槽失败时不删旧键，下次还能重试", async () => {
    seedMainDraft("C", "不能丢的行");
    ctl.failSetItem = true;

    await useReconDraft().migrateLegacyDrafts();

    expect(store.has(LEGACY_MAIN)).toBe(true); // 源还在
    expect(store.has(SLOT_C)).toBe(false);
  });

  it("旧识别候选槽：txn 候选迁到域 C，补 currentStep=2 与 ledger_id", async () => {
    store.set(LEGACY_RECOGNIZER, {
      domain: "C",
      ledgerId: 42,
      savedAt: NOW(),
      candidates: [
        { kind: "txn", symbol: "110011", op_type: "buy", quantity: 100 }
      ]
    });

    const draft = useReconDraft();
    await draft.migrateLegacyDrafts();

    const c = await draft.getDraft("C");
    expect(c?.currentStep).toBe(2);
    // ledger_id 缺失会让后端 ledger_guard 判「缺少目标账本」整批跳过，
    // 所以必须从旧 payload 的 ledgerId 补上
    expect(c?.rows[0].ledger_id).toBe(42);
    expect(c?.rows[0].symbol).toBe("110011");
    expect(store.has(LEGACY_RECOGNIZER)).toBe(false);
  });

  it("旧识别候选槽：holding 候选迁到域 A，currentStep=0 且 ledgerId=null", async () => {
    store.set(LEGACY_RECOGNIZER, {
      domain: "A",
      ledgerId: 42,
      savedAt: NOW(),
      candidates: [{ kind: "holding", symbol: "510300", quantity: "500" }]
    });

    const draft = useReconDraft();
    await draft.migrateLegacyDrafts();

    const a = await draft.getDraft("A");
    // 域 A 恒回上传与预览步（#1694：result 不随草稿保存）
    expect(a?.currentStep).toBe(0);
    // E账户按快照域聚合，不带具体账本
    expect(a?.ledgerId).toBeNull();
    expect(a?.rows[0].symbol).toBe("510300");
    expect(store.has(SLOT_C)).toBe(false);
  });

  it("空候选的旧槽直接清掉，不建空草稿", async () => {
    store.set(LEGACY_RECOGNIZER, {
      domain: "C",
      ledgerId: 1,
      savedAt: NOW(),
      candidates: []
    });

    await useReconDraft().migrateLegacyDrafts();

    expect(store.has(LEGACY_RECOGNIZER)).toBe(false);
    expect(store.has(SLOT_C)).toBe(false);
  });
});
