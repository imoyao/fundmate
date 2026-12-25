<!-- 连接自己的私有存储：只在选「我的私有存储」时展开，不出现技术缩写 -->
<template>
  <div class="byo-box">
    <template v-if="status?.configured">
      <p class="byo-hint">已连接到你的存储（{{ status.bucket }}）。</p>
    </template>
    <template v-else>
      <p class="byo-hint">还没连接自己的存储，填下面几项就能连上。</p>
      <input
        v-model.trim="endpoint"
        type="url"
        placeholder="存储地址（https）"
      />
      <input v-model.trim="bucket" type="text" placeholder="存储空间名称" />
      <input
        v-model.trim="accessKey"
        type="text"
        placeholder="访问标识"
        autocomplete="off"
      />
      <input
        v-model.trim="secretKey"
        type="password"
        placeholder="专用密钥（只授权这一个空间）"
        autocomplete="off"
      />
      <button type="button" class="byo-btn" @click="connect">
        连接我的私有存储
      </button>
      <p v-if="error" class="byo-error" role="alert">{{ error }}</p>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { configureByoStorage, type ByoStorageStatus } from "@/api/research";

defineOptions({ name: "RoadByoConnect" });

const props = defineProps<{ status: ByoStorageStatus | null }>();
const emit = defineEmits<{ connected: [status: ByoStorageStatus] }>();

const endpoint = ref("");
const bucket = ref("");
const accessKey = ref("");
const secretKey = ref("");
const error = ref("");

async function connect() {
  error.value = "";
  if (
    !/^https:\/\//i.test(endpoint.value) ||
    !bucket.value ||
    !accessKey.value ||
    !secretKey.value
  ) {
    error.value = "请填全存储地址、空间名称和专用密钥。";
    return;
  }
  try {
    const res = await configureByoStorage({
      endpoint_url: endpoint.value,
      bucket: bucket.value,
      access_key_id: accessKey.value,
      secret_access_key: secretKey.value
    });
    secretKey.value = "";
    accessKey.value = "";
    emit("connected", res.data);
  } catch {
    error.value = "没能连上你的存储，请检查地址、空间名称和密钥。";
  }
}
</script>

<style scoped>
.byo-box {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-2);
  background: var(--bg-soft);
  border-radius: var(--radius-sm);
}

.byo-hint,
.byo-error {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.byo-error {
  color: var(--brand-ink);
}

.byo-box input {
  width: 100%;
  padding: 8px 10px;
  font-size: var(--text-small);
  color: var(--text-primary);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.byo-btn {
  align-self: flex-start;
  padding: 5px 12px;
  font-size: var(--text-label);
  color: var(--brand-ink);
  background: var(--brand-100);
  border: 1px solid var(--brand-400);
  border-radius: var(--radius-button);
}
</style>
