<!--
  字段行尾的「删除」按钮（2026-12-22）：七个规则行各要一颗，整段写在
  `AlertRuleFields.vue` 里会把那个文件顶过 400 行规模门禁；这里只承载
  「破坏性文字按钮」这一种观感，不自带状态与文案逻辑。

  只有详情页抽屉（`manageable`）渲染它——提醒中心的规则列表已在卡片上给动作。
-->
<script setup lang="ts">
defineOptions({ name: "AlertRuleDeleteButton" });
</script>

<template>
  <el-button size="small" text type="danger">删除</el-button>
</template>
