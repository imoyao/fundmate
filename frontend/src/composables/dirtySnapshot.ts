/**
 * 「未保存修改」快照的唯一序列化入口（2026-12-24）。
 *
 * ## 为什么不能直接 `JSON.stringify` 比文本
 *
 * 脏基线原先就是两次 `JSON.stringify` 的字符串比较。它对**真正的编辑**很准，
 * 但对下面三类差异一律判成「有未保存修改」——而这三类差异用户**根本看不出来**：
 *
 * 1. **空值形态差异**：`null` / `undefined` / `""` 三者互转。
 *    典型来源是「后端回填 `null` → 表单默认 `""`」「`el-select` 清空写 `null`」
 *    「`el-input-number` 清空写 `undefined`」；用户什么都没动，值却换了个空写法。
 * 2. **首尾空白差异**：只在两端增减空格（含从别处粘贴带进来的空白）。
 * 3. **对象键顺序差异**：`Object.assign(form, defaults)`、后端字段顺序变化、
 *    `{...a, ...b}` 重组都会改键序，而值一模一样。
 *
 * 每一处都弹一次「确定放弃吗」，用户的感觉就是「我只是打开看了一下，你不让我关」。
 *
 * ## 归一化口径（只消除「肉眼等价」的差异）
 *
 * - `null` / `undefined` / 非有限数字（`NaN` / `Infinity`）→ `""`，彼此等价；
 *   **`0` 与 `false` 不并入**——它们是用户真的填过的值，与「空」不等价。
 * - 字符串去首尾空白（`"5 "` 与 `"5"` 等价）。
 * - 对象按键名排序后递归（键序不是信息）。
 * - 数组**保持顺序**：顺序是用户可感知的（标签 / 分组 / 明细行）。
 * - `Date` 取 ISO 串。
 *
 * ## 判据边界（别当成「放宽脏判定」）
 *
 * 归一化只消除肉眼等价的差异。字段真的换了值（包括把一个有值的字段清空）仍然为脏。
 * 这一层**不**负责判断「哪个字段算用户输入」——`tab` / `mode` / `step` / 展开态 /
 * 搜索关键字这类**界面状态根本不该进快照**，见 `useUnsavedChangesGuard.ts` 文件头
 * 的「快照里放什么」。
 */
export function normalizeDirtyValue(value: unknown): unknown {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value.trim();
  if (typeof value === "number") return Number.isFinite(value) ? value : "";
  if (typeof value === "boolean") return value;
  if (value instanceof Date) return value.toISOString();
  if (Array.isArray(value)) return value.map(normalizeDirtyValue);
  if (typeof value === "object") {
    const source = value as Record<string, unknown>;
    const normalized: Record<string, unknown> = {};
    for (const key of Object.keys(source).sort()) {
      normalized[key] = normalizeDirtyValue(source[key]);
    }
    return normalized;
  }
  // bigint / symbol / function 等不应出现在表单快照里：原样保留，交给 JSON 处理
  return value;
}

/**
 * 快照序列化：记基线与比当前值**必须走同一个函数**，否则「归一化只做了一半」，
 * 比较结果会跟原始 JSON 比较完全不同（那正是最难查的一类假脏）。
 */
export function toSnapshotJson(value: unknown): string {
  return JSON.stringify(normalizeDirtyValue(value));
}
