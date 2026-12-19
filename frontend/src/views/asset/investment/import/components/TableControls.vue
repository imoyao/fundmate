<script setup lang="ts">
import { computed, ref } from "vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import SearchInput from "@/components/SearchInput/index.vue";
import { useImportWizardContext } from "../composables/useImportWizardContext";
import { ASSET_TYPE_LABELS } from "@/constants/assetType";

const {
  showProblemOnly,
  tableFilterKeyword,
  tableTypeFilter,
  duplicateCount,
  duplicatesHandled,
  hiddenSelectedDuplicateCount,
  deselectAllDuplicates,
  summaryCounts,
  fixBreakdown,
  showFixPanel,
  toggleFixPanel,
  isFundMode
} = useImportWizardContext();

/**
 * 待修正条数取概览条同一个数（`summaryCounts.fix`，四分区之和）。
 *
 * 曾经这里写的是 `blockedCount + errorCount`，只数「待补全 + 解析错误」，
 * 漏掉「代码未匹配」和「金额不一致」——于是概览条说「需要修正 3 条」、
 * 按钮上却写「智能修正 1」，用户对着两个不同的数字不知道信哪个。
 * 数字只有一个来源，术语也只留一个：「需要修正」。
 */
const fixCount = computed(() => summaryCounts.value.fix);

/** 按钮 tooltip：把「点开之后能干什么」写在按之前，而不是点进去才发现 */
const fixHint = computed(() => {
  const b = fixBreakdown.value;
  const parts = [
    b.error ? `解析错误 ${b.error}` : "",
    b.missingCode ? `代码未匹配 ${b.missingCode}` : "",
    b.missingQtyPrice ? `数量或价格缺失 ${b.missingQtyPrice}` : "",
    b.mismatch ? `金额对不上 ${b.mismatch}` : ""
  ].filter(Boolean);
  return `逐条处理：${parts.join("、")}。修完可勾选的行会进「可导入」`;
});

/**
 * 操作说明与行色图例的显隐。
 *
 * 默认收起：两行常驻说明（约 40px）只有首次进入才需要，长期占着把表格往下推。
 * 也**刻意不用 popover / tooltip**：#1790 验收①要求本页无浮层（就地编辑不得弹层），
 * 用浮层承载说明会与那条判据互斥，故走页内展开——点「?」在原位展开，不浮、不遮挡。
 */
/**
 * 「全部 / 只看问题」是**二选一**，不是一个开关（#2836）。
 *
 * 原来用 `el-switch` + 两端 active-text / inactive-text：两个词组看上去像两个
 * 可选项，实际只有滑块能点，点文字没反应；而且未选中的那一侧仍是正文色，
 * 用户分不清「当前在哪一档」。改用全站统一的分段控制器（`SegmentedControl`）：
 * 两个都是真靶区，选中项有软底 + 深色字。顺带给「只看问题」带上条数——
 * 切之前就知道里面有多少行，不用切过去再数。
 */
const problemCount = computed(
  () => summaryCounts.value.fix + summaryCounts.value.duplicate
);
const viewMode = computed({
  get: () => (showProblemOnly.value ? "problem" : "all"),
  set: (v: string) => {
    showProblemOnly.value = v === "problem";
  }
});
const viewOptions = computed(() => [
  { label: "全部数据", value: "all" },
  { label: "只看问题", value: "problem", count: problemCount.value }
]);

const showHelp = ref(false);
</script>

<template>
  <div class="table-controls">
    <div class="flex items-center gap-4 flex-wrap">
      <SegmentedControl
        v-model="viewMode"
        :options="viewOptions"
        size="small"
        aria-label="全部数据与只看问题数据"
      />
      <SearchInput
        v-model="tableFilterKeyword"
        size="sm"
        aria-label="搜索代码或名称"
        placeholder="搜索代码或名称"
      />
      <el-select
        v-model="tableTypeFilter"
        placeholder="按类型筛选"
        size="small"
        style="width: 140px"
        clearable
        multiple
        collapse-tags
        collapse-tags-tooltip
      >
        <el-option
          v-for="(label, key) in ASSET_TYPE_LABELS"
          :key="key"
          :label="label"
          :value="key"
        />
      </el-select>
    </div>
    <div class="flex items-center gap-2 flex-wrap">
      <el-tooltip
        content="请切换到“只看问题数据”视图后使用"
        :disabled="showProblemOnly"
      >
        <span>
          <el-button
            v-if="duplicateCount > 0"
            :type="duplicatesHandled ? 'warning' : ''"
            :plain="duplicatesHandled"
            :disabled="!showProblemOnly"
            @click="deselectAllDuplicates"
          >
            {{ duplicatesHandled ? "显示重复行" : "隐藏重复行" }}
          </el-button>
        </span>
      </el-tooltip>
      <!-- #2274：显隐与勾选解耦后，隐藏但仍勾选的重复行仍会导入——给出可见提示，
           避免「看不见自己要导什么」；仅在问题视图成立（全部数据视图下重复行本就可见） -->
      <el-tooltip
        v-if="showProblemOnly && hiddenSelectedDuplicateCount > 0"
        content="这些行不出现在当前视图，但会随「已选择」一起导入；点「显示重复行」可重新显示并核对"
        placement="bottom"
      >
        <el-tag type="warning" size="small" class="hidden-selected-hint">
          已有 {{ hiddenSelectedDuplicateCount }}
          条勾选的重复行被隐藏，仍将导入
        </el-tag>
      </el-tooltip>
      <!-- #1736：不再是 type="warning" 的描边按钮——同屏只有「确认导入」一个强主按钮。
           这里要回答的是「还有几行要修」，用数字徽章说，不用警示色喧宾夺主。 -->
      <el-tooltip :content="fixHint" placement="bottom">
        <el-button
          v-if="fixCount > 0"
          :type="showFixPanel ? 'primary' : ''"
          :plain="showFixPanel"
          @click="toggleFixPanel"
        >
          <IconifyIconOffline icon="ep:magic-stick" class="mr-1" />
          修正问题
          <span class="fix-count">{{ fixCount }}</span>
        </el-button>
      </el-tooltip>
      <!-- #2838：原「折叠表格 / 展开表格」按钮已移除。折叠只是把表格 v-show 掉，
           释放出来的高度没有任何消费者（.step3-right 仍 flex:1 占满），视觉结果
           是一块同尺寸空白；且折叠后底栏照样可「确认导入 N 条」，用户反而看不见
           自己要导什么。表格看更多行由内滚 + 分页解决。 -->
      <!-- 操作说明与行色图例：首次进入才需要，从常驻两行（约 40px）收进「?」
           （2026-11-02）。概览条的语义色点已替代「哪类数据」的图例，这里只留
           行级高亮与编辑快捷键两件表格内才知道的事 -->
      <el-button
        class="help-trigger"
        link
        aria-label="表格操作说明与图例"
        :aria-expanded="showHelp"
        @click="showHelp = !showHelp"
      >
        <IconifyIconOffline icon="ep:question-filled" />
      </el-button>
    </div>
  </div>

  <div v-if="showHelp" class="help-body" role="note">
    <p class="help-line">
      点击{{
        isFundMode ? "份额 / 确认净值 / 金额" : "数量 / 单价 / 金额"
      }}单元格可就地修改：Enter 提交并停留、Esc 取消还原、Tab
      跳到下一格；改数量或单价会自动重算金额
    </p>
    <p v-if="duplicateCount > 0" class="help-line">
      <span
        class="help-swatch help-swatch--duplicate"
      />黄色行：已识别重复，自动跳过，可勾选保留
    </p>
    <p v-if="fixBreakdown.missingQtyPrice > 0" class="help-line">
      <span
        class="help-swatch help-swatch--blocked"
      />红色行：信息缺失，需补全数量或价格
    </p>
  </div>
</template>

<style scoped>
.table-controls {
  display: flex;
  gap: 12px;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.table-controls > div:last-child {
  flex-shrink: 0;
}

.help-trigger {
  color: var(--text-tertiary-ink);
}

.help-body {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 10px;
  margin: -4px 0 8px;
  background: var(--bg-subtle);
  border-radius: var(--radius-sm);
}

.help-line {
  display: flex;
  gap: 6px;
  align-items: baseline;
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.help-swatch {
  display: inline-block;
  flex-shrink: 0;
  width: 10px;
  height: 10px;
  border-radius: var(--radius-xs);
}

.help-swatch--duplicate {
  background: rgb(250 236 216);
}

.help-swatch--blocked {
  background: var(--bg-card);
  border-left: 3px solid var(--color-danger);
}

/* #2274 隐藏勾选提示：允许在窄断面折行，不撑破控件行 */
.hidden-selected-hint {
  max-width: 240px;
  height: auto;
  line-height: 1.5;
  white-space: normal;
}

.fix-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 16px;
  height: 16px;
  padding: 0 4px;
  margin-left: 2px;
  font-size: var(--text-label);
  line-height: 1;
  color: var(--text-primary);
  background: var(--color-warning);
  border-radius: var(--radius-pill);
}
</style>
