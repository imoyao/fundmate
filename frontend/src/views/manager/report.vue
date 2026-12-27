<!--
  基金经理研究报告页（#4056）。

  ## 为什么单独一页

  详情页是「3 秒扫到那一行」的索引，报告是「读十分钟」的叙事。同一份数据换个容器，
  排版目标就反了：详情页要压缩（30 多个区块、13/14px、无图），报告要展开（40px 标题、
  1.75 行高、图表说话）。把报告的排版塞回详情页，得到的是「更精致的 SDK 文档」——
  每个块一个字段名 + 一张数字表 + 一段口径脚注。

  故本页的三条硬规矩：
  1. **每个 h2 是一句结论**（「任职以来跑赢基准 12.4%」），不是字段名（「超额归因」）；
  2. **图表先说话**，数字表退到图表之后的细读区；
  3. **口径只出现一次**，压在页脚，不在每节末尾重复。

  ## 数据来源

  - 结论/归因/象限/回撤/复核：`manager-deep-analysis`（有指纹缓存，付费门禁）；
  - 图表序列：`manager-series`（不缓存，纯派生）；
  - 判断层叙事：`manager-narrative`（经机器质检，QC 不过只渲染事实层）；
  - 三个端点并发取、分别降级：叙事与序列挂了都不影响结论，结论挂了也没有图可看。

  ## 不做的事

  - **前端不做任何换算**（除了把「指数 = 1.05」读成「+5%」这种纯展示）：年化、超额、
    回撤、胜率全部由后端算好，口径只有一份。
-->
<template>
  <div class="rpt">
    <header class="rpt__mast">
      <p class="rpt__eyebrow">基金经理研究报告</p>
      <h1 class="rpt__h1">{{ report?.name || series?.name || "—" }}</h1>
      <p v-if="report" class="rpt__sub">
        {{ report.company || "—" }} · 代表作
        {{ report.subject.fund_name || report.subject.fund_code || "—" }}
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
      <ManagerReportExportBar v-if="report" :mgr-code="report.mgr_code" />
    </header>

    <!-- 页内导航：<xl 顶部胶囊；xl+ 右侧 PageToc rail（站点统一形态 A，复用 usePageNav） -->
    <PageNav
      v-if="navItems.length > 1"
      :items="navItems"
      :active-id="navActiveId"
      @navigate="goToSection"
    />

    <div class="rpt__body">
      <div ref="pageMain" class="rpt__main">
        <p v-if="loading" class="rpt__state">正在计算…</p>
        <p v-else-if="failure === 'entitlement'" class="rpt__state">
          深度报告需要开通「经理深度分析」。
        </p>
        <p v-else-if="quotaExceeded" class="rpt__state">
          本月经理深度分析额度已用完，下月自动恢复。
        </p>
        <p v-else-if="failure === 'error'" class="rpt__state">
          报告暂时取不到，稍后再试。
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
          <section id="nav-verdict" class="rpt__sec">
            <p class="rpt__tag">01 · 结论</p>
            <h2 class="rpt__h2">{{ report.conclusion.summary }}</h2>
            <ManagerVerdictFacts
              :report="report"
              :series="series"
              :nav-total="navTotal"
              :bench-total="benchTotal"
              :drawdown-caption="drawdownCaption"
              :alpha-caption="alphaCaption"
            />
            <ManagerNarrativeBlock
              :narrative="narrative"
              :label="narrativeLabel"
            />
          </section>

          <section id="nav-return" class="rpt__sec">
            <p class="rpt__tag">02 · 收益</p>
            <h2 class="rpt__h2">{{ returnHeading }}</h2>
            <CardBlock>
              <ReportChart
                :categories="navCats"
                :series="navSeries"
                :height="320"
                unit=""
                :digits="2"
              />
              <p class="rpt__cap">
                累计净值指数（起点 = 1），比较基准为
                <b>{{
                  series?.benchmark?.label || series?.benchmark?.code || "—"
                }}</b>。只算共同交易日，停牌日不补 0——补 0
                会造出一段凭空走平的曲线。
              </p>
            </CardBlock>
            <ManagerNarrativeBlock
              :narrative="narrative"
              section-id="return"
              :label="narrativeLabel"
            />
          </section>

          <section id="nav-drawdown" class="rpt__sec">
            <p class="rpt__tag">03 · 回撤</p>
            <h2 class="rpt__h2">{{ drawdownHeading }}</h2>
            <CardBlock>
              <ReportChart
                :categories="ddCats"
                :series="ddSeries"
                :height="240"
                inverted
              />
              <p class="rpt__cap">
                {{ drawdownCaption }} · {{ report.drawdown.basis }}
              </p>
            </CardBlock>
            <ManagerNarrativeBlock
              :narrative="narrative"
              section-id="drawdown"
              :label="narrativeLabel"
            />
          </section>

          <section id="nav-timing" class="rpt__sec">
            <p class="rpt__tag">04 · 超额什么时候出现</p>
            <h2 class="rpt__h2">{{ timingHeading }}</h2>
            <CardBlock>
              <ReportChart
                :categories="rollingCats"
                :series="rollingSeries"
                :height="220"
                zero-line
              />
              <p class="rpt__cap">
                滚动 252 个交易日的累计超额（复利后相减，不是日均 × 天数）。
              </p>
            </CardBlock>
            <CardBlock class="rpt__gap">
              <ReportChart
                :categories="annualCats"
                :series="annualSeries"
                :height="240"
              />
              <table class="detail-table">
                <thead>
                  <tr>
                    <th>年度</th>
                    <th class="detail-table__num">基金</th>
                    <th class="detail-table__num">基准</th>
                    <th class="detail-table__num">超额</th>
                    <th class="detail-table__num">交易日</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in series?.annual || []" :key="row.year">
                    <td>
                      {{ row.year }}
                      <span v-if="row.partial" class="rpt__flag"
                        >不完整年度</span
                      >
                    </td>
                    <td class="detail-table__num">{{ fmt(row.fund, 2) }}%</td>
                    <td class="detail-table__num">{{ fmt(row.bench, 2) }}%</td>
                    <td class="detail-table__num">{{ fmt(row.excess, 2) }}%</td>
                    <td class="detail-table__num">{{ row.days }}</td>
                  </tr>
                </tbody>
              </table>
            </CardBlock>
            <ManagerNarrativeBlock
              :narrative="narrative"
              section-id="timing"
              :label="narrativeLabel"
            />
          </section>

          <section id="nav-source" class="rpt__sec">
            <p class="rpt__tag">05 · 超额从哪里来</p>
            <h2 class="rpt__h2">{{ sourceHeading }}</h2>
            <CardBlock>
              <table class="detail-table">
                <thead>
                  <tr>
                    <th>因子</th>
                    <th class="detail-table__num">暴露 β</th>
                    <th class="detail-table__num">t 值</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in betaRows" :key="row.key">
                    <td>{{ row.label }}</td>
                    <td class="detail-table__num">{{ fmt(row.beta, 2) }}</td>
                    <td class="detail-table__num">{{ fmt(row.t, 2) }}</td>
                  </tr>
                </tbody>
              </table>
              <p class="rpt__cap">
                年化 α <b>{{ fmt(report.attribution.alpha_annual, 2) }}%</b>（t
                = {{ fmt(report.attribution.alpha_t, 2) }}），R² =
                {{ fmt(report.attribution.r2, 2) }}， 样本
                {{ report.attribution.n ?? 0 }} 天{{
                  report.attribution.sample_short ? "（样本偏少）" : ""
                }}。
                {{ report.attribution.basis }}
              </p>
              <p
                v-if="report.attribution.shrinkage?.available"
                class="rpt__cap"
              >
                收缩区间（先验 σ =
                {{ fmt(report.attribution.shrinkage.prior_sd_annual, 0) }}%）：
                {{ fmt(report.attribution.shrinkage.low_annual, 2) }}% ~
                {{ fmt(report.attribution.shrinkage.high_annual, 2) }}% ·
                {{
                  report.attribution.shrinkage.interval_includes_zero
                    ? "区间跨 0，与运气无法区分"
                    : "区间不含 0"
                }}
                （仅敏感性检验，不参与结论判定）
              </p>
            </CardBlock>
            <CardBlock class="rpt__gap">
              <div class="rpt__quad">
                <div
                  v-for="cell in report.quadrants.cells || []"
                  :key="cell.key"
                  class="rpt__quad-cell"
                >
                  <span class="rpt__quad-label">{{ cell.label }}</span>
                  <span
                    class="rpt__quad-value"
                    :style="{ color: excessColor(cell.mean_excess) }"
                  >
                    {{ fmt(cell.mean_excess, 2, true) }}%
                  </span>
                  <span class="rpt__quad-meta">
                    {{ cell.months }} 个月 · 胜率
                    {{
                      cell.win_rate == null
                        ? "—"
                        : `${Math.round(cell.win_rate)}%`
                    }}
                  </span>
                </div>
              </div>
              <p class="rpt__cap">
                格子内是该风格象限下的月均超额。均值必须与胜率一起看：少数月份大赚会把均值拉正，
                而胜率仍可能很低。{{ report.quadrants.basis }}
              </p>
            </CardBlock>
            <ManagerNarrativeBlock
              :narrative="narrative"
              section-id="source"
              :label="narrativeLabel"
            />
          </section>

          <ReportTail
            :report="report"
            :series="series"
            :narrative="narrative"
            :narrative-label="narrativeLabel"
          />
        </template>
      </div>
      <PageToc
        v-if="navItems.length > 1"
        :items="navItems"
        :active-id="navActiveId"
        @navigate="goToSection"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { useRoute } from "vue-router";
import CardBlock from "@/components/CardBlock/index.vue";
import PageNav from "@/components/PageNav/index.vue";
import PageToc from "@/components/PageToc/index.vue";
import ManagerNarrativeBlock from "./components/ManagerNarrativeBlock.vue";
import ManagerReportExportBar from "./components/ManagerReportExportBar.vue";
import ReportChart from "./components/ReportChart.vue";
import ReportTail from "./components/ReportTail.vue";
import { MANAGER_REPORT_STAGE_LABEL } from "./composables/useManagerReportTask";
import { useManagerReportLoader } from "./composables/useManagerReportLoader";
import { useManagerReportNav } from "./composables/useManagerReportNav";
import {
  excessColor,
  fmt,
  useManagerReportPresentation
} from "./composables/useManagerReport";

defineOptions({ name: "ManagerReport" });

const route = useRoute();
const mgrCode = computed(() => String(route.params.mgrCode || ""));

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
  quotaExceeded
} = useManagerReportLoader(mgrCode);

const {
  container: pageMain,
  items: navItems,
  activeId: navActiveId,
  goTo: goToSection
} = useManagerReportNav();

const {
  navTotal,
  benchTotal,
  navCats,
  navSeries,
  ddCats,
  ddSeries,
  rollingCats,
  rollingSeries,
  annualCats,
  annualSeries,
  betaRows,
  returnHeading,
  drawdownHeading,
  drawdownCaption,
  timingHeading,
  sourceHeading,
  alphaCaption
} = useManagerReportPresentation(report, series);
</script>

<style lang="scss" scoped src="./report.scss"></style>
