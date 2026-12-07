import { Component, ElementRef, OnDestroy, computed, inject, input, output, signal } from '@angular/core';
import { moneyExact, moneyShort } from '../../../shared/format/pj-format';
import { AheadPlan, DAY, dayLong, dayShort, isoOf } from './ahead-plan';

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const L = 60;
const R = 16;
const T = 24;
let nextId = 0;

/** A scale step of 1, 2, 2.5 or 5 times a power of ten, about five steps over the range. */
function niceStep(range: number): number {
  const raw = Math.max(range, 1) / 5, power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? raw;
}

/**
 * The balance line: what was held each day (solid) and what is expected from tomorrow (dashed), with a dot for each day
 * something is expected, the lowest point, the safety line, and today. It is drawn at its real width, so its words stay
 * the same size however wide the page is. Hover gives the day; a dot opens what falls on it.
 */
@Component({
  selector: 'app-fin-runway-chart',
  standalone: true,
  host: { class: 'fa-chart' },
  template: `
    @if (g(); as c) {
      <svg [attr.viewBox]="'0 0 ' + c.W + ' ' + c.H" [attr.width]="c.W" [attr.height]="c.H" role="group" [attr.aria-label]="c.label"
        (mousemove)="hover($event)" (mouseleave)="tip.set(null)">
        <defs>
          <pattern [attr.id]="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="6" height="6" class="fa-hatch-bg"></rect><line x1="0" x2="0" y1="0" y2="6" class="fa-hatch-line"></line>
          </pattern>
        </defs>
        @if (c.under) { <rect class="fa-under" [attr.x]="L" [attr.y]="c.under.y" [attr.width]="c.W - R - L" [attr.height]="c.under.h"></rect> }
        @for (k of c.ticks; track k.v) {
          <line class="fa-grid" [attr.x1]="L" [attr.x2]="c.W - R" [attr.y1]="k.y" [attr.y2]="k.y"></line>
          <text class="fa-tick" [attr.x]="L - 8" [attr.y]="k.y + 4" text-anchor="end">{{ k.text }}</text>
        }
        @for (m of c.months; track m.x) {
          <line class="fa-month" [attr.x1]="m.x" [attr.x2]="m.x" [attr.y1]="T" [attr.y2]="c.base"></line>
          <text class="fa-tick" [attr.x]="m.x + 5" [attr.y]="c.H - 7">{{ m.text }}</text>
        }
        @if (!closer()) {
          <path class="fa-area-held" [attr.d]="c.areaPast"></path>
          <path class="fa-area-ahead" [attr.fill]="'url(#' + hatch + ')'" [attr.d]="c.areaNext"></path>
        }
        @if (c.floor) {
          <line class="fa-floor" [attr.x1]="L" [attr.x2]="c.W - R" [attr.y1]="c.floor.y" [attr.y2]="c.floor.y"></line>
          <text class="fa-floor-label" [attr.x]="L + 6" [attr.y]="c.floor.y - 6">Safety line {{ c.floor.text }}</text>
        }
        <path class="fa-line-held" [attr.d]="c.linePast"></path>
        <path class="fa-line-ahead" [attr.d]="c.lineNext"></path>
        <line class="fa-now" [attr.x1]="c.now.x" [attr.x2]="c.now.x" [attr.y1]="T - 8" [attr.y2]="c.base"></line>
        <text class="fa-label" [attr.x]="c.now.x - 8" [attr.y]="T - 10" text-anchor="end">Today {{ c.now.text }}</text>
        <circle class="fa-now-dot" [attr.cx]="c.now.x" [attr.cy]="c.now.y" r="5"></circle>
        @for (d of c.dots; track d.day) {
          <circle class="fa-dot" [class.in]="d.sum > 0" [class.hot]="d.hot" [attr.cx]="d.x" [attr.cy]="d.y" [attr.r]="d.r" tabindex="0" role="button"
            [attr.aria-label]="d.label" (click)="pick.emit(d.day)" (keydown.enter)="pick.emit(d.day)" (keydown.space)="$event.preventDefault(); pick.emit(d.day)"></circle>
        }
        @if (c.low) {
          <circle class="fa-low-dot" [attr.cx]="c.low.x" [attr.cy]="c.low.y" r="5"></circle>
          <text class="fa-label fa-low" [attr.x]="c.low.x" [attr.y]="c.low.y + 22" [attr.text-anchor]="c.low.anchor">{{ c.low.text }}</text>
        }
        <text class="fa-label fa-end" [attr.x]="c.W - R" [attr.y]="c.endY - 12" text-anchor="end">{{ c.endText }}</text>
        @if (tip(); as t) { <line class="fa-cross" [attr.x1]="t.x" [attr.x2]="t.x" [attr.y1]="T" [attr.y2]="c.base"></line> }
      </svg>
      @if (tip(); as t) {
        <div class="fa-tip" role="status" [style.left.px]="t.left" [style.top.px]="t.top">
          <span>{{ t.when }}</span><b>{{ t.amount }}</b>
          @for (x of t.items; track $index) { <span class="fa-tip-item">{{ x }}</span> }
        </div>
      }
    }
  `,
})
export class FinRunwayChartComponent implements OnDestroy {
  readonly height = input(250);
  readonly pick = output<string>();

  readonly plan = inject(AheadPlan);
  private host = inject<ElementRef<HTMLElement>>(ElementRef);
  readonly hatch = `fa-hatch-${++nextId}`;
  readonly L = L;
  readonly R = R;
  readonly T = T;
  readonly width = signal(0);
  readonly closer = this.plan.closer;
  readonly tip = signal<{ x: number; left: number; top: number; when: string; amount: string; items: string[] } | null>(null);
  private observer = new ResizeObserver((entries) => this.width.set(Math.floor(entries[0].contentRect.width)));

  constructor() {
    this.observer.observe(this.host.nativeElement);
  }

  ngOnDestroy(): void {
    this.observer.disconnect();
  }

  readonly g = computed(() => {
    const f = this.plan.forecast(), W = this.width(), H = this.height();
    if (!f || W < 200) return null;
    const base = H - 24, floor = this.plan.floor(), closer = this.closer(), hot = this.plan.hot();
    const values = f.past.concat(f.next).map((p) => p[1]);
    const max = Math.max(...values, floor), min = Math.min(...values);
    let step = niceStep(max - (closer ? min : Math.min(min, 0)));
    let top = Math.ceil((max * 1.06) / step) * step || step;
    let bottom = closer ? Math.floor((min * 0.97) / step) * step : Math.min(0, Math.floor(min / step) * step);
    if (closer && bottom === top) bottom -= step;
    if ((top - bottom) / step > 7) { step *= 2; top = Math.ceil(top / step) * step; bottom = Math.floor(bottom / step) * step; }
    const x = (ms: number) => L + ((ms - f.from) / (f.to - f.from || DAY)) * (W - L - R);
    const y = (v: number) => base - ((v - bottom) / (top - bottom || 1)) * (base - T);
    const line = (pts: [number, number][]) => pts.map((p, i) => `${i ? 'L' : 'M'}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join('');
    const ground = y(Math.max(bottom, 0));
    const area = (pts: [number, number][]) => `${line(pts)}L${x(pts[pts.length - 1][0]).toFixed(1)},${ground}L${x(pts[0][0]).toFixed(1)},${ground}Z`;
    const ticks = [];
    for (let v = bottom; v <= top + step / 2; v += step) ticks.push({ v, y: y(v), text: v ? moneyShort(v) : '0' });
    const months = [];
    for (let d = new Date(f.from); d.getTime() <= f.to; d = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1))) {
      const t = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1);
      if (t < f.from) continue;
      months.push({ x: x(t), text: `${MON[d.getUTCMonth()]}${d.getUTCMonth() === 0 ? ' ' + d.getUTCFullYear() : ''}` });
    }
    const byDay = new Map<string, { sum: number; ids: string[]; names: string[] }>();
    for (const e of f.events) {
      const k = byDay.get(e.date) ?? { sum: 0, ids: [], names: [] };
      k.sum += this.plan.effectOf(e);
      k.ids.push(e.id);
      k.names.push(e.what);
      byDay.set(e.date, k);
    }
    const scale = Math.sqrt(Math.max(...[...byDay.values()].map((k) => Math.abs(k.sum)), 1));
    const dots = [...byDay].flatMap(([day, k]) => {
      const p = f.next.find((q) => isoOf(q[0]) === day);
      if (!p || !k.sum) return [];
      return [{ day, sum: k.sum, x: x(p[0]), y: y(p[1]), r: 3.5 + 5.5 * Math.sqrt(Math.abs(k.sum)) / scale, hot: !!hot && k.ids.includes(hot),
        label: `${dayLong(day)}: ${k.names.join(', ')}, ${k.sum > 0 ? 'in' : 'out'} ${moneyExact(Math.abs(k.sum))}` }];
    });
    const lowX = x(f.low[0]);
    const low = f.low[0] !== f.now ? { x: lowX, y: y(f.low[1]), anchor: lowX > W - 200 ? 'end' : lowX < L + 140 ? 'start' : 'middle',
      text: `Lowest ${moneyShort(f.low[1])}, ${dayShort(isoOf(f.low[0]))}` } : null;
    const what = this.plan.view() === 'free' ? 'Money free to use' : 'All money';
    return {
      W, H, base, ticks, months, dots, low,
      areaPast: area(f.past), areaNext: area(f.next), linePast: line(f.past), lineNext: line(f.next),
      now: { x: x(f.now), y: y(f.today), text: moneyShort(f.today) },
      floor: floor > bottom && floor < top ? { y: y(floor), text: moneyShort(floor) } : null,
      under: f.below && floor > bottom ? { y: y(Math.min(floor, top)), h: base - y(Math.min(floor, top)) } : null,
      endY: y(f.end), endText: moneyShort(f.end),
      x, from: f.from, to: f.to,
      label: `${what} from ${dayLong(isoOf(f.from))}: ${moneyExact(f.today)} today, ${moneyExact(f.end)} expected on ${dayLong(isoOf(f.to))}, lowest ${moneyExact(f.low[1])} on ${dayLong(isoOf(f.low[0]))}`,
    };
  });

  hover(event: MouseEvent): void {
    const c = this.g(), f = this.plan.forecast();
    if (!c || !f) return;
    const box = (event.currentTarget as SVGElement).getBoundingClientRect();
    const vx = event.clientX - box.left;
    const t = Math.max(f.from, Math.min(f.to, f.from + Math.round((((vx - L) / (c.W - L - R)) * (f.to - f.from)) / DAY) * DAY));
    const point = (t > f.now ? f.next : f.past).find((p) => p[0] === t) ?? f.past[f.past.length - 1];
    const day = isoOf(point[0]);
    const that = f.events.filter((e) => e.date === day && this.plan.effectOf(e));
    const items = that.slice(0, 4).map((e) => `${e.what} ${e.amount > 0 ? '+' : '−'} ${moneyShort(Math.abs(e.amount))}`);
    if (that.length > 4) items.push(`and ${that.length - 4} more`);
    const px = c.x(point[0]);
    this.tip.set({
      x: px, left: Math.min(px + 14, c.W - 250), top: Math.max(event.clientY - box.top + 14, 0),
      when: `${dayLong(day)}${point[0] > f.now ? ', expected' : ''}`, amount: moneyExact(point[1]), items,
    });
  }
}
