import { Observable, from, map, mergeMap, toArray } from 'rxjs';
import { PjPage } from '../ui';
import type { RegisterSpec } from './work-register.component';

const PAGE = 100;

/** Every row a list holds, a hundred at a time, a few pages side by side, in the list's own order. */
export function allRows<T>(fetch: (page: { skip: number; limit: number }) => Observable<PjPage<T>>): Observable<T[]> {
  return fetch({ skip: 0, limit: PAGE }).pipe(
    mergeMap((first) => {
      const starts = Array.from({ length: Math.max(0, Math.ceil(first.total / PAGE) - 1) }, (_, i) => (i + 1) * PAGE);
      return from(starts).pipe(
        mergeMap((skip) => fetch({ skip, limit: PAGE }).pipe(map((p) => ({ skip, items: p.items }))), 4),
        toArray(),
        map((pages) => [first.items, ...pages.sort((a, b) => a.skip - b.skip).map((p) => p.items)].flat()),
      );
    }),
  );
}

/** A list as a table of words: each column, its quieter line beside it, and the state. */
export function tableOf<T>(spec: RegisterSpec<T>, rows: T[]): { heads: { text: string; num: boolean }[]; rows: string[][] } {
  const noted = spec.columns.map((c) => !!c.note && rows.some((r) => !!c.note!(r)));
  return {
    heads: [...spec.columns.flatMap((c, i) => [{ text: c.head, num: !!c.num }, ...(noted[i] ? [{ text: c.noteHead || `${c.head}, more`, num: false }] : [])]), { text: spec.stateHead || 'State', num: false }],
    rows: rows.map((r) => [...spec.columns.flatMap((c, i) => [c.text(r) || '', ...(noted[i] ? [c.note!(r) || ''] : [])]), spec.tag(r).text]),
  };
}

/**
 * One cell of the file. A sum loses its sign and commas so the sheet can add it up; words that a spreadsheet would run as a formula are kept as words.
 */
export function cellForSheet(text: string, num: boolean): string {
  const v = (text || '').trim();
  if (num && /^[–-]?\s?₹?[\d,]+(\.\d+)?$/.test(v)) return v.replace(/[₹,\s]/g, '').replace('–', '-');
  return /^[=+\-@\t]/.test(v) ? `'${v}` : v;
}
