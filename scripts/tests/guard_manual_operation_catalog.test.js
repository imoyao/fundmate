// M29/P3：guard_manual_operation_catalog 回归网（含变异探针）。
import test from 'node:test';
import assert from 'node:assert/strict';
import { checkManualCatalogSource, runGuard } from '../guard_manual_operation_catalog.mjs';

const goodSource = `
const OP_FORMS = { buy: { form: 'buy', kinds: ['stock'] } };
export function opLayoutOf(ledgerType, operations) { return operations; }
`;

test('合法源码（仅派发映射）通过', () => {
  assert.deepEqual(checkManualCatalogSource(goodSource), []);
});

test('变异探针：重新声明 STOCK_OP_ORDER 必须报红', () => {
  const bad = `${goodSource}\nconst STOCK_OP_ORDER = ['buy', 'sell'];`;
  const problems = checkManualCatalogSource(bad);
  assert.ok(problems.some(p => p.includes('STOCK_OP_ORDER')));
});

test('变异探针：重新声明 FUND_OP_LABELS 必须报红', () => {
  const bad = `${goodSource}\nconst FUND_OP_LABELS = { fund_subscribe: '申购' };`;
  const problems = checkManualCatalogSource(bad);
  assert.ok(problems.some(p => p.includes('FUND_OP_LABELS')));
});

test('变异探针：注释里的旧写法不误报（stripComments）', () => {
  const withComment = `${goodSource}\n// 旧实现: STOCK_OP_ORDER = ['buy']\n`;
  assert.deepEqual(checkManualCatalogSource(withComment), []);
});

test('真实仓库必须通过', () => {
  const res = runGuard();
  assert.equal(res.ok, true, res.problems.join('; '));
});
