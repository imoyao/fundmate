/**
 * 编辑交易弹窗的表单状态与联动（#980 从 TransactionEditDialog.vue 抽出）。
 *
 * ## 为什么是 composable 而不是子组件
 *
 * 这些联动全靠 `watch` 互相咬合：
 *
 * 1. 基金金额 / 份额双向：以**用户最后编辑的一侧**为准（Last-write-wins）——
 * 改金额 / 手续费 → 反算份额；改份额 → 正算金额。两边都改过也不打架：最后动的
 *    一侧权威，另一侧跟随；不再有「手改过份额就永久锁死反算」的一次性闸门。
 * 2. 股票 / 可转债：quantity / price → 正算毛额（手续费单列，不参与）。
 * 3. `[trade_date, isAfter15]` → 算确认日 + 拉净值。
 *
 * 程序回写另一侧会在同一次 flush 里反过来触发对应 watch；靠 `recomputeWriting`
 * 这个「程序写入窗口」把它和用户手改区分开（窗口在 `nextTick` 里关），避免死循环，
 * 也避免把程序回写误记成用户最后编辑的一侧。
 *
 * 拆成子组件的话，`form` 要跨组件传、`formRef.validate()` 要 `defineExpose` 出去，
 * 顺序还看不见了——所以这里只搬状态，模板留在 SFC 里。
 */
import type { TxnRecordLike } from "./transactionEditModel";
import { errorMessageOf } from "@/utils/errorMessage";
import { computed, nextTick, ref, watch } from "vue";
import { updateLedgerTransaction } from "@/api/ledger";
import { DIVIDEND_MODE_LABELS, type DividendMode } from "@/constants";
import { resolveFundNav } from "@/api/funds";
import { useFundTradeDate } from "@/composables/useFundTradeDate";
import {
  createStockPriceValidator,
  useSecurityPriceRange
} from "@/composables/useSecurityPrice";
import {
  useFormDirty,
  useUnsavedChangesGuard
} from "@/composables/useUnsavedChangesGuard";
import { ElMessage, ElMessageBox } from "element-plus";
import { disabledTradeDate } from "@/utils/date";
import { priceInputMeta } from "@/utils/pricePrecision";
import {
  allowsNegativeAmount,
  blankForm,
  buildUpdatePayload,
  formSnapshotOf,
  isDividendModeEditable,
  isDividendRecord,
  isFundAssetType,
  isStockAssetType,
  quantityMeta,
  recalcAmount,
  recalcAmountFromShares,
  recalcShares,
  resolveAssetType,
  shareMismatchRatio,
  tradeDateOriginOf,
  transactionTypeLabelOf,
  type TradeDateOrigin,
  type TransactionEditForm
} from "./transactionEditModel";

export function useTransactionEditForm(opts: {
  /** 当前交易记录（用 getter 保持响应性） */
  transaction: () => TxnRecordLike;
  /** 产品代码，用于拉净值 */
  symbol: () => string | undefined;
  /** 外部传入的资产类型（优先级高于记录里的字段） */
  assetTypeOverride: () => string | undefined;
  /** 保存成功回调 */
  onSaved: (data: unknown) => void;
  /** 请求父层把弹窗关掉（`update:modelValue → false`） */
  onClose: () => void;
}) {
  const saving = ref(false);
  const formRef = ref();
  const form = ref<TransactionEditForm>(blankForm());

  // 初始化标记：防止 initForm 赋值时触发 watch 覆盖原始金额
  const isInitializing = ref(false);

  // 日期框里的值从哪来（流水自己的成交日 / 回落的确认日）+ 打开时的原值。
  // 两者一起决定「保存时要不要真的写 trade_date」，见 handleSave。
  const dateOrigin = ref<TradeDateOrigin>("none");
  const initialTradeDate = ref<string | null>(null);

  // ── Last-write-wins 联动方向 ──
  // 用户最后编辑的一侧为权威：改金额/手续费 ⇒ 反算份额；改份额 ⇒ 正算金额。
  // null 表示本次打开还没编辑过任一侧（打开时不擅自联动、不改原值）。
  // 后端语义不变：最终 quantity 一旦变化仍会清 pending_nav（手动优先于净值回填）。
  const lastEdited = ref<"amount" | "quantity" | null>(null);
  // 程序回写另一侧时的短暂窗口：窗口内的变化不算用户编辑，避免被记成权威侧 / 死循环
  const recomputeWriting = ref(false);

  // 交易日期不允许选未来（#1835）：规则收在 utils/date，这里只留别名保持模板可读
  const disabledDate = disabledTradeDate;

  // 15:00 后下单（影响确认日计算）
  const isAfter15 = ref(false);

  // 基金交易日期联动 composable（calcFundConfirmDate + fetchFundNav）
  const {
    navLoading,
    confirmDate: confirmDateDisplay,
    calcConfirmAndNav
  } = useFundTradeDate();

  // 资产类型：多字段兜底检测（外部传入 → asset_type → type → security_type → position_type）
  const assetType = computed(() =>
    resolveAssetType(opts.transaction(), opts.assetTypeOverride())
  );

  // 证券（股票 / 可转债等）卖出价区间校验与日期联动，统一走 useSecurityPriceRange（#948）
  // 注意：必须在 assetType 之后声明，否则 const 暂时性死区会抛 ReferenceError
  const isStock = computed(() => isStockAssetType(assetType.value));
  const { priceRange: stockPriceRange } = useSecurityPriceRange(
    computed(() =>
      isStock.value ? opts.symbol() || opts.transaction()?.symbol : undefined
    ),
    computed(() => form.value.trade_date),
    isStock
  );

  // 基金类（含货币基金）按份额（小数）处理；其余按股 / 张（整数）
  const isFund = computed(() => isFundAssetType(assetType.value));

  // 是否手工编辑记录（未导入，import_hash 为空）：弹窗内展示对账提示，无需保存后弹窗
  const isManual = computed(() => opts.transaction()?.import_hash == null);

  // ── 分红方式（现金 ↔ 红利再投资）──
  // 只对 `txn_type='dividend'` 的基金 / 货基、且关联持仓的行开放；`dividend_cash`
  // 只展示类型（后端统计集合不含它，切换会造出「已再投但统计不认」）。
  const txnTypeLabelText = computed(() =>
    transactionTypeLabelOf(opts.transaction() || {})
  );
  const isDividendRow = computed(() =>
    isDividendRecord(opts.transaction() || {})
  );
  const isDividendReinvest = computed(
    () => isDividendRow.value && form.value.dividend_mode === "reinvest"
  );
  /** 现金分红：金额 / 份额 / 净值之间不联动（份额与净值对现金分红没有意义） */
  const dividendLinkBlocked = computed(
    () => isDividendRow.value && !isDividendReinvest.value
  );
  const canEditDividendMode = computed(() => {
    const t = opts.transaction() || {};
    return (
      isDividendModeEditable(t) &&
      isFund.value &&
      t.position_id != null &&
      t.dividend_mode != null
    );
  });
  const originalDividendMode = computed<DividendMode | null>(
    () => opts.transaction()?.dividend_mode ?? null
  );
  const dividendModeChanged = computed(
    () =>
      canEditDividendMode.value &&
      form.value.dividend_mode !== originalDividendMode.value
  );
  const dividendModeOptions = [
    { label: DIVIDEND_MODE_LABELS.cash, value: "cash" as const },
    { label: DIVIDEND_MODE_LABELS.reinvest, value: "reinvest" as const }
  ];

  // 红利税一类负值流水不能套「数量 × 单价」：既不能被 min=0 夹成 0，
  // 也不能在联动里被 0 × 0 覆盖成 0（见 transactionEditModel.allowsNegativeAmount）。
  const negativeAmountAllowed = computed(() =>
    allowsNegativeAmount(opts.transaction())
  );
  const amountMin = computed(() =>
    negativeAmountAllowed.value ? undefined : 0
  );

  /** 用户是否动过日期框（与打开时的值比，改回原值也算没动） */
  const dateEdited = computed(
    () => form.value.trade_date !== initialTradeDate.value
  );

  /**
   * 日期框下面那行说明。只在「日期是回落的确认日」时出现，回答两个问题：
   * 这个日期是哪来的、改了会怎样。没有它，用户会以为流水本来就有成交日，
   * 于是「顺手改一下日期」就把确认日写成了成交日（基金 T+1 会整体错一天）。
   *
   * 文案走 computed 而不是模板内联插值：长句内联会被 prettier 拆成多段。
   */
  const dateSourceHint = computed(() => {
    if (dateOrigin.value !== "confirm") return "";
    if (dateEdited.value)
      return `已改为成交日 ${form.value.trade_date ?? "（空）"}，保存后写入这条流水。`;
    return `这条流水没有单独记录成交日，此处按确认日 ${initialTradeDate.value} 显示；不改动则保持原样。`;
  });

  /**
   * 确认日期输入框下面那行说明。确认日现在是**可编辑字段**（推算偏差要能修），
   * 规则必须一句话说清：改交易日会重算它、手改它不回写交易日；推算失败时明示可手填。
   */
  const confirmDateHint = computed(() => {
    if (navLoading.value) return "确认日推算中…";
    if (confirmDateDisplay.value === "计算失败")
      return "确认日推算失败，可直接手动填写正确日期。";
    return "改交易日期会自动重算确认日；推算与实际不符（QDII、假期等）可直接修正。";
  });

  // ── 净值纠正（只读净值的唯一补救入口）──
  // 基金净值是**系统派生量**：不让用户手改（只读），但它会错——历史上后端取不到净值时
  // 用 1.0 兜底，把 1000 元算成了 1000 份（真实约 849 份），用户看得见却改不了。
  // 故给一个显式的「重新获取」：按交易日期解析（当日或之前最近一条），**把实际净值日
  // 显示出来**（净值日 ≠ 交易日必须说清），命中后复用 recomputeFundLink 按当前权威侧
  // 重算另一侧；取不到就一个字段都不动，绝不静默替换。
  const navRefreshing = ref(false);
  const navResolution = ref<{
    nav_date: string;
    exact: boolean;
    unit_nav: number;
  } | null>(null);

  const navHint = computed(() => {
    const meta = navResolution.value;
    if (!meta || meta.exact) return "";
    return `净值取自 ${meta.nav_date}（该日无净值）`;
  });

  async function refreshNav(options: { silent?: boolean } = {}): Promise<void> {
    if (!isFund.value || !form.value.trade_date) return;
    const code = opts.symbol() || opts.transaction()?.symbol;
    if (!code) return;
    navRefreshing.value = true;
    try {
      const res = await resolveFundNav(code, form.value.trade_date);
      const data = res?.data;
      if (!data) {
        if (!options.silent)
          ElMessage.warning("未取到该日净值，请确认交易日期或稍后再试");
        return;
      }
      form.value.price = data.unit_nav;
      navResolution.value = {
        nav_date: data.nav_date,
        exact: data.exact,
        unit_nav: data.unit_nav
      };
      recomputeFundLink();
      if (!options.silent)
        ElMessage.success(`已更新为 ${data.nav_date} 净值 ${data.unit_nav}`);
    } catch (e) {
      console.warn("[useTransactionEditForm] 净值解析失败:", e);
      if (!options.silent)
        ElMessage.warning("净值获取失败，请稍后再试或核对交易日期");
    } finally {
      navRefreshing.value = false;
    }
  }

  const quantityPrecision = computed(
    () => quantityMeta(assetType.value).precision
  );
  const quantityStep = computed(() => quantityMeta(assetType.value).step);

  // 单价录入位数按品种最小报价单位（股票 2 / 可转债·ETF 3 / 基金净值 4）：
  // 写死 2 位时 `el-input-number` 会**边输边四舍五入**，可转债 116.036 一进框就
  // 变成 116.04，金额跟着算错，且没有提示（issue #3120）。
  const priceInput = computed(() => priceInputMeta(assetType.value));

  // 交易日期必填（确认日期由系统自动计算，不需用户输入）
  const rules = {
    trade_date: [
      {
        required: true,
        message: "请选择交易日期",
        trigger: ["blur", "change"]
      }
    ],
    price: [
      {
        validator: createStockPriceValidator(
          () => stockPriceRange.value,
          () => isStock.value
        ),
        trigger: ["blur", "change"]
      }
    ]
  };

  // ── 未保存离开保护（#1835）──
  // 脏状态交给共用的 useFormDirty：原先这里的 `initialSnapshot = ref("")` 与表单初值 `{}`
  // 比永不相等，**弹窗没打开就算“有未保存修改”**；叠上 onBeforeRouteLeave 后，
  // 用户在账户列表点卡片进详情都会被问「确定放弃吗？」（#1845 回归）。
  const { isDirty, markClean } = useFormDirty(() => form.value);

  const { onBeforeClose, requestClose: confirmThenClose } =
    useUnsavedChangesGuard(() => isDirty.value);

  function initForm() {
    isInitializing.value = true;
    const t = opts.transaction() || {};
    isAfter15.value = false;
    lastEdited.value = null;
    form.value = formSnapshotOf(t);
    navResolution.value = null;
    // 日期框的取值来源与打开时的原值：保存时据此判断「要不要把日期写成成交日」
    dateOrigin.value = tradeDateOriginOf(t);
    initialTradeDate.value = form.value.trade_date;
    // 展示已有确认日期（若交易记录里有）
    confirmDateDisplay.value = t.confirm_date || "";
    // 未保存离开保护（#1835）的基线：弹窗打开时的表单快照
    markClean();
    nextTick(() => {
      isInitializing.value = false;
    });

    // 没有净值的基金流水（典型：借 1.0 兜底算过份额的旧流水）打开时自动取一次，
    // 让用户第一眼看到的就是真实净值。**只补空值**：已有价格（哪怕明显不对）一律不动，
    // 自动改写等于静默改成本；那种情况由用户点「重新获取净值」显式纠正。
    // 系统派生值不算用户编辑，故补完要重记脏基线（否则一关弹窗就问「放弃修改吗」）。
    if (
      isFund.value &&
      !dividendLinkBlocked.value &&
      form.value.trade_date &&
      (form.value.price == null || Number(form.value.price) <= 0)
    ) {
      void refreshNav({ silent: true }).then(() => markClean());
    }
  }

  /**
   * 关闭后把表单与基线一起清空（#1880，与 AssetEditDialog / CreateAccountDialog 同源）。
   *
   * `@open="initForm"` 只覆盖打开这一侧。关闭侧以前完全没处理，于是「保存」与「放弃修改」
   * 都只是 `modelValue → false`，表单里留着改后的值而基线还是打开时的值 → `isDirty` 为 true，
   * 叠上 `onBeforeRouteLeave` 就是「关掉弹窗后点侧边栏仍弹未保存修改、导航被拦死」。
   *
   * 挂 `@close` 而非 `before-close`：后者是**询问**是否关闭，用户点「继续编辑」时不能复位。
   */
  function resetAfterClose() {
    form.value = blankForm();
    dateOrigin.value = "none";
    initialTradeDate.value = null;
    confirmDateDisplay.value = "";
    markClean();
  }

  async function requestClose() {
    await confirmThenClose(() => opts.onClose());
  }

  // ── 联动（Last-write-wins：用户最后编辑的一侧当权威，见文件头注释）──

  // 基金：用户改「金额 / 手续费」→ 记 amount 权威 → 反算份额。
  // price 变化也会走到这里（净值回填后按当前权威侧重算），但不把它单独记成权威——
  // 净值是被日期联动拉回来的派生量，用户并没有手动编辑它。
  watch([() => form.value.amount, () => form.value.fee], () => {
    if (
      isInitializing.value ||
      recomputeWriting.value ||
      !isFund.value ||
      dividendLinkBlocked.value
    )
      return;
    lastEdited.value = "amount";
    recomputeFundLink();
  });

  // 基金：用户改「份额」→ 记 quantity 权威 → 正算金额。
  watch(
    () => form.value.quantity,
    () => {
      if (
        isInitializing.value ||
        recomputeWriting.value ||
        !isFund.value ||
        dividendLinkBlocked.value
      )
        return;
      lastEdited.value = "quantity";
      recomputeFundLink();
    }
  );

  // 基金净值（price）被日期联动填回 → 按当前权威侧重算另一侧（不改权威标记）。
  watch(
    () => form.value.price,
    () => {
      if (
        isInitializing.value ||
        recomputeWriting.value ||
        !isFund.value ||
        dividendLinkBlocked.value
      )
        return;
      recomputeFundLink();
    }
  );

  /**
   * 按 lastEdited 把基金的金额 / 份额同步成自洽的一对：
   * - 权威是份额 → 用 份额×净值+手续费 正算金额（recalcAmountFromShares）
   * - 权威是金额（默认，含「还没编辑过」）→ 用 (金额−手续费)/净值 反算份额
   * 净值缺失 / 负值流水不联动，宁可保留用户输入，也不写 0。
   */
  function recomputeFundLink() {
    if (
      !isFund.value ||
      negativeAmountAllowed.value ||
      dividendLinkBlocked.value
    )
      return;
    const { amount, quantity, price, fee } = form.value;
    if (price == null || Number(price) <= 0) return;
    recomputeWriting.value = true;
    if (lastEdited.value === "quantity") {
      const next = recalcAmountFromShares(quantity, price, fee);
      if (next != null && next !== amount) form.value.amount = next;
    } else {
      const next = recalcShares(amount, price, fee);
      if (next != null && next !== quantity) form.value.quantity = next;
    }
    nextTick(() => {
      recomputeWriting.value = false;
    });
  }

  // 股票 / 可转债：quantity / price 变化 → 正算毛额 amount（手续费单列，不参与）
  watch(
    [() => form.value.quantity, () => form.value.price],
    ([quantity, price]) => {
      if (isInitializing.value || isFund.value || negativeAmountAllowed.value)
        return;
      const next = recalcAmount(quantity, price);
      if (next == null) return;
      form.value.amount = next;
    }
  );

  // 核心联动：交易日期变化 → 自动计算确认日期 → 自动拉取净值
  // 统一走 useFundTradeDate composable，与 BuyForm / SellForm 共用同一套逻辑
  //
  // `isInitializing` 这一道是必须的：`initForm` 把 `form.value` 整体换掉，日期 getter
  // 因此「变化」一次。少了它，**光是打开弹窗**就会按 trade_date 重算确认日、并把基金
  // 价格覆写成当日净值——用户什么都没改，保存后数据已经变了（2026-11-13 修日期回显时
  // 一并收口；否则「日期回落到确认日」会把确认日再往后推一天）。
  watch(
    [() => form.value.trade_date, () => isAfter15.value],
    async ([newDate]) => {
      if (isInitializing.value) return;
      if (!newDate) {
        confirmDateDisplay.value = "";
        return;
      }

      if (!isFund.value) {
        // 股票 / 可转债：确认日 = 交易日
        form.value.confirm_date = newDate as string;
        confirmDateDisplay.value = "";
        return;
      }

      // 换日期 ⇒ 上一次解析出的「实际净值日」作废，避免提示张冠李戴
      navResolution.value = null;

      // 基金：调 composable 计算确认日 + 拉净值
      const code = opts.symbol() || opts.transaction()?.symbol;
      const result = await calcConfirmAndNav({
        tradeDate: newDate as string,
        symbol: code,
        isAfter15: isAfter15.value
      });
      if (result) {
        form.value.confirm_date = result.confirmDate;
        if (result.nav != null) {
          form.value.price = result.nav;
        }
      } else {
        confirmDateDisplay.value = "计算失败";
      }
    }
  );

  /**
   * 提交前的一致性兜底（Last-write-wins 的第二道闸）：
   * 正常编辑两侧已被联动调成自洽（偏差≈0），这里只在净值异步回填等边界导致最终
   * 金额与份额仍对不上时拦一下，让用户显式选权威，避免「两边都动过却存了错值」。
   * 净值缺失 / 负值流水算不出可比口径 → 跳过，不打扰。
   */
  async function confirmAmountShareConsistency(): Promise<boolean> {
    if (
      !isFund.value ||
      negativeAmountAllowed.value ||
      dividendLinkBlocked.value
    )
      return true;
    const ratio = shareMismatchRatio(
      form.value.amount,
      form.value.quantity,
      form.value.price,
      form.value.fee
    );
    if (ratio == null || ratio <= 0.005) return true; // 0.5% 内视为舍入噪声

    const sharesByAmount = recalcShares(
      form.value.amount,
      form.value.price,
      form.value.fee
    );
    const amountByShares = recalcAmountFromShares(
      form.value.quantity,
      form.value.price,
      form.value.fee
    );
    let choice: "amount" | "shares" | "cancel" = "amount";
    try {
      await ElMessageBox.confirm(
        `金额 ${form.value.amount} 元按净值算约 ${sharesByAmount} 份，` +
          `与当前填写的 ${form.value.quantity} 份不一致（差 ${(ratio * 100).toFixed(1)}%）。` +
          `请选择以哪个为准（关闭本窗口可返回继续编辑）：`,
        "金额与份额不一致",
        {
          confirmButtonText: "以金额为准",
          cancelButtonText: "以份额为准",
          distinguishCancelAndClose: true,
          type: "warning"
        }
      );
      choice = "amount";
    } catch (e) {
      // distinguishCancelAndClose：点「以份额为准」抛 'cancel'，关闭弹窗抛 'close'
      if (e === "cancel") choice = "shares";
      else return false; // 关闭 = 继续编辑，不保存
    }
    if (choice === "amount" && sharesByAmount != null) {
      form.value.quantity = sharesByAmount;
    } else if (choice === "shares" && amountByShares != null) {
      form.value.amount = amountByShares;
    }
    return true;
  }

  /**
   * 切换分红方式：先确认（会新增 / 删除配对买入流水），再改表单状态。
   *
   * 取消时**不改** `form.dividend_mode`——SegmentedControl 用 `:model-value` 受控，
   * 它自己不会抢先改值；这里返回即视觉回到原选项。
   */
  async function onDividendModeChange(next: DividendMode): Promise<void> {
    const prev = form.value.dividend_mode;
    if (!next || next === prev) return;
    const toReinvest = next === "reinvest";
    try {
      await ElMessageBox.confirm(
        toReinvest
          ? "改为红利再投资会新增一笔配对买入流水，并按流水重算持仓份额（若该笔早于持仓快照日，快照已包含，份额可能不变）。"
          : "改为现金分红会删除配对的再投买入流水，持仓份额会按剩余流水重算（可能减少）。",
        toReinvest ? "改为红利再投资？" : "改为现金分红？",
        {
          confirmButtonText: "确认切换",
          cancelButtonText: "取消",
          type: "warning"
        }
      );
    } catch {
      return;
    }
    form.value.dividend_mode = next;
    if (!toReinvest) return;
    if (form.value.price == null || Number(form.value.price) <= 0) {
      void refreshNav();
    } else {
      lastEdited.value = "amount";
      recomputeFundLink();
    }
  }

  async function handleSave() {
    const valid = await formRef.value?.validate().catch(() => false);
    if (!valid) return;
    if (isDividendReinvest.value) {
      if (
        form.value.price == null ||
        Number(form.value.price) <= 0 ||
        form.value.quantity == null ||
        Number(form.value.quantity) <= 0
      ) {
        ElMessage.warning("请填写再投净值和再投份额");
        return;
      }
    }
    if (!(await confirmAmountShareConsistency())) return;

    const t = opts.transaction();
    if (!t?.ledger_id || !t?.id) {
      ElMessage.error("缺少账户或交易信息，无法保存");
      return;
    }
    saving.value = true;
    try {
      // 日期框回落的确认日 + 用户没动过 ⇒ 不写 trade_date（后端对 null 是 no-op）。
      // 写了就等于把确认日伪造成成交日，基金 T+1 会整体错一天，且事后无法区分。
      const payload = buildUpdatePayload(form.value, {
        writeTradeDate: !(dateOrigin.value === "confirm" && !dateEdited.value),
        isDividend: isDividendRow.value,
        dividendModeChanged: dividendModeChanged.value
      });
      const res = await updateLedgerTransaction(t.ledger_id, t.id, payload);
      const data = res.data;
      // 保存成功后重置脏基线：否则紧接着的关闭会弹「放弃修改？」，问得毫无意义（#1835）
      markClean();
      // 顺序与原实现一致：先通知父层刷新行数据，再关弹窗
      opts.onSaved(data);
      opts.onClose();
      ElMessage.success("保存成功");
    } catch (e) {
      ElMessage.error(errorMessageOf(e) || "保存失败");
    } finally {
      saving.value = false;
    }
  }

  return {
    saving,
    formRef,
    form,
    isAfter15,
    confirmDateDisplay,
    confirmDateHint,
    navRefreshing,
    navResolution,
    navHint,
    refreshNav,
    navLoading,
    isManual,
    isFund,
    txnTypeLabelText,
    isDividendRow,
    isDividendReinvest,
    canEditDividendMode,
    dividendModeOptions,
    onDividendModeChange,
    dateSourceHint,
    quantityPrecision,
    quantityStep,
    priceInput,
    amountMin,
    disabledDate,
    rules,
    initForm,
    resetAfterClose,
    onBeforeClose,
    requestClose,
    handleSave
  };
}
