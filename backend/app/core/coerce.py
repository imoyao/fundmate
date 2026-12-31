# -*- coding: utf-8 -*-
"""值转换的**唯一入口**：按「缺失给什么」分成四种口径，不再各服务各写一份。

## 为什么单开一个模块

这些函数被写成了 14 份 ``_to_float`` + 6 份 ``_iso``（#3507 后续实测），彼此只在
「拿到 ``None`` / 空串时返回什么」上不同。散在各自服务里时，这种差异靠读实现才能
发现；两张报表一个把空值补 0、一个保持 None，就是「同一笔脏数据算成两个数」的来源。

**四种口径，选错的后果**：

- :func:`iso_or_none` —— ``date``/``datetime`` → ISO 串；空值 ``None``（前端渲染「—」）。
- :func:`to_float_or_none` —— 数值 → ``float``；缺失 / 不可解析 → ``None``。
  用于**缺失就是缺失**的字段（收益率、占比）：补 0 会被读成「确实为 0」。
- :func:`to_float_or_zero` —— 缺失 / 非法 → ``0.0``。用于**没有值就当 0 合理**的字段
  （份额、价格，下游判据是「至少一个为正」）。
- :func:`column_float` —— 表格列值先 ``str()`` 再转；空 / 非数字 → ``None``。
  服务于 Excel / Wind 风格的值域（``Decimal`` / ``numpy`` / 带空格字符串）。

``app.core.utils.to_float`` 仍保留在原处：它是更早的**宽口径**入口（额外吞掉
``'--'`` / ``'N/A'`` 这类脏标记），现有调用方按它写的，不在本模块的收束范围内。
"""

from datetime import date, datetime
from typing import Any, Optional, Union


def iso_or_none(value: Optional[Union[date, datetime]]) -> Optional[str]:
    """``date`` / ``datetime`` → ISO 串；``None`` 原样返回 ``None``。

    空值**不写空串**：``''`` 在前端会渲染成一个空白日期格，``None`` 才触发占位符。

    **不接**三种同名实现（刻意保留）：
    - ``services/mcp/call_log._iso``：naive 墙钟需先 ``as_shanghai``，输出带偏移；
    - ``services/adapters/macro_cache._iso``：输入是 Unix 时间戳、输出到分钟；
    - ``services/dangling/dangling_ref_remediation_service._iso``：非日期类型**原值透传**，
      供后续 ``json.dumps`` 序列化，把字符串变 ``None`` 会丢字段。
    """
    if value is None:
        return None
    return value.isoformat()


def to_float_or_none(value: Any) -> Optional[float]:
    """数值 → ``float``；**缺失保持缺失**：``None`` / 空串 / 不可解析 → ``None``，绝不补 0。

    收束自 ``howbuy_advisor_adapter`` / ``tiantian_advisor_adapter`` / ``advisor_nav`` /
    ``bank_wealth_store`` / ``fund_style_service`` / ``strategy_engine.allocation`` /
    ``watchlist_display`` / ``watchlist_service`` / ``mcp.sync_flow`` 九处 ``_to_float``。
    """
    try:
        if value in (None, ''):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def to_float_or_zero(value: Any) -> float:
    """数值 → ``float``；**缺失 / 非法一律 0.0**（调用方已确定「没有值就当 0」合理）。

    与 :func:`to_float_or_none` 的分界是**下游怎么用这个 0**：份额 / 价格参与数量判定
    （「至少一个为正」才建仓）时缺失即 0 不会误导；收益率 / 占比缺失补 0 会被读成
    「确实为 0」，必须用前者。
    """
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def column_float(value: Any) -> Optional[float]:
    """**表格列值** → ``float``；空 / 非数字返回 ``None``（不写 0，0 会被下游当成真实值）。

    先 ``str()`` 再转：Wind 一类的导出值是 Excel 风格（``Decimal`` / ``numpy`` / 带空格
    的字符串），统一走文本再解析最省事。代价是 ``True`` 会变成 ``'True'`` → 不可解析 →
    ``None``——这正是它没有并入 :func:`to_float_or_none` 的原因（后者对 bool 返回 1.0；
    数值列里真出现 bool 说明源有问题，宁可丢成缺失）。
    """
    text = str(value if value is not None else '').strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None
