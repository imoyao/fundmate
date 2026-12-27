<!--
  IMA 目标知识库区块（#4144，对齐「默认账本」绑定范式）：
  上游候选按需拉（不在打开抽屉时悄悄打 IMA），用户自己选 / 换 / 移除，
  服务端按 user_id 持久化；前端不写死任何知识库 ID。
-->
<template>
  <section class="imakb">
    <div class="imakb__head">
      <div class="imakb__heading">
        <h3 class="imakb__title">目标知识库</h3>
        <span class="imakb__count">{{ target ? 1 : 0 }}</span>
      </div>
      <el-button
        v-if="!formOpen"
        link
        type="primary"
        class="imakb__add"
        :disabled="pending"
        @click="openForm"
      >
        <IconifyIconOffline icon="ep:plus" class="imakb__add-icon" />
        {{ target ? "更换" : "选择" }}
      </el-button>
    </div>
    <p class="imakb__desc">
      从你的 IMA
      账号里选一个知识库作为读写目标，可随时更换；读取原文与镜像只在目标库内执行。
    </p>

    <p v-if="!target && !formOpen" class="imakb__empty">
      尚未选择目标知识库。选库后才能读取原文或镜像链接，已有研究记录不受影响。
    </p>
    <div v-else-if="target && !formOpen" class="imakb__selected">
      <div class="imakb__selected-main">
        <span class="imakb__name">{{ target.name }}</span>
        <span class="imakb__id">{{ target.id }}</span>
      </div>
      <div class="imakb__selected-actions">
        <el-button
          link
          class="imakb__action imakb__action--danger"
          :disabled="pending"
          @click="emit('clear')"
        >
          移除
        </el-button>
      </div>
    </div>

    <div v-if="formOpen" class="imakb__form">
      <p v-if="loading" class="imakb__state" role="status">
        正在读取你的 IMA 知识库…
      </p>
      <template v-else-if="error">
        <p class="imakb__state imakb__state--error">{{ error }}</p>
        <el-button
          link
          type="primary"
          :disabled="pending"
          @click="emit('load-candidates')"
        >
          重试
        </el-button>
      </template>
      <template v-else>
        <el-select
          v-model="selectedId"
          class="imakb__select"
          placeholder="选择目标知识库"
          :disabled="pending"
        >
          <el-option
            v-for="item in candidates ?? []"
            :key="item.knowledge_base_id"
            :label="item.name"
            :value="item.knowledge_base_id"
          >
            <span>{{ item.name }}</span>
            <span class="imakb__option-id">{{ item.knowledge_base_id }}</span>
          </el-option>
        </el-select>
        <p v-if="!(candidates ?? []).length" class="imakb__state">
          账号下没有可添加的知识库，请先在 IMA 客户端创建。
        </p>
        <div class="imakb__form-actions">
          <el-button
            type="primary"
            :loading="pending"
            :disabled="!selectedId"
            @click="onSave"
          >
            保存
          </el-button>
          <el-button :disabled="pending" @click="formOpen = false"
            >取消</el-button
          >
        </div>
      </template>
    </div>
  </section>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import type { ImaKnowledgeBase } from "@/api/mcp";

defineOptions({ name: "McpImaTargetKb" });

const props = defineProps<{
  target: { id: string; name: string } | null;
  candidates: ImaKnowledgeBase[] | null;
  loading: boolean;
  error: string;
  pending: boolean;
}>();

const emit = defineEmits<{
  "load-candidates": [];
  save: [knowledgeBaseId: string];
  clear: [];
}>();

const formOpen = ref(false);
const selectedId = ref("");

function openForm(): void {
  selectedId.value = props.target?.id ?? "";
  formOpen.value = true;
  emit("load-candidates");
}

function onSave(): void {
  const id = selectedId.value.trim();
  if (!id) return;
  emit("save", id);
  formOpen.value = false;
}
</script>

<style scoped>
.imakb {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.imakb__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.imakb__heading {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.imakb__title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  line-height: 1.4;
  color: var(--text-primary);
}

.imakb__count {
  padding: 0 var(--space-2);
  border-radius: 999px;
  background: var(--el-fill-color-light);
  color: var(--text-secondary);
  font-size: var(--text-extra-small);
}

.imakb__add {
  padding: 0;
  height: auto;
}

.imakb__add-icon {
  margin-right: 2px;
}

.imakb__desc {
  margin: 0;
  font-size: var(--text-extra-small);
  line-height: 1.5;
  color: var(--text-secondary);
}

.imakb__empty,
.imakb__state {
  margin: 0;
  font-size: var(--text-extra-small);
  line-height: 1.5;
  color: var(--text-secondary);
}

.imakb__state--error {
  color: var(--el-color-danger);
}

.imakb__selected {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: var(--border-radius-base);
}

.imakb__selected-main {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-2);
  min-width: 0;
}

.imakb__name {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.imakb__id {
  font-size: var(--text-extra-small);
  color: var(--text-secondary);
  word-break: break-all;
}

.imakb__action {
  padding: 0;
  height: auto;
}

.imakb__action--danger {
  color: var(--el-color-danger);
}

.imakb__form {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.imakb__select {
  width: 100%;
}

.imakb__option-id {
  float: right;
  font-size: var(--text-extra-small);
  color: var(--text-secondary);
}

.imakb__form-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
</style>
