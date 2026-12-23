<script setup lang="ts">
/**
 * 自选同步入口（S1）：一个下拉 + 两个弹窗（导入预览 / 解除同步）。
 *
 * 三条产品规则在这里的表达方式（规则本体在后端 `services/watchlist_sync.py`）：
 * 1. 超容量**不替用户截断**：默认全不勾，选满剩余名额后其余禁选，按钮显示真实可导入数；
 * 2. 已在自选的行灰显、不占名额；
 * 3. 解除同步**默认不删**：只有勾了「同时删除」才 purge。
 *
 * 只读接口 preview 打开即调；apply 的 409（need_selection）从 error 响应里取同一份
 * preview 契约，用来把「还能加几条」显示出来，而不是抛一个红条了事。
 */
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { IconifyIconOffline } from "@/components/ReIcon";
import {
  applyWatchlistSync,
  detachWatchlistSync,
  previewWatchlistSync,
  type WatchlistSyncItem,
  type WatchlistSyncPreview
} from "@/api/watchlist";

const PROVIDERS = [
  { key: "qieman", label: "且慢" },
  { key: "ttfund", label: "天天基金" }
] as const;

const emit = defineEmits<{ (e: "applied"): void }>();

/** 后端错误信封（`{data, message, error_code}`）；用 unknown 收口，避免 any 逃逸。 */
type SyncErrorBody = { message?: string; data?: WatchlistSyncPreview };
function errorBody(err: unknown): SyncErrorBody {
  const resp = (err as { response?: { data?: SyncErrorBody } } | undefined)
    ?.response;
  return resp?.data ?? {};
}

const importVisible = ref(false);
const detachVisible = ref(false);
const provider = ref<string>("qieman");
const loading = ref(false);
const submitting = ref(false);
const errorMsg = ref("");
const preview = ref<WatchlistSyncPreview | null>(null);
const selected = ref<string[]>([]);
const purgeOnDetach = ref(false);

const providerLabel = computed(
  () =>
    PROVIDERS.find(item => item.key === provider.value)?.label ?? provider.value
);

/** 可勾选的行：上游有、本地还没有 */
const selectable = computed<WatchlistSyncItem[]>(() =>
  (preview.value?.items ?? []).filter(item => !item.exists)
);

/** 剩余名额：null = Pro 不限 */
const remaining = computed(() => preview.value?.remaining_slots ?? null);

/** 名额已满：一行都不许选，也不许点导入 */
const limitReached = computed(
  () => preview.value?.decision === "limit_reached"
);

const selectionFull = computed(
  () => remaining.value !== null && selected.value.length >= remaining.value
);

function overCap(code: string): boolean {
  if (remaining.value === null) return false;
  if (selected.value.includes(code)) return false;
  return selected.value.length >= remaining.value;
}

function toggleAll(checked: boolean) {
  if (!checked) {
    selected.value = [];
    return;
  }
  const cap = remaining.value;
  const codes = selectable.value.map(item => item.code);
  selected.value = cap === null ? codes : codes.slice(0, cap);
}

async function loadPreview() {
  loading.value = true;
  errorMsg.value = "";
  preview.value = null;
  selected.value = [];
  try {
    const resp = await previewWatchlistSync(provider.value);
    preview.value = resp.data;
    // 默认全选「能加的」——但受名额限制；满额时可勾为空（不让用户误以为导入了）
    const cap = preview.value.remaining_slots;
    const codes = selectable.value.map(item => item.code);
    selected.value = cap === null ? codes : codes.slice(0, Math.max(cap, 0));
  } catch (err) {
    // 上游不可用 / 未授权：后端已给用户能看懂的文案，这里原样呈现
    errorMsg.value = errorBody(err).message || "读取失败，请稍后重试";
  } finally {
    loading.value = false;
  }
}

function openImport(key: string) {
  provider.value = key;
  importVisible.value = true;
}

function openDetach(key: string) {
  provider.value = key;
  purgeOnDetach.value = false;
  detachVisible.value = true;
}

watch(importVisible, visible => {
  if (visible) loadPreview();
});

const submitLabel = computed(() =>
  selected.value.length ? `导入 ${selected.value.length} 条` : "导入"
);

async function submitImport() {
  if (!selected.value.length || submitting.value) return;
  submitting.value = true;
  try {
    const resp = await applyWatchlistSync(provider.value, selected.value);
    ElMessage.success(`已导入 ${resp.data.applied} 条自选`);
    importVisible.value = false;
    emit("applied");
  } catch (err) {
    const body = errorBody(err);
    if (body?.data?.decision === "need_selection") {
      // 后端一行都没写：把「还能加几条」原样告诉用户，让人自己勾
      preview.value = body.data;
      selected.value = selected.value.slice(0, body.data.remaining_slots ?? 0);
      errorMsg.value = `超出剩余名额，本次最多再导入 ${
        body.data.remaining_slots ?? 0
      } 条`;
    } else {
      errorMsg.value = body?.message || "导入失败，请稍后重试";
    }
  } finally {
    submitting.value = false;
  }
}

async function submitDetach() {
  if (submitting.value) return;
  submitting.value = true;
  try {
    const resp = await detachWatchlistSync(provider.value, purgeOnDetach.value);
    ElMessage.success(
      purgeOnDetach.value
        ? `已删除 ${resp.data.affected} 条同步自选`
        : "已解除同步，自选仍会保留"
    );
    detachVisible.value = false;
    emit("applied");
  } catch (err) {
    errorMsg.value = errorBody(err).message || "解除失败，请稍后重试";
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <el-dropdown trigger="click">
    <el-button class="sync-entry-btn" text>
      <IconifyIconOffline icon="ep:download" class="mr-1" />
      从平台导入
    </el-button>
    <template #dropdown>
      <el-dropdown-menu>
        <el-dropdown-item
          v-for="item in PROVIDERS"
          :key="item.key"
          @click="openImport(item.key)"
        >
          从{{ item.label }}导入自选
        </el-dropdown-item>
        <el-dropdown-item divided @click="openDetach('qieman')">
          解除且慢同步
        </el-dropdown-item>
        <el-dropdown-item @click="openDetach('ttfund')">
          解除天天基金同步
        </el-dropdown-item>
      </el-dropdown-menu>
    </template>
  </el-dropdown>

  <!-- 导入预览 -->
  <el-dialog
    v-model="importVisible"
    :title="`从${providerLabel}导入自选`"
    width="var(--dialog-width-form)"
    append-to-body
  >
    <div v-if="loading" class="sync-hint text-xs">正在读取上游关注列表…</div>

    <el-alert
      v-else-if="errorMsg"
      type="warning"
      :closable="false"
      show-icon
      :title="errorMsg"
    />

    <template v-else-if="preview">
      <p class="sync-hint text-xs">
        上游 {{ preview.upstream_total }} 条 · 已在自选
        {{ preview.upstream_total - preview.would_add }} 条
      </p>

      <el-alert
        v-if="limitReached"
        type="info"
        :closable="false"
        show-icon
        :title="`自选已到 ${preview.limit_total} 条上限，先清理一些再来`"
      />
      <el-alert
        v-else-if="preview.decision === 'need_selection'"
        type="info"
        :closable="false"
        show-icon
        :title="`当前 ${preview.current_total} 条，本次最多再选 ${preview.remaining_slots} 条`"
      />

      <el-checkbox
        v-if="!limitReached"
        class="sync-select-all"
        :model-value="
          selected.length ===
          Math.min(selectable.length, remaining ?? selectable.length)
        "
        :disabled="!selectable.length"
        @change="(v: boolean) => toggleAll(v)"
      >
        全选可导入（{{ selectable.length }}）
      </el-checkbox>

      <el-scrollbar max-height="320px">
        <el-checkbox-group v-model="selected" class="sync-list">
          <el-checkbox
            v-for="item in preview.items"
            :key="item.code"
            :value="item.code"
            :disabled="item.exists || limitReached || overCap(item.code)"
            class="sync-row"
          >
            <span class="sync-row__name">{{ item.name || item.code }}</span>
            <span class="sync-row__meta text-xs">
              {{ item.asset_type === "portfolio" ? "组合" : "基金" }}
              <template v-if="item.exists"> · 已在自选</template>
            </span>
          </el-checkbox>
        </el-checkbox-group>
      </el-scrollbar>

      <p v-if="selectionFull && remaining !== null" class="sync-hint">
        已选满本次名额，其余条目本次不导入。
      </p>
    </template>

    <template #footer>
      <el-button @click="importVisible = false">取消</el-button>
      <el-button
        type="primary"
        :loading="submitting"
        :disabled="!selected.length || limitReached || loading"
        @click="submitImport"
      >
        {{ submitLabel }}
      </el-button>
    </template>
  </el-dialog>

  <!-- 解除同步：默认不删数据 -->
  <el-dialog
    v-model="detachVisible"
    :title="`解除与${providerLabel}的同步`"
    width="var(--dialog-width-confirm)"
    append-to-body
  >
    <p class="sync-hint text-xs">
      解除后已同步过来的自选仍会保留，只是不再跟随{{ providerLabel }}更新。
    </p>
    <el-checkbox v-model="purgeOnDetach">
      同时删除已同步的条目（不可撤销）
    </el-checkbox>

    <template #footer>
      <el-button @click="detachVisible = false">取消</el-button>
      <el-button type="primary" :loading="submitting" @click="submitDetach">
        解除同步
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.sync-hint {
  margin: 0 0 8px;
  color: var(--text-secondary);
}

.sync-select-all {
  margin-bottom: 4px;
}

.sync-list {
  display: block;
}

.sync-row {
  display: flex;
  align-items: center;
  height: 30px;
}

.sync-row__name {
  color: var(--text-primary);
}

.sync-row__meta {
  margin-left: 8px;
  color: var(--text-secondary);
}
</style>
