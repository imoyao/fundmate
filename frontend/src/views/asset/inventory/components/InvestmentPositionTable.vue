<template>
  <CardBlock class="flex flex-col">
    <!-- #3857：加载失败给错误态与重试，不静默成空表（空表会被读成「无持仓」） -->
    <ErrorState
      v-if="error"
      kind="error"
      message="持仓明细加载失败"
      hint="请检查网络后重试"
      @retry="emit('retry')"
    />
    <template v-else>
      <el-table
        v-loading="loading"
        height="400"
        :data="positions"
        style="width: 100%"
        :header-cell-style="INVENTORY_TABLE_HEADER_STYLE"
        :cell-style="INVENTORY_TABLE_CELL_STYLE"
      >
        <!-- 列宽：非固定列一律 `min-width`（#1421 口径）。EP 只把「不带数字 width」的列
           纳入容器余量分配，本表此前除产品信息外全是固定宽 ⇒ 宽屏下余量**全部**灌给
           第一列（1440 视口实测 376/1036 = 36%，右侧大片空白），同时 120px 的「归属账户」
           被挤到折行。改为全员 min-width 后余量按比例分摊，首列不再独吃。 -->
        <el-table-column label="产品信息" min-width="240" show-overflow-tooltip>
          <template #default="{ row }">
            <!-- 市场徽标（源 CNB #1684 四轮）：全面盘点持仓跨市场混排 ⇒ 判据成立。
               Position.market 是契约市场（CN_A 不推向交易所）⇒ 主要靠 symbol 前缀判 -->
            <ProductDisplay
              :name="row.name"
              :symbol="row.symbol"
              :type-label="row.type_label"
              :badge="
                marketBadgeOf({
                  symbol: row.symbol,
                  market: row.market,
                  asset_type: row.type
                })
              "
            />
          </template>
        </el-table-column>
        <el-table-column prop="account_name" label="归属账户" min-width="140" />
        <!-- 所属组合（D20 二期 UI）：账户维度与组合维度是正交两轴，故与「归属账户」并列而非合并。
           单元格自带改派浮层，归属解析由页面数据层注入——表格不实现「显式压过继承」的推导，
           那是服务端口径（portfolio_service.portfolio_position_conditions）的投影。 -->
        <el-table-column label="所属组合" min-width="180">
          <template #default="{ row }">
            <PortfolioAssignCell
              :row="row as Position"
              :portfolios="portfolios"
              :mode="resolvePortfolio(row as Position).mode"
              :label-text="resolvePortfolio(row as Position).labelText"
              @select="
                portfolioId => emit('reassign', row as Position, portfolioId)
              "
            />
          </template>
        </el-table-column>
        <el-table-column label="市值" min-width="130" align="right">
          <template #default="{ row }">
            <MoneyDisplay
              :value="marketValue(row as Position)"
              :show-sign="false"
              size="sm"
            />
          </template>
        </el-table-column>
        <!-- 盈亏双线（#1104）：主行＝已确认（T-1 净值 / 收盘价口径，后端权威值），
           副行＝当日预估（前端实时链路，带「估」标记）。两行同显见 PnlDualLine 头注释。 -->
        <el-table-column label="盈亏" min-width="170" align="right">
          <template #default="{ row }">
            <PnlDualLine
              :confirmed="confirmedPnl(row as Position)"
              :estimated="valuation.estimatedPnl(row as Position)"
              :hint="valuation.estimateHint(row as Position)"
              :price-date="(row as Position).price_date"
              :settled-today="(row as Position).settled_today"
            />
          </template>
        </el-table-column>
        <!-- 「问这个」（#1764）：行末入口按 design.md 行内操作规范默认隐藏，
           行 hover 200ms 淡入、键盘 focus 可达；manual 代码无标的语义，不出口 -->
        <el-table-column
          label="操作"
          width="60"
          align="center"
          class-name="ask-actions-col"
        >
          <template #default="{ row }">
            <el-tooltip content="问这个" placement="top">
              <el-button
                v-if="row.symbol && row.symbol !== 'manual'"
                circle
                size="small"
                class="ask-btn"
                :aria-label="`问这个：${row.name}`"
                @click.stop="emit('ask', row as Position)"
              >
                <el-icon><ChatDotSquare /></el-icon>
              </el-button>
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>

      <div class="flex justify-end mt-4">
        <el-pagination
          :current-page="page"
          :page-size="INVESTMENT_PAGE_SIZE"
          :total="total"
          layout="prev, pager, next"
          small
          @current-change="emit('update:page', $event)"
        />
      </div>
    </template>
  </CardBlock>
</template>

<script setup lang="ts">
/**
 * 投资理财 · 持仓明细表（后端分页）。
 *
 * 自 `views/asset/inventory/index.vue` 拆出（#955）。纯展示 + 翻页事件，
 * 数据由页面数据层提供（`useInventoryData`），本组件不发请求。
 *
 * #1501：外层卡片容器收敛为 `CardBlock`，表格视觉基线（边框 / hover / 行高）
 * 一律走 `src/style/el-table.css`，本组件不再写 `:deep(.el-table ...)`。
 *
 * #1104：盈亏列改为「已确认 / 预估」双线（`PnlDualLine`）。估值实例由页面注入
 * （`valuation` prop，与自选页注入 `realtime` 同模式），本组件仍不持业务状态。
 *
 * D20 二期 UI：新增「所属组合」列（`PortfolioAssignCell`），显示归属方式并提供改派入口。
 * 该列的**归属解析与提交都在页面数据层**（`useInventoryData.resolvePortfolioOf` /
 * `reassignPosition`）——本组件只接收 `resolvePortfolio` 回调和 `portfolios` 选项，
 * 再把用户选择以 `reassign` 事件抛回，仍未破坏「不发请求、不持业务状态」的原有边界。
 */
import type { Position } from "@/api/types";
import type { PortfolioItem } from "@/api/portfolio";
import { ChatDotSquare } from "@element-plus/icons-vue";
import CardBlock from "@/components/CardBlock/index.vue";
import ErrorState from "@/components/ErrorState/index.vue";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import { marketBadgeOf } from "@/utils/marketBadge";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import PnlDualLine from "@/components/PnlDualLine/index.vue";
import PortfolioAssignCell from "./PortfolioAssignCell.vue";
import type { PortfolioAssignment } from "../portfolioAssignModel";
import {
  confirmedPnl,
  type PositionValuation
} from "@/composables/usePositionValuation";
import {
  INVESTMENT_PAGE_SIZE,
  INVENTORY_TABLE_CELL_STYLE,
  INVENTORY_TABLE_HEADER_STYLE
} from "../constants";

defineProps<{
  /** 当前页持仓明细 */
  positions: Position[];
  /** 总条数（分页器用） */
  total: number;
  /** 表格 loading */
  loading: boolean;
  /** 加载失败（#3857）：置位时整表换成错误态 + 重试，不渲染空表 */
  error?: boolean;
  /** 当前页码 */
  page: number;
  /** 盈亏双线的估值接线（页面注入；组件不取数） */
  valuation: PositionValuation;
  /** 可改派的目标组合（「所属组合」列浮层选项） */
  portfolios: PortfolioItem[];
  /**
   * 归属解析（页面数据层注入，D20 继承语义的唯一前端实现）。
   * 表格与单元格都不自行推导——复制一份「显式压过继承」的规则必然与服务端漂移。
   *
   * 返回类型直接引用 `portfolioAssignModel.PortfolioAssignment`（而不是在props里
   * 再抄一遍 mode 的字面量联合）：D20 二期开口项 4 新增 `excluded` 时，抄一份的写法
   * 会让表格与纯函数各说一套，且 TS 不会报错——只会渲染成「有归属」的样子。
   */
  resolvePortfolio: (row: Position) => PortfolioAssignment;
}>();

const emit = defineEmits<{
  "update:page": [page: number];
  /** 「问这个」（#1764）：携带该行上下文跳账本精灵页（纯展示组件不持路由） */
  ask: [row: Position];
  /** 改派组合（D20 二期 UI）：`portfolioId = null` 表示退回账户默认组合 */
  reassign: [row: Position, portfolioId: number | null];
  /** 加载失败后点「重试」（#3857）：页面重新拉当前页 */
  retry: [];
}>();

/**
 * 市值：优先后端 `market_value`，缺失时用「数量 × 现价」回退。
 *
 * 后端分页路径（`GET /api/positions/`）实测不产出 `market_value`（见 `api/types.d.ts`
 * 的 Position 注释），缺回退会让整列恒显示 `--`；而该列口径与盈亏主行同源
 * （都用 `current_price`），回退值与右列的已确认盈亏自洽，不会出现「市值有值、盈亏为 0」
 * 自相矛盾的行。
 */
function marketValue(row: Position): number | null {
  if (row.market_value != null) return row.market_value;
  const quantity = Number(row.quantity ?? 0);
  const current = Number(row.current_price ?? 0);
  if (!(quantity > 0) || !(current > 0)) return null;
  return quantity * current;
}
</script>

<style lang="scss" scoped>
/* 「问这个」行内入口（#1764）：按 design.md 行内操作规范——默认隐藏，
   行 hover 经 200ms ease-out 淡入；键盘 focus 同样必须显形（验收「键盘可达」）。
   基态隐藏必须配双兜底（scripts/guard_a11y_interaction.py 阻断）：
   键盘走 :focus-within 显形；触屏没有 hover 概念，@media (hover: none) 下常驻可见 */
:deep(.ask-actions-col .ask-btn) {
  opacity: 0;
  transition: opacity 200ms ease-out;
}

:deep(.el-table__row:hover .ask-actions-col .ask-btn),
:deep(.ask-actions-col .ask-btn:focus),
:deep(.el-table__row:focus-within .ask-actions-col .ask-btn) {
  opacity: 1;
}

@media (hover: none) {
  :deep(.ask-actions-col .ask-btn) {
    opacity: 1;
  }
}
</style>
