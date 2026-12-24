<template>
  <!-- #3932：「忽略」有两种语义——本期忽略（下期对账会自己回来）/ 以后都不提醒（永久）。
       永久是「以后每期都不再列出」的承诺，必须在下拉里当场选、并在选永久时二次确认；
       表格页（size=small、text）与抽屉处理区共用本组件，保证两处语义一致。 -->
  <el-dropdown trigger="click" @command="onPick">
    <el-button :size="size" :text="text">
      忽略 <span class="recon-ignore__caret" aria-hidden="true">▾</span>
    </el-button>
    <template #dropdown>
      <el-dropdown-menu>
        <el-dropdown-item
          v-for="option in IGNORE_OPTIONS"
          :key="option.command"
          :command="option.command"
        >
          {{ option.label }}
        </el-dropdown-item>
      </el-dropdown-menu>
    </template>
  </el-dropdown>
</template>

<script setup lang="ts">
import { ElMessageBox } from "element-plus";
import {
  IGNORE_OPTIONS,
  PERMANENT_IGNORE_TEXT,
  PERMANENT_IGNORE_TITLE,
  isPermanentIgnore,
  type IgnoreCommand
} from "../utils/ignoreAction";

defineOptions({ name: "ReconIgnoreAction" });

withDefaults(defineProps<{ size?: "small"; text?: boolean }>(), {
  text: false
});

const emit = defineEmits<{ ignore: [permanent: boolean] }>();

/** 选「后来都不提醒」先二次确认；取消即什么都不做（不发事件，行保持原样） */
async function onPick(command: IgnoreCommand): Promise<void> {
  if (!isPermanentIgnore(command)) {
    emit("ignore", false);
    return;
  }
  try {
    await ElMessageBox.confirm(PERMANENT_IGNORE_TEXT, PERMANENT_IGNORE_TITLE, {
      type: "warning",
      confirmButtonText: "以后不提醒",
      cancelButtonText: "取消"
    });
  } catch {
    return; // 用户取消
  }
  emit("ignore", true);
}
</script>

<style scoped>
.recon-ignore__caret {
  font-size: var(--text-label);
  line-height: 1;
}
</style>
