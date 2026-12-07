import {
  computed,
  getCurrentScope,
  onScopeDispose,
  ref,
  shallowRef,
  watch
} from "vue";
import type { Ref } from "vue";
import { previewPosition } from "@/api/positions";
import type { PositionCreate, PositionPreview } from "@/api/types";

/**
 * 记账表单的「本次变更」预演（§preview 接口的前端壳）。
 *
 * ## 为什么载荷用 computed 传进来，而不是 expose 一个 refresh()
 *
 * 调用方（`manual/index.vue`）只需要一个 computed：它内部调用表单的
 * `buildPreviewPayload()`，而那个函数读的是表单的 reactive 字段 —— 于是这个
 * computed 天然把「改了哪个字段」变成依赖，字段一变它就重算、返回新对象、
 * 触发这里的 watch。表单不需要为预览额外广播 change 事件（少一处要维护的接缝）。
 *
 * ## 三条失败策略
 *
 * 1. **防抖**（默认 400ms）：金额/数量是连续输入的，逐键请求既浪费也会让预览条闪烁；
 * 2. **丢弃过期响应**：序号（seq）比对，旧响应回来直接扔掉 —— 否则「先发的慢请求」
 *    会把新结果覆盖成旧数字，用户看到的与输入框对不上；
 * 3. **静默失败**：预览是辅助信息，不是提交的前置条件。接口报错就清空预览条，
 *    绝不拦着用户记账（提交路径自己有完整校验）。
 */
export function usePositionPreview(
  payload: Ref<PositionCreate | null>,
  options: { delay?: number } = {}
) {
  const delay = options.delay ?? 400;

  /** 最近一次有效响应；null = 还没有可展示的结论 */
  const preview = shallowRef<PositionPreview | null>(null);
  /** 请求在飞 */
  const inFlight = ref(false);
  /** 防抖窗口内（载荷已变、尚未发请求） */
  const waiting = ref(false);

  let timer: ReturnType<typeof setTimeout> | null = null;
  let seq = 0;
  /** 上一次发起请求的载荷指纹：同一份载荷不重复请求 */
  let lastKey = "";

  const loading = computed(() => waiting.value || inFlight.value);

  function clearTimer() {
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
  }

  async function run(key: string, body: PositionCreate) {
    const mySeq = ++seq;
    lastKey = key;
    waiting.value = false;
    inFlight.value = true;
    try {
      const res = await previewPosition(body);
      if (mySeq !== seq) return;
      preview.value = res?.data ?? null;
    } catch {
      if (mySeq !== seq) return;
      preview.value = null;
    } finally {
      if (mySeq === seq) inFlight.value = false;
    }
  }

  watch(
    payload,
    next => {
      clearTimer();
      waiting.value = false;
      // 载荷不完整（表单还没填到能算的程度）：清空，并把序号推进一格，
      // 让此前在飞的请求回来时被判定为过期。
      if (!next) {
        seq++;
        preview.value = null;
        inFlight.value = false;
        return;
      }
      const key = JSON.stringify(next);
      if (key === lastKey && preview.value) return;
      waiting.value = true;
      timer = setTimeout(() => {
        timer = null;
        void run(key, next);
      }, delay);
    },
    { immediate: true }
  );

  // 只在 setup 作用域内注册清理；直接在单测里调用时没有作用域，注册会告警
  if (getCurrentScope()) onScopeDispose(clearTimer);

  /** 提交成功 / 切换操作类型后调用：丢弃当前结论，避免旧预览挂在新表单旁边 */
  function reset() {
    clearTimer();
    seq++;
    lastKey = "";
    preview.value = null;
    waiting.value = false;
    inFlight.value = false;
  }

  return { preview, loading, reset };
}
