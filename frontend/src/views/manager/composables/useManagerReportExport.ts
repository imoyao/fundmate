// 经理深度报告交付导出（#4154，设计稿 §4）：单文件 HTML 与 @media print PDF 派生。
// 后端确定性渲染，零外链；这里只负责带鉴权头取 Blob 并交给浏览器下载 / 打印。
import { ref } from "vue";
import { fetchManagerReportHtml } from "@/api/products";
// 下载文件名（不含内部编码）的纯函数口径独立成模块，便于单测与复用：
// 详见 managerReportFileName.ts。
import { managerReportFileName } from "./managerReportFileName";

export { managerReportFileName };

export function useManagerReportExport() {
  const exporting = ref(false);
  const exportError = ref("");

  async function fetchBlob(mgrCode: string, legs?: string, inline = false) {
    exporting.value = true;
    exportError.value = "";
    try {
      return await fetchManagerReportHtml({
        mgr_code: mgrCode,
        legs,
        audience: "public",
        inline
      });
    } catch (e: unknown) {
      exportError.value =
        e instanceof Error ? e.message : "导出失败，请稍后重试";
      return null;
    } finally {
      exporting.value = false;
    }
  }

  async function downloadHtml(mgrCode: string, legs?: string, name?: string) {
    const blob = await fetchBlob(mgrCode, legs);
    if (!blob) return;
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = managerReportFileName(name);
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function printPdf(mgrCode: string, legs?: string) {
    const blob = await fetchBlob(mgrCode, legs, true);
    if (!blob) return;
    const url = URL.createObjectURL(blob);
    const win = window.open(`${url}#autoprint`, "_blank");
    if (!win) {
      exportError.value = "浏览器拦截了新标签页，请允许弹窗后重试";
    }
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  }

  return { exporting, exportError, downloadHtml, printPdf };
}
