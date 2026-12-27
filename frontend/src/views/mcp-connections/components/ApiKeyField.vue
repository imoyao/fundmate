<!--
  API Key 输入块（自 ServiceCard 拆出，#3304）：粘贴 → 保存 / 取消两态。
  不回显、不落 localStorage——保存即清空，交给父层递交后端加密入库。
  IMA（#4139）是账号级 Client ID + API Key 双字段，并在此明示真实授权范围。
-->
<template>
  <div class="mcp-key">
    <el-input
      v-if="needsClientId"
      v-model="clientId"
      clearable
      autocomplete="off"
      placeholder="填写 Client ID"
      @keyup.enter="onSave"
    />
    <el-input
      v-model="apiKey"
      type="password"
      show-password
      clearable
      autocomplete="off"
      placeholder="粘贴 API Key"
      @keyup.enter="onSave"
    />
    <p v-if="needsClientId" class="mcp-key__scope">
      IMA
      仅提供账号级授权，无法按知识库收窄；实际读写只在后端白名单知识库内执行，
      且我们保留权威副本、断开不删研究记录与判断快照。
    </p>
    <div class="mcp-key__actions">
      <el-button type="primary" :loading="pending" @click="onSave"
        >保存</el-button
      >
      <el-button :disabled="pending" @click="onCancel">取消</el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";

defineOptions({ name: "McpApiKeyField" });

const props = defineProps<{
  provider: string;
  pending: boolean;
}>();

const emit = defineEmits<{
  save: [payload: { apiKey: string; clientId?: string }];
  cancel: [];
}>();

const needsClientId = computed(() => props.provider === "ima");
const clientId = ref("");
const apiKey = ref("");

function onSave(): void {
  const key = apiKey.value.trim();
  if (!key) return;
  if (needsClientId.value) {
    const cid = clientId.value.trim();
    if (!cid) return;
    emit("save", { apiKey: key, clientId: cid });
  } else {
    emit("save", { apiKey: key });
  }
  clientId.value = "";
  apiKey.value = "";
}

function onCancel(): void {
  clientId.value = "";
  apiKey.value = "";
  emit("cancel");
}
</script>

<style scoped>
.mcp-key {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.mcp-key__scope {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.mcp-key__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
</style>
