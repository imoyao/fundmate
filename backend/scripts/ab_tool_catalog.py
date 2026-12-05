# -*- coding: utf-8 -*-
# File : ab_tool_catalog.py
"""工具清单序列化 A/B：24 条 GOLDEN 问句，JSON schema vs 紧凑签名式。

用法（在 backend/ 目录下）：
    pdm run python scripts/ab_tool_catalog.py                    # 两种格式各跑 24 条
    pdm run python scripts/ab_tool_catalog.py --provider ark     # 走生产档 ARK_MODEL_AGENT
    pdm run python scripts/ab_tool_catalog.py --format compact --limit 5   # 冒烟
    pdm run python scripts/ab_tool_catalog.py --cache-ratio 0.02 --json out.json

回答什么问题
------------
`tool_budget` 把工具清单从 JSON schema 换成一行一工具的签名式（8155 → 5089 字符）。
**省字符不等于省钱，也不等于模型没退化。** 本脚本同时量三件事：

1. **准确率**：用真实决策 prompt（`agent_loop._decision_system_prompt('')`，fail-open
   全量清单）+ 真实解析器（`parse_agent_action` → `plan_executor.primary_tool`），
   判据 `chosen == required`。两种格式必须逐条对齐，任何一条「从对变错」即退化。
2. **token 口径**：字符降幅会被高估成收益——同样的「命中」在两种格式下折掉的输入量
   不同，所以直接读上游 `usage`，不拿字符数换算。
3. **缓存收益**：24 条共用同一份 system（只换 user），第一条 miss、其后应命中；
   按 `cost = r·hit + 1·miss` 折成当量成本。`r` 默认 0.1（DeepSeek 缓存价≈输入价
   1/10），换方舟/智谱必须用 `--cache-ratio` 填实测值，否则算的是别人的账。

设计取舍
--------
- **GOLDEN 单源**：直接从 `tests/services/ai_recognizer/test_tool_budget.py` 导入。
  另抄一份的话，某次改线索后两张网就会漂移，A/B 变成自证（该文件里有一条用例
  钉着「脚本必须导入本文件的 GOLDEN」）。
- **两种格式只差清单段**：JSON 版由真实 system 的清单段整段替换而来，并在替换前
  断言该段唯一出现——否则会混入「预筛 / 能力全景」等第二个自变量。
- **不做重试**：非 200 立即中止整批。重试只会用采样次数掩盖退化，或把额度故障
  刷成一批假 FAIL（`scripts/agent_eval.py` 模块注释里记着这个坑）。
- **退出码**：默认 0（诊断工具，Bad Case 是信号不是红灯）；`--strict` 下出现退化
  或设施故障返回非 0。
"""

import argparse
import json
import os
import sys
import time
import unicodedata
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(dotenv_path=BACKEND_DIR / '.env')

import requests  # noqa: E402

from app.services.ai_recognizer import agent_loop, llm, plan_executor, tool_budget, usage_stats  # noqa: E402
from app.services.ai_recognizer import tools as tools_mod  # noqa: E402
from tests.services.ai_recognizer.test_tool_budget import CONTEXT, GOLDEN  # noqa: E402

#: 各家的端点 / 凭证 / 缺省模型。适配器层的雏形：差异全部收在这张表里。
PROVIDERS = {
    'deepseek': {
        'url': 'https://api.deepseek.com/chat/completions',
        'key_env': 'DEEPSEEK_CHAT_API_KEY',
        'model': 'deepseek-chat',
    },
    'ark': {
        'url': llm.ARK_ENDPOINT,
        'key_env': 'ARK_API_KEY',
        'model': llm.ARK_MODEL_AGENT,
    },
}

FORMATS = ('json', 'compact')


def _pad(text, width):
    """按**显示宽度**补空格（中文占两列），否则表格必然错位。"""
    text = str(text)
    shown = sum(2 if unicodedata.east_asian_width(ch) in 'WF' else 1 for ch in text)
    return text + ' ' * max(0, width - shown)


def build_systems():
    """返回 {格式: system prompt}，两者只差「工具清单」这一段。

    以真实决策 system 为底：`user_input=''` → 无域命中 → fail-open 全量清单，
    这条路恰好让 24 条问句共用同一份前缀，缓存对比才有意义。
    """
    compact = agent_loop._decision_system_prompt('')
    if compact.count(tool_budget._FULL_CATALOG) != 1:
        raise SystemExit(
            '清单段在 system prompt 里出现 '
            f'{compact.count(tool_budget._FULL_CATALOG)} 次，整段替换会有歧义；'
            '先查 tool_budget.decision_prompt 的拼装，再跑本脚本。'
        )
    json_catalog = json.dumps(tools_mod.TOOLS_METADATA, ensure_ascii=False)
    return {'compact': compact, 'json': compact.replace(tool_budget._FULL_CATALOG, json_catalog)}


def ask(provider, api_key, model, system, question, timeout):
    """发一次决策请求；返回解析结果 + usage。非 200 一律抛错（不重试）。"""
    spec = PROVIDERS[provider]
    payload = {
        'model': model,
        'messages': [
            {'role': 'system', 'content': system},
            {'role': 'user', 'content': question},
        ],
        # 与 agent_loop 决策轮一致（agent_loop.py 调 call_llm 时 temperature=0.1）
        'temperature': 0.1,
        'response_format': {'type': 'json_object'},
    }
    started = time.monotonic()
    resp = requests.post(
        spec['url'],
        headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
        json=payload,
        timeout=timeout,
    )
    elapsed = time.monotonic() - started
    if resp.status_code != 200:
        raise RuntimeError(f'HTTP {resp.status_code}: {resp.text[:400]}')

    data = resp.json()
    usage = data.get('usage') or {}
    text = (data['choices'][0]['message'] or {}).get('content') or ''
    action = agent_loop.parse_agent_action(text)
    return {
        'action': action.get('action'),
        'chosen': plan_executor.primary_tool(action),
        'prompt_tokens': int(usage.get('prompt_tokens') or 0),
        'cached_tokens': usage_stats.cached_tokens(usage),
        'completion_tokens': int(usage.get('completion_tokens') or 0),
        'elapsed': elapsed,
        'raw': text[:300],
    }


def run_format(fmt, system, provider, api_key, model, limit, timeout, quiet):
    """跑一种格式的整批问句，按序累积 usage（顺序执行才有前缀缓存可言）。"""
    rows = []
    for idx, (question, required) in enumerate(GOLDEN[:limit], 1):
        try:
            got = ask(provider, api_key, model, system, CONTEXT.get(question, '') + question, timeout)
        except Exception as exc:  # 设施故障：整批中止，不产出「缩水分母」的通过率
            raise SystemExit(f'[{fmt}] 第 {idx} 条「{question}」失败，整批中止：{exc}')

        got.update({'question': question, 'required': required, 'ok': got['chosen'] == required})
        rows.append(got)
        if not quiet:
            mark = 'OK  ' if got['ok'] else 'FAIL'
            print(
                f'  {_pad(idx, 3)} {mark} {_pad(question, 26)} 期望 {_pad(required, 30)}'
                f'实得 {_pad(got["chosen"] or got["action"] or "-", 30)}'
                f'prompt={got["prompt_tokens"]:<5} cached={got["cached_tokens"]:<5} {got["elapsed"]:.1f}s'
            )
    return rows


def summarize(fmt, rows, system, cache_ratio):
    prompt = sum(r['prompt_tokens'] for r in rows)
    cached = sum(r['cached_tokens'] for r in rows)
    hit_rate = cached / prompt if prompt else 0.0
    # 当量成本：命中部分按 r 折，未命中部分全价。单位 = 「一个全价输入 token」。
    cost = cached * cache_ratio + (prompt - cached)
    return {
        'format': fmt,
        'system_chars': len(system),
        'correct': sum(1 for r in rows if r['ok']),
        'total': len(rows),
        'prompt_tokens': prompt,
        'cached_tokens': cached,
        'hit_rate': hit_rate,
        'cost_equiv': cost,
        'cost_per_case': cost / len(rows) if rows else 0,
        'avg_elapsed': sum(r['elapsed'] for r in rows) / len(rows) if rows else 0,
        'failures': [
            {'question': r['question'], 'required': r['required'], 'chosen': r['chosen'], 'action': r['action']}
            for r in rows
            if not r['ok']
        ],
    }


def print_report(stats, cache_ratio):
    head = (
        f'{_pad("格式", 10)}{_pad("system字符", 12)}{_pad("准确率", 12)}'
        f'{_pad("prompt_tok", 12)}{_pad("cached", 10)}{_pad("命中率", 10)}{_pad("当量成本", 12)}'
    )
    print()
    print(head)
    print('-' * 82)
    for s in stats:
        print(
            f'{_pad(s["format"], 10)}{_pad(s["system_chars"], 12)}'
            f'{_pad(f"{s['correct']}/{s['total']}", 12)}{_pad(s["prompt_tokens"], 12)}'
            f'{_pad(s["cached_tokens"], 10)}{_pad(f"{s['hit_rate']:.1%}", 10)}{_pad(f"{s['cost_equiv']:.0f}", 12)}'
        )
    if len(stats) < 2:
        return

    old, new = stats[0], stats[1]
    char_gain = 1 - new['system_chars'] / old['system_chars']
    tok_gain = 1 - new['prompt_tokens'] / old['prompt_tokens']
    cost_gain = 1 - new['cost_equiv'] / old['cost_equiv']
    print()
    print(
        f'字符降幅 {char_gain:.1%}（账面）｜prompt token 降幅 {tok_gain:.1%}（计费口径）｜成本降幅 {cost_gain:.1%}（r={cache_ratio}）'
    )
    print(f'命中率 {old["hit_rate"]:.1%} → {new["hit_rate"]:.1%}（同域连发，第一条 miss 之后应接近 100%）')

    degraded = {f['question'] for f in new['failures']} - {f['question'] for f in old['failures']}
    improved = {f['question'] for f in old['failures']} - {f['question'] for f in new['failures']}
    print()
    print(f'退化项（JSON 对 → 紧凑错）：{sorted(degraded) or "无"}')
    print(f'改善项（JSON 错 → 紧凑对）：{sorted(improved) or "无"}')
    print(
        f'共同错误（两种格式都错，属描述歧义而非格式问题）：{sorted({f["question"] for f in new["failures"]} & {f["question"] for f in old["failures"]}) or "无"}'
    )
    print()
    if degraded:
        print('结论：FAIL —— 紧凑格式降低了选工具准确率，收益不能覆盖退化。')
    elif new['correct'] < new['total']:
        print('结论：PASS（准确率不退化为准）——共同错误与序列化无关，应另案修工具描述。')
    else:
        print('结论：PASS —— 零退化，紧凑格式可以启用。')


def main(argv=None):
    parser = argparse.ArgumentParser(description='工具清单序列化 A/B（24 条 GOLDEN）')
    parser.add_argument('--provider', choices=sorted(PROVIDERS), default='deepseek')
    parser.add_argument('--model', default=None, help='缺省取该 provider 的预设档')
    parser.add_argument('--format', choices=('both', *FORMATS), default='both')
    parser.add_argument('--limit', type=int, default=len(GOLDEN))
    parser.add_argument('--cache-ratio', type=float, default=0.1, help='缓存命中单价 / 输入单价')
    parser.add_argument('--timeout', type=float, default=90.0)
    parser.add_argument('--json', dest='json_out', default=None)
    parser.add_argument('--strict', action='store_true', help='出现退化时返回非 0')
    parser.add_argument('--quiet', action='store_true', help='只打汇总，不打逐条')
    args = parser.parse_args(argv)

    sys.stdout.reconfigure(encoding='utf-8')

    spec = PROVIDERS[args.provider]
    api_key = (os.getenv(spec['key_env']) or '').strip()
    if not api_key:
        raise SystemExit(f'缺少凭证：{spec["key_env"]}（写进 backend/.env）')
    model = args.model or spec['model']

    systems = build_systems()
    formats = FORMATS if args.format == 'both' else (args.format,)
    print(
        f'provider={args.provider} model={model} 问句={min(args.limit, len(GOLDEN))} 条 缓存折叠率 r={args.cache_ratio}'
    )
    print(f'GOLDEN 单源：tests/services/ai_recognizer/test_tool_budget.py（共 {len(GOLDEN)} 条，导入非抄写）')

    stats, raw = [], {}
    for fmt in formats:
        print()
        print(f'── {fmt} ── system {len(systems[fmt])} 字符')
        rows = run_format(fmt, systems[fmt], args.provider, api_key, model, args.limit, args.timeout, args.quiet)
        raw[fmt] = rows
        stats.append(summarize(fmt, rows, systems[fmt], args.cache_ratio))

    print_report(stats, args.cache_ratio)

    if args.json_out:
        out = {
            'provider': args.provider,
            'model': model,
            'cache_ratio': args.cache_ratio,
            'summary': stats,
            'rows': raw,
        }
        Path(args.json_out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'\n机器可读报告：{args.json_out}')

    if args.strict and len(stats) == 2:
        old, new = stats[0], stats[1]
        degraded = {f['question'] for f in new['failures']} - {f['question'] for f in old['failures']}
        if degraded:
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
