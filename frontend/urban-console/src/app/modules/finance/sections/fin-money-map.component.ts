import { Component, ElementRef, HostListener, OnDestroy, OnInit, computed, inject, signal, viewChild } from '@angular/core';
import { FinMoneyMap, FinMoneyMapGroup } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { moneyExact, moneyShort } from '../../../shared/format/pj-format';
import { ErrorStateComponent, SidePanelComponent, SkeletonComponent } from '../../../shared/ui';
import { day, errorText } from '../fin-utils';

const SHOWN = 6; // groups drawn on each side; the rest are folded into "Everything else"
const TOP = 34; // room for the column headings drawn above the streams
const GAP = 12;
const BAR = 16;
const BOX = 190;

interface Node { key: string; side: 'in' | 'fund' | 'out'; name: string; amount: number; y: number; h: number; group?: FinMoneyMapGroup; sub?: string }
interface Band { key: string; from: string; to: string; d: string; side: 'in' | 'out'; amount: number }

/**
 * The money map: since 1 April, where cash and bank money came from (1), which fund holds it (2), and what it was spent on
 * (3), drawn as streams, with the sum written above it and plain questions that answer in a sentence. A list shows the same
 * figures for anyone who prefers rows.
 */
@Component({
  selector: 'app-fin-money-map',
  standalone: true,
  imports: [ErrorStateComponent, SkeletonComponent, SidePanelComponent],
  template: `
    @if (problem()) {
      <pj-error-state heading="We could not draw the money map" (retry)="load()" /><p class="fin-note">{{ problem() }}</p>
    } @else if (!map()) {
      <section class="ptx-section" aria-busy="true"><pj-skeleton shape="block" height="6rem" /><pj-skeleton shape="block" height="20rem" /></section>
    } @else {
      @if (map(); as m) {
        <section class="mm-sum" aria-label="The sum since {{ date(m.from) }}">
          <div><span>Held on {{ date(m.from) }}</span><b>{{ short(m.opening) }}</b><small>{{ exact(m.opening) }}</small></div>
          <i aria-hidden="true">+</i>
          <div><span>Credits</span><b class="mm-in">{{ short(m.cameIn) }}</b><small>{{ exact(m.cameIn) }}</small></div>
          <i aria-hidden="true">−</i>
          <div><span>Debits</span><b class="mm-out">{{ short(m.wentOut) }}</b><small>{{ exact(m.wentOut) }}</small></div>
          <i aria-hidden="true">=</i>
          <div class="mm-now"><span>Held today</span><b>{{ short(m.today) }}</b><small>{{ exact(m.today) }}</small></div>
        </section>

        <div class="mm-bar">
          <div class="mm-view" role="group" aria-label="View">
            <button type="button" [attr.aria-pressed]="!list()" (click)="showMap()">Map</button>
            <button type="button" [attr.aria-pressed]="list()" (click)="list.set(true)">List</button>
          </div>
          @if (!list()) {
            <div class="mm-questions" role="group" aria-label="Point out">
              <span>Show:</span>
              @for (q of questions; track q.key) {
                <button type="button" [attr.aria-pressed]="asked() === q.key" (click)="ask(q.key)">{{ q.text }}</button>
              }
            </div>
          }
        </div>
        @if (answer() && !list()) { <p class="mm-answer" role="status">{{ answer() }}</p> }

        @if (!list()) {
          <section class="mm-card">
            <div class="mm-draw" #draw>
              @if (layout(); as l) {
                <svg [attr.viewBox]="'0 0 ' + l.W + ' ' + l.tall" [attr.width]="l.W" [attr.height]="l.tall" role="img"
                  [attr.aria-label]="'Since ' + date(m.from) + ', ' + exact(m.cameIn) + ' was credited and ' + exact(m.wentOut) + ' debited. Use the list for every figure.'">
                  <text class="mm-col" [attr.x]="l.left + BAR" y="14" text-anchor="end">1 · Where it came from</text>
                  <text class="mm-col" [attr.x]="l.mid" y="14" text-anchor="middle">2 · Which fund holds it</text>
                  <text class="mm-col" [attr.x]="l.right" y="14" text-anchor="start">3 · What it was spent on</text>
                  @for (b of l.bands; track b.key) {
                    <path class="mm-band" [class.mm-band-in]="b.side === 'in'" [class.mm-dim]="!!lit() && !isLit(b)" [attr.d]="b.d"
                      (mouseenter)="hover.set(b.side === 'in' ? b.from : b.to)" (mouseleave)="hover.set(null)"></path>
                  }
                  @for (n of l.nodes; track n.key) {
                    <g class="mm-node" [class.mm-dim]="!!lit() && !nodeLit(n)" tabindex="0" role="button" [attr.aria-label]="n.name + ', ' + exact(n.amount) + '. Open the accounts.'"
                      (click)="pick(n)" (keydown.enter)="pick(n)" (mouseenter)="hover.set(n.key)" (mouseleave)="hover.set(null)">
                      @if (n.side === 'fund') {
                        <rect class="mm-fund" [attr.x]="l.mid - BOX / 2" [attr.y]="n.y" [attr.width]="BOX" [attr.height]="n.h" rx="6"></rect>
                        <text class="mm-fund-name" [attr.x]="l.mid" [attr.y]="n.y + n.h / 2 - 3" text-anchor="middle">{{ n.name }}</text>
                        <text class="mm-fund-sum" [attr.x]="l.mid" [attr.y]="n.y + n.h / 2 + 14" text-anchor="middle">{{ short(n.amount) }} held today</text>
                      } @else {
                        <rect [class]="n.side === 'in' ? 'mm-src' : 'mm-use'" [attr.x]="n.side === 'in' ? l.left : l.right" [attr.y]="n.y" [attr.width]="BAR" [attr.height]="n.h" rx="3"></rect>
                        <text class="mm-label" [attr.x]="n.side === 'in' ? l.left - 10 : l.right + BAR + 10" [attr.y]="n.y + n.h / 2 - 2"
                          [attr.text-anchor]="n.side === 'in' ? 'end' : 'start'">{{ n.name }}</text>
                        <text class="mm-amount" [attr.x]="n.side === 'in' ? l.left - 10 : l.right + BAR + 10" [attr.y]="n.y + n.h / 2 + 14"
                          [attr.text-anchor]="n.side === 'in' ? 'end' : 'start'">{{ short(n.amount) }} · {{ pct(n) }}</text>
                      }
                    </g>
                  }
                </svg>
              }
            </div>
            <p class="mm-note">Since {{ date(m.from) }}, from posted vouchers. Transfers between the city’s own accounts are left out. Choose a stream or a fund for its accounts.</p>
          </section>
        } @else {
          <div class="mm-lists">
            @for (part of [{ title: 'Where it came from', rows: m.sources }, { title: 'What it was spent on', rows: m.uses }]; track part.title) {
              <section class="mm-card">
                <h2>{{ part.title }}</h2>
                <table class="mm-table"><tbody>
                  @for (g of part.rows; track g.code) {
                    <tr><td><button type="button" class="pj-btn pj-btn-tertiary" (click)="pickGroup(g)">{{ g.name }}</button></td><td class="mm-r">{{ exact(g.amount) }}</td></tr>
                  }
                </tbody></table>
              </section>
            }
            <section class="mm-card">
              <h2>Which fund holds it</h2>
              <table class="mm-table">
                <thead><tr><th>Fund</th><th class="mm-r">On {{ date(m.from) }}</th><th class="mm-r">Credits</th><th class="mm-r">Debits</th><th class="mm-r">Today</th></tr></thead>
                <tbody>
                  @for (f of m.funds; track f.id) {
                    <tr><td>{{ f.name }}</td><td class="mm-r">{{ exact(f.opening) }}</td><td class="mm-r">{{ exact(f.cameIn) }}</td><td class="mm-r">{{ exact(f.wentOut) }}</td><td class="mm-r"><b>{{ exact(f.today) }}</b></td></tr>
                  }
                </tbody>
              </table>
            </section>
          </div>
        }
      }
    }
    <pj-side-panel [open]="!!picked()" [heading]="picked()?.name" (closed)="picked.set(null)">
      @if (picked(); as g) {
        <p class="mm-panel-sum">{{ exact(g.amount) }}</p>
        <ul class="fin-panel-lines">
          @for (h of g.heads; track h.code) { <li><div>{{ h.name }}<span class="pj-cell-sub">{{ h.code }}</span></div><span class="fin-panel-amount">{{ exact(h.amount) }}</span></li> }
        </ul>
        @if (fundSplit(g).length > 1) {
          <h3 class="mm-panel-h">By fund</h3>
          <ul class="fin-panel-lines">
            @for (f of fundSplit(g); track f.name) { <li><div>{{ f.name }}</div><span class="fin-panel-amount">{{ exact(f.amount) }}</span></li> }
          </ul>
        }
      }
    </pj-side-panel>
  `,
})
export class FinMoneyMapComponent implements OnInit, OnDestroy {
  private fin = inject(FinService);
  private draw = viewChild<ElementRef<HTMLElement>>('draw');
  readonly BOX = BOX;
  readonly BAR = BAR;
  readonly map = signal<FinMoneyMap | null>(null);
  readonly problem = signal('');
  readonly width = signal(0);
  readonly list = signal(false);
  readonly hover = signal<string | null>(null);
  readonly asked = signal<string | null>(null);
  readonly picked = signal<FinMoneyMapGroup | null>(null);
  readonly questions = [
    { key: 'came', text: 'Largest source' },
    { key: 'spent', text: 'Largest spend' },
    { key: 'fund', text: 'Fund holding most' },
  ];
  private observer = new ResizeObserver(() => this.measure());

  ngOnInit(): void {
    this.load();
  }

  /**
   * The drawing fills the screen below the sum and the toolbar, leaving room for the note under it, so a tall monitor shows no
   * empty space; it is never shorter than its labels need (a laptop scrolls a little) and never taller than reads well.
   */
  private readonly viewHeight = signal(typeof window === 'undefined' ? 768 : window.innerHeight);
  private readonly drawTop = signal(0);
  readonly height = computed(() => {
    const room = this.drawTop() ? this.viewHeight() - this.drawTop() - 84 : 340;
    return Math.round(Math.min(Math.max(room, 340), 720));
  });

  @HostListener('window:resize')
  resized(): void {
    this.viewHeight.set(window.innerHeight);
    this.measure();
  }

  /** A stream's share of all that came in, or of all that went out. */
  pct(n: Node): string {
    const m = this.map();
    if (!m) return '';
    const whole = n.side === 'in' ? m.cameIn : m.wentOut;
    const p = whole ? (n.amount / whole) * 100 : 0;
    return p > 0 && p < 1 ? 'under 1%' : `${Math.round(p)}%`;
  }

  ngOnDestroy(): void {
    this.observer.disconnect();
  }

  load(): void {
    this.problem.set('');
    this.fin.get<FinMoneyMap>('/money-map').subscribe({
      next: (m) => {
        this.map.set(m);
        setTimeout(() => {
          const el = this.draw()?.nativeElement;
          if (el) this.observer.observe(el);
          this.measure();
        });
      },
      error: (e) => this.problem.set(errorText(e)),
    });
  }

  private measure(): void {
    const el = this.draw()?.nativeElement;
    if (!el) return;
    this.width.set(Math.floor(el.clientWidth));
    // where the drawing starts on the page, scrolled to the top, so its height can take the rest of the screen
    const scroller = el.closest('.ptx-main') as HTMLElement | null;
    this.drawTop.set(Math.round(el.getBoundingClientRect().top + (scroller?.scrollTop ?? 0)));
  }

  /** At most six groups a side; the rest become one. */
  private fold(groups: FinMoneyMapGroup[], key: string): FinMoneyMapGroup[] {
    if (groups.length <= SHOWN) return groups;
    const rest = groups.slice(SHOWN - 1);
    const byFund: Record<string, number> = {};
    for (const g of rest) for (const [f, a] of Object.entries(g.byFund)) byFund[f] = (byFund[f] ?? 0) + a;
    return [...groups.slice(0, SHOWN - 1), { code: key, name: 'Everything else', amount: rest.reduce((s, g) => s + g.amount, 0), byFund,
      heads: rest.flatMap((g) => g.heads).sort((a, b) => b.amount - a.amount).slice(0, 8) }];
  }

  readonly layout = computed(() => {
    const m = this.map(), W = this.width();
    if (!m || W < 520) return null;
    const H = this.height(), side = Math.min(280, Math.max(190, W * 0.22));
    const left = side, right = W - side - BAR, mid = W / 2;
    const sources = this.fold(m.sources, 'OTHER-IN'), uses = this.fold(m.uses, 'OTHER-OUT');
    const funds = m.funds.filter((f) => f.cameIn || f.wentOut || f.today);
    const most = Math.max(m.cameIn, m.wentOut, 1);
    const fit = (count: number) => (H - TOP - GAP * Math.max(count - 1, 0)) / most;
    const k = Math.min(fit(sources.length), fit(uses.length), fit(funds.length));
    const stack = (items: { key: string; amount: number; min: number }[]) => {
      let y = TOP;
      return items.map((i) => {
        const h = Math.max(i.amount * k, i.min);
        const out = { y, h };
        y += h + GAP;
        return out;
      });
    };
    const nodes: Node[] = [];
    stack(sources.map((g) => ({ key: g.code, amount: g.amount, min: 30 }))).forEach((p, i) => nodes.push({ key: 'in:' + sources[i].code, side: 'in', name: sources[i].name, amount: sources[i].amount, group: sources[i], ...p }));
    stack(funds.map((f) => ({ key: f.id, amount: Math.max(f.cameIn, f.wentOut), min: 46 }))).forEach((p, i) => nodes.push({ key: 'fund:' + funds[i].id, side: 'fund', name: funds[i].name, amount: funds[i].today, ...p }));
    stack(uses.map((g) => ({ key: g.code, amount: g.amount, min: 30 }))).forEach((p, i) => nodes.push({ key: 'out:' + uses[i].code, side: 'out', name: uses[i].name, amount: uses[i].amount, group: uses[i], ...p }));
    const at = (key: string) => nodes.find((n) => n.key === key)!;
    const used: Record<string, number> = {};
    const take = (key: string, h: number) => {
      const y = (used[key] ?? 0) + at(key).y;
      used[key] = (used[key] ?? 0) + h;
      return y;
    };
    const band = (x0: number, y0: number, x1: number, y1: number, h: number) => {
      const c = (x1 - x0) / 2;
      return `M${x0},${y0}C${x0 + c},${y0} ${x1 - c},${y1} ${x1},${y1}L${x1},${y1 + h}C${x1 - c},${y1 + h} ${x0 + c},${y0 + h} ${x0},${y0 + h}Z`;
    };
    const bands: Band[] = [];
    for (const g of sources) for (const f of funds) {
      const a = g.byFund[f.id] ?? 0;
      if (a <= 0) continue;
      const h = Math.max(a * k, 1);
      const y1 = at('fund:' + f.id).y + (used['fund:' + f.id + ':in'] ?? 0);
      used['fund:' + f.id + ':in'] = (used['fund:' + f.id + ':in'] ?? 0) + h;
      bands.push({ key: `${g.code}>${f.id}`, from: 'in:' + g.code, to: 'fund:' + f.id, side: 'in', amount: a,
        d: band(left + BAR, take('in:' + g.code, h), mid - BOX / 2, y1, h) });
    }
    for (const f of funds) for (const g of uses) {
      const a = g.byFund[f.id] ?? 0;
      if (a <= 0) continue;
      const h = Math.max(a * k, 1);
      const y0 = at('fund:' + f.id).y + (used['fund:' + f.id + ':out'] ?? 0);
      used['fund:' + f.id + ':out'] = (used['fund:' + f.id + ':out'] ?? 0) + h;
      bands.push({ key: `${f.id}>${g.code}`, from: 'fund:' + f.id, to: 'out:' + g.code, side: 'out', amount: a, d: band(mid + BOX / 2, y0, right, take('out:' + g.code, h), h) });
    }
    const tall = Math.max(H, ...nodes.map((n) => n.y + n.h)) + 4;
    return { W, tall, left, right, mid, nodes, bands };
  });

  readonly lit = computed(() => this.hover() ?? this.highlight());
  private readonly highlight = computed(() => {
    const m = this.map(), a = this.asked();
    if (!m || !a) return null;
    if (a === 'came' && m.sources[0]) return 'in:' + m.sources[0].code;
    if (a === 'spent' && m.uses[0]) return 'out:' + m.uses[0].code;
    const top = [...m.funds].sort((x, y) => y.today - x.today)[0];
    return top ? 'fund:' + top.id : null;
  });

  isLit(b: Band): boolean {
    const l = this.lit();
    return b.from === l || b.to === l;
  }

  nodeLit(n: Node): boolean {
    const l = this.lit(), lay = this.layout();
    if (!l || !lay) return true;
    return n.key === l || lay.bands.some((b) => (b.from === l && b.to === n.key) || (b.to === l && b.from === n.key));
  }

  readonly answer = computed(() => {
    const m = this.map(), a = this.asked();
    if (!m || !a) return '';
    const share = (x: number, of: number) => (of ? Math.round((x / of) * 100) : 0);
    if (a === 'came' && m.sources[0]) {
      const g = m.sources[0];
      return `Most came from ${g.name.toLowerCase()}: ${moneyShort(g.amount)} of the ${moneyShort(m.cameIn)} credited since ${day(m.from)} (${share(g.amount, m.cameIn)}%).`;
    }
    if (a === 'spent' && m.uses[0]) {
      const g = m.uses[0];
      return `Most went on ${g.name.toLowerCase()}: ${moneyShort(g.amount)} of the ${moneyShort(m.wentOut)} debited since ${day(m.from)} (${share(g.amount, m.wentOut)}%).`;
    }
    const top = [...m.funds].sort((x, y) => y.today - x.today)[0];
    return top ? `The ${top.name.toLowerCase()} holds the most: ${moneyShort(top.today)} of the ${moneyShort(m.today)} held today.` : '';
  });

  showMap(): void {
    this.list.set(false);
    setTimeout(() => {
      const el = this.draw()?.nativeElement;
      if (el) this.observer.observe(el);
      this.measure();
    });
  }

  ask(key: string): void {
    this.asked.set(this.asked() === key ? null : key);
  }

  pick(n: Node): void {
    if (n.group) this.picked.set(n.group);
    else {
      const m = this.map(), f = m?.funds.find((x) => 'fund:' + x.id === n.key);
      if (!m || !f) return;
      this.picked.set({ code: f.id, name: f.name, amount: f.today, byFund: {}, heads: [
        { code: `On ${day(m.from)}`, name: 'Held at the start of the year', amount: f.opening },
        { code: 'Since then', name: 'Credits', amount: f.cameIn },
        { code: 'Since then', name: 'Debits', amount: -f.wentOut },
      ] });
    }
  }

  pickGroup(g: FinMoneyMapGroup): void {
    this.picked.set(g);
  }

  fundSplit(g: FinMoneyMapGroup): { name: string; amount: number }[] {
    const funds = this.map()?.funds ?? [];
    return Object.entries(g.byFund).map(([id, amount]) => ({ name: funds.find((f) => f.id === id)?.name ?? id, amount })).sort((a, b) => b.amount - a.amount);
  }

  short(n: number): string {
    return moneyShort(n);
  }

  exact(n: number): string {
    return moneyExact(n);
  }

  date(iso: string): string {
    return day(iso);
  }
}
