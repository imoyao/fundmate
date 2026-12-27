<!--
  报告快照历史、上期对比、多版本对照与按需归档 IMA（#4168 / P3）。
  快照由导出/打印时幂等留档；IMA 归档必须显式勾选，绝不因生成完成自动推送。
-->
<template>
  <section class="mrp" aria-label="报告历史与归档">
    <header class="mrp__head">
      <div>
        <h2>历史版本与归档</h2>
        <p>导出或打印时自动幂等留档；仅你主动勾选才会归档到 IMA 目标库。</p>
      </div>
      <button
        type="button"
        class="mrp__close"
        aria-label="关闭历史版本"
        @click="emit('close')"
      >
        关闭
      </button>
    </header>

    <p v-if="error" class="mrp__err" role="alert">{{ error }}</p>
    <p v-if="loading" class="mrp__hint">正在读取历史快照…</p>

    <div v-else-if="snapshots.length" class="mrp__grid">
      <div class="mrp__list">
        <h3>快照列表（{{ snapshots.length }}）</h3>
        <ul>
          <li
            v-for="item in snapshots"
            :key="item.id"
            :class="{ 'is-on': selectedId === item.id }"
          >
            <button type="button" class="mrp__item" @click="select(item.id)">
              <span class="mrp__meta">
                {{ formatTime(item.created_at) }} ·
                {{ item.prompt_version || "事实层" }}
                <span v-if="item.archived_media_id"> · 已归档</span>
              </span>
              <span class="mrp__summary">{{ item.summary || "—" }}</span>
            </button>
          </li>
        </ul>
      </div>

      <div class="mrp__detail">
        <h3>与上期对比</h3>
        <template v-if="comparison">
          <p v-if="comparison.first_generated" class="mrp__hint">
            {{ comparison.notice || "首次生成，暂无上期可对比" }}
          </p>
          <template v-else>
            <p class="mrp__verdict">
              <b>总判断：</b>
              {{ comparison.verdict_change.changed ? "已变化" : "未变化" }}
            </p>
            <p v-if="comparison.verdict_change.changed" class="mrp__delta">
              上期：{{ comparison.verdict_change.previous || "—" }}<br />
              本期：{{ comparison.verdict_change.current || "—" }}
            </p>
            <p v-if="comparison.condition_changes.length" class="mrp__verdict">
              <b>判据跃迁：</b>
              {{
                comparison.condition_changes.map(c => c.transition).join("；")
              }}
            </p>
            <p v-if="comparison.key_number_changes.length" class="mrp__verdict">
              <b>关键数字变化：</b>
              {{
                comparison.key_number_changes
                  .map(c => `${c.label} ${fmt(c.previous)} → ${fmt(c.current)}`)
                  .join("；")
              }}
            </p>
          </template>
        </template>

        <h3>多版本对照</h3>
        <p v-if="versionKeys.length < 2" class="mrp__hint">
          当前仅 {{ versionKeys.length }} 个判断层版本；版本升级后可并列对照。
        </p>
        <div v-else class="mrp__versions">
          <label>
            左版本
            <select v-model="leftVersion">
              <option v-for="k in versionKeys" :key="k" :value="k">
                {{ k }}
              </option>
            </select>
          </label>
          <label>
            右版本
            <select v-model="rightVersion">
              <option v-for="k in versionKeys" :key="k" :value="k">
                {{ k }}
              </option>
            </select>
          </label>
          <button
            type="button"
            class="mrp__btn"
            :disabled="busy"
            @click="runCompare"
          >
            并列对照
          </button>
        </div>
        <div v-if="pair" class="mrp__pair">
          <p>
            <b>左：</b>{{ pair.left.prompt_version || "事实层" }} ·
            {{ pair.left.summary || "—" }}
          </p>
          <p>
            <b>右：</b>{{ pair.right.prompt_version || "事实层" }} ·
            {{ pair.right.summary || "—" }}
          </p>
          <p v-if="pair.diff.key_number_changes.length" class="mrp__delta">
            {{
              pair.diff.key_number_changes
                .map(c => `${c.label} ${fmt(c.previous)} → ${fmt(c.current)}`)
                .join("；")
            }}
          </p>
        </div>

        <h3>按需归档到 IMA</h3>
        <p class="mrp__hint">
          仅写入你在连接详情中选定的 IMA 目标知识库；导出报告不会自动推送。
        </p>
        <label class="mrp__optin">
          <input v-model="syncOptIn" type="checkbox" />
          同步到我的 IMA
        </label>
        <div class="mrp__actions">
          <button
            type="button"
            class="mrp__btn"
            :disabled="!selectedId || busy"
            @click="replay"
          >
            回看单文件 HTML
          </button>
          <button
            type="button"
            class="mrp__btn mrp__btn--primary"
            :disabled="!selectedId || !syncOptIn || busy"
            @click="archive"
          >
            {{ busy ? "处理中…" : "归档到 IMA" }}
          </button>
        </div>
        <p v-if="archiveResult" class="mrp__ok">
          已归档：{{ archiveResult.file_name || archiveResult.media_id }}
        </p>
      </div>
    </div>

    <p v-else class="mrp__hint">
      暂无历史快照，导出或打印一次报告后即可回看与对比。
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import {
  archiveManagerReportSnapshotToIma,
  compareManagerReportSnapshots,
  fetchManagerReportSnapshotHtml,
  fetchManagerReportSnapshots,
  getManagerReportSnapshot,
  type ManagerReportPreviousComparison,
  type ManagerReportSnapshot
} from "@/api/products/managerReport";

defineOptions({ name: "ManagerReportArchivePanel" });

const props = defineProps<{ mgrCode: string }>();
const emit = defineEmits<{ (e: "close"): void }>();

const snapshots = ref<ManagerReportSnapshot[]>([]);
const selectedId = ref<number | null>(null);
const comparison = ref<ManagerReportPreviousComparison | null>(null);
const pair = ref<{
  left: ManagerReportSnapshot;
  right: ManagerReportSnapshot;
  diff: ManagerReportPreviousComparison;
} | null>(null);
const leftVersion = ref("");
const rightVersion = ref("");
const syncOptIn = ref(false);
const loading = ref(false);
const busy = ref(false);
const error = ref("");
const archiveResult = ref<{ media_id: string; file_name?: string } | null>(
  null
);

const versionKeys = computed(() =>
  Array.from(
    new Set(snapshots.value.map(s => s.prompt_version || "事实层"))
  ).sort()
);

function fmt(value: unknown): string {
  return value === null || value === undefined || value === ""
    ? "—"
    : String(value);
}

function formatTime(value: string | null): string {
  return value ? value.replace("T", " ").slice(0, 16) : "—";
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    const res = await fetchManagerReportSnapshots({ mgr_code: props.mgrCode });
    snapshots.value = res.data || [];
    if (snapshots.value.length) {
      await select(snapshots.value[0].id);
    }
    leftVersion.value = versionKeys.value[0] || "";
    rightVersion.value = versionKeys.value[versionKeys.value.length - 1] || "";
  } catch (e) {
    error.value = e instanceof Error ? e.message : "读取历史快照失败";
  } finally {
    loading.value = false;
  }
}

async function select(id: number) {
  selectedId.value = id;
  archiveResult.value = null;
  try {
    const res = await getManagerReportSnapshot(id);
    comparison.value = res.data?.previous_comparison || null;
  } catch (e) {
    error.value = e instanceof Error ? e.message : "读取上期对比失败";
  }
}

async function runCompare() {
  if (!leftVersion.value || !rightVersion.value) return;
  const left = snapshots.value.find(
    s => (s.prompt_version || "事实层") === leftVersion.value
  );
  const right = snapshots.value.find(
    s => (s.prompt_version || "事实层") === rightVersion.value
  );
  if (!left || !right) return;
  busy.value = true;
  try {
    const res = await compareManagerReportSnapshots(left.id, right.id);
    pair.value = res.data || null;
  } catch (e) {
    error.value = e instanceof Error ? e.message : "版本对照失败";
  } finally {
    busy.value = false;
  }
}

async function replay() {
  if (!selectedId.value) return;
  busy.value = true;
  try {
    const blob = await fetchManagerReportSnapshotHtml(selectedId.value, true);
    const url = URL.createObjectURL(blob);
    const win = window.open(url, "_blank", "noopener,noreferrer");
    if (!win) URL.revokeObjectURL(url);
  } catch (e) {
    error.value = e instanceof Error ? e.message : "回看快照失败";
  } finally {
    busy.value = false;
  }
}

async function archive() {
  if (!selectedId.value || !syncOptIn.value) return;
  busy.value = true;
  error.value = "";
  try {
    const res = await archiveManagerReportSnapshotToIma(selectedId.value, true);
    archiveResult.value = res.data;
    await load();
  } catch (e) {
    error.value = e instanceof Error ? e.message : "归档到 IMA 失败";
  } finally {
    busy.value = false;
  }
}

onMounted(load);
watch(() => props.mgrCode, load);
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.mrp {
  padding: var(--space-3);
  background: var(--bg-muted);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.mrp__head {
  display: flex;
  gap: var(--space-2);
  align-items: flex-start;
  justify-content: space-between;

  h2 {
    margin: 0;
    font-size: var(--text-small);
  }

  p {
    margin: 4px 0 0;
    font-size: var(--text-label);
    color: var(--text-secondary);
  }
}

.mrp__close,
.mrp__btn {
  padding: 6px 10px;
  font-size: var(--text-label);
  color: var(--brand-700);
  cursor: pointer;
  background: transparent;
  border: 1px solid var(--border-light);
  border-radius: var(--radius-button);
}

.mrp__btn--primary {
  color: var(--text-inverse);
  background: var(--brand-700);
  border-color: var(--brand-700);
}

.mrp__close:disabled,
.mrp__btn:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.mrp__grid {
  display: grid;
  grid-template-columns: minmax(220px, 1fr) minmax(320px, 2fr);
  gap: var(--space-3);
  margin-top: var(--space-3);

  @include bp.below("md") {
    grid-template-columns: 1fr;
  }
}

.mrp__list ul {
  padding: 0;
  margin: 0;
  list-style: none;
}

.mrp__item {
  display: flex;
  flex-direction: column;
  width: 100%;
  padding: 8px 10px;
  text-align: left;
  cursor: pointer;
  background: transparent;
  border: 0;
  border-bottom: 1px solid var(--border-light);
}

.mrp__item:hover,
li.is-on .mrp__item {
  background: var(--brand-100);
}

.mrp__meta {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.mrp__summary {
  margin-top: 4px;
  font-size: var(--text-small);
}

.mrp__detail h3 {
  margin: var(--space-2) 0 6px;
  font-size: var(--text-small);
}

.mrp__hint,
.mrp__verdict,
.mrp__delta,
.mrp__ok {
  margin: 4px 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.mrp__delta {
  padding: 6px 8px;
  background: var(--brand-100);
  border-radius: var(--radius-xs);
}

.mrp__ok {
  color: var(--brand-ink);
}

.mrp__err {
  margin: var(--space-2) 0;
  font-size: var(--text-small);
  color: var(--color-rise-ink);
}

.mrp__versions,
.mrp__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-top: 6px;
}

.mrp__versions label {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.mrp__versions select {
  padding: 4px 6px;
  margin-left: 4px;
  font-size: var(--text-label);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-xs);
}

.mrp__optin {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  margin-top: 6px;
  font-size: var(--text-label);
}

.mrp__pair {
  padding: 8px;
  margin-top: 6px;
  font-size: var(--text-label);
  border-bottom: 1px solid var(--border-light);
}

.mrp__pair p {
  margin: 4px 0;
}

@media print {
  .mrp {
    display: none;
  }
}
</style>
