import { errorMessageOf, errorStatusOf } from "@/utils/errorMessage";
import { ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { createPosition } from "@/api/positions";
import {
  duplicateSellMessage,
  findDuplicateSell,
  type DuplicateSellHit
} from "@/composables/useDuplicateSellGuard";
import type { PositionCreate } from "@/api/types";
import { venueOfAssetType } from "@/constants/market";
import { genIdempotencyKey } from "@/utils/idempotency";
import { emitter } from "@/utils/mitt";

/**
 * 统一提交层（issue #933）：手动记账 / 资产简记等所有持仓写入口的唯一通道。
 *
 * 为什么收敛：此前 BuyForm / SellForm 各自直写 createPosition，错误信封解析、
 * 双击防抖、成功后刷新广播等业务规则散落两份且行为漂移（SellForm 的 catch
 * 是空的，错误被静默吞掉）。收敛后表单组件只负责校验与组装 body，
 * 写入规则单点维护；后续接入 ImportOrchestrator（#1020 去重作用域降级）
 * 也只需改本层。
 *
 * 职责：
 * - submitting 防抖：同一时刻只允许一个在途写入；
 * - 后端错误信封解析：422 字段级明细转可读文案（原 BuyForm 逻辑上移）；
 * - 成功提示 + refresh-ledger-data 广播（原各页面散落的刷新逻辑收口）。
 */
export function usePositionSubmit() {
  const submitting = ref(false);
  // 幂等键：每次「提交意图」固定一个 UUID，随请求落到后端的 import_hash 字段。
  // 服务端 UNIQUE(ledger_id, import_hash) 据此拦截「网络超时后客户端重发」造成的重复写入（issue #933 衍生）。
  // - 成功后才清空，下一次真实的记账会生成新键；
  // - 同一种意图失败重试时复用同一键 → 命中唯一约束被友好拦截，而非产生重复流水。
  const idempotencyKey = ref<string>("");

  // 键生成本身收口在 `@/utils/idempotency`（#980：转换提交曾有一份逐字相同的实现，
  // 两份一旦漂移，服务端的 UNIQUE(ledger_id, import_hash) 拦截行为会按入口分裂）

  /** 后端错误 → 可读文案（422 携带字段级明细时逐项拼接） */
  function parseSubmitError(e: unknown): string {
    let msg = errorMessageOf(e) || "记账失败，请重试";
    if (errorStatusOf(e) === 422) {
      const detail: unknown = errorMessageOf(e);
      if (detail) {
        if (typeof detail === "object") {
          const errors = Object.entries(detail as Record<string, unknown>)
            .map(
              ([field, errs]) =>
                `${field}: ${Array.isArray(errs) ? errs.join(", ") : String(errs)}`
            )
            .join("; ");
          msg = `数据错误 (422): ${errors}`;
        } else if (typeof detail === "string") {
          msg = `数据错误 (422): ${detail}`;
        }
      }
    }
    return msg;
  }

  /**
   * 提交持仓写操作（buy/sell/dividend/deposit/withdraw 统一入口）。
   * @returns 是否成功（失败已在本层完成错误提示，调用方无需重复弹错）
   */
  async function submitPosition(body: PositionCreate): Promise<boolean> {
    if (submitting.value) return false;
    submitting.value = true;
    try {
      // 每个独立的提交意图复用同一幂等键；失败时不清空 → 重发命中唯一约束被拦截，
      // 避免网络抖动下「已写入却重发」产生重复流水。
      if (!idempotencyKey.value) {
        idempotencyKey.value = genIdempotencyKey();
      }
      // 卖出防呆：提交前查库，疑似同笔（账本+标的+类型+归属日+数量，不比手填价格）
      // 先让用户确认。查库失败不拦记账——这是软提示而非硬闸门，拦住等于替用户删账。
      if (body.op_type === "sell") {
        let hit: DuplicateSellHit | null = null;
        try {
          hit = await findDuplicateSell(body);
        } catch {
          hit = null;
        }
        if (hit) {
          const ok = await ElMessageBox.confirm(
            duplicateSellMessage(hit),
            "重复卖出确认",
            {
              confirmButtonText: "继续记录",
              cancelButtonText: "取消",
              type: "warning",
              distinguishCancelAndClose: true
            }
          )
            .then(() => true)
            .catch(() => false);
          if (!ok) return false;
        }
      }
      // venue 显式入参（#1662）：本层是全部持仓写入口的唯一通道，在此统一补齐。
      // 后端据此把 symbol 归一到该场所的唯一形态（场内带 SH/SZ 前缀 / 场外裸 6 位码），
      // 避免「同一只场外基金并存 SZ004369 与 004369 两行」（positions 唯一约束是字面量，拦不住）。
      await createPosition({
        ...body,
        venue: body.venue || venueOfAssetType(body.type),
        import_hash: idempotencyKey.value
      });
      // #3871：成功提示带对象（标的），不再只说「记账成功」
      ElMessage.success(
        body.symbol ? `已记账「${body.symbol}」，持仓已更新` : "记账成功"
      );
      emitter.emit("refresh-ledger-data");
      idempotencyKey.value = "";
      return true;
    } catch (e) {
      ElMessage.error(parseSubmitError(e));
      return false;
    } finally {
      submitting.value = false;
    }
  }

  return { submitting, submitPosition };
}
