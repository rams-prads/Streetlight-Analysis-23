import { AfterViewInit, Component, ElementRef, OnDestroy, computed, input, signal, viewChild } from '@angular/core';
import { TrlCurve, TrlSeason } from '../../../core/models/trl.model';

interface Band { from: string; to: string; label: string; cls: string }
interface Tick { x: number; label: string }

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const DAY_MS = 864e5;

function ms(iso: string): number {
  const [y, m, d] = iso.split('-').map(Number);
  return Date.UTC(y, m - 1, d);
}

function iso(t: number): string {
  const d = new Date(t);
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}-${String(d.getUTCDate()).padStart(2, '0')}`;
}

function dayText(value: string): string {
  const [y, m, d] = value.split('-').map(Number);
  return `${d} ${MONTHS[m - 1]} ${y}`;
}

/**
 * The renewal season as one picture (TRL-T07, T20): renewals added up day by day from the day the season opened, over the
 * on-time, 25% and 50% late-fee periods, against the licences that ended on 31 March. The gap to that line is the trades not
 * renewed. Hover any day to read it. The line draws itself in once, and not for people who turn motion off.
 */
@Component({
  selector: 'app-trl-season-chart',
  standalone: true,
  template: `
    <div class="trl-season" #box>
      <svg [attr.viewBox]="'0 0 ' + w() + ' ' + h" [attr.width]="w()" [attr.height]="h" role="img" [attr.aria-label]="spoken()"
        (mousemove)="hover($event)" (mouseleave)="hoverAt.set(-1)">
        <defs>
          <pattern id="trl-hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="7" height="7" class="trl-hatch-bg"></rect><line x1="0" y1="0" x2="0" y2="7" class="trl-hatch-line"></line>
          </pattern>
          <linearGradient id="trl-area-fade" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" class="trl-area-top"></stop><stop offset="1" class="trl-area-bottom"></stop>
          </linearGradient>
        </defs>
        @for (b of bandBoxes(); track b.label) {
          <rect [attr.x]="b.x" [attr.y]="m.t" [attr.width]="b.width" [attr.height]="h - m.t - m.b" [class]="'trl-band ' + b.cls"></rect>
          @if (b.width > 60) { <text [attr.x]="b.x + 8" [attr.y]="m.t - 9" [class]="'trl-band-label ' + b.cls">{{ b.label }}</text> }
        }
        @for (g of grid(); track g.v) {
          <line [attr.x1]="m.l" [attr.x2]="w() - m.r" [attr.y1]="g.y" [attr.y2]="g.y" class="trl-grid-line"></line>
          <text [attr.x]="m.l - 8" [attr.y]="g.y + 4" class="trl-axis" text-anchor="end">{{ g.label }}</text>
        }
        @for (t of ticks(); track t.label + t.x) { <text [attr.x]="t.x" [attr.y]="h - 8" class="trl-axis" text-anchor="middle">{{ t.label }}</text> }
        <path [attr.d]="area()" class="trl-season-area"></path>
        <path #line [attr.d]="path()" class="trl-season-line" [class.drawing]="drawing()"></path>
        @if (endedY() !== null) {
          <line [attr.x1]="m.l" [attr.x2]="todayX()" [attr.y1]="endedY()" [attr.y2]="endedY()" class="trl-ended-line"></line>
          <text [attr.x]="m.l + 8" [attr.y]="endedLabelY()" class="trl-ended-label">{{ n(season().ended) }} licences ended on {{ day(endedOn()) }}</text>
        }
        <line [attr.x1]="todayX()" [attr.x2]="todayX()" [attr.y1]="m.t" [attr.y2]="h - m.b" class="trl-today-line"></line>
        <text [attr.x]="todayX()" [attr.y]="h - 8" class="trl-today-label" text-anchor="middle">{{ shortDay(season().today) }}</text>
        @if (season().notRenewed && endedY() !== null) {
          <path [attr.d]="'M' + (todayX() + 6) + ',' + (endedY()! + 1) + 'h6V' + (renewedY() - 1) + 'h-6'" class="trl-gap"></path>
          <text [attr.x]="todayX() + 17" [attr.y]="(endedY()! + renewedY()) / 2 + 4.5" class="trl-gap-label">{{ n(season().notRenewed) }} not renewed</text>
        }
        <circle [attr.cx]="todayX()" [attr.cy]="renewedY()" r="5.5" class="trl-now-dot"></circle>
        <text [attr.x]="todayX() - 10" [attr.y]="renewedY() + 21" class="trl-now-label" text-anchor="end">{{ n(season().renewed) }} renewed</text>
        @if (nextBox(); as nb) {
          <text [attr.x]="nb.cx" [attr.y]="nb.cy" class="trl-next-label" text-anchor="middle">{{ n(season().next.ending) }} licences</text>
          <text [attr.x]="nb.cx" [attr.y]="nb.cy + 17" class="trl-axis" text-anchor="middle">end {{ day(season().yearEnds) }}</text>
        }
        @if (hoverPoint(); as hp) {
          <line [attr.x1]="hp.x" [attr.x2]="hp.x" [attr.y1]="m.t" [attr.y2]="h - m.b" class="trl-hair"></line>
          <circle [attr.cx]="hp.x" [attr.cy]="hp.y" r="4" class="trl-hair-dot"></circle>
        }
      </svg>
      @if (hoverPoint(); as hp) {
        <div class="trl-tip" [style.left.px]="hp.tipX" [style.top.px]="hp.tipY" aria-hidden="true">
          <b>{{ day(hp.date) }}</b><br />{{ n(hp.count) }} renewed so far<br /><span class="trl-muted">{{ hp.that ? hp.that + ' that day, ' + hp.when : 'none that day' }}</span>
        </div>
      }
    </div>
  `,
})
export class TrlSeasonChartComponent implements AfterViewInit, OnDestroy {
  readonly season = input.required<TrlSeason>();
  readonly curve = input.required<TrlCurve>();
  private box = viewChild.required<ElementRef<HTMLElement>>('box');
  private line = viewChild<ElementRef<SVGPathElement>>('line');
  readonly w = signal(760);
  readonly h = 300;
  readonly m = { l: 50, r: 16, t: 28, b: 28 };
  readonly hoverAt = signal(-1);
  readonly drawing = signal(false);
  private observer?: ResizeObserver;

  /** The season runs from the day renewals opened to the day next season's licences end. */
  private readonly start = computed(() => ms(this.season().seasonOpened));
  private readonly end = computed(() => ms(this.season().yearEnds) + DAY_MS);
  readonly x = (d: string) => this.m.l + ((ms(d) - this.start()) / (this.end() - this.start())) * (this.w() - this.m.l - this.m.r);
  private readonly top = computed(() => Math.max(250, Math.ceil((Math.max(this.season().ended, this.season().renewed) * 1.08) / 250) * 250));
  readonly y = (v: number) => this.m.t + (1 - v / this.top()) * (this.h - this.m.t - this.m.b);

  readonly endedOn = computed(() => iso(ms(this.season().yearStarts) - DAY_MS));
  readonly todayX = computed(() => this.x(this.season().today));
  readonly renewedY = computed(() => this.y(this.season().renewed));
  readonly endedY = computed(() => (this.season().ended ? this.y(this.season().ended) : null));
  readonly endedLabelY = computed(() => {
    const y = this.endedY() ?? 0;
    return y - 7 < this.m.t + 18 ? y + 16 : y - 7;
  });

  /** On time until the year starts, then one band per late-fee step, then next season. */
  readonly bands = computed<Band[]>(() => {
    const s = this.season();
    const out: Band[] = [{ from: s.seasonOpened, to: s.yearStarts, label: 'On time', cls: 'ok' }];
    const year = Number(s.yearStarts.slice(0, 4));
    const steps = s.lateSteps.map((st) => {
      const [mo, d] = st.from.split('-').map(Number);
      return { from: iso(Date.UTC(mo >= 4 ? year : year + 1, mo - 1, d)), percent: st.percent };
    });
    steps.forEach((st, i) => {
      const to = i + 1 < steps.length ? steps[i + 1].from : s.next.opensOn;
      if (st.from > out[out.length - 1].from) out.push({ from: st.from, to, label: `${st.percent}% more`, cls: st.percent >= 50 ? 'hi' : 'late' });
    });
    if (out.length === 1) out[0].to = s.next.opensOn;
    out.push({ from: s.next.opensOn, to: iso(this.end()), label: 'Next season', cls: 'next' });
    return out;
  });
  readonly bandBoxes = computed(() => this.bands().map((b) => ({ ...b, x: this.x(b.from), width: Math.max(0, this.x(b.to) - this.x(b.from)) })));

  readonly grid = computed(() => {
    const top = this.top();
    const step = top >= 2000 ? 500 : 250;
    const out = [];
    for (let v = 0; v < top; v += step) out.push({ v, y: this.y(v), label: v.toLocaleString('en-IN') });
    return out;
  });

  readonly ticks = computed<Tick[]>(() => {
    const out: Tick[] = [];
    const first = new Date(this.start());
    const narrow = this.w() < 620;
    for (let k = 0; k < 16; k++) {
      const t = Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + k, 15);
      if (t >= this.end()) break;
      const x = this.x(iso(t));
      if (Math.abs(x - this.todayX()) < 34 || (narrow && k % 3)) continue;
      const d = new Date(t);
      out.push({ x, label: MONTHS[d.getUTCMonth()] + (d.getUTCMonth() === 0 ? ' ' + d.getUTCFullYear() : '') });
    }
    return out;
  });

  readonly path = computed(() => this.curve().points.map((p, i) => `${i ? 'L' : 'M'}${this.x(p.date).toFixed(1)},${this.y(p.count).toFixed(1)}`).join(''));
  readonly area = computed(() => {
    const pts = this.curve().points;
    if (!pts.length) return '';
    return `${this.path()}L${this.x(pts[pts.length - 1].date).toFixed(1)},${this.y(0)}L${this.x(pts[0].date).toFixed(1)},${this.y(0)}Z`;
  });

  readonly nextBox = computed(() => {
    const b = this.bandBoxes().find((x) => x.cls === 'next');
    if (!b || b.width < 90) return null;
    return { cx: b.x + b.width / 2, cy: this.m.t + (this.h - this.m.t - this.m.b) * 0.58 };
  });

  readonly hoverPoint = computed(() => {
    const i = this.hoverAt();
    const pts = this.curve().points;
    if (i < 0 || i >= pts.length) return null;
    const p = pts[i];
    const x = this.x(p.date);
    const yv = this.y(p.count);
    const s = this.season();
    const when = p.date < s.yearStarts ? 'on time' : `at ${this.bands().find((b) => p.date >= b.from && p.date < b.to)?.label ?? 'late'}`;
    return { ...p, x, y: yv, when, tipX: Math.min(Math.max(x - 90, 0), this.w() - 180), tipY: Math.max(yv - 86, 0) };
  });

  readonly spoken = computed(() => {
    const s = this.season();
    return `Renewals for ${s.yearLabel}: ${s.renewed.toLocaleString('en-IN')} of the ${s.ended.toLocaleString('en-IN')} licences that ended on ${dayText(this.endedOn())} ` +
      `are renewed; ${s.notRenewed.toLocaleString('en-IN')} are not.`;
  });

  readonly n = (v: number) => v.toLocaleString('en-IN');
  readonly day = dayText;
  shortDay(value: string): string {
    return dayText(value).replace(/ \d{4}$/, '');
  }

  ngAfterViewInit(): void {
    const el = this.box().nativeElement;
    this.observer = new ResizeObserver(() => this.w.set(Math.max(320, Math.round(el.clientWidth))));
    this.observer.observe(el);
    this.w.set(Math.max(320, Math.round(el.clientWidth)));
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      queueMicrotask(() => {
        const p = this.line()?.nativeElement;
        if (!p) return;
        const length = p.getTotalLength();
        p.style.strokeDasharray = `${length}`;
        p.style.strokeDashoffset = `${length}`;
        p.getBoundingClientRect();
        this.drawing.set(true);
        requestAnimationFrame(() => (p.style.strokeDashoffset = '0'));
        setTimeout(() => {
          p.style.strokeDasharray = '';
          p.style.strokeDashoffset = '';
          this.drawing.set(false);
        }, 1400);
      });
    }
  }

  ngOnDestroy(): void {
    this.observer?.disconnect();
  }

  hover(event: MouseEvent): void {
    const svg = event.currentTarget as SVGSVGElement;
    const px = event.clientX - svg.getBoundingClientRect().left;
    const t = this.start() + ((px - this.m.l) / (this.w() - this.m.l - this.m.r)) * (this.end() - this.start());
    const i = Math.round((t - this.start()) / DAY_MS);
    this.hoverAt.set(i >= 0 && i < this.curve().points.length ? i : -1);
  }
}
