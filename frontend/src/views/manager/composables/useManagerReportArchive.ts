import { computed, ref, watch, type Ref } from "vue";
import {
  archiveManagerReportSnapshotToIma,
  compareManagerReportSnapshots,
  fetchManagerReportSnapshotHtml,
  fetchManagerReportSnapshots,
  getManagerReportSnapshot,
  type ManagerReportPreviousComparison,
  type ManagerReportSnapshot
} from "@/api/products/managerReport";

/** 报告快照历史、上期对比、多版本对照与按需归档 IMA 的交互状态（#4168）。 */
export function useManagerReportArchive(mgrCode: Ref<string>) {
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

  function message(e: unknown, fallback: string): string {
    return e instanceof Error ? e.message : fallback;
  }

  async function select(id: number) {
    selectedId.value = id;
    archiveResult.value = null;
    try {
      const res = await getManagerReportSnapshot(id);
      comparison.value = res.data?.previous_comparison || null;
    } catch (e) {
      error.value = message(e, "读取上期对比失败");
    }
  }

  async function load() {
    loading.value = true;
    error.value = "";
    try {
      const res = await fetchManagerReportSnapshots({
        mgr_code: mgrCode.value
      });
      snapshots.value = res.data || [];
      if (snapshots.value.length) {
        await select(snapshots.value[0].id);
      }
      leftVersion.value = versionKeys.value[0] || "";
      rightVersion.value =
        versionKeys.value[versionKeys.value.length - 1] || "";
    } catch (e) {
      error.value = message(e, "读取历史快照失败");
    } finally {
      loading.value = false;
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
      error.value = message(e, "版本对照失败");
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
      error.value = message(e, "回看快照失败");
    } finally {
      busy.value = false;
    }
  }

  async function archive() {
    if (!selectedId.value || !syncOptIn.value) return;
    busy.value = true;
    error.value = "";
    try {
      const res = await archiveManagerReportSnapshotToIma(
        selectedId.value,
        true
      );
      archiveResult.value = res.data;
      await load();
    } catch (e) {
      error.value = message(e, "归档到 IMA 失败");
    } finally {
      busy.value = false;
    }
  }

  watch(mgrCode, load);

  return {
    snapshots,
    selectedId,
    comparison,
    pair,
    leftVersion,
    rightVersion,
    syncOptIn,
    loading,
    busy,
    error,
    archiveResult,
    versionKeys,
    fmt,
    formatTime,
    load,
    select,
    runCompare,
    replay,
    archive
  };
}
