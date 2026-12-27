/**
 * 「增加线索」与「记一次复盘」两个抽屉的纯逻辑与文案（#4069 / #4083 / #4084）。
 *
 * 文案口径：面向用户，不出现 BYO、R2、append-only、SHA-256 等内部词；
 * 判断只由用户显式写，AI 只整理线索摘要。
 */
import type { ResearchSnapshotItem } from "@/api/research";

export const DIRECTION_OPTIONS = [
  { key: "bull", label: "看好" },
  { key: "watch", label: "观察" },
  { key: "avoid", label: "回避" },
  { key: "open", label: "未定" }
] as const;

export type DirectionKey = (typeof DIRECTION_OPTIONS)[number]["key"];

export const SOURCE_TYPES = [
  "URL 链接",
  "PDF",
  "Word",
  "Markdown",
  "纯文本",
  "截图"
] as const;

export type SourceType = (typeof SOURCE_TYPES)[number];

export const DETECT_HINT: Record<string, string> = {
  auto: "拖入文件或粘贴链接后会自动认出来源；一般不用自己选。",
  "URL 链接": "已识别为网页链接，会读取正文并整理摘要。",
  PDF: "已识别为 PDF 文件，会提取文字并整理摘要。",
  Word: "已识别为 Word 文档，会提取文字并整理摘要。",
  Markdown: "已识别为 Markdown 文本，保留标题层级并整理摘要。",
  纯文本: "已识别为纯文本，会直接整理摘要。",
  截图: "已识别为图片，会识别图中文字并整理摘要；来源标「截图（无原文链接）」。"
};

export const VISIBILITY_HINT: Record<"private" | "public", string> = {
  private: "这条线索和你写的备注只给你自己看，别人看不到。",
  public: "这条线索大家都能看到；你写过的复盘仍然只属于你自己。"
};

export const STORAGE_HINT = {
  default: "文件由我们保管，同一份文件只存一次，不会重复占空间。",
  byo: "文件只写进你自己的存储，我们不另存副本；取消授权后原件会看不见，但记录、摘要和复盘都还在，重新授权后自动恢复。"
};

export const TITLE_MAX = 60;
export const BODY_MAX = 2000;

/** 自动识别优先；只有用户手动改过时才覆盖识别结果 */
export function detectSourceType(
  file: File | null,
  url: string,
  manualType: string | null
): string {
  if (manualType) return manualType;
  if (url.trim()) return "URL 链接";
  if (!file) return "auto";
  const name = file.name.toLowerCase();
  if (/\.pdf$/.test(name) || file.type === "application/pdf") return "PDF";
  if (/\.docx?$/.test(name)) return "Word";
  if (/\.(md|markdown)$/.test(name)) return "Markdown";
  if (/\.txt$/.test(name) || file.type.startsWith("text/plain"))
    return "纯文本";
  if (/^image\//.test(file.type)) return "截图";
  return "auto";
}

/** 仅公网 http/https，拒绝内网与环回地址（与后端抓取校验同源） */
export function isPublicHttpUrl(url: string): boolean {
  try {
    const u = new URL(url);
    if (u.protocol !== "http:" && u.protocol !== "https:") return false;
    const host = u.hostname.toLowerCase();
    return !(
      host === "localhost" ||
      host === "127.0.0.1" ||
      host === "::1" ||
      /^10\./.test(host) ||
      /^192\.168\./.test(host) ||
      /^172\.(1[6-9]|2\d|3[01])\./.test(host)
    );
  } catch {
    return false;
  }
}

export interface MaterialDraft {
  subjectKey: string;
  file: File | null;
  url: string;
  text: string;
  title: string;
  visibility: "private" | "public";
  storageBackend: "default" | "byo";
  byoConnected: boolean;
  sourceType: string;
}

export function validateMaterial(draft: MaterialDraft): string {
  if (!draft.subjectKey.trim()) return "请先选一个标的再增加线索。";
  if (draft.storageBackend === "byo" && draft.visibility !== "private")
    return "放在「我的私有存储」里的原件只能自己看；已自动切为「只有我自己」。";
  if (draft.storageBackend === "byo" && !draft.byoConnected)
    return "还没连接自己的存储，请先连接或改用「系统」。";
  if (!draft.file && !draft.url.trim() && !draft.text.trim())
    return "请选一个文件，或粘贴网页链接 / 正文。";
  if (draft.sourceType === "URL 链接" && !isPublicHttpUrl(draft.url.trim()))
    return "请填写以 http:// 或 https:// 开头的公网链接。";
  return "";
}

export interface SnapshotDraft {
  subjectKey: string;
  title: string;
  body: string;
}

export function validateSnapshot(draft: SnapshotDraft): string {
  if (!draft.subjectKey.trim()) return "请先选一个标的再记复盘。";
  if (!draft.title.trim() || !draft.body.trim())
    return "一句话结论和当时的依据都要填。";
  if (draft.title.trim().length > TITLE_MAX)
    return `一句话结论最多 ${TITLE_MAX} 字。`;
  if (draft.body.trim().length > BODY_MAX)
    return `当时的依据最多 ${BODY_MAX} 字。`;
  return "";
}

/** 现行一句话结论：优先用户指定的最新置顶，否则取最新一次复盘，只改显示不改历史 */
export function currentSnapshotOf(
  snapshots: ResearchSnapshotItem[]
): ResearchSnapshotItem | null {
  const ordered = [...snapshots].sort((a, b) =>
    (b.occurred_at || b.created_at || "").localeCompare(
      a.occurred_at || a.created_at || ""
    )
  );
  return ordered.find(s => s.is_current) || ordered[0] || null;
}
