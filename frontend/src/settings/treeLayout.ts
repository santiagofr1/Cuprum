// Where each block of the power tree goes: a column per kind, the children in the order of their parents so that the
// edges do not cross.
export const COLUMNS = ["source", "regulator", "link", "load"] as const;
export type Kind = (typeof COLUMNS)[number];

export interface LayoutNode {
  id: string;
  kind: Kind;
  parent?: string | null;
  height: number;
}

export const NODE_WIDTH = 176;
export const COLUMN_GAP = 40;
export const ROW_GAP = 16;

export function treeLayout(nodes: LayoutNode[]): Record<string, { x: number; y: number }> {
  const ids = new Set(nodes.map((n) => n.id));
  // a column with no block takes no width: the drawing is as large as it can be
  const used = COLUMNS.filter((kind) => nodes.some((n) => n.kind === kind));
  const column = (n: LayoutNode) => used.indexOf(n.kind);
  const order = (a: LayoutNode, b: LayoutNode) => column(a) - column(b) || a.id.localeCompare(b.id, "en", { numeric: true });
  const children = new Map<string, LayoutNode[]>();
  for (const n of [...nodes].sort(order)) {
    const parent = n.parent && ids.has(n.parent) ? n.parent : "";
    children.set(parent, [...(children.get(parent) ?? []), n]);
  }
  const out: Record<string, { x: number; y: number }> = {};
  const free = used.map(() => 0); // the next free y of each column
  const place = (n: LayoutNode, above: number) => {
    if (out[n.id]) return;
    const col = column(n);
    const y = Math.max(free[col], above);
    out[n.id] = { x: col * (NODE_WIDTH + COLUMN_GAP), y };
    free[col] = y + n.height + ROW_GAP;
    for (const child of children.get(n.id) ?? []) place(child, y);
  };
  for (const root of children.get("") ?? []) place(root, 0);
  for (const n of [...nodes].sort(order)) place(n, 0); // a loop has no root
  return out;
}
