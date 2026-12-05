// 账本展示名（#3334）。入口链接只带 ledger=<id>，用户要看到的是账本名称。
// 查不到名称时回退到 id —— 但绝不把回退值伪装成「名称」。

export function ledgerLabel(
  name: string | null | undefined,
  id: number
): string {
  const trimmed = (name ?? "").trim();
  return trimmed || `账本 #${id}`;
}
