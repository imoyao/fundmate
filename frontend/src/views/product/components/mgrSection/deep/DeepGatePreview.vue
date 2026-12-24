<script setup lang="ts">
/**
 * 未开通 Pro 家庭的「缩略引导」（#4038）。
 *
 * ## 为什么不是一段纯文字墙
 *
 * 入口可见、首屏给缩略、下面是怎么算的说明——是「经理深度分析」最初约定的转化形态。
 * 纯文字 gate 让用户无从判断这块到底值不值得开通；缩略把「能拿到什么」摆到眼前，
 * 同时**绝不泄露真实数值**：结论带与示意图都是模糊/示意占位，仅表达结构与口径。
 *
 * ## 三条边界（不把免费层变成全量可见）
 *
 * 1. 结论带 `filter: blur` + `aria-hidden`：模糊不可读，也不进读屏；
 * 2. 示意图是纯装饰 SVG（象限网格 + 占位点），**不带任何真实数据**，显式标「示意图」；
 * 3. 口径说明讲「怎么算、按什么配额」，不出现任何具体经理的 α / β / 回撤数值，
 *    也不出现买卖动作词（沿用 `DeepConclusion` 的跟踪强度词表）。
 */
</script>

<template>
  <div class="dgate">
    <p class="dgate__title">深度分析是付费功能</p>
    <p class="dgate__lead">
      开通后可查看这位经理的完整拆解。下面是结论带与图表的**缩略示意**，以及每一块的计算口径。
    </p>

    <!-- 结论带缩略：模糊占位 + 遮罩，首屏可见但不可读 -->
    <div class="dgate__preview" aria-hidden="true">
      <div class="dgate__conclusion dgate__blur">
        <span class="dgate__bar dgate__bar--title" />
        <span class="dgate__bar dgate__bar--wide" />
        <span class="dgate__bar dgate__bar--mid" />
        <span class="dgate__bar dgate__bar--narrow" />
      </div>
      <div class="dgate__charts dgate__blur">
        <span class="dgate__tile" />
        <span class="dgate__tile" />
        <span class="dgate__tile" />
      </div>
      <span class="dgate__lock">开通后可见</span>
    </div>

    <!-- 示意图：纯装饰象限网格，不含真实数据 -->
    <figure class="dgate__figure" aria-hidden="true">
      <svg class="dgate__svg" viewBox="0 0 200 120" role="presentation">
        <rect
          x="1"
          y="1"
          width="198"
          height="118"
          rx="6"
          class="dgate__frame"
        />
        <line x1="100" y1="8" x2="100" y2="112" class="dgate__axis" />
        <line x1="8" y1="60" x2="192" y2="60" class="dgate__axis" />
        <circle cx="64" cy="36" r="5" class="dgate__dot" />
        <circle cx="132" cy="44" r="5" class="dgate__dot" />
        <circle cx="78" cy="88" r="5" class="dgate__dot" />
        <circle cx="146" cy="82" r="5" class="dgate__dot" />
      </svg>
      <figcaption class="dgate__caption">
        风格象限 · 示意图（非真实数据）
      </figcaption>
    </figure>

    <div class="dgate__caliber">
      <p class="dgate__caliber-title">怎么算的（开通后可见全部数值）</p>
      <ul class="dgate__caliber-list">
        <li>市值档：前十大持仓含权占比推定，也可人工认定，两者分开标注。</li>
        <li>
          超额归因：近 3 年净值与四条指数腿做三因子回归，拆出 α 与风格暴露。
        </li>
        <li>风格象限：按自然月统计「市场 × 风格 × 市值」各格超额与胜率。</li>
        <li>
          同质度与回撤：在管基金两两相关、历史深跌后的再跌幅度与修复时长。
        </li>
      </ul>
      <p class="dgate__quota">
        配额口径：按「每月 N
        个经理」计，同一经理命中缓存重复查看不扣额，只有首次分析才计入。
      </p>
    </div>
  </div>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.dgate {
  padding: var(--space-4);
  background: var(--brand-100);
  border-radius: var(--radius-md);
}

.dgate__title {
  margin: 0 0 var(--space-1);
  font-size: var(--text-label);
  color: var(--text-primary);
}

.dgate__lead {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dgate__preview {
  position: relative;
  padding: var(--space-3);
  margin-top: var(--space-3);
  overflow: hidden;
  background: var(--bg-card, var(--bg-subtle));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dgate__blur {
  user-select: none;
  filter: blur(4px);
}

.dgate__conclusion {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.dgate__bar {
  display: block;
  height: 10px;
  background: var(--border-light);
  border-radius: var(--radius-pill);
}

.dgate__bar--title {
  width: 38%;
  height: 14px;
}

.dgate__bar--wide {
  width: 92%;
}

.dgate__bar--mid {
  width: 74%;
}

.dgate__bar--narrow {
  width: 56%;
}

.dgate__charts {
  display: flex;
  gap: var(--space-2);
  margin-top: var(--space-3);
}

.dgate__tile {
  flex: 1;
  height: 54px;
  background: var(--border-light);
  border-radius: var(--radius-sm);
}

.dgate__lock {
  position: absolute;
  top: 50%;
  left: 50%;
  padding: var(--space-1) var(--space-3);
  font-size: var(--text-small);
  color: var(--text-primary);
  white-space: nowrap;
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-pill);
  transform: translate(-50%, -50%);
}

.dgate__figure {
  margin: var(--space-3) 0 0;
}

.dgate__svg {
  display: block;
  width: 200px;
  max-width: 100%;
  height: auto;
}

.dgate__frame,
.dgate__axis,
.dgate__dot {
  fill: none;
  stroke: var(--border-light);
}

.dgate__dot {
  fill: var(--brand-ink);
  stroke: none;
}

.dgate__caption {
  margin-top: var(--space-1);
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dgate__caliber {
  margin-top: var(--space-3);
}

.dgate__caliber-title {
  margin: 0 0 var(--space-1);
  font-size: var(--text-small);
  color: var(--text-primary);
}

.dgate__caliber-list {
  padding-left: var(--space-4);
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dgate__caliber-list li {
  margin-bottom: var(--space-1);
}

.dgate__quota {
  margin: var(--space-2) 0 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}
</style>
