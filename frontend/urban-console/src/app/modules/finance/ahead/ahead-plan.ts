import { Injectable, computed, signal } from '@angular/core';
import { FinAhead, FinAheadEvent, FinAheadGroup, FinAheadHorizon } from '../../../core/models/fin.model';
import { dateText } from '../../../shared/format/pj-format';

/**
 * Money ahead: the plan behind the Finance home graph. The server sends what was held each day and what is expected; this
 * class works out the line from tomorrow on, and keeps the person's trial changes (leave something out, move it to another
 * month, count what waits for approval, add a new cost). Nothing here is saved or posted: a page reload starts again.
 * One instance is provided by the home page and shared with its side panels.
 */
export const DAY = 86_400_000;
export const stamp = (iso: string): number => Date.parse(iso);
export const isoOf = (t: number): string => new Date(t).toISOString().slice(0, 10);
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const MONTH = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
/** "25 Mar" */
export const dayShort = (iso: string): string => `${+iso.slice(8, 10)} ${MON[+iso.slice(5, 7) - 1]}`;
/** "25 Mar 2027" */
export const dayLong = (iso: string): string => dateText(iso);
export const monthLabel = (t: number): string => MON[new Date(t).getUTCMonth()];

export type AheadView = 'all' | 'free';
export type AheadHorizon = FinAheadHorizon['key'];
type Point = [number, number];

export const GROUP_NAME: Record<FinAheadGroup, string> = {
  due: 'Approved or contracted', waiting: 'Waiting for approval', usual: 'Usual monthly costs', income: 'Money expected in', trial: 'Your trial entries',
};
export const GROUP_WHY: Record<FinAheadGroup, string> = {
  due: 'Passed bills, pay runs, deductions, loan and bond dates', waiting: 'Counted as if all of it is approved',
  usual: 'Costs paid in each of the last three months', income: 'Average collections, and deposits that mature', trial: 'What you added below',
};

/** An expected movement with the date the plan now has for it; `on` is the date it was expected on. */
export interface AheadEvent extends FinAheadEvent {
  on: string;
}

export interface Forecast {
  h: FinAheadHorizon;
  from: number;
  to: number;
  now: number;
  past: Point[];
  next: Point[];
  /** What is counted in the line, up to the end of the span. */
  events: AheadEvent[];
  low: Point;
  below: Point | null;
  end: number;
  today: number;
}

export interface Period {
  label: string;
  long: string;
  from: number;
  to: number;
  past: boolean;
}

export interface Column {
  period: Period;
  index: number;
  cameIn: number;
  wentOut: number;
  ends: number;
  dip: Point | null;
  top: AheadEvent[];
  more: number;
}

const round2 = (n: number) => Math.round(n * 100) / 100;

@Injectable()
export class AheadPlan {
  readonly data = signal<FinAhead | null>(null);
  readonly horizon = signal<AheadHorizon>('long');
  readonly view = signal<AheadView>('all');
  readonly on = signal<Record<FinAheadGroup, boolean>>({ due: true, waiting: false, usual: true, income: true, trial: true });
  /** Warn when the line goes below this; 0 draws no line. */
  readonly floor = signal(0);
  /** Start the scale near the lowest point, not at zero. */
  readonly closer = signal(false);
  readonly off = signal<ReadonlySet<string>>(new Set());
  /** Months each movable payment has been moved by. */
  readonly moved = signal<Readonly<Record<string, number>>>({});
  readonly trials = signal<FinAheadEvent[]>([]);
  /** The movement to point out in a panel. */
  readonly hot = signal<string | null>(null);
  private nextTrial = 1;

  load(d: FinAhead): void {
    this.data.set(d);
    this.floor.set(d.safetyLine);
    if (!d.freeReady) this.view.set('all');
  }

  readonly span = computed(() => this.data()?.horizons.find((h) => h.key === this.horizon()) ?? null);
  readonly tomorrow = computed(() => {
    const d = this.data();
    return d ? isoOf(stamp(d.today) + DAY) : '';
  });
  readonly lastDay = computed(() => this.data()?.horizons.at(-1)?.to ?? '');

  /** The date a movement falls on once moved by whole months (the same day, or the month's last). */
  shifted(e: FinAheadEvent, by = this.moved()[e.id] || 0): string {
    if (!by) return e.date;
    const [y, m, d] = e.date.split('-').map(Number);
    const to = new Date(Date.UTC(y, m - 1 + by, 1));
    const last = new Date(Date.UTC(to.getUTCFullYear(), to.getUTCMonth() + 1, 0)).getUTCDate();
    const iso = isoOf(Date.UTC(to.getUTCFullYear(), to.getUTCMonth(), Math.min(d, last)));
    return iso < this.tomorrow() ? this.tomorrow() : iso;
  }

  readonly events = computed<AheadEvent[]>(() => {
    const d = this.data();
    if (!d) return [];
    this.moved();
    return [...d.events, ...this.trials()]
      .map((e) => ({ ...e, on: e.date, date: this.shifted(e) }))
      .sort((a, b) => a.date.localeCompare(b.date) || a.amount - b.amount);
  });

  counted(e: FinAheadEvent): boolean {
    return this.on()[e.group] && !this.off().has(e.id);
  }

  /** What a movement does to the line: tied money does not change money free to use. */
  effectOf(e: FinAheadEvent): number {
    return this.view() === 'free' && e.tied ? 0 : e.amount;
  }

  readonly forecast = computed<Forecast | null>(() => {
    const d = this.data(), h = this.span();
    if (!d || !h || !d.history.all.length) return null;
    const now = stamp(d.today), from = stamp(h.from), to = stamp(h.to), start = stamp(d.history.from);
    const held = this.view() === 'free' && d.history.free ? d.history.free : d.history.all;
    const past: Point[] = [];
    for (let t = Math.max(from, start); t <= now; t += DAY) past.push([t, held[Math.round((t - start) / DAY)]]);
    const events = this.events().filter((e) => this.counted(e) && e.date <= h.to);
    const byDay = new Map<string, number>();
    for (const e of events) byDay.set(e.date, (byDay.get(e.date) ?? 0) + this.effectOf(e));
    let balance = past[past.length - 1][1];
    const next: Point[] = [[now, balance]];
    for (let t = now + DAY; t <= to; t += DAY) {
      balance += byDay.get(isoOf(t)) ?? 0;
      next.push([t, round2(balance)]);
    }
    const low = next.reduce((a, p) => (p[1] < a[1] ? p : a), next[0]);
    const floor = this.floor();
    const below = floor > 0 ? next.find((p) => p[1] < floor) ?? null : null;
    return { h, from: past[0][0], to, now, past, next, events, low, below, end: next[next.length - 1][1], today: next[0][1] };
  });

  /** The lowest day between two dates, so a dip that a month's closing figure would hide is still shown. */
  lowestBetween(f: Forecast, a: number, b: number): Point | null {
    return f.next.filter((p) => p[0] >= a && p[0] <= b).reduce<Point | null>((m, p) => (!m || p[1] < m[1] ? p : m), null);
  }

  /** The columns under the graph: what has happened, then weeks of this month or each month ahead. */
  readonly periods = computed<Period[]>(() => {
    const f = this.forecast();
    if (!f) return [];
    const out: Period[] = [{ label: `Since ${dayShort(isoOf(f.from))}`, long: `Since ${dayLong(isoOf(f.from))}`, from: f.from, to: f.now, past: true }];
    if (f.h.key === 'month') {
      for (let a = f.now + DAY; a <= f.to;) {
        let b = Math.min(a + 6 * DAY, f.to);
        if (f.to - b < 3 * DAY) b = f.to;
        const label = `${new Date(a).getUTCDate()} to ${new Date(b).getUTCDate()} ${monthLabel(b)}`;
        out.push({ label, long: label.replace(/ (\w+)$/, (m, x) => ` ${MONTH[MON.indexOf(x)]}`), from: a, to: b, past: false });
        a = b + DAY;
      }
      return out;
    }
    const nowDate = new Date(f.now);
    for (let t = Date.UTC(nowDate.getUTCFullYear(), nowDate.getUTCMonth(), 1); t <= f.to;) {
      const d = new Date(t), end = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0), current = t <= f.now;
      out.push({
        label: `${MON[d.getUTCMonth()]}${current ? ', rest' : ''}`, long: current ? `Rest of ${MONTH[d.getUTCMonth()]}` : `${MONTH[d.getUTCMonth()]} ${d.getUTCFullYear()}`,
        from: Math.max(t, f.now + DAY), to: Math.min(end, f.to), past: false,
      });
      t = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1);
    }
    return out.filter((p) => p.from <= p.to);
  });

  readonly columns = computed<Column[]>(() => {
    const f = this.forecast(), d = this.data();
    if (!f || !d) return [];
    const start = stamp(d.history.from);
    return this.periods().map((period, index) => {
      if (period.past) {
        const a = Math.round((period.from - start) / DAY), b = Math.round((period.to - start) / DAY) + 1;
        const sum = (xs: number[]) => xs.slice(a, b).reduce((s, x) => s + x, 0);
        return { period, index, cameIn: sum(d.history.cameIn), wentOut: sum(d.history.wentOut), ends: f.today, dip: null, top: [], more: 0 };
      }
      const list = this.within(f, period).filter((e) => this.effectOf(e));
      const ends = f.next.find((p) => p[0] === period.to)?.[1] ?? f.end;
      const dip = this.lowestBetween(f, period.from, period.to);
      const big = [...list].sort((x, y) => Math.abs(y.amount) - Math.abs(x.amount));
      return {
        period, index, ends, top: big.slice(0, 2), more: Math.max(big.length - 2, 0),
        cameIn: list.filter((e) => e.amount > 0).reduce((s, e) => s + this.effectOf(e), 0),
        wentOut: -list.filter((e) => e.amount < 0).reduce((s, e) => s + this.effectOf(e), 0),
        dip: dip && this.floor() > 0 && dip[1] < this.floor() ? dip : null,
      };
    });
  });

  /** What the line counts in a period. */
  within(f: Forecast, p: Period): AheadEvent[] {
    return f.events.filter((e) => stamp(e.date) >= p.from && stamp(e.date) <= p.to);
  }

  /** Everything shown for a period in its panel, including what was left out (so it can be ticked again). */
  listFor(p: Period): AheadEvent[] {
    return this.events().filter((e) => this.on()[e.group] && e.amount !== 0 && stamp(e.date) >= p.from && stamp(e.date) <= p.to);
  }

  /** The period a day falls in, for a dot on the graph. */
  periodOf(iso: string): number {
    const t = stamp(iso);
    return this.periods().findIndex((p) => !p.past && t >= p.from && t <= p.to);
  }

  readonly changed = computed(() => {
    const on = this.on(), d = this.data();
    return this.off().size > 0 || Object.keys(this.moved()).length > 0 || this.trials().length > 0 || this.view() !== 'all' || on.waiting
      || !on.due || !on.usual || !on.income || this.closer() || (!!d && this.floor() !== d.safetyLine);
  });

  /** Total of a kind of money up to the end of the span, as the line counts it. */
  groupTotal(g: FinAheadGroup): number {
    const h = this.span();
    return this.events().filter((e) => e.group === g && !this.off().has(e.id) && !!h && e.date <= h.to).reduce((s, e) => s + this.effectOf(e), 0);
  }

  setGroup(g: FinAheadGroup, value: boolean): void {
    this.on.update((o) => ({ ...o, [g]: value }));
  }

  setCounted(id: string, value: boolean): void {
    this.off.update((s) => {
      const n = new Set(s);
      if (value) n.delete(id);
      else n.add(id);
      return n;
    });
  }

  canMove(e: AheadEvent, by: number): boolean {
    if (e.fixed || e.group === 'trial' || e.amount > 0) return false;
    const to = this.shifted({ ...e, date: e.on }, (this.moved()[e.id] || 0) + by);
    return by < 0 ? e.date.slice(0, 7) > this.tomorrow().slice(0, 7) && to < e.date : to > e.date && to <= this.lastDay();
  }

  move(e: AheadEvent, by: number): void {
    if (!this.canMove(e, by)) return;
    this.moved.update((m) => {
      const n = { ...m, [e.id]: (m[e.id] || 0) + by };
      if (!n[e.id]) delete n[e.id];
      return n;
    });
    this.hot.set(e.id);
  }

  /** A new cost to try. Returns what is wrong with it, or '' when it was added. */
  addTrial(what: string, amount: string, on: string): string {
    const n = parseFloat(String(amount).replace(/[,\s₹]/g, ''));
    if (!what.trim()) return 'Say what it is.';
    if (!(n > 0)) return 'Enter the amount in rupees.';
    if (!(on >= this.tomorrow() && on <= this.lastDay())) return `Choose a date from ${dayLong(this.tomorrow())} to ${dayLong(this.lastDay())}.`;
    const id = `trial:${this.nextTrial++}`;
    const name = what.trim().slice(0, 80);
    this.trials.update((t) => [...t, { id, date: on, what: name, short: name.split(/[,(]/)[0].trim().split(/\s+/).slice(0, 2).join(' ').replace(/\s+(and|of|for|to|the|in|on)$/i, ''), who: 'Your trial', amount: -n,
      group: 'trial', fixed: false, tied: false, section: '' }]);
    this.setGroup('trial', true);
    const span = this.span();
    if (span && on > span.to) this.horizon.set('long');
    this.hot.set(id);
    return '';
  }

  removeTrial(id: string): void {
    this.trials.update((t) => t.filter((x) => x.id !== id));
  }

  reset(): void {
    this.off.set(new Set());
    this.moved.set({});
    this.trials.set([]);
    this.hot.set(null);
    this.on.set({ due: true, waiting: false, usual: true, income: true, trial: true });
    this.view.set('all');
    this.closer.set(false);
    this.floor.set(this.data()?.safetyLine ?? 0);
  }
}
