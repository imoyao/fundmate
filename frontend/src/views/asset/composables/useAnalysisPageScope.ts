/**
 * 复盘页的口径主控（#3287 B）：档位状态 + 账户下拉数据 + 一行口径说明。
 *
 * ## 为什么抽成 composable
 *
 * 复盘页已顶在 `check_vue_size.mjs` 的 400 行闸门上（拆出净值区块后仍然差 11 行），
 * 而这段与页面结构无关——它是「页级口径」这一件事的完整实现。搬进来后页面只剩
 * 一行解构 + 模板里的绑定。
 *
 * ## 为什么账户与组合的选项要分开取
 *
 * 切换器的下拉内容是**档位的函数**：账户档列账户、组合档列组合。合成一份
 * 「id → 名字」的清单会撞 id（账户 3 与组合 3 是两个东西），所以按档位取，
 * 且两个列表都**一次性预热**（切换器要能立刻展开，不能点一下等一次接口）。
 *
 * 取不到只是「这一档暂时没东西可选」，不弹错、不阻塞家庭级首屏——组合接口失败
 * 不该让整页打不开（它只影响组合档的选择）。
 *
 * ## 为什么档位是算出来的
 *
 * `commonAnalysisKinds()` 取所有区块支持档位的**交集**。硬编码 `["family","ledger"]`
 * 会在某天某块补上组合档之后过期（没人记得回来改），而**多开一档的代价是静默错数**：
 * 不支持的块会拿 `undefined` 当 props，面板侧把 `{}` 读成家庭级，于是「组合」标签下
 * 摆着全家庭的钱。
 */

import { computed, ref } from "vue";
import { useRoute } from "vue-router";
import { useAnalysisScope } from "@/composables/analysisScope";
import type { ScopeKind } from "@/composables/analysisScope/toScopeProps";
import { getLedgers, type LedgerItem } from "@/api/ledger";
import { getPortfolios, type PortfolioItem } from "@/api/portfolio";
import { commonAnalysisKinds } from "../analysisScopeSupport";

/** 上次有效口径：从侧栏再进 /analysis 时直接恢复，不用每次重新选账户 */
const STORAGE_KEY = "fundmate:analysis-scope";
type StoredScope = { kind: ScopeKind; id: number | null };

export function useAnalysisPageScope() {
  const route = useRoute();
  const scopeKinds = commonAnalysisKinds();
  const {
    kind: scopeKind,
    id: scopeId,
    isReady: scopeReady,
    scopeProps,
    setKind: setScopeKind,
    setId: setScopeId
  } = useAnalysisScope({ kinds: scopeKinds });

  const ledgers = ref<LedgerItem[]>([]);
  const portfolios = ref<PortfolioItem[]>([]);
  const optionsLoading = ref(false);

  /**
   * 下拉选项：**只取 id + 名称**（账户 / 组合对象其余字段这里用不到）。
   *
   * 两份**分开给**，不做「按档位合成一份」：`ScopeBar` 的 `ledgers` / `portfolios`
   * 是两条独立入参，由它自己按档位挑；合成一份再喂给 `ledgers` 会让组合档读到
   * 空的 `portfolios`——切换器照常显示「组合」按钮与「暂无组合」提示，看起来像
   * 「这个家庭还没有组合」，实际是接线错了。两份 id 空间本来就互不相干。
   */
  const toOptions = (list: Array<{ id: number; name: string }>) =>
    list.map(o => ({ id: o.id, name: o.name }));
  // 账户多时「最近有交易的排前面」：下拉第一屏就能看到常用账户，
  // 与 LedgerItem.last_used_at 的既有口径一致，不另造「收藏」概念。
  const usedAt = (v?: string | null) => {
    const t = v ? Date.parse(v) : 0;
    return Number.isFinite(t) ? t : 0;
  };
  const ledgerOptions = computed(() =>
    toOptions(
      [...ledgers.value].sort(
        (a, b) => usedAt(b.last_used_at) - usedAt(a.last_used_at)
      )
    )
  );
  const portfolioOptions = computed(() => toOptions(portfolios.value));

  /** 记住 / 恢复上次口径。深链带了 scope 时以 URL 为准，不覆盖 */
  function saveScope() {
    // 切档与选对象是两次事件：中途只写「ledger + 空 id」会让下次进来停在空态，
    // 不如保留上一次完整口径，等用户真的选了对象再落盘。
    if (scopeKind.value !== "family" && scopeId.value == null) return;
    try {
      const value: StoredScope = {
        kind: scopeKind.value,
        id: scopeId.value
      };
      localStorage.setItem(STORAGE_KEY, JSON.stringify(value));
    } catch {
      /* 隐私模式写不进去就算了，不影响本次使用 */
    }
  }

  function readStoredScope(): StoredScope | null {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw) as StoredScope;
      return parsed && typeof parsed.kind === "string" ? parsed : null;
    } catch {
      return null;
    }
  }

  function restoreScope() {
    // URL 深链（含从账户详情 / 组合详情点过来）优先；家庭档则保持默认。
    if (route.query.scope != null) return;
    if (scopeKind.value !== "family" || scopeId.value != null) return;
    const stored = readStoredScope();
    if (!stored || !scopeKinds.includes(stored.kind)) return;
    if (stored.kind !== "family") {
      const list = stored.kind === "ledger" ? ledgers.value : portfolios.value;
      if (!list.some(o => o.id === stored.id)) return; // 账户已删 / id 过期
    }
    setScopeKind(stored.kind);
    setScopeId(stored.id);
  }

  /** 宿主只用这两个包装后的 setter：用户主动切档才落盘 */
  function chooseKind(next: ScopeKind) {
    setScopeKind(next);
    saveScope();
  }

  function chooseId(next: number | null) {
    setScopeId(next);
    saveScope();
  }

  /**
   * 右侧一行小字：档位按钮说明「按什么看」，这里说明「实际取到了什么」。
   * 未选对象时正文已有空态提示，这里不重复（见 IntelligentAnalysis.vue 的
   * `scopeReady` 分支）；拿不到事实时同样留空，避免复述下拉选中项。
   */
  const scopeHint = computed(() => {
    if (scopeKind.value === "family") {
      return ledgers.value.length
        ? `全家庭 · ${ledgers.value.length} 个账户`
        : "";
    }
    // 未选对象：正文已有「在上方选择一个账户或组合后开始分析」，
    // 这里不再复述一遍「选择XX后取数」（两处提示同一件事＝噪音）。
    if (scopeId.value == null) return "";
    // components.md §分析页口径：档位按钮说明「意图」，hint 说明「实际取到了什么」。
    // 复述下拉里的名字（「只看 XX」）仍然只是意图，不是事实；拿不到事实就留空。
    if (scopeKind.value === "portfolio") {
      const item = portfolios.value.find(o => o.id === scopeId.value);
      if (!item) return "";
      const parts: string[] = [];
      if (item.account_count != null)
        parts.push(`${item.account_count} 个账户`);
      if (item.position_count != null)
        parts.push(`${item.position_count} 只持仓`);
      return parts.length ? parts.join(" · ") : "";
    }
    const item = ledgers.value.find(o => o.id === scopeId.value);
    if (!item?.last_used_at) return "";
    const date = new Date(item.last_used_at);
    if (Number.isNaN(date.getTime())) return "";
    return `最近交易 ${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
  });

  /**
   * 预热两份清单。用 `allSettled` 而不是 `all`：组合接口挂了不该连带把账户列表
   * 一起丢掉（反之亦然），两档各自降级成「暂无可选项」即可。
   */
  const loadScopeOptions = async () => {
    optionsLoading.value = true;
    try {
      const [ledgerRes, portfolioRes] = await Promise.allSettled([
        getLedgers(),
        getPortfolios()
      ]);
      ledgers.value =
        ledgerRes.status === "fulfilled" ? (ledgerRes.value.data ?? []) : [];
      portfolios.value =
        portfolioRes.status === "fulfilled"
          ? (portfolioRes.value.data ?? [])
          : [];
      // 选项回来后才敢恢复：既要校验 id 仍存在，也避免深链打开先按家庭级拉一遍。
      restoreScope();
    } finally {
      optionsLoading.value = false;
    }
  };

  return {
    scopeKinds,
    scopeKind,
    scopeId,
    scopeReady,
    scopeProps,
    setScopeKind: chooseKind,
    setScopeId: chooseId,
    ledgerOptions,
    portfolioOptions,
    optionsLoading,
    scopeHint,
    loadScopeOptions
  };
}
