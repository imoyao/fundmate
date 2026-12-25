/**
 * 历史复盘档案纯派生逻辑的网：
 * 1. 已移出特别关注的标的仍出现在清单里（isFavorite=false），不级联删除；
 * 2. 混合流按日期倒序，同日期时复盘在前（判断主轴）；
 * 3. 断链提示文案保持约定措辞。
 */
import { describe, expect, it } from "vitest";
import type { ResearchArchiveResponse } from "@/api/research";
import {
  CURRENT_HINT,
  DIRECTION_LABEL,
  groupArchivedSubjects,
  mergeTimeline
} from "../researchArchiveModel";

const ARCHIVE: ResearchArchiveResponse = {
  materials: [
    {
      id: 1,
      user_id: 1,
      subject_key: "110011",
      source_type: "pdf",
      url: null,
      site: "某券商研究所",
      title: "消费蓝筹的定价锚",
      published_at: "2025-08-06",
      content: "正文",
      ai_summary: "摘要",
      note: "备注",
      fetch_status: "ok",
      visibility: "private",
      visibility_hint: "仅自己可见",
      storage_backend: "byo",
      blob_sha256: "a".repeat(64),
      object_key: "blobs/" + "a".repeat(64),
      mime: "application/pdf",
      size: 100,
      created_at: "2025-08-06",
      original_status: "unavailable",
      original_hint: CURRENT_HINT,
      download_url: null
    }
  ],
  snapshots: [
    {
      id: 2,
      user_id: 1,
      subject_key: "110011",
      occurred_at: "2025-09-18",
      kind: "judgment",
      direction: "watch",
      title: "改成观察规模与风格约束",
      body: "规模上行后选股自由度被压缩",
      linked_material_ids: [1],
      is_current: true,
      created_at: "2025-09-18"
    },
    {
      id: 3,
      user_id: 1,
      subject_key: "SH.600519",
      occurred_at: "2024-11-28",
      kind: "judgment",
      direction: "open",
      title: "先不下新结论",
      body: "等三季报",
      linked_material_ids: [],
      is_current: false,
      created_at: "2024-11-28"
    }
  ],
  counts: {
    materials: 1,
    snapshots: 2,
    ai_summaries: 1,
    notes: 1,
    unavailable_originals: 1
  }
};

describe("groupArchivedSubjects", () => {
  it("已移出特别关注的标的仍保留，并标 isFavorite=false", () => {
    const list = groupArchivedSubjects(
      ARCHIVE,
      { "110011": "易方达蓝筹精选混合", "SH.600519": "贵州茅台" },
      new Set(["110011"])
    );
    expect(list).toHaveLength(2);
    expect(list[0]).toMatchObject({
      subjectKey: "110011",
      name: "易方达蓝筹精选混合",
      snapshotCount: 1,
      materialCount: 1,
      isFavorite: true,
      latestAt: "2025-09-18"
    });
    expect(list[1]).toMatchObject({
      subjectKey: "SH.600519",
      isFavorite: false,
      snapshotCount: 1
    });
  });

  it("无显示名映射时退回 subject_key", () => {
    expect(groupArchivedSubjects(ARCHIVE)[0].name).toBe("110011");
  });
});

describe("mergeTimeline", () => {
  it("按日期倒序，同日期复盘在前", () => {
    const entries = mergeTimeline(ARCHIVE);
    expect(entries.map(e => e.key)).toEqual(["s-2", "m-1", "s-3"]);
    expect(DIRECTION_LABEL.watch).toBe("观察");
    expect(CURRENT_HINT).toBe("原件不可见，重新授权后可恢复");
  });
});
