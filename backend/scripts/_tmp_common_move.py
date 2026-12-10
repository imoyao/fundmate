# -*- coding: utf-8 -*-
"""一次性搬运：把 services 根目录的横切件收进 services/common/（用完即删）。"""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / 'backend'
COMMON = BACKEND / 'app' / 'services' / 'common'

MODULES = [
    'cash_flow_scope',
    'cold_set_guard',
    'cold_set_write_scope',
    'conversion_duplicate_guard',
    'position_presenter',
    'position_scope',
    'sell_gap_guard',
    'snapshot_scope',
    'summary_scope',
    'symbol_scope',
    'transaction_scope',
    'transaction_symbol_scope',
]

COMMON.mkdir(parents=True, exist_ok=True)
(COMMON / '__init__.py').write_text(
    '''# -*- coding: utf-8 -*-
"""跨域共享的横切件：查询作用域 / 写入门禁 / 展示组装。

放这里的判据是「**不属于任何单一业务域，而是被多个域同时复用**」：

- ``*_scope``：把一个查询的可见范围收成一个入口（持仓 ``active_holdings``、
  符号查询条件、快照/现金流/汇总的过滤条件），避免各调用方各写一份口径；
- ``*_guard``：写入门禁（冷启动写入、转换重复、卖出缺口），拦的是「不该落库」；
- ``*_presenter``：把 ORM 对象组装成展示结构，视图层不再直接碰字段口径。

约束：本包**不写库、不联网、不含业务流程**；模块之间的依赖只允许 scope/guard/
presenter 互相引用，不得反向依赖 `services/*` 里的具体业务服务（否则这里就成了
第二个上帝模块）。各模块各自的「为什么这么做」注释与守卫（如
``scripts/guard_watchlist_active_scope.py``）保持有效，收口只改路径、不改口径。
"""''',
    encoding='utf-8',
    newline='\n',
)

for name in MODULES:
    src = BACKEND / 'app' / 'services' / f'{name}.py'
    subprocess.run(['git', 'mv', str(src), str(COMMON / f'{name}.py')], cwd=ROOT, check=True)

RULES = []
for name in MODULES:
    RULES.append((f'app.services.{name}', f'app.services.common.{name}'))
    RULES.append((f'backend/app/services/{name}.py', f'backend/app/services/common/{name}.py'))
    RULES.append((f'services/{name}.py', f'services/common/{name}.py'))

TARGET_DIRS = [BACKEND / 'app', BACKEND / 'tests', BACKEND / 'scripts', ROOT / 'scripts']
changed = []
for base in TARGET_DIRS:
    for path in base.rglob('*.py'):
        text = path.read_text(encoding='utf-8')
        new = text
        for old, repl in RULES:
            new = new.replace(old, repl)
        if new != text:
            path.write_text(new, encoding='utf-8', newline='\n')
            changed.append(str(path.relative_to(ROOT)))

print('moved', len(MODULES), 'files; rewrote', len(changed), 'files')
for rel in changed:
    print('  ', rel)
