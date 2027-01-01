# -*- coding: utf-8 -*-
"""手动记账入参归一：`POST /api/positions/` 与其预演 `/api/positions/preview/` 共用。

## 为什么单开一个模块，而不是留在 `positions/views.py`

这两件事都属于「写路径的前置判定」，不属于 HTTP 编排——视图层边界由
`scripts/check_view_thickness.py` 冻结（#1606，`views.py` 只减不增），
而它们**预览与提交必须同口径**：

1. **`op_type` 白名单**：不在名单里的操作类型要能被视图 abort 成 400，
   否则会被 `except Exception` 兜底成 500（前端只看到「服务器内部错误」）。
2. **货基类型归一**（#863 P0-3）：代码是货基却标成 `fund` 时自动改判 `money_fund`。
   预览若跳过这一步，返回的 `asset_type` / 份额口径会与真正落库的那笔不一致
   （货基按 balance 计价），用户就会在预览里看到一套、落库后看到另一套。

放在 `position_write_support.py` 也不合适：那个模块是 2337 行 `position_service`
拆分出来的**写路径原语**，体量已冻结（`guard_service_size.py`，365 行只减不增）。
"""

from __future__ import annotations

from loguru import logger

#: 手动记账支持的操作类型。
#: `bond_redeem`（#2832）＝债券到期兑付 / 强赎：扣份额，但金额口径是「到账净额」，
#: 不能用「价格 × 数量」。
KNOWN_OP_TYPES = frozenset(
    {
        'buy',
        'deposit',
        'sell',
        'withdraw',
        'dividend',
        'dividend_reinvest',
        'split',
        'bond_redeem',
        # M29/P3：手动记账新增操作（配股缴款 / 新股中签缴款 / 红利税补扣）
        'stock_rights',
        'stock_ipo_allot',
        'dividend_tax',
    }
)


def normalize_money_fund_type(data: dict, op_type: str) -> None:
    """货基代码被误标普通 fund 时，就地改判为 `money_fund`（#863 P0-3）。

    前端 `resolveFundAssetType` 已做兜底，这里再拦一次是为了「绕过前端直连 API」的
    脏数据（脚本 / 导入器 / 老客户端）。判定只对「买入 / 存入」的 `fund` 生效，
    且**失败不阻断**：market 域名录不可达时保留原类型，宁可记成普通基金，也不要因为
    一次查询异常拒绝记账。
    """
    if op_type not in ('buy', 'deposit') or data.get('asset_type') != 'fund' or not data.get('symbol'):
        return
    try:
        from app.services.fund.fund_utils import is_money_fund_symbol

        if is_money_fund_symbol(str(data['symbol'])):
            logger.info('货基 type 归一：symbol=%s asset_type fund -> money_fund', data['symbol'])
            data['asset_type'] = 'money_fund'
    except Exception:
        logger.warning('货基 type 归一查询失败（market 名录不可达），保留原类型', exc_info=True)


__all__: list[str] = ['KNOWN_OP_TYPES', 'normalize_money_fund_type']
