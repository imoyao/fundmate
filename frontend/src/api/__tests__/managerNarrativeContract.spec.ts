import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 经理研究报告判断层接线契约（#4148，源码断言，不依赖桩）。
 *
 * 防两类「测试全绿但线上空态」的坑：
 * 1. `http.request` 的第三参数是 AxiosRequestConfig，POST body 必须放 `{ data }`；
 * 2. QC 不过时后端返回 `status='degraded'` / `narrative=null`，报告页必须只渲染
 *    事实层，不能把降级态当叙事渲染。
 */
const apiSource = readFileSync(
  new URL("../products/managerReport.ts", import.meta.url),
  "utf8"
);
const reportSource = readFileSync(
  new URL("../../views/manager/report.vue", import.meta.url),
  "utf8"
);
const loaderSource = readFileSync(
  new URL(
    "../../views/manager/composables/useManagerReportLoader.ts",
    import.meta.url
  ),
  "utf8"
);
const blockSource = readFileSync(
  new URL(
    "../../views/manager/components/ManagerNarrativeBlock.vue",
    import.meta.url
  ),
  "utf8"
);

describe("经理判断层 API 契约", () => {
  it("POST 端点带 /api 前缀且 body 包在 data 字段", () => {
    expect(apiSource).toContain('"/api/products/manager-narrative/"');
    expect(apiSource).toMatch(
      /"post",\s*"\/api\/products\/manager-narrative\/",\s*\{\s*data\s*\}/
    );
  });

  it("请求类型包含 mgr_code / legs / audience / refresh", () => {
    expect(apiSource).toMatch(
      /export function generateManagerNarrative\(data: \{[\s\S]*?mgr_code: string;[\s\S]*?legs\?: string;[\s\S]*?audience\?: "public" \| "private";[\s\S]*?refresh\?: boolean;/
    );
  });
});

describe("报告页 QC 降级与渲染边界", () => {
  it("异步任务只在 ready 且 status === ok 时消费叙事，失败独立降级", () => {
    expect(loaderSource).toMatch(
      /waitForManagerNarrative\(\s*\{\s*mgr_code:\s*code\s*\}/
    );
    expect(loaderSource).toContain("narrative.value = outcome.narrative");
    const taskSource = readFileSync(
      new URL(
        "../../views/manager/composables/useManagerReportTask.ts",
        import.meta.url
      ),
      "utf8"
    );
    expect(apiSource).toContain('"/api/products/manager-report-tasks/"');
    expect(apiSource).toMatch(
      /"post",\s*"\/api\/products\/manager-report-tasks\/",\s*\{\s*data\s*\}/
    );
    expect(apiSource).toMatch(
      /"get",\s*"\/api\/products\/manager-report-tasks\/",\s*\{\s*params\s*\}/
    );
    expect(taskSource).toContain(
      'result?.status === "ok" ? result.narrative : null'
    );
  });

  it("事实层与叙事解耦：叙事不进入报告主体的 allSettled，且不阻塞事实层渲染", () => {
    const factsPromise =
      /Promise\.allSettled\(\[([\s\S]*?)\]\)/.exec(loaderSource)?.[1] ?? "";
    expect(factsPromise).toContain("getManagerDeepAnalysis");
    expect(factsPromise).toContain("getManagerSeries");
    expect(factsPromise).not.toContain("waitForManagerNarrative");
    // 叙事 pending 只做非阻塞提示，不得再占掉报告主体的 v-else-if 分支
    expect(reportSource).not.toContain('v-else-if="narrativePending"');
    expect(reportSource).toContain('v-if="narrativePending"');
  });

  it("渲染组件在 narrative 为空时不输出任何判断层内容", () => {
    expect(blockSource).toContain('v-if="visible"');
    expect(blockSource).toContain("props.narrative &&");
    expect(blockSource).toContain("props.narrative.verdict");
    expect(blockSource).not.toContain("fact_refs");
  });

  it("六节均接入叙事块，且结论节由后端裁剪代表作", () => {
    // #4167 分析/数据页拆分到 ReportAnalysisContent.vue，复核与附录留在 ReportTail.vue
    const sectionSources =
      reportSource +
      readFileSync(
        new URL(
          "../../views/manager/components/ReportAnalysisContent.vue",
          import.meta.url
        ),
        "utf8"
      ) +
      readFileSync(
        new URL(
          "../../views/manager/components/ReportTail.vue",
          import.meta.url
        ),
        "utf8"
      );
    for (const id of ["return", "drawdown", "timing", "source", "review"]) {
      expect(sectionSources).toContain(`section-id="${id}"`);
    }
    expect(blockSource).toContain(
      "narrative.representative_products?.by_direction?.length"
    );
  });
});
