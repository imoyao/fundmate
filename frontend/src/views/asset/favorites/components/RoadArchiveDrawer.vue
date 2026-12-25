<!--
  RoadArchiveDrawer · 历史复盘档案入口（#4069 / #4084）

  回答「移出特别关注后，写过的复盘和线索怎么办」：
  - 数据来自 `GET /api/research/archive/`，按 user_id 私有隔离，与 favorite 无关；
  - 先列所有写过的标的（含已移出特别关注的），点进某条看按日期倒序的混合时间线；
  - AI 摘要与我的备注分层展示，原件断链显示「原件不可见，重新授权后可恢复」，
    记录、摘要、备注与复盘快照全保留。
-->
<template>
  <AppDrawer
    :model-value="modelValue"
    size="min(540px, 100vw)"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template #header>
      <div class="arch-head">
        <h3>历史复盘档案</h3>
        <p>移出特别关注后，写过的复盘和线索都还在这里。</p>
      </div>
    </template>

    <div v-loading="loading" class="arch-body">
      <div v-if="error" class="arch-error" role="alert">
        {{ error }}
        <button type="button" class="arch-link" @click="loadAll">
          再试一次
        </button>
      </div>

      <!-- 标的清单 -->
      <template v-if="!activeSubject">
        <p v-if="!loading && !subjects.length" class="arch-empty">
          还没有写过复盘或线索。在卡片里点「复盘档案」就能记下第一次复盘。
        </p>
        <ul v-else class="arch-subjects">
          <li v-for="s in subjects" :key="s.subjectKey">
            <button type="button" class="arch-subject" @click="openSubject(s)">
              <span class="arch-subject__name">{{ s.name }}</span>
              <span class="arch-subject__meta">
                {{ s.snapshotCount }} 条复盘 · {{ s.materialCount }} 条线索
                <template v-if="!s.isFavorite"> · 已移出特别关注</template>
              </span>
              <span class="arch-subject__date">{{ s.latestAt || "—" }}</span>
            </button>
          </li>
        </ul>
      </template>

      <!-- 单个标的的时间线 -->
      <template v-else>
        <button type="button" class="arch-back" @click="closeSubject">
          ← 返回标的列表
        </button>
        <div class="arch-title">
          <h4>{{ activeSubject.name }}</h4>
          <span v-if="!activeSubject.isFavorite" class="arch-tag"
            >已移出特别关注</span
          >
        </div>
        <p v-if="!loading && !entries.length" class="arch-empty">
          这个标的还没有复盘或线索。
        </p>
        <ol v-else class="arch-timeline">
          <li v-for="entry in entries" :key="entry.key" class="arch-entry">
            <div class="arch-entry__head">
              <span class="arch-entry__date">{{ entry.date || "—" }}</span>
              <span class="arch-chip">
                {{ entry.kind === "snapshot" ? "我的复盘" : "线索" }}
              </span>
              <span
                v-if="directionLabelOf(entry)"
                class="arch-chip arch-chip--dir"
              >
                {{ directionLabelOf(entry) }}
              </span>
            </div>

            <template v-if="entry.kind === 'snapshot'">
              <h5 class="arch-entry__title">{{ entry.data.title }}</h5>
              <p class="arch-entry__body">{{ entry.data.body }}</p>
            </template>

            <template v-else>
              <h5 class="arch-entry__title">{{ entry.data.title }}</h5>
              <p class="arch-entry__source">
                {{ entry.data.site || entry.data.source_type }}
                <a
                  v-if="entry.data.url"
                  :href="entry.data.url"
                  target="_blank"
                  rel="noopener noreferrer"
                  >原文 ↗</a
                >
              </p>
              <p
                v-if="entry.data.original_status === 'unavailable'"
                class="arch-broken"
              >
                {{ entry.data.original_hint || CURRENT_HINT }}
              </p>
              <div v-if="entry.data.ai_summary" class="arch-ai">
                <b>AI 摘要</b><span class="arch-flag">自动生成 · 待核对</span>
                <p>{{ entry.data.ai_summary }}</p>
              </div>
              <div v-if="entry.data.note" class="arch-note">
                <b>我的备注：</b>{{ entry.data.note }}
              </div>
            </template>
          </li>
        </ol>
      </template>

      <p class="arch-footnote">
        复盘只由你自己写，写过的不会被覆盖；AI 只整理线索摘要，不会替你下结论。
        若原件放在「我的私有存储」里，取消授权后仅原件暂时看不见，记录、摘要和复盘都保留。
      </p>
    </div>
  </AppDrawer>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import AppDrawer from "@/components/AppDrawer/index.vue";
import {
  getResearchArchive,
  type ResearchArchiveResponse
} from "@/api/research";
import {
  CURRENT_HINT,
  directionLabelOf,
  groupArchivedSubjects,
  mergeTimeline,
  type ArchivedSubject
} from "../researchArchiveModel";

defineOptions({ name: "RoadArchiveDrawer" });

const props = defineProps<{
  modelValue: boolean;
  /** 从某张卡片进入时预选的标的（symbol 即 subject_key） */
  subjectKey?: string | null;
  /** 已知名称映射：symbol → display_name，用于把 subject_key 显示成人话名称 */
  knownNames?: Record<string, string>;
  /** 当前仍在特别关注的 symbol 集合，用于标「已移出特别关注」 */
  favoriteSymbols?: string[];
}>();

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
}>();

const loading = ref(false);
const error = ref("");
const all = ref<ResearchArchiveResponse>({
  materials: [],
  snapshots: [],
  counts: {
    materials: 0,
    snapshots: 0,
    ai_summaries: 0,
    notes: 0,
    unavailable_originals: 0
  }
});
const activeSubject = ref<ArchivedSubject | null>(null);

const subjects = computed(() =>
  groupArchivedSubjects(
    all.value,
    props.knownNames || {},
    new Set(props.favoriteSymbols || [])
  )
);
const entries = computed(() => mergeTimeline(all.value));

async function loadAll() {
  loading.value = true;
  error.value = "";
  try {
    const res = await getResearchArchive();
    all.value = res.data ?? {
      materials: [],
      snapshots: [],
      counts: {
        materials: 0,
        snapshots: 0,
        ai_summaries: 0,
        notes: 0,
        unavailable_originals: 0
      }
    };
    if (props.subjectKey) {
      const hit = subjects.value.find(s => s.subjectKey === props.subjectKey);
      activeSubject.value = hit || {
        subjectKey: props.subjectKey,
        name: props.knownNames?.[props.subjectKey] || props.subjectKey,
        snapshotCount: 0,
        materialCount: 0,
        isFavorite: Boolean(props.favoriteSymbols?.includes(props.subjectKey)),
        latestAt: ""
      };
    }
  } catch {
    error.value = "读取历史复盘档案失败，请稍后再试。";
  } finally {
    loading.value = false;
  }
}

function openSubject(subject: ArchivedSubject) {
  activeSubject.value = subject;
}

function closeSubject() {
  activeSubject.value = null;
}

watch(
  () => props.modelValue,
  open => {
    if (open) {
      activeSubject.value = null;
      void loadAll();
    }
  }
);
</script>

<style scoped>
.arch-head h3 {
  margin: 0;
  font-size: var(--text-heading);
  font-weight: 600;
}

.arch-head p {
  margin: 4px 0 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.arch-body {
  font-size: var(--text-small);
}

.arch-error {
  padding: var(--space-3);
  color: var(--brand-ink);
  background: var(--brand-100);
  border-radius: var(--radius-sm);
}

.arch-link {
  padding: 0;
  margin-left: var(--space-2);
  color: var(--brand-700);
  text-decoration: underline;
  background: transparent;
  border: 0;
}

.arch-empty {
  padding: var(--space-6) 0;
  color: var(--text-tertiary-ink);
  text-align: center;
}

.arch-subjects,
.arch-timeline {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}

.arch-subject {
  display: flex;
  flex-wrap: wrap;
  gap: 4px var(--space-2);
  align-items: center;
  width: 100%;
  padding: var(--space-3);
  text-align: left;
  background: var(--bg-soft);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.arch-subject:hover {
  border-color: var(--brand-400);
}

.arch-subject__name {
  flex: 1;
  font-weight: 600;
  color: var(--text-primary);
}

.arch-subject__meta {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.arch-subject__date {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.arch-back {
  padding: 0;
  margin-bottom: var(--space-3);
  color: var(--brand-700);
  background: transparent;
  border: 0;
}

.arch-title {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-3);
}

.arch-title h4 {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
}

.arch-tag,
.arch-chip {
  padding: 1px 8px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  background: var(--bg-soft);
  border-radius: var(--radius-pill);
}

.arch-tag {
  color: var(--brand-ink);
  background: var(--brand-100);
}

.arch-entry {
  padding: var(--space-3);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-left: 3px solid var(--brand-700);
  border-radius: var(--radius-sm);
}

.arch-entry__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-1);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.arch-chip--dir {
  color: var(--brand-ink);
  background: var(--brand-100);
}

.arch-entry__title {
  margin: 0 0 var(--space-1);
  font-size: var(--text-small);
  font-weight: 600;
}

.arch-entry__body {
  margin: 0;
  color: var(--text-secondary);
}

.arch-entry__source {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.arch-broken {
  padding: var(--space-2);
  margin: var(--space-2) 0;
  font-size: var(--text-label);
  color: var(--brand-ink);
  background: var(--brand-100);
  border: 1px dashed var(--brand-400);
  border-radius: var(--radius-sm);
}

.arch-ai {
  padding: var(--space-2) var(--space-3);
  margin: var(--space-2) 0;
  font-size: var(--text-label);
  background: var(--ai-bg, var(--bg-soft));
  border-radius: var(--radius-sm);
}

.arch-flag {
  margin-left: var(--space-2);
  color: var(--text-tertiary-ink);
}

.arch-ai p {
  margin: var(--space-1) 0 0;
}

.arch-note {
  padding: var(--space-2) var(--space-3);
  font-size: var(--text-label);
  color: var(--brand-ink);
  background: var(--brand-100);
  border-radius: var(--radius-sm);
}

.arch-footnote {
  padding-top: var(--space-3);
  margin-top: var(--space-6);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  border-top: 1px solid var(--border-light);
}
</style>
