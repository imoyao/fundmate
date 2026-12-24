# -*- coding: utf-8 -*-
"""探市「大类资产观察」的 20 个品种配置（#3817 从 `market_service` 下沉）。

为什么独立成文件：这张表是**纯配置**，却让 `market_service` 长期贴着体量闸门
（`scripts/guard_service_size.py` 只减不增），每次补一个品种都要挤别处的行数。
下沉后 market_service 只留取数/计算逻辑，本文件按「加一行配置」演进。

字段约定：
- category：6 大分组（A股 / 港股 / 海外 / 债券 / 商品 / 汇率）
- source：`akshare` 函数名 / `tencent_direct`（A 股宽基腾讯直连）/ `eastmoney_direct`（东财日线）
- args：传给该取数入口的位置参数（akshare 函数参数 / 腾讯码 / 东财 secid）
- position_basis：相对位置口径（价格分位 / 收益率分位）
- caliber：口径提示（商品含夜盘 / 汇率口径等），前端 tooltip 展示
- available=False：软占位资产（缺源），reason 说明原因

⚠️ reason / caliber / notes 是**直接展示给用户**的文案（探市资产卡下的小字、口径提示、
全局口径备注），这里只能写人话：不出现通道名、akshare 函数名、异常原文、「软占位」
「降级」「无稳定日频源」「按决策」等内部黑话，也不承诺排期。技术细节一律留在条目上方的
注释里给开发看。
"""

from typing import Any, Dict, List

# ─────────────────────────── 20 资产配置 ───────────────────────────
ASSET_CONFIG: List[Dict[str, Any]] = [
    # ───────── A股 ─────────
    # 3 只宽基现拉走腾讯直连（source=tencent_direct，#1829）：与 index_daily 落库
    # （#870/#275/#1825）同源同口径，消除两源分差（2026-09-30 沪深300 新浪 4357.6155
    # vs 腾讯 4357.620）；fallback_source 是腾讯失败时的新浪回退，双失败由调用方降级。
    {
        'key': 'sh000001',
        'name': '上证指数',
        'category': 'A股',
        'source': 'tencent_direct',
        'fallback_source': 'stock_zh_index_daily',
        'args': ('sh000001',),
        'position_basis': '价格分位',
        'position_window': 500,
    },
    {
        'key': 'sh000300',
        'name': '沪深300',
        'category': 'A股',
        'source': 'tencent_direct',
        'fallback_source': 'stock_zh_index_daily',
        'args': ('sh000300',),
        'position_basis': '价格分位',
        'position_window': 500,
    },
    {
        'key': 'sh000905',
        'name': '中证500',
        'category': 'A股',
        'source': 'tencent_direct',
        'fallback_source': 'stock_zh_index_daily',
        'args': ('sh000905',),
        'position_basis': '价格分位',
        'position_window': 500,
    },
    {
        # 2026-12-21 起改走**中证官网**（#3817）：akshare 的新浪通道不认中证专属码，
        # 腾讯也没有 `sh932000`；中证官网 `index-perf` 实测可取全历史（2026-12-21：3154 行）。
        # 走 `direct_feeds.fetch_daily_csindex`，与指数详情页同源同口径。
        'key': 'sh932000',
        'name': '中证2000',
        'category': 'A股',
        'source': 'csindex_direct',
        'args': ('932000',),
        'position_basis': '价格分位',
        'position_window': 500,
    },
    # ───────── 港股 ─────────
    {
        'key': 'HSI',
        'name': '恒生指数',
        'category': '港股',
        'source': 'stock_hk_index_daily_sina',
        'args': ('HSI',),
        'position_basis': '价格分位',
        'position_window': 500,
    },
    {
        'key': 'HSTECH',
        'name': '恒生科技',
        'category': '港股',
        'source': 'stock_hk_index_daily_sina',
        'args': ('HSTECH',),
        'position_basis': '价格分位',
        'position_window': 500,
    },
    # ───────── 海外 ─────────
    # 4 个境外指数（日经 / 富时 / DAX / CAC）2026-12-21 起改走东财日线（#3817）：
    # akshare 的 `index_us_stock_sina` 只覆盖美股（`.N225` / `.FTSE` / `.GDAXI` / `.FCHI`
    # 一律抛 list index out of range），东财 `100.xxx` 通道实测四个都能取到日线。
    {
        'key': '.INX',
        'name': '标普500',
        'category': '海外',
        'source': 'index_us_stock_sina',
        'args': ('.INX',),
        'position_basis': '价格分位',
        'position_window': 500,
    },
    {
        'key': '.IXIC',
        'name': '纳斯达克',
        'category': '海外',
        'source': 'index_us_stock_sina',
        'args': ('.IXIC',),
        'position_basis': '价格分位',
        'position_window': 500,
        'caliber': '纳指综合（.IXIC）',
    },
    {
        'key': '.N225',
        'name': '日经225',
        'category': '海外',
        'source': 'eastmoney_direct',
        'args': ('100.N225',),
        'position_basis': '价格分位',
        'position_window': 500,
    },
    {
        'key': '.FTSE',
        'name': '富时100',
        'category': '海外',
        'source': 'eastmoney_direct',
        'args': ('100.FTSE',),
        'position_basis': '价格分位',
        'position_window': 500,
    },
    {
        'key': '.GDAXI',
        'name': '德国DAX',
        'category': '海外',
        'source': 'eastmoney_direct',
        'args': ('100.GDAXI',),
        'position_basis': '价格分位',
        'position_window': 500,
    },
    {
        'key': '.FCHI',
        'name': '法国CAC40',
        'category': '海外',
        'source': 'eastmoney_direct',
        'args': ('100.FCHI',),
        'position_basis': '价格分位',
        'position_window': 500,
    },
    # ───────── 债券（价格轨：ETF；收益率轨单独取 bond_zh_us_rate）─────────
    {
        'key': 'sh511010',
        'name': '国债ETF',
        'category': '债券',
        'source': 'fund_etf_hist_sina',
        'args': ('sh511010',),
        'track': 'price',
        'position_basis': '价格分位',
        'position_window': 500,
    },
    {
        'key': 'TLT',
        'name': '美债ETF',
        'category': '债券',
        'source': 'stock_us_daily',
        'args': ('TLT', ''),
        'track': 'price',
        'position_basis': '价格分位',
        'position_window': 500,
    },
    # ───────── 商品（国内口径 · 含夜盘）─────────
    {
        'key': 'AU0',
        'name': '黄金',
        'category': '商品',
        'source': 'futures_main_sina',
        'args': ('AU0',),
        'caliber': '国内口径·含夜盘',
        'position_basis': '价格分位',
        'position_window': 500,
    },
    {
        'key': 'AG0',
        'name': '白银',
        'category': '商品',
        'source': 'futures_main_sina',
        'args': ('AG0',),
        'caliber': '国内口径·含夜盘',
        'position_basis': '价格分位',
        'position_window': 500,
    },
    {
        'key': 'SC0',
        'name': '原油',
        'category': '商品',
        'source': 'futures_main_sina',
        'args': ('SC0',),
        'caliber': '国内口径·含夜盘',
        'position_basis': '价格分位',
        'position_window': 500,
    },
    {
        # 仍不可得（2026-12-21 复核，内部留档）：东财 `100.BTC` / `100.BTCUSD` 直接断连；
        # akshare 只有 crypto_js_spot 实时快照（无日线），按 #1436 决策软占位。
        'key': 'BTC',
        'name': '比特币',
        'category': '商品',
        'available': False,
        'reason': '暂时取不到行情，先留个位置',
    },
    # ───────── 汇率 ─────────
    {
        # 仍走 akshare 中行牌价（#3817 复核后决定不换）：东财 `100.UDI` / `133.USDCNH`
        # 口径更准（真 DXY / 真离岸），但 `push2his` 对突发请求会直接掐连接且是 IP 级、
        # 分钟级以上的封禁（同日实测：连打几十次后同一 secid 从可取变成一律断连）。
        # 汇率卡现在**能用**，为了「更准的口径」把它换到一条会抖的通道上不划算——
        # 宁可保留口径提示，也不让两张能用的卡变成占位。境外指数没有替代源，才必须换。
        'key': 'USD_INDEX',
        'name': '美元指数',
        'category': '汇率',
        'source': 'currency_boc_sina',
        'args': ('美元',),
        'caliber': '中行牌价，不是标准美元指数',
        'position_basis': '价格分位',
        'position_window': 500,
    },
    {
        # 同上（#3817）：离岸价取不到，展示的是中行在岸牌价，caliber 如实标注。
        'key': 'USDCNH',
        'name': '离岸人民币',
        'category': '汇率',
        'source': 'currency_boc_sina',
        'args': ('美元',),
        'caliber': '离岸价取不到，展示的是中行在岸牌价',
        'position_basis': '价格分位',
        'position_window': 500,
    },
]


# ── overview 的固定文案 ──
# 实时取数路径与「读库组装」路径（market_overview_read）共用，避免两处维护导致文案漂移。
AS_OF_NOTE = '数据截止：A股 15:00 / 港股 16:00 / 美股 05:00，商品 08:00（均为北京时间）'
OVERVIEW_NOTES = [
    '黄金、白银、原油看的是国内口径，和海外同类产品的涨跌偶尔会不一致。',
    '离岸人民币暂时取不到，先用中行在岸牌价代替，和离岸价会有一点差价。',
    # 比特币那条的「无稳定日频源/按决策软占位」是内部黑话，且已由资产卡上的 reason
    # 说明（同一份文案不重复两遍），故不再列入全局备注。
    '⚡ 标了闪电的是当日波动偏大的资产：涨跌明显超出近期常态，或单日超过 3%。这只是提醒你多看一眼，不构成买卖建议。',
]
