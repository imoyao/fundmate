<!--
  基金经理研究报告页（#4056；#4167 对齐 IMA design.md 四段式 IA 与双模式交互）。

  ## 页面骨架
  结论 → 分析 → 数据 → 附录，每页五件套（页头 / 小结框 / 图表区 / 分析段落 / 翻页），
  左上角切换「分页浏览 / 连续滚动」，方向键翻页，`?section=` 深链直达。
  页头统一走 PageHeaderBar；连续滚动模式的页内目录走页头右上角 PageTocMenu
  （形态 B，与其他页面一致），滚动/spy 仍由 usePageNav 承担，
  前端不做任何指标换算，数字唯一真相源仍是事实层与序列。

  ## 数据来源
  - 结论/归因/象限/回撤/复核：`manager-deep-analysis`（有指纹缓存，付费门禁）；
  - 图表序列：`manager-series`（不缓存，纯派生）；
  - 判断层叙事：`manager-narrative`（经机器质检，QC 不过只渲染事实层）；
  - 三个端点并发取、分别降级：叙事与序列挂了都不影响结论，结论挂了也没有图可看。
-->
<template>
  <div class="rpt">
    <PageHeaderBar :title="report?.name || series?.name || '—'">
      <template #subtitle>
        <p class="rpt__eyebrow">基金经理研究报告</p>
        <p v-if="report" class="rpt__sub">
          {{ report.company || "—" }} · 代表作
          <FundRef
            :code="report.subject.fund_code"
            :name="report.subject.fund_name"
          />
          <span v-if="!report.subject.is_representative" class="rpt__flag">
            代表作取不到，已退化为净值点最多的基金
          </span>
        </p>
        <div v-if="series?.window" class="rpt__meta">
          <span
            >窗口 <b>{{ series.window.start }}</b> →
            <b>{{ series.window.end }}</b></span
          >
          <span
            >比较基准
            <b>{{
              series.benchmark?.label || series.benchmark?.code || "—"
            }}</b></span
          >
        </div>
      </template>
      <template #action>
        <PageTocMenu
          v-if="mode === 'scroll' && navItems.length > 1"
          :items="navItems"
          :active-id="navActiveId"
          @navigate="goToSection"
        />
        <ManagerReportExportBar
          v-if="report"
          :mgr-code="report.mgr_code"
          :mgr-name="report.name"
          @toggle-archive="archiveOpen = !archiveOpen"
        />
        <ManagerIdentityDecisionDialog />
      </template>
    </PageHeaderBar>

    <div class="rpt__body">
      <ManagerReportArchivePanel
        v-if="report && archiveOpen"
        :mgr-code="report.mgr_code"
        @close="archiveOpen = false"
      />

      <ReportNavBar
        v-if="report"
        :mode="mode"
        :tabs="tabs"
        :active-tab="activeTab"
        :index="activeIndex"
        :page-info="pageInfo"
        @update:mode="setMode"
        @navigate="navigate"
        @step="step"
      />

      <div ref="pageMain" class="rpt__main">
        <p v-if="loading" class="rpt__state">正在计算…</p>
        <p v-else-if="failure === 'entitlement'" class="rpt__state">
          深度报告需要开通「经理深度分析」。
        </p>
        <p v-else-if="quotaExceeded" class="rpt__state">
          本月经理深度分析额度已用完，下月自动恢复。
        </p>
        <p v-else-if="failure === 'error'" class="rpt__state">
          <template v-if="retrying">报告暂时取不到，正在自动重试…</template>
          <template v-else>报告暂时取不到，稍后再试。</template>
        </p>

        <template v-else-if="report">
          <div
            v-if="narrativePending"
            class="rpt__narrative-state"
            role="status"
            aria-live="polite"
          >
            <span class="rpt__narrative-spinner" aria-hidden="true" />
            <div class="rpt__narrative-copy">
              <p class="rpt__narrative-title">
                {{ MANAGER_REPORT_STAGE_LABEL[narrativeStage!] }}…
              </p>
              <p class="rpt__narrative-hint">
                事实数据已可阅读；AI 解释就绪后自动补入各节。
              </p>
            </div>
          </div>
          <p
            v-else-if="narrativeStage === 'failed' && !narrative"
            class="rpt__narrative-state"
            role="status"
          >
            {{ narrativeError || MANAGER_REPORT_STAGE_LABEL.failed }}
          </p>

          <section
            id="nav-verdict"
            class="rpt__sec"
            :class="{
              'is-paged-off': mode === 'paged' && activeTab !== 'nav-verdict'
            }"
          >
            <ReportSectionFrame
              idx="01"
              part="结论"
              :title="reportCopy?.headings['nav-verdict']"
              :summary="reportCopy?.summaries['nav-verdict']"
              :mode="mode"
              next="nav-return"
              @navigate="navigate"
            >
              <ReportSummaryContent
                :report="report"
                :series="series"
                :narrative="narrative"
                :narrative-label="narrativeLabel"
                :nav-total="navTotal"
                :bench-total="benchTotal"
                :drawdown-caption="drawdownCaption"
                :alpha-caption="alphaCaption"
              />
            </ReportSectionFrame>
          </section>

          <section
            id="nav-return"
            class="rpt__sec"
            :class="{
              'is-paged-off': mode === 'paged' && activeTab !== 'nav-return'
            }"
          >
            <ReportSectionFrame
              idx="02"
              part="分析"
              :title="reportCopy?.headings['nav-return']"
              :summary="reportCopy?.summaries['nav-return']"
              :mode="mode"
              prev="nav-verdict"
              next="nav-drawdown"
              @navigate="navigate"
            >
              <ReportAnalysisContent
                section="return"
                :report="report"
                :series="series"
                :narrative="narrative"
                :narrative-label="narrativeLabel"
                :window-key="windowKey"
                :windows="windows"
                @update:window-key="windowKey = $event"
              />
            </ReportSectionFrame>
          </section>

          <section
            id="nav-drawdown"
            class="rpt__sec"
            :class="{
              'is-paged-off': mode === 'paged' && activeTab !== 'nav-drawdown'
            }"
          >
            <ReportSectionFrame
              idx="03"
              part="分析"
              :title="reportCopy?.headings['nav-drawdown']"
              :summary="reportCopy?.summaries['nav-drawdown']"
              :mode="mode"
              prev="nav-return"
              next="nav-timing"
              @navigate="navigate"
            >
              <ReportAnalysisContent
                section="drawdown"
                :report="report"
                :series="series"
                :narrative="narrative"
                :narrative-label="narrativeLabel"
                :window-key="windowKey"
                :windows="windows"
                @update:window-key="windowKey = $event"
              />
            </ReportSectionFrame>
          </section>

          <section
            id="nav-timing"
            class="rpt__sec"
            :class="{
              'is-paged-off': mode === 'paged' && activeTab !== 'nav-timing'
            }"
          >
            <ReportSectionFrame
              idx="04"
              part="分析"
              :title="reportCopy?.headings['nav-timing']"
              :summary="reportCopy?.summaries['nav-timing']"
              :mode="mode"
              prev="nav-drawdown"
              next="nav-source"
              @navigate="navigate"
            >
              <ReportAnalysisContent
                section="timing"
                :report="report"
                :series="series"
                :narrative="narrative"
                :narrative-label="narrativeLabel"
                :window-key="windowKey"
                :windows="windows"
                @update:window-key="windowKey = $event"
              />
            </ReportSectionFrame>
          </section>

          <section
            id="nav-source"
            class="rpt__sec"
            :class="{
              'is-paged-off': mode === 'paged' && activeTab !== 'nav-source'
            }"
          >
            <ReportSectionFrame
              idx="05"
              part="数据"
              :title="reportCopy?.headings['nav-source']"
              :summary="reportCopy?.summaries['nav-source']"
              :mode="mode"
              prev="nav-timing"
              next="nav-review"
              @navigate="navigate"
            >
              <ReportAnalysisContent
                section="source"
                :report="report"
                :series="series"
                :narrative="narrative"
                :narrative-label="narrativeLabel"
                :window-key="windowKey"
                :windows="windows"
                @update:window-key="windowKey = $event"
              />
            </ReportSectionFrame>
          </section>

          <section
            id="nav-evidence"
            class="rpt__sec"
            :class="{
              'is-paged-off': mode === 'paged' && activeTab !== 'nav-evidence'
            }"
          >
            <ReportSectionFrame
              idx="06"
              part="数据"
              :title="reportCopy?.headings['nav-evidence']"
              :summary="reportCopy?.summaries['nav-evidence']"
              :mode="mode"
              prev="nav-source"
              next="nav-review"
              @navigate="navigate"
            >
              <ReportEvidenceContent :report="report" />
              <ReportCareerTimeline v-if="report" :mgr-code="report.mgr_code" />
            </ReportSectionFrame>
          </section>

          <div
            class="rpt__tail-wrap"
            :class="{
              'is-paged-off': mode === 'paged' && activeTab !== 'nav-review'
            }"
          >
            <ReportTail
              :report="report"
              :series="series"
              :narrative="narrative"
              :narrative-label="narrativeLabel"
            />
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { useRoute } from "vue-router";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import PageTocMenu from "@/components/PageTocMenu/index.vue";
import FundRef from "./components/FundRef.vue";
import ManagerIdentityDecisionDialog from "./components/ManagerIdentityDecisionDialog.vue";
import ManagerReportArchivePanel from "./components/ManagerReportArchivePanel.vue";
import ManagerReportExportBar from "./components/ManagerReportExportBar.vue";
import ReportAnalysisContent from "./components/ReportAnalysisContent.vue";
import ReportCareerTimeline from "./components/ReportCareerTimeline.vue";
import ReportEvidenceContent from "./components/ReportEvidenceContent.vue";
import ReportNavBar from "./components/ReportNavBar.vue";
import ReportSectionFrame from "./components/ReportSectionFrame.vue";
import ReportSummaryContent from "./components/ReportSummaryContent.vue";
import ReportTail from "./components/ReportTail.vue";
import { MANAGER_REPORT_STAGE_LABEL } from "./composables/useManagerReportTask";
import { useManagerReportLoader } from "./composables/useManagerReportLoader";
import { useManagerReportNav } from "./composables/useManagerReportNav";
import { useManagerReportView } from "./composables/useManagerReportView";
import { useManagerReportPresentation } from "./composables/useManagerReport";

defineOptions({ name: "ManagerReport" });

const route = useRoute();
const mgrCode = computed(() => String(route.params.mgrCode || ""));
const archiveOpen = ref(false);

const {
  report,
  series,
  narrative,
  narrativeLabel,
  narrativeStage,
  narrativeError,
  narrativePending,
  loading,
  failure,
  quotaExceeded,
  retrying
} = useManagerReportLoader(mgrCode);

const {
  container: pageMain,
  items: navItems,
  activeId: navActiveId,
  goTo: goToSection
} = useManagerReportNav();

const {
  mode,
  windowKey,
  activeTab,
  activeIndex,
  pageInfo,
  tabs,
  windows,
  show,
  step,
  setMode
} = useManagerReportView(navActiveId);

const { reportCopy, navTotal, benchTotal, drawdownCaption, alphaCaption } =
  useManagerReportPresentation(report, series);

function navigate(id: string) {
  show(id);
  if (mode.value === "scroll") goToSection(id);
}
</script>

<style lang="scss" scoped src="./report.scss"></style>
