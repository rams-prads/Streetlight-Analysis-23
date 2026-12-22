import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { GrvAccess, GrvDashboard } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI } from '../../../shared/ui';
import { channelText, duration, happinessText, plural } from '../grv-utils';

/**
 * The grievance dashboard (GRV-G26) for the Commissioner, the grievance cell and department officers: what is open and late,
 * how each department does against its time limits, where complaints come from (a ward heat grid), what they are about, how
 * they came in, the daily trend and how happy citizens are with the work. Every chart also reads as a table, for screen readers.
 */
@Component({
  selector: 'app-grv-dashboard',
  standalone: true,
  imports: [...PJ_UI],
  templateUrl: './grv-dashboard.component.html',
})
export class GrvDashboardComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly plural = plural;
  readonly duration = duration;
  readonly happinessText = happinessText;
  readonly channelText = (c: string) => channelText(c, this.i18n.lang());
  readonly periods = [7, 30, 90, 365];

  readonly days = signal(30);
  readonly dept = signal('');
  readonly d = signal<GrvDashboard | null>(null);
  readonly failed = signal(false);

  /** The trend's tallest day, so the bars share one scale. */
  readonly trendMax = computed(() => Math.max(1, ...(this.d()?.trend ?? []).map((t) => Math.max(t.received, t.resolved))));
  /** Busiest ward by complaints received, for the heat grid's scale. */
  readonly wardMax = computed(() => Math.max(1, ...(this.d()?.wards ?? []).map((w) => w.received)));
  readonly catMax = computed(() => Math.max(1, ...(this.d()?.categories ?? []).map((c) => c.received)));
  readonly channelTotal = computed(() => (this.d()?.channels ?? []).reduce((s, c) => s + c.count, 0) || 1);
  readonly ratingTotal = computed(() => (this.d()?.ratings ?? []).reduce((s, r) => s + r.count, 0) || 1);
  /** Trend labels: one date every few bars, so they never crowd. */
  readonly labelEvery = computed(() => Math.max(1, Math.ceil((this.d()?.trend.length ?? 1) / 8)));

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.grv.get<GrvDashboard>('/dashboard', { days: this.days(), departmentCode: this.dept() }).subscribe({
      next: (d) => this.d.set(d),
      error: () => this.failed.set(true),
    });
  }

  setDays(n: number): void {
    this.days.set(n);
    this.load();
  }

  setDept(code: string): void {
    this.dept.set(code);
    this.load();
  }

  pct(v: number | null): string {
    return v === null || v === undefined ? '–' : `${v}%`;
  }

  /** 0..1, how hot a ward is: complaints received against the busiest ward. */
  heat(n: number): number {
    return Math.round((n / this.wardMax()) * 100) / 100;
  }

  shortDate(iso: string): string {
    const [, m, d] = iso.split('-').map(Number);
    return `${d} ${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][m - 1]}`;
  }
}
