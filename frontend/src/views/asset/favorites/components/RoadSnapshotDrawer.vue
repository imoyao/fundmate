<!--
  RoadSnapshotDrawer · 记一次复盘（#4069 / #4084）

  对齐原型 `docs/design/road-not-taken-research-archive-prototype.html` 与 design.md：
  写作型任务——日期、方向四胶囊、60 字结论、2000 字当时依据、关联线索、设为现行。
  只由用户自己写，append-only；AI 只整理线索，不替用户下结论。
-->
<template>
  <AppDrawer
    :model-value="modelValue"
    size="min(540px, 100vw)"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template #header>
      <div class="snap-head">
        <h3>记一次复盘</h3>
        <p>记下这一刻你怎么看，以及当时为什么这么想。写过的不会覆盖。</p>
        <RoadSubjectSelect
          v-if="subjectOptions.length"
          :model-value="subjectKey"
          :options="subjectOptions"
          @update:model-value="emit('update:subjectKey', $event)"
        />
      </div>
    </template>

    <div class="snap-body">
      <div class="snap-field">
        <label for="snap-date">复盘日期</label>
        <input id="snap-date" v-model="occurredAt" type="date" />
      </div>

      <div class="snap-field">
        <label>当时的方向</label>
        <div class="snap-pills" role="group" aria-label="当时的方向">
          <button
            v-for="opt in DIRECTION_OPTIONS"
            :key="opt.key"
            type="button"
            class="snap-pill"
            :class="['snap-pill--' + opt.key]"
            :aria-pressed="direction === opt.key"
            @click="direction = opt.key"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>

      <div class="snap-field">
        <div class="snap-row">
          <label for="snap-title">一句话结论</label>
          <span class="snap-count">{{ title.length }} / {{ TITLE_MAX }}</span>
        </div>
        <input
          id="snap-title"
          v-model="title"
          type="text"
          :maxlength="TITLE_MAX"
          placeholder="例如：规模与风格漂移叠加，先维持观察"
        />
        <p class="snap-hint">
          用一句话写清当时怎么看，最多
          {{ TITLE_MAX }} 字；这句会显示在档案最上面。
        </p>
      </div>

      <div class="snap-field">
        <div class="snap-row">
          <label for="snap-body-text">当时的依据</label>
          <span class="snap-count">{{ body.length }} / {{ BODY_MAX }}</span>
        </div>
        <textarea
          id="snap-body-text"
          v-model="body"
          rows="7"
          :maxlength="BODY_MAX"
          placeholder="写清当时看到了什么、哪条线索让你这样判断、哪些前提后来可能变"
        />
        <p class="snap-hint">
          这里只写你自己想说的话。文章、文件、网页请先在「增加线索」里保存，再在下面关联到这里。
        </p>
      </div>

      <div v-if="materials.length" class="snap-field">
        <label>关联当时参考的线索（选填）</label>
        <div
          class="snap-pills snap-pills--refs"
          role="group"
          aria-label="关联当时参考的线索"
        >
          <button
            v-for="m in materials"
            :key="m.id"
            type="button"
            class="snap-pill snap-pill--ref"
            :class="{ 'is-active': refIds.includes(m.id) }"
            :aria-pressed="refIds.includes(m.id)"
            :title="m.title"
            @click="toggleRef(m.id)"
          >
            {{ m.title }}
          </button>
        </div>
      </div>

      <label class="snap-check">
        <input v-model="isCurrent" type="checkbox" />
        <span>把这句放在档案最上面，作为现在的看法</span>
      </label>
      <p class="snap-hint">
        只改哪一条显示在最上面，不会改动或覆盖任何写过的复盘。
      </p>

      <p v-if="error" class="snap-error" role="alert">{{ error }}</p>
    </div>

    <template #footer>
      <div class="snap-foot">
        <button
          type="button"
          class="snap-btn"
          @click="emit('update:modelValue', false)"
        >
          取消
        </button>
        <button
          type="button"
          class="snap-btn snap-btn--primary"
          :disabled="saving"
          @click="submit"
        >
          {{ saving ? "保存中…" : "保存这次复盘" }}
        </button>
      </div>
    </template>
  </AppDrawer>
</template>

<script setup lang="ts">
import { ref, watch } from "vue";
import AppDrawer from "@/components/AppDrawer/index.vue";
import RoadSubjectSelect, { type SubjectOption } from "./RoadSubjectSelect.vue";
import {
  createResearchSnapshot,
  type ResearchMaterialItem
} from "@/api/research";
import {
  BODY_MAX,
  DIRECTION_OPTIONS,
  TITLE_MAX,
  validateSnapshot,
  type DirectionKey
} from "../researchForms";

defineOptions({ name: "RoadSnapshotDrawer" });

const props = defineProps<{
  modelValue: boolean;
  subjectKey: string;
  subjectName: string;
  subjectOptions: SubjectOption[];
  materials: ResearchMaterialItem[];
}>();
const emit = defineEmits<{
  "update:modelValue": [value: boolean];
  "update:subjectKey": [value: string];
  saved: [];
}>();

const today = () => new Date().toLocaleDateString("sv-SE");
const occurredAt = ref(today());
const direction = ref<DirectionKey>("watch");
const title = ref("");
const body = ref("");
const refIds = ref<number[]>([]);
const isCurrent = ref(true);
const error = ref("");
const saving = ref(false);

watch(
  () => props.modelValue,
  open => {
    if (!open) return;
    occurredAt.value = today();
    direction.value = "watch";
    title.value = "";
    body.value = "";
    refIds.value = [];
    isCurrent.value = true;
    error.value = "";
  }
);

function toggleRef(id: number) {
  refIds.value = refIds.value.includes(id)
    ? refIds.value.filter(x => x !== id)
    : [...refIds.value, id];
}

async function submit() {
  error.value = "";
  const msg = validateSnapshot({
    subjectKey: props.subjectKey,
    title: title.value,
    body: body.value
  });
  if (msg) {
    error.value = msg;
    return;
  }
  saving.value = true;
  try {
    await createResearchSnapshot({
      subjectKey: props.subjectKey,
      title: title.value.trim(),
      body: body.value.trim(),
      occurredAt: occurredAt.value,
      direction: direction.value,
      linkedMaterialIds: refIds.value,
      isCurrent: isCurrent.value
    });
    emit("saved");
    emit("update:modelValue", false);
  } catch {
    error.value = "这次复盘没能保存，请稍后再试。";
  } finally {
    saving.value = false;
  }
}
</script>

<style scoped>
.snap-head h3 {
  margin: 0 0 var(--space-1);
  font-size: var(--text-title);
  font-weight: 600;
}

.snap-head p,
.snap-hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.snap-head .subject-select {
  margin-top: var(--space-2);
}

.snap-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.snap-field {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.snap-field label {
  font-size: var(--text-small);
  font-weight: 600;
}

.snap-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.snap-count {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.snap-field input,
.snap-field textarea {
  width: 100%;
  min-height: 40px;
  padding: 8px 11px;
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--text-primary);
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
}

.snap-field textarea {
  resize: vertical;
}

.snap-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.snap-pill {
  min-height: 38px;
  padding: 0 16px;
  font-size: var(--text-small);
  font-weight: 600;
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

.snap-pill:hover {
  border-color: var(--brand-400);
}

.snap-pill--bull.is-active {
  color: var(--color-rise-ink, var(--brand-ink));
  background: var(--brand-100);
  border-color: var(--brand-400);
}

.snap-pill--watch.is-active {
  color: var(--amber-ink, #8a5a12);
  background: var(--amber-bg, #fdf4e3);
  border-color: var(--amber-bd, #f2d9a8);
}

.snap-pill--avoid.is-active {
  color: var(--color-fall-ink, #1f6b43);
  background: var(--fall-bg, #e9f5ee);
  border-color: var(--fall-ink, #7bc49a);
}

.snap-pill--open.is-active {
  color: var(--text-primary);
  background: var(--bg-soft);
  border-color: var(--border-default);
}

.snap-pills--refs {
  gap: 6px;
}

.snap-pill--ref {
  max-width: 100%;
  min-height: 30px;
  padding: 0 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  font-weight: 400;
  white-space: nowrap;
}

.snap-pill--ref.is-active {
  font-weight: 600;
  color: var(--brand-ink);
  background: var(--brand-100);
  border-color: var(--brand-400);
}

.snap-check {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  font-size: var(--text-small);
  cursor: pointer;
}

.snap-error {
  padding: var(--space-2) var(--space-3);
  margin: 0;
  font-size: var(--text-label);
  color: var(--brand-ink);
  background: var(--brand-100);
  border: 1px solid var(--brand-400);
  border-radius: var(--radius-sm);
}

.snap-foot {
  display: flex;
  gap: var(--space-2);
  justify-content: flex-end;
}

.snap-btn {
  min-height: 40px;
  padding: 0 20px;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

.snap-btn:hover {
  border-color: var(--brand-400);
}

.snap-btn--primary {
  color: var(--text-inverse, #fff);
  background: var(--brand-solid, var(--brand-800));
  border-color: var(--brand-solid, var(--brand-800));
}

.snap-btn--primary:hover {
  background: var(--brand-900, var(--brand-800));
  border-color: var(--brand-900, var(--brand-800));
}

.snap-btn:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}
</style>
