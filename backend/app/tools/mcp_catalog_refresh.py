# -*- coding: utf-8 -*-
"""MCP 工具采样目录手动刷新（B2，2026-12-10）。

## 为什么要有它

agent MCP 工具桥（``services/ai_recognizer/tools_mcp.py``）的真源是
``mcp_provider_tools`` 采样表，表内容只在两个时机更新：用户在连接页点校验、
每日调度的刷新 cron（``SCHEDULER_MCP_CATALOG_*``）。但部署后立刻想要工具面生效
（不等明天 8:40）、或调度被关掉时，需要一条手动通道——就是本命令。

与 ``pdm run mcp-probe`` 同款只读纪律：只做 ``tools/list`` 采样对齐，不调用任何
数据工具；凭据缺失的域按 skip 跳过并在输出里如实标注，不算失败。

## 用法

```powershell
# 全部登记域（qieman + wind_stock/wind_fund/wind_index）
python -m app.tools.mcp_catalog_refresh

# 只刷一个域
python -m app.tools.mcp_catalog_refresh --provider wind_stock
```

退出码：0 = 所有域 synced/skipped（无 error）；1 = 至少一个域 error（结论有效，可重试）。
"""

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(dotenv_path=BACKEND_DIR / '.env')


def main() -> int:
    parser = argparse.ArgumentParser(prog='mcp-catalog-refresh', description='手动刷新 MCP 工具采样目录')
    parser.add_argument('--provider', action='append', help='只刷新指定域（可重复）；缺省刷全部登记域')
    args = parser.parse_args()

    from app.services.mcp.connection_check import CATALOG_REFRESH_PROVIDERS, refresh_catalog

    names = tuple(args.provider) if args.provider else tuple(CATALOG_REFRESH_PROVIDERS)
    unknown = [n for n in names if n not in CATALOG_REFRESH_PROVIDERS]
    for name in unknown:
        print(f'[ERROR] {name}: 未登记刷新范围（可用：{", ".join(CATALOG_REFRESH_PROVIDERS)}）')

    valid = tuple(n for n in names if n in CATALOG_REFRESH_PROVIDERS)
    results = refresh_catalog(valid) if valid else {}
    has_error = bool(unknown)
    for name, outcome in results.items():
        if 'synced' in outcome:
            print(f'[OK] {name}: 采样 {outcome["synced"]} 个工具')
        elif 'skipped' in outcome:
            print(f'[SKIP] {name}: {outcome["skipped"]}')
        else:
            print(f'[ERROR] {name}: {outcome.get("error", "未知错误")}')
            has_error = True
    return 1 if has_error else 0


if __name__ == '__main__':
    sys.exit(main())
