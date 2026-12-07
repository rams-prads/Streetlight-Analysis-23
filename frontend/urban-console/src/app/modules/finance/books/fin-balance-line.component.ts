import { Component, ElementRef, OnDestroy, computed, inject, input, signal } from '@angular/core';
import { moneyExact, moneyShort } from '../../../shared/format/pj-format';
import { dateText } from '../../../shared/format/pj-format';

const L = 64;
const R = 12;
const T = 12;
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

function niceStep(range: number): number {
  const raw = Math.max(range, 1) / 4, power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? raw;
}

/** One account's balance at the end of each day, as a line, drawn at its real width; hover reads any day. */
@Component({
  selector: 'app-fin-balance-line',
  standalone: true,
  host: { class: 'fb-line' },
  template: `
    @if (g(); as c) {
      <svg [attr.viewBox]="'0 0 ' + c.W + ' ' + height()" [attr.width]="c.W" [attr.height]="height()" role="img" [attr.aria-label]="label()"
        (mousemove)="hover($event)" (mouseleave)="tip.set(null)">
        @for (k of c.ticks; track k.v) {
          <line class="fb-grid" [attr.x1]="L" [attr.x2]="c.W - R" [attr.y1]="k.y" [attr.y2]="k.y"></line>
          <text class="fb-tick" [attr.x]="L - 8" [attr.y]="k.y + 4" text-anchor="end">{{ k.text }}</text>
        }
        @for (m of c.months; track m.x) { <text class="fb-tick" [attr.x]="m.x + 4" [attr.y]="height() - 4">{{ m.text }}</text> }
        <path class="fb-area" [attr.d]="c.area"></path>
        <path class="fb-path" [attr.d]="c.line"></path>
        <circle class="fb-end" [attr.cx]="c.endX" [attr.cy]="c.endY" r="4"></circle>
        @if (tip(); as t) { <line class="fb-cross" [attr.x1]="t.x" [attr.x2]="t.x" [attr.y1]="T" [attr.y2]="c.base"></line> }
      </svg>
      @if (tip(); as t) { <div class="fb-tip" [style.left.px]="t.left"><span>{{ t.when }}</span><b>{{ t.amount }}</b></div> }
    }
  `,
})
export class FinBalanceLineComponent implements OnDestroy {
  /** [date, balance]: a balance in the account's own direction (more is more of what it normally holds). */
  readonly points = input.required<[string, number][]>();
  readonly height = input(150);
  readonly label = input('');
  private host = inject<ElementRef<HTMLElement>>(ElementRef);
  readonly L = L;
  readonly R = R;
  readonly T = T;
  readonly width = signal(0);
  readonly tip = signal<{ x: number; left: number; when: string; amount: string } | null>(null);
  private observer = new ResizeObserver((e) => this.width.set(Math.floor(e[0].contentRect.width)));

  constructor() {
    this.observer.observe(this.host.nativeElement);
  }

  ngOnDestroy(): void {
    this.observer.disconnect();
  }

  readonly g = computed(() => {
    const pts = this.points(), W = this.width(), H = this.height();
    if (pts.length < 2 || W < 200) return null;
    const base = H - 20, vals = pts.map((p) => p[1]);
    const lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
    const step = niceStep(hi - lo);
    const top = Math.ceil(hi / step) * step || step, bottom = Math.floor(lo / step) * step;
    const x = (i: number) => L + (i / (pts.length - 1)) * (W - L - R);
    const y = (v: number) => base - ((v - bottom) / (top - bottom || 1)) * (base - T);
    const line = pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p[1]).toFixed(1)}`).join('');
    const zero = y(0);
    const ticks = [];
    for (let v = bottom; v <= top + step / 2; v += step) ticks.push({ v, y: y(v), text: v ? moneyShort(v).replace('₹', v < 0 ? '−₹' : '₹') : '0' });
    const months = pts.map((p, i) => ({ p, i })).filter(({ p, i }) => p[0].endsWith('-01') || i === 0)
      .map(({ p, i }) => ({ x: x(i), text: `${MON[+p[0].slice(5, 7) - 1]}${p[0].slice(5, 7) === '01' ? ' ' + p[0].slice(0, 4) : ''}` }));
    return { W, base, ticks, months, line, area: `${line}L${x(pts.length - 1)},${zero}L${x(0)},${zero}Z`, endX: x(pts.length - 1), endY: y(vals[vals.length - 1]), x };
  });

  hover(e: MouseEvent): void {
    const c = this.g(), pts = this.points();
    if (!c) return;
    const box = (e.currentTarget as SVGElement).getBoundingClientRect();
    const i = Math.max(0, Math.min(pts.length - 1, Math.round(((e.clientX - box.left - L) / (c.W - L - R)) * (pts.length - 1))));
    const px = c.x(i);
    this.tip.set({ x: px, left: Math.min(px + 12, c.W - 200), when: dateText(pts[i][0]), amount: moneyExact(pts[i][1]) });
  }
}
