// The assistant's answer as lines to draw. Models write a little Markdown: "**bold**", "- item"
// list lines, "## heading" lines, "| a | b |" tables and "> " quotes. Shown as written, the marks reached the screen (QA 2026-12-06:
// "**أوميز 10 ملجم**"), so they are read here and drawn as bold text, list lines and table rows.

export type Span = { text: string; bold: boolean };
export type AnswerLine = {
  kind: 'text' | 'item' | 'heading' | 'gap' | 'row';
  spans: Span[];
  cells?: Span[][]; // a table row's cells, for kind 'row'
  header?: boolean; // the first row of a table
};

const ITEM = /^\s*(?:[-*•]|\d+[.)])\s+/;
const HEADING = /^\s*#{1,6}\s+/;
const QUOTE = /^\s*>\s*/;
const BOLD = /\*\*(.+?)\*\*/g;
const TABLE_ROW = /^\s*\|.*\|\s*$/;
const TABLE_RULE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

function cells(row: string): string[] {
  return row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((cell) => cell.trim());
}

/** "a **b** c" as spans; a lone "**" with no partner stays as text. */
export function spans(text: string): Span[] {
  const out: Span[] = [];
  let at = 0;
  for (const match of text.matchAll(BOLD)) {
    const start = match.index ?? 0;
    if (start > at) out.push({ text: text.slice(at, start), bold: false });
    out.push({ text: match[1], bold: true });
    at = start + match[0].length;
  }
  if (at < text.length) out.push({ text: text.slice(at), bold: false });
  return out;
}

/** The answer's lines; a run of empty lines is one gap. */
export function answerLines(answer: string): AnswerLine[] {
  const lines: AnswerLine[] = [];
  for (const line of answer.split('\n')) {
    const raw = line.replace(QUOTE, '');
    if (!raw.trim()) {
      if (lines.length && lines[lines.length - 1].kind !== 'gap') lines.push({ kind: 'gap', spans: [] });
      continue;
    }
    if (TABLE_RULE.test(raw)) continue; // the |---|---| line under a table's header
    if (TABLE_ROW.test(raw)) {
      const header = !lines.length || lines[lines.length - 1].kind !== 'row';
      lines.push({ kind: 'row', spans: [], cells: cells(raw).map(spans), header });
      continue;
    }
    if (HEADING.test(raw)) lines.push({ kind: 'heading', spans: spans(raw.replace(HEADING, '')) });
    else if (ITEM.test(raw)) lines.push({ kind: 'item', spans: spans(raw.replace(ITEM, '')) });
    else lines.push({ kind: 'text', spans: spans(raw.trim()) });
  }
  while (lines.length && lines[lines.length - 1].kind === 'gap') lines.pop();
  return lines;
}

/** The answer without the marks, for reading aloud. */
export function plainAnswer(answer: string): string {
  return answer
    .split('\n')
    .filter((line) => !TABLE_RULE.test(line))
    .map((line) =>
      (TABLE_ROW.test(line) ? cells(line).join('، ') : line).replace(QUOTE, '').replace(HEADING, '').replace(ITEM, '').replace(BOLD, '$1'),
    )
    .join('\n');
}
