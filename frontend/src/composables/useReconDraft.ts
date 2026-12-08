import { localForage } from "@/utils/localforage";
import type { OcrTxnRow, OcrHoldingRow } from "@/api/ocr";

/**
 * 统一对账中心草稿层（#1232 P0-B / #1239）。
 *
 * 设计（对齐 docs/working-notes/reconciliation-framework-design-2026-08-31.md §5.7）：
 * - **按域分槽**：key = `recon-draft:<domain>`（`C` 交易 / `A` 持仓 / `B` 快照一致性）。
 *   2026-12-08 起取代旧版「全局单槽 `recon-draft`」——旧版 domain 只在 payload 里、
 *   不进 key，而交易导入（域 C）与持仓导入（域 A）两处 `persistDraft` 写的是同一个
 *   key，读取时各自按 `draft.domain !== draftDomain` 过滤 ⇒ **后保存的覆盖先保存的，
 *   被覆盖那份既看不见、也不能恢复、且零提示**。按域分槽直接消掉这个窗口。
 * - **旧版识别候选槽退役**：`recon-draft:recognizer`（P3-1 / #1250）原本是为绕开上面
 *   那个覆盖窗口开的补丁槽，逐字段比对并无独有能力（缺 `currentStep` / `selectedKeys` /
 *   `selectedMode`），且 AI 识别已统一走导入向导预览步，故由 `migrateLegacyDrafts()`
 *   一次性迁到域槽后不再写入。
 * - **payload 必须带 domain 标记**（A/E账户、B/快照一致性、C/对账单交割单导入），
 *   避免跨域恢复时类型错乱（§5.8）。
 * - **TTL 7 天**（localforage 单位为分钟，7×24×60=10080）；过期仅影响未提交编辑态。
 *   另以 payload 自带的 `savedAt` 做第二道过期判定（#1789）：存储层 expires 依赖写入时钟
 *   与驱动实现，savedAt 是数据自带的权威时间戳，任一判定过期即不提示恢复。
 * - **不存文件二进制**：只存解析结果——恢复后无法重新解析，行内编辑是刚需。
 *
 * Set 序列化：`selectedKeys` 是 `Set`（不可 JSON 序列化），写入转数组、读取转回 Set。
 *
 * 域间不对称是**设计**，不要为了"结构统一"强行拉平：域 A（持仓）预览无勾选态、全量
 * 提交，`currentStep` 恒 0（#1694：result 不随草稿保存，写 1 会让恢复后内容区空白）；
 * 域 C（交易）有 `selectedKeys`、`currentStep >= 2 → 2`、错误行可跳过。
 */

export type ReconDomain = "A" | "B" | "C";

/** AI 识别候选类型：交易（→域 C）/ 持仓（→域 A） */
export type RecognizerCandidateKind = "txn" | "holding";

/**
 * 识别候选行（#1250）。直接复用 OCR 预览行结构（OcrTxnRow / OcrHoldingRow），
 * 仅附加 `kind` 标记以便工作台路由到对应域。提交入库时剥离 `kind` 即可原样回传
 * `/api/importers/confirm/`（txn）或 `/api/importers/holdings/confirm/`（holding）。
 */
export type RecognizerCandidate =
  (OcrTxnRow & { kind: "txn" }) | (OcrHoldingRow & { kind: "holding" });

/** 识别候选草稿 payload（key = `recon-draft:recognizer`） */
export interface RecognizerDraftPayload {
  /** 目标对账域：txn→C（对账单导入）/ holding→A（E账户） */
  domain: ReconDomain;
  /** 关联账户 ID（txn 场景需要，holding 场景后端自动归到 E账户） */
  ledgerId: number | null;
  /** 保存时间（ISO） */
  savedAt: string;
  /** 候选行（交易/持仓混合，按 kind 区分） */
  candidates: RecognizerCandidate[];
}

/** 对账行：导入解析结果/预览行均为异构键值对，用此类型替代裸 `any` */
export interface ReconRow {
  [key: string]: unknown;
}

export interface ReconDraftPayload {
  /** 对账域：A=E账户 / B=持仓快照一致性 / C=对账单交割单导入 */
  domain: ReconDomain;
  /** 选中账户 ID（E账户/交易导入均需，用于恢复账本上下文） */
  ledgerId: number | null;
  /** 保存时间（ISO） */
  savedAt: string;
  /** 恢复目标步骤（域内约定：交易导入=2 预览修正，E账户=1 对账结果） */
  currentStep: number;
  /** 解析结果行（交易导入=previewData / E账户=previewRows），行内编辑是刚需 */
  rows: ReconRow[];
  /** 交易导入专用：勾选键（Set 序列化后的数组） */
  selectedKeys?: string[];
  /** 交易导入专用：账本上下文 */
  selectedLedgerId?: number | null;
  /** 交易导入专用：导入模板（standard_fund/ths/...） */
  selectedMode?: string;
}

const KEY_PREFIX = "recon-draft";
const TTL_MINUTES = 7 * 24 * 60; // 7 天
const DRAFT_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000; // 7 天（#1789，与 TTL 同口径的第二道防线）

/**
 * 草稿是否已超过 7 天有效期（#1789）。
 * savedAt 缺失或不可解析视同过期——宁可不提示恢复，也不把来路不明的旧数据塞回向导。
 */
export function isDraftExpired(savedAt: string | null | undefined): boolean {
  const t = savedAt ? Date.parse(savedAt) : NaN;
  if (Number.isNaN(t)) return true;
  return Date.now() - t > DRAFT_MAX_AGE_MS;
}

/** 合法对账域——迁移旧数据时用于校验，避免损坏的 payload 建出野槽 */
const RECON_DOMAINS: readonly ReconDomain[] = ["A", "B", "C"];

/**
 * 域槽 key：`recon-draft:<domain>`。
 *
 * domain 进 key 是有意的：旧版 domain 只在 payload 里，域 A / 域 C 两处写入共用同一个
 * key 且各自按 domain 过滤读取 ⇒ 后保存的覆盖先保存的，被覆盖那份零提示消失。
 */
const draftKey = (domain: ReconDomain): string => `${KEY_PREFIX}:${domain}`;

/** 旧版全局单槽 key——**仅供迁移读取**，迁移完成后即删，不再写入 */
const LEGACY_DRAFT_KEY = `${KEY_PREFIX}`;

/** 旧版识别候选槽 key（P3-1 / #1250）——**仅供迁移读取**，退役中 */
const RECOGNIZER_KEY = `${KEY_PREFIX}:recognizer`;

/** 序列化前清洗 rows：剥离不可 JSON 化的字段（函数/循环引用），保留行内编辑所需字段 */
function sanitizeRows(rows: ReconRow[]): ReconRow[] {
  return rows.map(row => {
    const copy: Record<string, unknown> = {};
    for (const key of Object.keys(row)) {
      const v = row[key];
      if (v === undefined || typeof v === "function") continue;
      if (typeof v === "object" && v !== null) {
        // Set/Map 等非 JSON 类型转普通数组/对象，避免序列化丢失
        try {
          JSON.stringify(v);
          copy[key] = v;
        } catch {
          copy[key] = Array.isArray(v) ? v.map(String) : String(v);
        }
      } else {
        copy[key] = v;
      }
    }
    return copy;
  });
}

/** 构建草稿 payload（内部统一清洗 + Set→数组） */
function buildPayload(partial: {
  domain: ReconDomain;
  ledgerId: number | null;
  currentStep: number;
  rows: ReconRow[];
  selectedKeys?: Set<string>;
  selectedLedgerId?: number | null;
  selectedMode?: string;
}): ReconDraftPayload {
  return {
    domain: partial.domain,
    ledgerId: partial.ledgerId,
    savedAt: new Date().toISOString(),
    currentStep: partial.currentStep,
    rows: sanitizeRows(partial.rows),
    selectedKeys: partial.selectedKeys ? [...partial.selectedKeys] : undefined,
    selectedLedgerId: partial.selectedLedgerId ?? partial.ledgerId,
    selectedMode: partial.selectedMode
  };
}

/**
 * 把旧识别候选行转成草稿行（迁移用）。
 *
 * `_rowKey` 不在这里补——`restoreDraft` 回填时会走 `addRowKeys(draft.rows)` 统一补，
 * 迁移里再补一次是重复造轮子。这里只补「缺了会导致提交被跳过」的业务字段：
 * `ledger_id` 缺失时后端 `ledger_guard` 会把整批行判成「缺少目标账本」全部跳过
 * （`orchestrator_commit.py:160` 按 `row.ledger_id` 落库），即便用户当时已选好账户。
 */
function toDraftRows(
  candidates: RecognizerCandidate[],
  ledgerId: number | null
): ReconRow[] {
  return candidates.map(c => {
    const { kind: _kind, ...rest } = c;
    const row = rest as Record<string, unknown>;
    return {
      ...row,
      ledger_id: row.ledger_id ?? ledgerId ?? null,
      account_name: row.account_name ?? "",
      allocation: row.allocation ?? "longterm",
      op_type: row.op_type || "buy",
      quantity: row.quantity || 0,
      price: row.price || 0
    };
  });
}

/**
 * 草稿层统一入口。**按域分槽**：每个 domain 一份，互不覆盖。
 *
 * 调用纪律：`saveDraft` 的 key 由 `payload.domain` 决定，所以调用方不需要额外传
 * domain——但传错 domain 就会写进别人的槽，`draftDomain` 必须是模块级常量而非可变状态。
 */
export function useReconDraft() {
  /** 写入草稿（覆盖**同域**旧草稿；TTL 7 天） */
  async function saveDraft(payload: {
    domain: ReconDomain;
    ledgerId: number | null;
    currentStep: number;
    rows: ReconRow[];
    selectedKeys?: Set<string>;
    selectedLedgerId?: number | null;
    selectedMode?: string;
  }): Promise<void> {
    await localForage().setItem<ReconDraftPayload>(
      draftKey(payload.domain),
      buildPayload(payload),
      TTL_MINUTES
    );
  }

  /** 读取指定域的草稿；不存在或已过期（存储层 expires 或 savedAt>7 天，#1789）返回 null */
  async function getDraft(
    domain: ReconDomain
  ): Promise<ReconDraftPayload | null> {
    const draft = await localForage().getItem<ReconDraftPayload>(
      draftKey(domain)
    );
    if (!draft) return null;
    if (isDraftExpired(draft.savedAt)) {
      // 懒 GC：过期即清，避免残留草稿反复参与判定
      await localForage().removeItem(draftKey(domain));
      return null;
    }
    return draft;
  }

  /** 丢弃指定域的草稿（「丢弃草稿」入口） */
  async function discardDraft(domain: ReconDomain): Promise<void> {
    await localForage().removeItem(draftKey(domain));
  }

  /** 指定域是否存在有效草稿 */
  async function hasDraft(domain: ReconDomain): Promise<boolean> {
    return (await getDraft(domain)) !== null;
  }

  /** 读取指定域草稿并把 selectedKeys 数组还原为 Set（交易导入专用） */
  async function getDraftWithSet(
    domain: ReconDomain
  ): Promise<(ReconDraftPayload & { selectedKeySet: Set<string> }) | null> {
    const draft = await getDraft(domain);
    if (!draft) return null;
    return { ...draft, selectedKeySet: new Set(draft.selectedKeys ?? []) };
  }

  // ── 旧版草稿迁移（2026-12-08 按域分槽） ──

  /**
   * 把旧版单槽草稿迁进按域槽。幂等：已迁过就是空操作，可每次进导入页调用。
   *
   * 两条来源：
   * 1. `recon-draft`（旧全局单槽，domain 在 payload 里）→ `recon-draft:<domain>`
   * 2. `recon-draft:recognizer`（旧识别候选补丁槽）→ 按候选 `kind` 拆成域 C / 域 A 两份
   *
   * **顺序纪律（localForage 无事务）**：先写新槽、**写成功后才**删旧键。任一步失败只
   * warn 不删任何东西——宁可下次重试，不能把用户未提交的行弄丢。
   *
   * **不覆盖更新的一份**：目标域槽已有未过期草稿时，旧槽是更早的一份，直接作废删除
   * （用户既然在新版本里存过，说明旧的那份已被取代）。
   */
  async function migrateLegacyDrafts(): Promise<void> {
    await migrateLegacyMainDraft();
    await migrateLegacyRecognizerDraft();
  }

  async function migrateLegacyMainDraft(): Promise<void> {
    try {
      const legacy =
        await localForage().getItem<ReconDraftPayload>(LEGACY_DRAFT_KEY);
      if (!legacy) return;
      // 损坏的 domain 不建野槽，但也不能删——留给人工排查，只 warn 跳过
      if (!RECON_DOMAINS.includes(legacy.domain)) {
        console.warn("旧草稿 domain 非法，跳过迁移", legacy.domain);
        return;
      }
      const existing = await getDraft(legacy.domain);
      if (!existing) {
        await localForage().setItem<ReconDraftPayload>(
          draftKey(legacy.domain),
          legacy,
          TTL_MINUTES
        );
      }
      await localForage().removeItem(LEGACY_DRAFT_KEY);
    } catch (e) {
      console.warn("迁移旧导入草稿失败（保留旧草稿，下次重试）", e);
    }
  }

  async function migrateLegacyRecognizerDraft(): Promise<void> {
    try {
      const legacy =
        await localForage().getItem<RecognizerDraftPayload>(RECOGNIZER_KEY);
      if (!legacy) return;
      if (!legacy.candidates?.length) {
        await localForage().removeItem(RECOGNIZER_KEY);
        return;
      }
      // 候选按 kind 分域：txn→C（对账单交割单导入）/ holding→A（E账户）。
      // 旧槽声称支持"混合"，实际 saveRecognizerCandidates 有互斥校验（txn 必须域 C、
      // holding 必须域 A），所以这里拆出来的两组最多只有一组非空。
      const txn = legacy.candidates.filter(c => c.kind === "txn");
      const holding = legacy.candidates.filter(c => c.kind === "holding");
      const groups: Array<{
        domain: ReconDomain;
        ledgerId: number | null;
        currentStep: number;
        rows: ReconRow[];
      }> = [];
      if (txn.length) {
        groups.push({
          domain: "C",
          ledgerId: legacy.ledgerId,
          currentStep: 2,
          rows: toDraftRows(txn, legacy.ledgerId)
        });
      }
      if (holding.length) {
        // 域 A 无勾选态、恒回上传与预览步（#1694），ledgerId 恒 null（后端按快照域聚合）
        groups.push({
          domain: "A",
          ledgerId: null,
          currentStep: 0,
          rows: toDraftRows(holding, null)
        });
      }
      for (const g of groups) {
        if (await getDraft(g.domain)) continue; // 已有更新的一份，不覆盖
        await localForage().setItem<ReconDraftPayload>(
          draftKey(g.domain),
          buildPayload({
            domain: g.domain,
            ledgerId: g.ledgerId,
            currentStep: g.currentStep,
            rows: g.rows
          }),
          TTL_MINUTES
        );
      }
      await localForage().removeItem(RECOGNIZER_KEY);
    } catch (e) {
      console.warn("迁移旧识别候选草稿失败（保留旧草稿，下次重试）", e);
    }
  }

  return {
    saveDraft,
    getDraft,
    getDraftWithSet,
    discardDraft,
    hasDraft,
    migrateLegacyDrafts
  };
}
