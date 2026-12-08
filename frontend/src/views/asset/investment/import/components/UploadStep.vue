<script setup lang="ts">
import { computed } from "vue";
import ParsingStatus from "./ParsingStatus.vue";
import TemplateDownloadSection from "./TemplateDownloadSection.vue";
import ModeSelect from "./ModeSelect.vue";
import UploadArea from "./UploadArea.vue";
import FormatGuide from "./FormatGuide.vue";
import AiInputPanel from "./AiInputPanel.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { useImportWizardContext } from "../composables/useImportWizardContext";

const {
  selectedLedgerName,
  ledgerTypeLabel,
  currentStep,
  formatGuides,
  selectedMode,
  parsing,
  importSource,
  selectedLedgerId,
  onAiRowsFound
} = useImportWizardContext();

/**
 * 三档并列，而不是「文件 / AI」两档再在 AI 内部套一层图片/文本分段。
 *
 * 两层分段会让用户在两个维度里各选一次，而这里本来就只有一个维度——数据从哪来。
 * 三档只切换**输入区**：文件走既有的模板下载 + 上传区，AI 两档走识别面板；
 * 识别完成后一律进 Step 2 预览核对，批量录入只保留一个核对界面（2026-12-08 定）。
 */
const INPUT_SOURCES = [
  { label: "上传文件", value: "file" },
  { label: "上传截图", value: "ai-image" },
  { label: "粘贴文本", value: "ai-text" }
] as const;

const isFileSource = computed(() => importSource.value === "file");

/** AI 面板的介质：截图 / 文本。两档共用同一个面板，只换输入控件 */
const aiMode = computed<"image" | "text">(() =>
  importSource.value === "ai-image" ? "image" : "text"
);
</script>

<template>
  <div class="upload-step">
    <ParsingStatus v-show="parsing" />

    <div v-show="!parsing" class="upload-layout">
      <!-- 账户上下文三档都要显示：AI 识别同样要把 ledgerId 带给后端，
           否则识别出的行没有账本归属，确认入库时会被 ledger_guard 整批跳过 -->
      <div class="ledger-select-area">
        <div class="flex items-center gap-4">
          <span class="text-base font-medium text-[var(--text-primary)]"
            >交易账户：</span
          >
          <el-tag size="large" type="primary"
            >{{ selectedLedgerName }}（{{ ledgerTypeLabel }}）</el-tag
          >
          <el-button type="primary" link @click="currentStep = 0"
            >更换账户</el-button
          >
        </div>
      </div>

      <div class="input-source-switch">
        <SegmentedControl
          v-model="importSource"
          :options="INPUT_SOURCES"
          size="small"
          aria-label="数据来源"
        />
      </div>

      <template v-if="isFileSource">
        <div class="upload-left">
          <ModeSelect />

          <TemplateDownloadSection />

          <UploadArea />
        </div>

        <!-- #2836：格式说明从「右侧 340px 窄栏」改为「上传区下方通栏横排」。
             窄栏里每条提示要折 3~4 行（"下载 CSV 模板填写数据，或直接上传同花顺
             等券商导出的 Excel/CSV 文件" 就占 4 行），是首屏阅读成本最高的一块；
             通栏后按 minmax(250px) 自动分栏，同样内容降到 1~2 行，卡片高度也从
             360+ 降到 130 左右。 -->
        <div v-if="formatGuides[selectedMode]" class="upload-guide">
          <FormatGuide />
        </div>
      </template>

      <AiInputPanel
        v-else
        :ledger-id="selectedLedgerId"
        :mode="aiMode"
        @rows-found="onAiRowsFound"
      />
    </div>
  </div>
</template>

<style scoped>
.upload-step {
  min-height: 380px;
  padding: 0;
}

.upload-layout {
  display: flex;
  flex-direction: column;
  gap: 20px;
  max-width: 1100px;
  margin: 0 auto;
}

.upload-left {
  display: flex;
  flex-direction: column;
  gap: 20px;
  min-width: 0;
}

.input-source-switch {
  display: flex;
  justify-content: flex-start;
}

.upload-guide {
  width: 100%;
  min-width: 0;
}

.ledger-select-area {
  margin-bottom: 0;
}
</style>
