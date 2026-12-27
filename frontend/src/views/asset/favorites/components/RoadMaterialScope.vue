<!-- 谁可以看 / 原件放在哪：人话两态，且私有存储强制私有可见 -->
<template>
  <div class="scope">
    <div class="scope-field">
      <label>谁可以看这条线索</label>
      <div class="scope-pills">
        <button
          type="button"
          class="scope-pill"
          :class="{ 'is-active': visibility === 'private' }"
          @click="pickVisibility('private')"
        >
          只有我自己
        </button>
        <button
          type="button"
          class="scope-pill"
          :class="{ 'is-active': visibility === 'public' }"
          @click="pickVisibility('public')"
        >
          所有人可见
        </button>
      </div>
      <p class="scope-hint">{{ VISIBILITY_HINT[visibility] }}</p>
    </div>

    <div class="scope-field">
      <label>原件放在哪</label>
      <div class="scope-pills">
        <button
          type="button"
          class="scope-pill"
          :class="{ 'is-active': storageBackend === 'default' }"
          @click="pickStorage('default')"
        >
          系统
        </button>
        <button
          type="button"
          class="scope-pill"
          :class="{ 'is-active': storageBackend === 'byo' }"
          @click="pickStorage('byo')"
        >
          我的私有存储
        </button>
      </div>
      <p class="scope-hint">{{ STORAGE_HINT[storageBackend] }}</p>
      <RoadByoConnect
        v-if="storageBackend === 'byo'"
        :status="byoStatus"
        @connected="emit('connected', $event)"
      />
    </div>

    <p v-if="hint" class="scope-hint scope-hint--warn" role="status">
      {{ hint }}
    </p>
  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import type { ByoStorageStatus } from "@/api/research";
import RoadByoConnect from "./RoadByoConnect.vue";
import { STORAGE_HINT, VISIBILITY_HINT } from "../researchForms";

defineOptions({ name: "RoadMaterialScope" });

const props = defineProps<{
  visibility: "private" | "public";
  storageBackend: "default" | "byo";
  byoStatus: ByoStorageStatus | null;
}>();
const emit = defineEmits<{
  "update:visibility": [value: "private" | "public"];
  "update:storageBackend": [value: "default" | "byo"];
  connected: [status: ByoStorageStatus];
}>();

const hint = ref("");

function pickVisibility(value: "private" | "public") {
  hint.value = "";
  if (value === "public" && props.storageBackend === "byo") {
    emit("update:storageBackend", "default");
    hint.value = "放在「我的私有存储」里的原件只能自己看；已自动切回「系统」。";
  }
  emit("update:visibility", value);
}

function pickStorage(value: "default" | "byo") {
  hint.value = "";
  if (value === "byo" && props.visibility !== "private") {
    emit("update:visibility", "private");
    hint.value =
      "放在「我的私有存储」里的原件只能自己看；已自动切为「只有我自己」。";
  }
  emit("update:storageBackend", value);
}
</script>

<style scoped>
.scope {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.scope-field {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.scope-field label {
  font-size: var(--text-small);
  font-weight: 600;
}

.scope-pills {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.scope-pill {
  min-height: 34px;
  padding: 0 14px;
  font-size: var(--text-small);
  color: var(--text-secondary);
  white-space: nowrap;
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
  transition:
    background-color 0.15s ease,
    border-color 0.15s ease,
    color 0.15s ease;
}

.scope-pill:hover {
  border-color: var(--brand-400);
}

.scope-pill.is-active {
  font-weight: 600;
  color: var(--brand-ink);
  background: var(--brand-100);
  border-color: var(--brand-400);
}

.scope-hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.scope-hint--warn {
  color: var(--brand-ink);
}
</style>
