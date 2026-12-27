<!--
  RoadImaPicker · 从用户自己的 IMA 目标知识库选资料（§9.12 / #4126 / #4144）

  设计口径：
  - IMA 是可选增强通道：读取用户自选目标库里的原文落研究档案，AI 摘要仍由我方大模型生成；
  - 未连接 / 未选目标库时给出清晰引导，不摆裸按钮，不泄露凭证明文；
  - 连接、选库、列资料、导入四步全部走后端受控白名单接口。
-->
<template>
  <section class="ima-picker">
    <div class="ima-picker__head">
      <div class="ima-picker__title-row">
        <span class="ima-picker__icon">IMA</span>
        <div>
          <h4>从我的 IMA 选资料</h4>
          <p>读取你 IMA 知识库里的文章或笔记，摘要与复盘仍在这里整理。</p>
        </div>
      </div>
      <button
        type="button"
        class="ima-picker__toggle"
        :aria-expanded="expanded"
        @click="toggle"
      >
        {{ expanded ? "收起" : "展开" }}
      </button>
    </div>

    <div v-if="expanded" class="ima-picker__body">
      <p v-if="loadingStatus" class="ima-picker__state" role="status">
        正在读取 IMA 连接状态…
      </p>

      <!-- 未连接：内联连接，不跳走 -->
      <template v-else-if="!status?.connected">
        <p class="ima-picker__notice">{{ SCOPE_NOTICE }}</p>
        <div class="ima-picker__form">
          <input
            v-model.trim="clientId"
            type="text"
            placeholder="IMA Client ID"
            autocomplete="off"
          />
          <input
            v-model.trim="apiKey"
            type="password"
            placeholder="IMA API Key"
            autocomplete="off"
          />
          <div class="ima-picker__actions">
            <button
              type="button"
              class="ima-picker__btn ima-picker__btn--primary"
              :disabled="connecting"
              @click="connect"
            >
              {{ connecting ? "连接中…" : "连接我的 IMA" }}
            </button>
            <router-link class="ima-picker__link" to="/mcp-connections">
              去数据连接页
            </router-link>
          </div>
          <p v-if="error" class="ima-picker__error" role="alert">{{ error }}</p>
        </div>
      </template>

      <!-- 已连接：选目标库 / 列资料 -->
      <template v-else>
        <div class="ima-picker__target">
          <div class="ima-picker__target-info">
            <span class="ima-picker__target-label">目标知识库</span>
            <strong v-if="status.target_knowledge_base_name">
              {{ status.target_knowledge_base_name }}
            </strong>
            <span v-else class="ima-picker__target-empty">
              还没选定目标库，选一个才能列出里面的资料
            </span>
          </div>
          <button
            type="button"
            class="ima-picker__btn"
            :disabled="loadingBases"
            @click="openBasePicker"
          >
            {{ status.target_knowledge_base_id ? "更换" : "选择" }}
          </button>
        </div>

        <div v-if="basePickerOpen" class="ima-picker__bases">
          <p v-if="loadingBases" class="ima-picker__state">
            正在读取你的 IMA 知识库…
          </p>
          <p v-else-if="basesError" class="ima-picker__error">
            {{ basesError }}
          </p>
          <template v-else>
            <button
              v-for="base in bases"
              :key="base.knowledge_base_id"
              type="button"
              class="ima-picker__base"
              :class="{
                'is-active': selectedBaseId === base.knowledge_base_id
              }"
              @click="selectedBaseId = base.knowledge_base_id"
            >
              <span>{{ base.name }}</span>
              <span v-if="base.selected" class="ima-picker__base-tag"
                >当前</span
              >
            </button>
            <p v-if="!bases.length" class="ima-picker__state">
              账号下没有可选知识库，请先在 IMA 客户端创建。
            </p>
            <div class="ima-picker__actions">
              <button
                type="button"
                class="ima-picker__btn ima-picker__btn--primary"
                :disabled="!selectedBaseId || savingBase"
                @click="saveBase"
              >
                {{ savingBase ? "保存中…" : "确定" }}
              </button>
              <button
                type="button"
                class="ima-picker__btn"
                @click="basePickerOpen = false"
              >
                取消
              </button>
            </div>
          </template>
        </div>

        <template v-if="status.target_knowledge_base_id">
          <div class="ima-picker__search">
            <input
              v-model.trim="keyword"
              type="text"
              placeholder="在目标知识库里搜资料名称"
            />
          </div>
          <p v-if="loadingItems" class="ima-picker__state" role="status">
            正在读取目标库资料…
          </p>
          <p v-else-if="itemsError" class="ima-picker__error">
            {{ itemsError }}
          </p>
          <ul v-else-if="filteredItems.length" class="ima-picker__list">
            <li
              v-for="item in filteredItems"
              :key="item.media_id"
              class="ima-picker__item"
            >
              <div class="ima-picker__item-main">
                <span class="ima-picker__item-title">{{
                  item.title || "未命名资料"
                }}</span>
                <span class="ima-picker__item-kind">{{
                  mediaTypeLabel(item.media_type)
                }}</span>
              </div>
              <button
                type="button"
                class="ima-picker__btn ima-picker__btn--primary"
                :disabled="importingId === item.media_id"
                @click="importItem(item)"
              >
                {{ importingId === item.media_id ? "导入中…" : "导入" }}
              </button>
            </li>
          </ul>
          <p v-else class="ima-picker__state">目标库里还没有资料。</p>
        </template>

        <p class="ima-picker__footnote">
          IMA
          只提供资料读取与链接导入，没有自动摘要接口；导入后由我们自己的大模型整理摘要。
        </p>
      </template>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import {
  connectIma,
  fetchImaKnowledge,
  fetchImaKnowledgeBases,
  importImaMaterial,
  saveImaTargetKb,
  type ImaConnectionStatus,
  type ImaKnowledgeBase,
  type ImaKnowledgeItem
} from "@/api/research";
import { fetchImaConnectionStatus } from "@/api/mcp";

defineOptions({ name: "RoadImaPicker" });

const props = defineProps<{
  /** 抽屉打开时重新拉一次连接态 */
  open: boolean;
  subjectKey: string;
  visibility: "private" | "public";
  storageBackend: "default" | "byo";
}>();

const emit = defineEmits<{
  imported: [title: string];
}>();

const SCOPE_NOTICE =
  "本应用将访问你 IMA 账号下的知识库，仅在你自己选定的目标库内读写，可随时更换；授权为账号级，不承诺技术上读不到其他资料。";

const expanded = ref(false);
const status = ref<ImaConnectionStatus | null>(null);
const loadingStatus = ref(false);
const clientId = ref("");
const apiKey = ref("");
const connecting = ref(false);
const error = ref("");

const bases = ref<ImaKnowledgeBase[]>([]);
const basePickerOpen = ref(false);
const loadingBases = ref(false);
const basesError = ref("");
const selectedBaseId = ref("");
const savingBase = ref(false);

const items = ref<ImaKnowledgeItem[]>([]);
const loadingItems = ref(false);
const itemsError = ref("");
const keyword = ref("");
const importingId = ref("");

const filteredItems = computed(() => {
  const q = keyword.value.trim().toLowerCase();
  if (!q) return items.value;
  return items.value.filter(i => (i.title || "").toLowerCase().includes(q));
});

function mediaTypeLabel(type: number | null): string {
  const map: Record<number, string> = {
    1: "PDF",
    3: "Word",
    4: "PPT",
    5: "Excel",
    7: "图片",
    9: "Markdown",
    11: "笔记",
    20: "纯文本"
  };
  return (type != null && map[type]) || "资料";
}

async function loadStatus() {
  loadingStatus.value = true;
  error.value = "";
  try {
    // 连接态是纯本地状态接口，不打 IMA 上游
    const st = await fetchImaConnectionStatus();
    status.value = st.data;
    if (status.value?.connected && status.value.target_knowledge_base_id) {
      void loadItems();
    }
  } catch {
    error.value = "读取 IMA 连接状态失败，请稍后重试。";
  } finally {
    loadingStatus.value = false;
  }
}

async function connect() {
  error.value = "";
  if (!clientId.value || !apiKey.value) {
    error.value = "请填写 IMA Client ID 与 API Key。";
    return;
  }
  connecting.value = true;
  try {
    const res = await connectIma(clientId.value, apiKey.value);
    status.value = res.data;
    clientId.value = "";
    apiKey.value = "";
    if (status.value?.connected && !status.value.target_knowledge_base_id) {
      void openBasePicker();
    }
  } catch {
    error.value = "没能连上 IMA，请检查 Client ID 与 API Key。";
  } finally {
    connecting.value = false;
  }
}

async function openBasePicker() {
  basePickerOpen.value = true;
  loadingBases.value = true;
  basesError.value = "";
  try {
    const res = await fetchImaKnowledgeBases();
    bases.value = res.data || [];
    selectedBaseId.value = status.value?.target_knowledge_base_id || "";
  } catch {
    basesError.value = "读取 IMA 知识库列表失败，请稍后重试。";
  } finally {
    loadingBases.value = false;
  }
}

async function saveBase() {
  if (!selectedBaseId.value) return;
  savingBase.value = true;
  basesError.value = "";
  try {
    const res = await saveImaTargetKb(selectedBaseId.value);
    status.value = res.data;
    basePickerOpen.value = false;
    void loadItems();
  } catch {
    basesError.value = "保存目标知识库失败，请稍后重试。";
  } finally {
    savingBase.value = false;
  }
}

async function loadItems() {
  loadingItems.value = true;
  itemsError.value = "";
  try {
    const res = await fetchImaKnowledge(status.value?.target_knowledge_base_id);
    items.value = res.data || [];
  } catch {
    itemsError.value = "读取目标库资料失败，请稍后重试。";
  } finally {
    loadingItems.value = false;
  }
}

async function importItem(item: ImaKnowledgeItem) {
  importingId.value = item.media_id;
  itemsError.value = "";
  try {
    await importImaMaterial({
      mediaId: item.media_id,
      knowledgeBaseId: item.knowledge_base_id,
      subjectKey: props.subjectKey,
      title: item.title,
      visibility: props.visibility,
      storageBackend: props.storageBackend
    });
    emit("imported", item.title || "IMA 资料");
  } catch {
    itemsError.value = "这条资料导入失败，请稍后重试。";
  } finally {
    importingId.value = "";
  }
}

function toggle() {
  expanded.value = !expanded.value;
  if (expanded.value && !status.value) void loadStatus();
}

watch(
  () => props.open,
  open => {
    expanded.value = false;
    basePickerOpen.value = false;
    keyword.value = "";
    items.value = [];
    if (open) void loadStatus();
  }
);
</script>

<style scoped>
.ima-picker {
  padding: var(--space-3);
  background: var(--bg-subtle);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
}

.ima-picker__head {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
}

.ima-picker__title-row {
  display: flex;
  gap: var(--space-2);
  align-items: flex-start;
  min-width: 0;
}

.ima-picker__icon {
  flex: none;
  padding: 2px 7px;
  font-size: var(--text-label);
  font-weight: 700;
  color: var(--brand-ink);
  letter-spacing: 0.02em;
  background: var(--brand-100);
  border: 1px solid var(--brand-400);
  border-radius: var(--radius-pill);
}

.ima-picker__title-row h4 {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.ima-picker__title-row p {
  margin: 2px 0 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

.ima-picker__toggle {
  flex: none;
  min-height: 28px;
  padding: 0 10px;
  font-size: var(--text-label);
  color: var(--brand-ink);
  white-space: nowrap;
  background: var(--card, var(--bg-card));
  border: 1px solid var(--brand-400);
  border-radius: var(--radius-pill);
}

.ima-picker__body {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding-top: var(--space-3);
  margin-top: var(--space-3);
  border-top: 1px solid var(--border-light);
}

.ima-picker__notice,
.ima-picker__state,
.ima-picker__footnote {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.ima-picker__footnote {
  padding-top: var(--space-1);
}

.ima-picker__form,
.ima-picker__search {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.ima-picker__form input,
.ima-picker__search input {
  width: 100%;
  min-height: 36px;
  padding: 6px 10px;
  font-size: var(--text-small);
  color: var(--text-primary);
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
}

.ima-picker__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.ima-picker__btn {
  min-height: 30px;
  padding: 0 12px;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-secondary);
  white-space: nowrap;
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

.ima-picker__btn:hover {
  border-color: var(--brand-400);
}

.ima-picker__btn--primary {
  color: var(--brand-ink);
  background: var(--brand-100);
  border-color: var(--brand-400);
}

.ima-picker__link {
  font-size: var(--text-label);
  color: var(--brand-ink);
}

.ima-picker__error {
  margin: 0;
  font-size: var(--text-label);
  color: var(--brand-ink);
}

.ima-picker__target {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  padding: var(--space-2) var(--space-3);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.ima-picker__target-info {
  display: flex;
  flex-wrap: wrap;
  gap: 4px var(--space-2);
  align-items: baseline;
  min-width: 0;
}

.ima-picker__target-label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.ima-picker__target-info strong {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.ima-picker__target-empty {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.ima-picker__bases {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-2);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.ima-picker__base {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  min-height: 34px;
  padding: 0 10px;
  font-size: var(--text-small);
  color: var(--text-primary);
  text-align: left;
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.ima-picker__base.is-active {
  color: var(--brand-ink);
  background: var(--brand-100);
  border-color: var(--brand-400);
}

.ima-picker__base-tag {
  font-size: var(--text-label);
  color: var(--brand-ink);
}

.ima-picker__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  max-height: 240px;
  padding: 0;
  margin: 0;
  overflow-y: auto;
  list-style: none;
}

.ima-picker__item {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  padding: var(--space-2) var(--space-3);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.ima-picker__item-main {
  display: flex;
  flex-wrap: wrap;
  gap: 4px var(--space-2);
  align-items: center;
  min-width: 0;
}

.ima-picker__item-title {
  font-size: var(--text-small);
  color: var(--text-primary);
  word-break: break-word;
}

.ima-picker__item-kind {
  flex: none;
  padding: 1px 6px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  background: var(--bg-soft);
  border-radius: var(--radius-pill);
}
</style>
