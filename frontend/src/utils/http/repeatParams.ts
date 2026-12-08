import type { CustomParamsSerializer } from "axios";
import { stringify } from "qs";

/**
 * 请求级参数序列化：数组按**重复参数**展开（`strategy=a&strategy=b`）。
 *
 * WHY 单独成文件
 *     全局 `paramsSerializer`（`src/utils/http/index.ts`）用的是 `qs` 默认的
 *     `arrayFormat: 'indices'`，数组会序列化成 `strategy[0]=a&strategy[1]=b`；
 *     而后端读的是 `request.args.getlist('strategy')` ⇒ **一个都收不到，且不报错**
 *     （筛了等于没筛）。需要「重复参数」的调用点按请求覆盖即可，**不要改全局配置**：
 *     其它调用依赖现有形态，改全局是一次范围不明的行为变更。
 *
 * WHY 不放 `utils/http/index.ts`
 *     那个模块为了带 token 会构造 Supabase 客户端，单测里导入它会因为缺少
 *     `VITE_SUPABASE_*` 环境变量直接抛错。序列化逻辑本身零依赖，独立成文件才能被单测覆盖。
 */
export const REPEAT_ARRAY_SERIALIZER = {
  serialize: ((params: Record<string, unknown>): string =>
    stringify(params, { arrayFormat: "repeat" })) as CustomParamsSerializer
};
