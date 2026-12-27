// src/constants/errorCodes.ts
/**
 * 后端业务错误码（与 `backend/app/core/exceptions.py::ErrorCode` 对齐）。
 *
 * 只登记**前端需要按码分支**的少数几个；不复制整张表——表一长就没人核对，
 * 反而会与后端漂移。新增前先问：前端真的要靠它分支吗？
 */

/**
 * `PRO_NOT_ENTITLED`（#2324）：家庭未开通该 Pro 功能（HTTP 403）。
 *
 * 为什么必须与通用 403 分开：403 在本仓还承载「viewer 只读」等语义，
 * 前端只凭状态码会把「该开通 Pro」误判成「没有权限做这件事」，
 * 或者反过来把权限问题说成故障。
 */
export const PRO_NOT_ENTITLED_CODE = 1007;

/**
 * `USAGE_LIMIT_EXCEEDED`（#4038）：家庭本月「N 个经理/月」配额已用完（HTTP 429）。
 *
 * 与 `PRO_NOT_ENTITLED` 分开：前者是「已开通但本月额度用完，下月恢复」，
 * 后者是「还没开通」，转化文案不同，不能混成同一句「稍后再试」。
 */
export const USAGE_LIMIT_EXCEEDED_CODE = 3004;
