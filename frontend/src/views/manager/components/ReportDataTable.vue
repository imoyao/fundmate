<!--
  可排序数据表（#4167，design.md §8.7）：点击表头排序，悬停行通知父级联动高亮图表。
  `sort-value` 保留原始数值，展示文本保留后端口径，前端不改任何指标定义。
-->
<template>
  <div class="rdt">
    <table class="rdt__table">
      <thead>
        <tr>
          <th
            v-for="col in columns"
            :key="col.key"
            :class="{
              'is-num': col.numeric,
              'is-sort': col.sortable
            }"
            :aria-sort="
              sortKey === col.key
                ? sortDir === 'desc'
                  ? 'descending'
                  : 'ascending'
                : undefined
            "
            @click="col.sortable && toggle(col.key)"
          >
            {{ col.label }}
            <span v-if="col.sortable" class="rdt__mark" aria-hidden="true">
              {{ sortKey === col.key ? (sortDir === "desc" ? "↓" : "↑") : "↕" }}
            </span>
          </th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="(row, index) in sortedRows"
          :key="rowKey(row, index)"
          @mouseenter="emit('hover', row)"
          @mouseleave="emit('hover', null)"
        >
          <td
            v-for="col in columns"
            :key="col.key"
            :class="{ 'is-num': col.numeric }"
            :data-v="row[col.sortValue || col.key]"
          >
            {{ display(row, col) }}
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";

export interface ReportColumn {
  key: string;
  label: string;
  numeric?: boolean;
  sortable?: boolean;
  /** 排序取值的字段名，默认同 key */
  sortValue?: string;
  /** 渲染后的展示文本；不传则直出原值 */
  format?: (row: Record<string, unknown>) => string;
}

defineOptions({ name: "ReportDataTable" });

const props = defineProps<{
  columns: ReportColumn[];
  rows: Array<Record<string, unknown>>;
}>();

const emit = defineEmits<{
  (e: "hover", row: Record<string, unknown> | null): void;
}>();

const sortKey = ref("");
const sortDir = ref<"asc" | "desc">("desc");

function toggle(key: string) {
  if (sortKey.value === key) {
    sortDir.value = sortDir.value === "desc" ? "asc" : "desc";
  } else {
    sortKey.value = key;
    sortDir.value = "desc";
  }
}

const sortedRows = computed(() => {
  if (!sortKey.value) return props.rows;
  const col = props.columns.find(c => c.key === sortKey.value);
  const field = col?.sortValue || sortKey.value;
  return [...props.rows].sort((a, b) => {
    const av = Number(a[field]);
    const bv = Number(b[field]);
    const ax = Number.isNaN(av) ? -1e9 : av;
    const bx = Number.isNaN(bv) ? -1e9 : bv;
    return sortDir.value === "desc" ? bx - ax : ax - bx;
  });
});

function display(row: Record<string, unknown>, col: ReportColumn): string {
  return col.format ? col.format(row) : String(row[col.key] ?? "—");
}

function rowKey(row: Record<string, unknown>, index: number): string {
  return String(row.id ?? row.year ?? row.key ?? index);
}
</script>

<style lang="scss" scoped>
.rdt {
  max-height: 560px;
  overflow: auto;
  border: 1px solid var(--border-light);
  border-radius: var(--radius-xs);
}

.rdt__table {
  width: 100%;
  font-size: var(--text-label);
  border-spacing: 0;
}

.rdt__table th,
.rdt__table td {
  padding: 6px 10px;
  text-align: left;
  white-space: nowrap;
  border-bottom: 1px solid var(--border-light);
}

.rdt__table th {
  position: sticky;
  top: 0;
  z-index: 1;
  font-weight: 600;
  color: var(--text-secondary);
  background: var(--bg-muted);
}

.rdt__table th.is-num,
.rdt__table td.is-num {
  font-family: var(--font-number);
  font-variant-numeric: tabular-nums;
  text-align: right;
}

.rdt__table th.is-sort {
  cursor: pointer;
}

.rdt__table th.is-sort:hover {
  color: var(--brand-700);
}

.rdt__table tbody tr:hover td {
  background: var(--brand-100);
}

.rdt__mark {
  margin-left: 4px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
