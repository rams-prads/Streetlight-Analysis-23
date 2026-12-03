import { Component, EventEmitter, Input, OnInit, Output, inject, signal } from '@angular/core';
import { WaterAccess } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../../shared/frame/page-header.component';
import { PjDatePipe, PjMoneyPipe, PjPercentPipe } from '../../../shared/format/pj-format.pipes';
import { moneyShort, plural } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FigureComponent, PjTask, ProgressComponent, SkeletonComponent, TaskListComponent,
} from '../../../shared/ui';

/** Counts from GET /dashboard/work: only the kinds of work this person's role does are present. */
type WorkCounts = { [kind: string]: { count: number; late: number } };

interface WardRow {
  wardNumber: number | null;
  wardName: string | null;
  demand: number;
  collection: number;
  balance: number;
  efficiencyPercent: number | null;
}

interface Action {
  label: string;
  icon: string;
  go: string;
}

/** Below this share collected, a ward's bar turns red and says "low" (the threshold is stated on the screen). */
const LOW_COLLECTION_PERCENT = 50;

/** Each kind of work: its plain name, where it is done, and whether it needs a decision (listed first). */
const WORK: { [kind: string]: { label: string; go: string; urgent: boolean } } = {
  approvals: { label: 'Approvals waiting for you', go: 'approvals', urgent: true },
  applications: { label: 'Applications waiting for you', go: 'applications', urgent: true },
  complaints: { label: 'Complaints to answer', go: 'complaints/complaints', urgent: false },
  readings: { label: 'Meter readings to check', go: 'readings', urgent: false },
  orders: { label: 'Disconnections and reconnections to carry out', go: 'arrears/orders', urgent: false },
  illegal: { label: 'Suspected illegal connections to inspect', go: 'complaints/illegal', urgent: false },
  dayCloses: { label: 'Day-end closings to count', go: 'collection/dayclose', urgent: false },
};

/**
 * Water home for staff (PUROJAS spec 7.1), laid out like the Property Tax home: a one-sentence answer under the greeting, the
 * main action on the right, the work waiting for this person, then (for those who see reports) at most three figures and
 * the wards, lowest collection first (WB-64). What appears depends on the role's permissions (WB-NF-10).
 */
@Component({
  selector: 'app-water-overview',
  standalone: true,
  imports: [
    IconComponent, PageHeaderComponent, TaskListComponent, EmptyStateComponent, ErrorStateComponent, SkeletonComponent, FigureComponent,
    ProgressComponent, PjMoneyPipe, PjPercentPipe, PjDatePipe,
  ],
  templateUrl: './water-overview.component.html',
})
export class WaterOverviewComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  /** "Good morning, Ravi", from the shell. */
  @Input() greeting = '';
  /** The role and area ("Water section officer · Wards 1–5"), shown when there is no answer to give. */
  @Input() roleLine = '';
  @Output() navigate = new EventEmitter<string>();
  private water = inject(WaterService);
  i18n = inject(WaterI18nService);
  readonly lowBelow = LOW_COLLECTION_PERCENT;

  dash = signal<any | null>(null);
  dashFailed = signal(false);
  work = signal<WorkCounts | null>(null);
  workFailed = signal(false);

  ngOnInit(): void {
    this.load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  load(): void {
    this.workFailed.set(false);
    this.water.get<WorkCounts>('/dashboard/work').subscribe({
      next: (w) => this.work.set(w),
      error: () => this.workFailed.set(true),
    });
    if (this.can('reports.view')) {
      this.dashFailed.set(false);
      this.water.get('/dashboard/commissioner').subscribe({
        next: (d) => this.dash.set(d),
        error: () => this.dashFailed.set(true),
      });
    }
  }

  /** The main action and at most one secondary action for the page header (spec 4.4), most used first. */
  actions(): Action[] {
    const list: Action[] = [];
    // field staff and meter readers start their day in the field; officers also hold field.execute but start at their desk
    const fieldFirst = (this.can('field.execute') || this.can('reading.capture')) && !this.can('approval.decide');
    if (fieldFirst) list.push({ label: this.can('field.execute') ? 'Start field work' : 'Read meters', icon: 'ri-walk-line', go: 'field' });
    if (this.can('payment.collect')) list.push({ label: 'Take a payment', icon: 'ri-hand-coin-line', go: 'collection/counter' });
    if (this.can('connection.view')) list.push({ label: 'Find a connection', icon: 'ri-search-line', go: 'connections' });
    if (this.can('application.create')) list.push({ label: 'New application', icon: 'ri-add-line', go: 'applications' });
    if (!this.can('payment.collect') && this.can('reports.view')) list.push({ label: 'Open reports', icon: 'ri-bar-chart-box-line', go: 'reports/dcb' });
    return list.slice(0, 2);
  }

  /** Work waiting for this person, decisions first; nothing waiting is not listed. */
  tasks(): (PjTask & { go: string; urgent: boolean })[] {
    const w = this.work() || {};
    return Object.keys(WORK)
      .filter((k) => (w[k]?.count || 0) > 0)
      .map((k) => ({
        id: k, label: WORK[k].label, count: w[k].count, go: WORK[k].go, urgent: WORK[k].urgent || w[k].late > 0,
        tag: w[k].late ? `${w[k].late} late` : undefined, tone: w[k].late ? ('problem' as const) : undefined,
      }))
      .sort((x, y) => Number(y.urgent) - Number(x.urgent));
  }

  /** Whether this person's role has any work counted here at all (a cashier who only collects has none). */
  hasWork(): boolean {
    return !!this.work() && Object.keys(this.work()!).length > 0;
  }

  openTask(row: PjTask): void {
    const t = this.tasks().find((x) => x.id === row.id);
    if (t) this.navigate.emit(t.go);
  }

  /**
   * The one-sentence answer under the greeting: what is still to collect this year, then how many things need this person.
   * With neither, the role and area.
   */
  answer(): string {
    const parts: string[] = [];
    const d = this.dash();
    if (d) parts.push(`${moneyShort(d.ytdBalance)} of water charges still to collect this year.`);
    if (this.hasWork()) {
      const n = this.tasks().reduce((sum, t) => sum + (t.count || 0), 0);
      parts.push(n ? `${plural(n, 'thing')} ${n === 1 ? 'needs' : 'need'} you today.` : 'Nothing needs you right now.');
    }
    return parts.length ? parts.join(' ') : this.roleLine;
  }

  /** Whether this role answers for collection across wards (officers, the Commissioner), not a single counter. */
  showWards(): boolean {
    return this.can('arrears.manage') || this.can('approval.decide');
  }

  /** The weakest wards, lowest share collected first. */
  wards(): WardRow[] {
    const rows: WardRow[] = this.dash()?.weakestWards || [];
    return [...rows].sort((a, b) => (a.efficiencyPercent ?? 0) - (b.efficiencyPercent ?? 0));
  }

  wardLabel(w: WardRow): string {
    const name = w.wardName && String(w.wardName) !== String(w.wardNumber) ? ` · ${w.wardName}` : '';
    return `Ward ${w.wardNumber}${name} · ${moneyShort(w.balance)} still to collect`;
  }
}
