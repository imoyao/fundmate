/**
 * 输入胶囊的单轮提问长度上限（2026-12-22 用户反馈「上千字照发，有成本问题」）。
 *
 * 为什么需要一个上限：后端原本对 `AgentChatRequest.message` **零约束**（实测填 3000 字
 * 发送按钮照常可点），而这一句话会连同账本上下文一起进上游模型——输入越长，单轮
 * token 成本越高，且超长提问在账本问答这个场景里并不产生更好的答案（问题是「哪只基金
 * 最近回撤大」这种，2000 字已经远超正常提问一个数量级）。
 *
 * 口径：**码点**（`utils/textLength`），与后端 Pydantic `max_length` 的 Python `len()`
 * 一致（decisions.md D73）。刻意**不用** Element Plus 的 `maxlength`——它数的是
 * UTF-16 code unit，一个 emoji 记 2，会比后端更早截断，两端口径漂。
 *
 * 反馈方式：**超限瞬间提示一次**（ElMessage），不常驻计数器——胶囊里已经有
 * 能力 / 深度思考 / 模型 / 发送四件，再塞一个 `0/2000` 只会挤掉文字区；
 * 而 2000 字是极值场景，用户不会常遇到，常驻噪声的代价大于它的价值。
 * 「本轮已提示过」在文字回落到上限以下时复位，用户再粘一次会再收到一次提醒。
 *
 * 抽成模块而不是留在 .vue：AgentComposer.vue 距 `check_vue_size` 的 400 行门禁只剩 6 行。
 */
import { ElMessage } from "element-plus";
import { watch } from "vue";
import type { Ref } from "vue";
import { textLength } from "@/utils/textLength";

/**
 * 单轮提问上限（码点）。取值 2000：
 * 中文 1 字 ≈ 0.6~1 token，2000 字 ≈ 1.2k~2k token，与账本上下文 + 系统提示相加仍在
 * 上游单轮预算内；同时高于「一口气描述一个复杂调仓诉求」的实际长度（实测长提问
 * 600 字已是少数派）。后端 `AgentChatRequest.message` 的 `max_length` 必须与此同值。
 */
export const COMPOSER_MAX_CHARS = 2000;

/** 按码点截断：与 `textLength` / 后端 `len()` 同口径，不会把代理对劈成两半 */
export function clampByCodePoints(text: string, max: number): string {
  if (textLength(text) <= max) return text;
  return [...text].slice(0, max).join("");
}

/**
 * 挂上限：值一旦超过 `max` 码点，就地截断并提示一次。
 *
 * 用 watch 而不是 el-input 的 maxlength：maxlength 走 UTF-16 口径（见文件头），
 * 且在 v-model 双向绑定下与 `textLength` 的判据互相打架。
 */
export function useComposerLimit(value: Ref<string>, max = COMPOSER_MAX_CHARS) {
  /** 本轮是否已经提示过（回落到上限以下时复位） */
  let noticed = false;

  watch(value, v => {
    if (textLength(v) > max) {
      value.value = clampByCodePoints(v, max);
      if (!noticed) {
        ElMessage.warning(`单次提问最多 ${max} 字，多出的部分已截断`);
        noticed = true;
      }
      return;
    }
    if (textLength(v) < max) noticed = false;
  });

  return { max };
}
