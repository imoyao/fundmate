<script setup lang="ts">
import { PropType } from "vue";
import { ListItem } from "@/utils/notificationDisplay";
import NoticeItem from "./NoticeItem.vue";

defineProps({
  list: {
    type: Array as PropType<Array<ListItem>>,
    default: () => []
  },
  emptyText: {
    type: String,
    default: ""
  }
});

// 两个意图必须分开（#3558 的教训是「已读」与「去现场」共用一个 return 会让第二次点击
// 毫无反应；这里干脆在事件层就分开）：
// - open：打开条目（有落地页就跳，没有就展开），是否顺手标已读由上层按 kind 决定；
// - read：只标已读，不跳。
const emit = defineEmits<{ open: [item: ListItem]; read: [item: ListItem] }>();
</script>

<template>
  <div v-if="list.length">
    <!-- key 用后端通知 id：列表会被重排、也会因局部已读而更新，
         用数组下标会让 Vue 就地复用错位的 DOM（标题对着别人的时间戳）。 -->
    <NoticeItem
      v-for="item in list"
      :key="item.id"
      :notice-item="item"
      @open="emit('open', item)"
      @read="emit('read', item)"
    />
  </div>
  <p v-else class="notice-list__empty">{{ emptyText }}</p>
</template>

<style lang="scss" scoped>
/* 空态用一行文字而不是 el-empty：浮层里 el-empty 自带 60px 插图 + 两行文案，
   把 330px 的列表区撑成一块空地，比「暂无提醒」四个字更抢眼。 */
.notice-list__empty {
  padding: var(--space-6) 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  text-align: center;
}
</style>
