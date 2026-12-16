/**
 * 探市概览「国家队ETF」锚点卡的**展示口径纯函数**（2026-12-15 概览 L0 改版）。
 *
 * WHY 独立纯函数：结论行 / 徽章 / 颜色的映射是卡片的全部产品语义，抽出来才能
 * 在不挂载组件（仓库测试栈无 @vue/test-utils）的情况下逐态单测——
 * 异动态 / 无异动 / 空态 / 失败态四种形态的口径钉在这里，
 * NtOverviewCard.vue 只做薄渲染。
 *
 * 口径（docs/design/explore-overview-l0-v2.md §3.2 内容契约）：
 * - 主数值 = top_mover 的 z 值（一位小数，正值显式 +）；
 * - 颜色与徽章色调：红=护盘(buy) / 绿=减持(sell)，对齐红涨绿跌；
 * - 结论行：「沪深300 护盘 z=+3.2」/「无显著异动（|z|<3）」/ 引导语；
 * - top_mover 为 null 或 max_level 为 null（未及异动阈值）都不显示徽章。
 */
import type { NtSignalDirection, NtSignalOverview } from "@/api/ntSignal";

/** 一张卡片的全部展示输出（NtOverviewCard 直接展开渲染） */
export interface NtOverviewCardView {
  /** 主数值文本（z，一位小数带符号）；空态 null → MetricCard 显示 "--" */
  value: string | null;
  valueColor: string;
  /** 徽章档位文本（P1/P2）；空串 = 不渲染徽章 */
  levelLabel: string;
  /** 徽章色调：high(红)=护盘 / low(绿)=减持；空串 = 不指定 */
  levelTone: "low" | "high" | "";
  /** 结论行一句话 */
  conclusion: string;
  /** 无障碍可读名（role=button 的 accessible name） */
  ariaLabel: string;
}

/** 红涨绿跌的**文字级**令牌（light/dark 两主题各自达标对比度，勿用非 ink 变体） */
const RISE_INK = "var(--color-rise-ink)";
const FALL_INK = "var(--color-fall-ink)";

/** z 值文本：保留一位小数，正值显式带 +（护盘方向） */
function formatZ(z: number): string {
  const v = z.toFixed(1);
  return z > 0 ? `+${v}` : v;
}

export function buildNtOverviewCardView(
  data: NtSignalOverview | null,
  failed: boolean
): NtOverviewCardView {
  const top = data?.top_mover ?? null;
  const hasAnomaly = Boolean(top && data?.max_level);

  let valueColor = "";
  let levelLabel = "";
  let levelTone: "low" | "high" | "" = "";
  let value: string | null = null;
  let conclusion: string;

  if (!data) {
    conclusion = failed ? "数据暂不可用，进入档位查看" : "进入档位查看";
  } else if (!hasAnomaly) {
    // top_mover 仍可能有 |z|<3 的数值（展示但不判异动），也可能为 null
    conclusion = "无显著异动（|z|<3）";
    if (top) {
      value = formatZ(top.z);
      valueColor = directionInk(top.direction);
    }
  } else {
    value = formatZ(top!.z);
    valueColor = directionInk(top!.direction);
    const verb = top!.direction === "buy" ? "护盘" : "减持";
    conclusion = `${top!.name} ${verb} z=${formatZ(top!.z)}`;
    levelLabel = data!.max_level!;
    levelTone = top!.direction === "buy" ? "high" : "low";
  }

  return {
    value,
    valueColor,
    levelLabel,
    levelTone,
    conclusion,
    ariaLabel: `国家队ETF：${conclusion}，点击进入国家队ETF档`
  };
}

function directionInk(direction: NtSignalDirection): string {
  return direction === "buy" ? RISE_INK : FALL_INK;
}
