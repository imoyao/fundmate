/**
 * 历史复盘档案的纯派生逻辑。
 *
 * 后端 /api/research/archive/ 只有 materials 与 snapshots 两条流，
 * 前端按 subject_key 聚合出「标的清单」，再按日期倒序合并成一条时间线。
 * subject_key 与自选 symbol 同口径，因此可按 symbol 反查显示名、判断是否仍在特别关注。
 */
import type {
  ResearchArchiveResponse,
  ResearchMaterialItem,
  ResearchSnapshotItem
} from "@/api/research";

export interface ArchivedSubject {
  subjectKey: string;
  name: string;
  snapshotCount: number;
  materialCount: number;
  /** false = 已移出特别关注，但复盘与线索仍保留 */
  isFavorite: boolean;
  latestAt: string;
}

export type TimelineEntry =
  | { kind: "snapshot"; key: string; date: string; data: ResearchSnapshotItem }
  | { kind: "material"; key: string; date: string; data: ResearchMaterialItem };

const dateOf = (value: string | null | undefined): string =>
  (value || "").slice(0, 10);

/** 按 subject_key 聚合标的；清单中「已移出」的标的也保留，供历史回看 */
export function groupArchivedSubjects(
  archive: ResearchArchiveResponse,
  knownNames: Record<string, string> = {},
  favoriteSymbols: ReadonlySet<string> = new Set()
): ArchivedSubject[] {
  const map = new Map<string, ArchivedSubject>();
  const touch = (subjectKey: string, date: string) => {
    if (!subjectKey) return;
    let row = map.get(subjectKey);
    if (!row) {
      row = {
        subjectKey,
        name: knownNames[subjectKey] || subjectKey,
        snapshotCount: 0,
        materialCount: 0,
        isFavorite: favoriteSymbols.has(subjectKey),
        latestAt: ""
      };
      map.set(subjectKey, row);
    }
    if (date > row.latestAt) row.latestAt = date;
  };
  for (const s of archive.snapshots ?? []) {
    touch(s.subject_key, dateOf(s.occurred_at || s.created_at));
    const row = map.get(s.subject_key);
    if (row) row.snapshotCount += 1;
  }
  for (const m of archive.materials ?? []) {
    touch(m.subject_key, dateOf(m.published_at || m.created_at));
    const row = map.get(m.subject_key);
    if (row) row.materialCount += 1;
  }
  return [...map.values()].sort((a, b) => b.latestAt.localeCompare(a.latestAt));
}

/** 复盘与线索按日期倒序合并（同日期时快照在前，强调判断主轴） */
export function mergeTimeline(
  archive: ResearchArchiveResponse
): TimelineEntry[] {
  const entries: TimelineEntry[] = [
    ...(archive.snapshots ?? []).map((data): TimelineEntry => ({
      kind: "snapshot",
      key: `s-${data.id}`,
      date: dateOf(data.occurred_at || data.created_at),
      data
    })),
    ...(archive.materials ?? []).map((data): TimelineEntry => ({
      kind: "material",
      key: `m-${data.id}`,
      date: dateOf(data.published_at || data.created_at),
      data
    }))
  ];
  return entries.sort(
    (a, b) => b.date.localeCompare(a.date) || (a.kind === "snapshot" ? -1 : 1)
  );
}

/** 方向人话文案 */
export const DIRECTION_LABEL: Record<
  ResearchSnapshotItem["direction"],
  string
> = {
  bull: "看好",
  watch: "观察",
  avoid: "回避",
  open: "未定"
};

export const CURRENT_HINT = "原件不可见，重新授权后可恢复";

/** 时间线条目的方向文案（线索条目返回空串） */
export function directionLabelOf(entry: TimelineEntry): string {
  return entry.kind === "snapshot"
    ? DIRECTION_LABEL[entry.data.direction] || "未定"
    : "";
}
