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
        <p class="ima-picker__notice">{{ IMA_SCOPE_NOTICE }}</p>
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
            <router-link
              class="ima-picker__link"
              :to="{ name: 'McpConnections' }"
            >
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
import {
  IMA_SCOPE_NOTICE,
  useRoadImaPicker
} from "../composables/useRoadImaPicker";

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

const {
  expanded,
  status,
  loadingStatus,
  clientId,
  apiKey,
  connecting,
  error,
  bases,
  basePickerOpen,
  loadingBases,
  basesError,
  selectedBaseId,
  savingBase,
  loadingItems,
  itemsError,
  keyword,
  importingId,
  filteredItems,
  mediaTypeLabel,
  connect,
  openBasePicker,
  saveBase,
  importItem,
  toggle
} = useRoadImaPicker({
  isOpen: () => props.open,
  subjectKey: () => props.subjectKey,
  visibility: () => props.visibility,
  storageBackend: () => props.storageBackend,
  onImported: title => emit("imported", title)
});
</script>

<style scoped src="./roadImaPicker.css"></style>
