<!--
  口径切换条 · 分析类页面的主控（#3287）

  「用哪个范围看这份分析」——全家庭 / 单账户 / 组合。三档不是三种视图，而是同一批
  端点的三种作用域；切档等于换一份数据，所以它是**页级**主控，不归某个区块。

  ## 为什么不塞进 PageHeaderBar 的 action 槽

  页头会滚走。复盘页有 7 段、合并后 9~10 段，用户滚到第 5 段时已经不记得自己选的是
  哪个账户——而口径错了整页都是错的，它必须**一直在视野里**。故由宿主页把它放进
  吸顶容器（见 `docs/design/components.md` 的登记条目），本组件只管控件本身、不带
  定位样式：同一组件在抽屉 / 弹窗里复用时不希望被 sticky 绑架。

  ## 为什么档位是可配置的

  **档位只能在「整页每一块都算得出来」时才摆出来。** 摆出组合档而页面上有 4 块
  返回「不支持」，用户读到的是半成品；反过来偷偷让那几块退回家庭级，就是 #2595
  那类静默错口径。`kinds` 让宿主页显式声明「本页现在支持到哪一档」——
  收窄是诚实，不是功能缺失。

  ## 视觉

  - 档位用 `SegmentedControl`（全站唯一的分段控制器实现，`guard_segmented.py` 拦回潮）。
    **不用 `el-radio-group`**：它的选中态是实心品牌底，本仓实测 3.02:1 不达 AA，
    且与同页真实主按钮撞脸（`SegmentedControl` 文件头有完整裁决）。
  - 当前口径用一行 mono 小字贴在右侧（`hint`）：档位按钮只说明「我要按什么看」，
    「实际是多少」需要宿主页给（如「16 个账户」「该账户快照 68 天」）。
  - 窄屏整行折行、不横向滚动：三档加一个下拉不会溢出，硬塞滚动会让最后一项点不到。
-->
<template>
  <div class="scope-bar" :class="{ 'scope-bar--stacked': stacked }">
    <SegmentedControl
      :model-value="kind"
      :options="kindOptions"
      size="default"
      aria-label="口径"
      @change="onKindChange"
    />

    <!-- 当前对象 chip：账户/组合多到平铺不下时，「当前是谁 + 可搜索切换」比
         空占位下拉更像「切换看什么」而不是「填写是什么」（components.md #1731）。
         `options.length` 守卫仍在：深链时 id 先于列表到位，等两者同批匹配后再显示
         名字，避免把裸 id「3」当账户名展示。 -->
    <el-popover
      v-if="kind !== 'family' && options.length > 0"
      v-model:visible="pickerVisible"
      placement="bottom-start"
      :width="260"
      trigger="click"
    >
      <template #reference>
        <div class="scope-bar__chip">
          <button
            type="button"
            class="scope-bar__chip-main"
            :disabled="loading"
            :aria-label="`切换${nounLabel}`"
            @click="keyword = ''"
          >
            <span class="scope-bar__chip-label">
              {{ id == null ? `切换${nounLabel}` : currentName }}
            </span>
            <IconifyIconOffline
              icon="ep:arrow-down"
              class="scope-bar__chip-arrow"
            />
          </button>
          <button
            v-if="id != null"
            type="button"
            class="scope-bar__chip-clear"
            aria-label="清除选择"
            @click.stop="onSelect(null)"
          >
            ×
          </button>
        </div>
      </template>
      <div class="scope-bar__picker">
        <el-input
          v-model="keyword"
          size="small"
          clearable
          :placeholder="`搜索${nounLabel}`"
        />
        <div class="scope-bar__options">
          <button
            v-for="opt in filteredOptions"
            :key="opt.id"
            type="button"
            class="scope-bar__option"
            :class="{ 'scope-bar__option--active': opt.id === id }"
            @click="choose(opt.id)"
          >
            <span>{{ opt.name }}</span>
            <IconifyIconOffline v-if="opt.id === id" icon="ep:check" />
          </button>
          <p v-if="!filteredOptions.length" class="scope-bar__no-match">
            没有匹配的{{ nounLabel }}
          </p>
        </div>
      </div>
    </el-popover>

    <span
      v-if="kind !== 'family' && !loading && options.length === 0"
      class="scope-bar__empty"
    >
      {{ kind === "ledger" ? "暂无账户" : "暂无组合" }}
    </span>

    <span v-if="hint" class="scope-bar__hint">{{ hint }}</span>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { Icon as IconifyIconOffline } from "@iconify/vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import {
  SCOPE_KIND_LABELS,
  type ScopeKind,
  type ScopeOption
} from "@/composables/analysisScope/toScopeProps";

defineOptions({ name: "ScopeBar" });

const props = withDefaults(
  defineProps<{
    /** 当前档位（配合 `@update:kind`） */
    kind: ScopeKind;
    /** 当前选中的账户 / 组合 id；家庭档为 null */
    id?: number | null;
    /** 本页支持的档位（有序）。默认三档全开 */
    kinds?: readonly ScopeKind[];
    /** 账户列表（档位为账户时用） */
    ledgers?: readonly ScopeOption[];
    /** 组合列表（档位为组合时用） */
    portfolios?: readonly ScopeOption[];
    /** 选项正在加载 */
    loading?: boolean;
    /** 右侧「当前口径」说明：档位按钮说明意图，这里说明实际取到的是什么 */
    hint?: string;
    /** 强制纵向堆叠（窄容器 / 抽屉里用） */
    stacked?: boolean;
  }>(),
  {
    id: null,
    kinds: () => ["family", "ledger", "portfolio"],
    ledgers: () => [],
    portfolios: () => [],
    loading: false,
    hint: "",
    stacked: false
  }
);

const emit = defineEmits<{
  (e: "update:kind", value: ScopeKind): void;
  (e: "update:id", value: number | null): void;
  /** 档位或对象任一变化（宿主页只需接这一个就能重取） */
  (e: "change", value: { kind: ScopeKind; id: number | null }): void;
}>();

const kindOptions = computed(() =>
  props.kinds.map(k => ({ label: SCOPE_KIND_LABELS[k], value: k }))
);

const options = computed<readonly ScopeOption[]>(() =>
  props.kind === "ledger" ? props.ledgers : props.portfolios
);

const nounLabel = computed(() => (props.kind === "ledger" ? "账户" : "组合"));
const currentName = computed(
  () => options.value.find(o => o.id === props.id)?.name ?? ""
);

const pickerVisible = ref(false);
const keyword = ref("");
const filteredOptions = computed(() => {
  const q = keyword.value.trim().toLowerCase();
  return q
    ? options.value.filter(o => o.name.toLowerCase().includes(q))
    : options.value;
});

/** 选中后关闭面板：连续切换时省掉「再点一次收起」的无谓动作 */
function choose(next: number) {
  pickerVisible.value = false;
  keyword.value = "";
  onSelect(next);
}

/**
 * 切档必须**同时清空对象**：`portfolio` 档带着上一档的账户 id 是脏口径，
 * 而面板对「档位与 id 不匹配」不做校验（它只看到 props），会照 id 取数。
 */
function onKindChange(next: ScopeKind) {
  pickerVisible.value = false;
  keyword.value = "";
  emit("update:kind", next);
  emit("update:id", null);
  emit("change", { kind: next, id: null });
}

/** 清空走统一的 null：面板侧只认一种「空」 */
function onSelect(value: unknown) {
  const next = typeof value === "number" ? value : null;
  emit("update:id", next);
  emit("change", { kind: props.kind, id: next });
}
</script>

<style scoped lang="scss">
.scope-bar {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-compact);
  align-items: center;
}

/* 纵向堆叠：档位一行、对象一行、说明一行。窄容器（抽屉 / 侧栏）里横排会把
   下拉压到 100px 以下，选中项名称被截断成「招…」 */
.scope-bar--stacked {
  flex-direction: column;
  align-items: stretch;
}

/* 当前对象 chip：胶囊形态与档位同族，但语义是「当前是谁 / 点此切换」，
   不是表单里的「请选择一个值」。固定上限宽度，长名字在 chip 内省略、面板里看全。 */
.scope-bar__chip {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  max-width: 240px;
  overflow: hidden;
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
  transition: border-color 0.15s ease;
}

.scope-bar__chip:hover {
  border-color: var(--brand-400);
}

.scope-bar__chip-main {
  display: flex;
  gap: var(--space-1);
  align-items: center;
  min-width: 0;
  padding: 6px var(--space-3);
  font-size: var(--text-label);
  color: var(--text-primary);
  cursor: pointer;
  background: transparent;
  border: 0;
}

.scope-bar__chip-main:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}

.scope-bar__chip-label {
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.scope-bar__chip-arrow {
  flex: 0 0 auto;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.scope-bar__chip-clear {
  flex: 0 0 auto;
  padding: 6px var(--space-2);
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
  cursor: pointer;
  background: transparent;
  border: 0;
}

.scope-bar__picker {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.scope-bar__options {
  max-height: 280px;
  overflow-y: auto;
}

.scope-bar__option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: 8px var(--space-2);
  font-size: var(--text-label);
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
  background: transparent;
  border: 0;
  border-radius: var(--radius-sm);
}

.scope-bar__option:hover {
  background: var(--bg-soft);
}

.scope-bar__option--active {
  color: var(--brand-700);
}

.scope-bar__no-match {
  padding: var(--space-2);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  text-align: center;
}

.scope-bar__empty {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 「当前口径」贴右：它是注释不是控件，不该跟档位抢视觉重量。
   用 `margin-inline-start: auto` 而不是 `margin-left` —— RTL 下同样贴尾侧。 */
.scope-bar__hint {
  margin-inline-start: auto;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  white-space: nowrap;
}

.scope-bar--stacked .scope-bar__hint {
  margin-inline-start: 0;
  white-space: normal;
}
</style>
