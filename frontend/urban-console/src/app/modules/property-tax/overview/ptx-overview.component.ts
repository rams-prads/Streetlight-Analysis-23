import { Component, EventEmitter, Input, OnInit, Output, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Ageing, Defaulter, PtxAccess } from '../../../core/models/ptx.model';
import { PtxService } from '../../../core/services/ptx.service';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { DialogService } from '../../../core/services/dialog.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../../shared/frame/page-header.component';
import { PjDatePipe, PjMoneyPipe, PjPercentPipe, PjPluralPipe } from '../../../shared/format/pj-format.pipes';
import { moneyShort, plural } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, FigureComponent, PjTask, ProgressComponent, SkeletonComponent, TaskListComponent,
} from '../../../shared/ui';
import { errorText } from '../ptx-utils';

interface MyDay {
  total: number;
  receipts: number;
}

interface MyEfficiency {
  collection: number;
  target: number | null;
  achievementPercent: number | null;
}

interface WardRow {
  wardNumber: string;
  wardName: string;
  due: number;
  collection: number;
  balance: number;
  efficiencyPercent: number | null;
}

interface Task {
  key: string;
  label: string;
  count: number;
  urgent: boolean;
  /** A short status word beside the count, e.g. "3 late". */
  tag?: string;
  go: string;
}

interface Action {
  label: string;
  icon: string;
  go: string;
}

/** Below this share collected, a ward's bar turns red and says "low" (the threshold is stated on the screen). */
const LOW_COLLECTION_PERCENT = 50;

/**
 * Home for staff (PUROJAS spec 7.1): a one-sentence answer under the greeting, the main action on the right, the things this
 * person should do next, then (for those who see reports) at most three figures and the wards, lowest collection first.
 * What appears depends on the role's permissions (PT-NF-10); the Commissioner's figures come from the dashboard (PT-48).
 */
@Component({
  selector: 'app-ptx-overview',
  standalone: true,
  imports: [
    IconComponent, PageHeaderComponent, TaskListComponent, EmptyStateComponent, SkeletonComponent, FigureComponent, ProgressComponent,
    PjMoneyPipe, PjPercentPipe, PjPluralPipe, PjDatePipe,
  ],
  templateUrl: './ptx-overview.component.html',
})
export class PtxOverviewComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  /** Counts the shell already loaded for the sidebar. */
  @Input() badges: { [k: string]: number } = {};
  /** "Good morning, Ravi", from the shell. */
  @Input() greeting = '';
  /** The role and area ("Revenue Officer · Wards 1–5"), shown when there is no answer to give. */
  @Input() roleLine = '';
  @Output() navigate = new EventEmitter<string>();
  private ptx = inject(PtxService);
  private dialog = inject(DialogService);
  private router = inject(Router);
  i18n = inject(PtxI18nService);
  readonly lowBelow = LOW_COLLECTION_PERCENT;

  dash = signal<any | null>(null);
  pending = signal<{ [step: string]: number }>({});
  overdueComplaints = signal(0);
  loaded = signal(false);
  myToday = signal<MyDay | null>(null);
  myEff = signal<MyEfficiency | null>(null);
  myDefaulters = signal<Defaulter[]>([]);

  readonly stepLabels: { [code: string]: string } = {
    DOC_CHECK: 'Documents to check',
    FIELD_INSPECTION: 'Site visits to make',
    APPROVAL: 'Applications to approve',
    NOTICE: 'Objection periods running',
  };

  ngOnInit(): void {
    this.load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  /** Officers and inspectors move applications along; counter staff and the Commissioner only look them up. */
  actsOnCases(): boolean {
    return this.can('case.view') && this.can('property.edit');
  }

  /** Whether this person has a to-do list at all (counter staff start from the actions instead). */
  hasWork(): boolean {
    return this.actsOnCases() || ['complaint.work', 'approval.decide', 'rates.approve', 'petition.decide', 'survey.review', 'integration.run'].some((p) => this.can(p));
  }

  /** A field collector sees their own numbers here, not the full Reports section (PT-NF-10). */
  collectorOnly(): boolean {
    return this.can('reports.view.own') && !this.can('reports.view');
  }

  load(): void {
    const fail = (e: unknown) => this.dialog.showToast(errorText(e), 'error');
    if (this.can('reports.view')) this.ptx.get('/dashboard/commissioner').subscribe({ next: (d) => this.dash.set(d), error: fail });
    if (this.actsOnCases()) {
      this.ptx.get('/cases-summary/pending').subscribe({ next: (p) => { this.pending.set(p); this.loaded.set(true); }, error: fail });
    } else {
      this.loaded.set(true);
    }
    if (this.can('complaint.work')) this.ptx.get('/complaints', { overdue: 'true', limit: 1 }).subscribe({ next: (r) => this.overdueComplaints.set(r.total), error: fail });
    if (this.collectorOnly()) {
      this.ptx.get('/reports/daily-collection').subscribe({ next: (d) => this.myToday.set({ total: d.total, receipts: d.receipts }), error: fail });
      this.ptx.get('/reports/efficiency', { by: 'collector', view: 'YTD' }).subscribe({ next: (r) => this.myEff.set(r.rows[0] || null), error: fail });
      this.ptx.get<Ageing>('/arrears/ageing', { limit: 5 }).subscribe({ next: (a) => this.myDefaulters.set(a.defaulters.items), error: fail });
    }
  }

  /** Jumps straight to this property's record, where the dues and a "Take payment" button are waiting. */
  openProperty(upin: string): void {
    this.router.navigate(['/modules/ptx', 'properties'], { queryParams: { upin } });
  }

  /** The main action and at most one secondary action for the page header (spec 4.4), most used first. */
  actions(): Action[] {
    const list: Action[] = [];
    // inspectors start their day in the field; everyone else who collects starts at the counter
    const fieldFirst = this.can('survey.capture') && !this.can('approval.decide');
    if (fieldFirst) list.push({ label: 'Start field work', icon: 'ri-walk-line', go: 'field/work' });
    if (this.can('payment.collect')) list.push({ label: 'Take a payment', icon: 'ri-hand-coin-line', go: 'collection/pay' });
    // a bill collector has no survey step, only notice.serve - this still gets them to the field screen
    if (this.can('notice.serve') && !fieldFirst) list.push({ label: 'Start field work', icon: 'ri-walk-line', go: 'field/work' });
    if (this.can('property.view')) list.push({ label: 'Find a property', icon: 'ri-search-line', go: 'properties' });
    if (this.can('case.create') && this.can('case.view')) list.push({ label: 'New application', icon: 'ri-add-line', go: 'cases/cases' });
    if (!this.can('payment.collect') && this.can('reports.view')) list.push({ label: 'Open reports', icon: 'ri-bar-chart-box-line', go: 'reports/dcb' });
    return list.slice(0, 2);
  }

  /** Work waiting for this person, most urgent first; nothing waiting is not listed. */
  tasks(): Task[] {
    const b = this.badges || {};
    const list: Task[] = [];
    // checking papers and visiting sites is for inspectors and officers; deciding, and the objection period, for officers
    const officer = this.can('approval.decide');
    for (const [code, n] of Object.entries(this.pending())) {
      if ((code === 'APPROVAL' || code === 'NOTICE') && !officer) continue;
      if (n > 0) list.push({ key: code, label: this.stepLabels[code] || code, count: n, urgent: code === 'APPROVAL', go: 'cases/cases' });
    }
    if ((b['approvals'] || 0) > 0) {
      list.push({ key: 'approvals', label: 'Approvals waiting for you', count: b['approvals'], urgent: true, go: 'approvals' });
    }
    if ((b['complaints'] || 0) > 0) {
      const late = this.overdueComplaints();
      list.push({ key: 'complaints', label: 'Complaints to answer', count: b['complaints'], urgent: late > 0, tag: late ? `${late} late` : undefined, go: 'cases/complaints' });
    }
    if ((b['petitions'] || 0) > 0) {
      list.push({ key: 'petitions', label: 'Petitions and appeals to decide', count: b['petitions'], urgent: true, go: 'cases/petitions' });
    }
    if ((b['surveys'] || 0) > 0) {
      list.push({ key: 'surveys', label: 'Field surveys to review', count: b['surveys'], urgent: false, go: 'field/review' });
    }
    if ((b['deeds'] || 0) > 0) {
      list.push({ key: 'deeds', label: 'Registered deeds to check', count: b['deeds'], urgent: false, go: 'connections/deeds' });
    }
    return list.sort((x, y) => Number(y.urgent) - Number(x.urgent));
  }

  /** The rows of "Needs your attention": a plain name, the count, and a red tag when some are late. */
  taskRows(): PjTask[] {
    return this.tasks().map((t) => ({ id: t.key, label: t.label, count: t.count, tag: t.tag, tone: t.tag ? 'problem' : undefined }));
  }

  openTask(row: PjTask): void {
    const t = this.tasks().find((x) => x.key === row.id);
    if (t) this.navigate.emit(t.go);
  }

  /**
   * The one-sentence answer under the greeting: what is still to collect (or what this collector took today), then how many
   * things need this person. With neither, the role and area.
   */
  answer(): string {
    const parts: string[] = [];
    const mine = this.myToday();
    const d = this.dash();
    if (this.collectorOnly() && mine) parts.push(`You have collected ${moneyShort(mine.total)} today.`);
    else if (d) parts.push(`${moneyShort(d.ytdBalance)} still to collect this year.`);
    if (this.hasWork() && this.loaded()) {
      const n = this.tasks().reduce((sum, t) => sum + t.count, 0);
      parts.push(n ? `${plural(n, 'thing')} ${n === 1 ? 'needs' : 'need'} you today.` : 'Nothing needs you right now.');
    }
    return parts.length ? parts.join(' ') : this.roleLine;
  }

  /** Whether this role is responsible for collection across wards (officers, Commissioner), not a single counter. */
  showWards(): boolean {
    return this.can('arrears.manage') || this.can('petition.decide') || this.can('approval.decide');
  }

  /** Wards with the lowest share collected first. */
  wards(): WardRow[] {
    const rows: WardRow[] = this.dash()?.weakestWards || [];
    return [...rows].sort((a, b) => (a.efficiencyPercent ?? 0) - (b.efficiencyPercent ?? 0));
  }

  wardLabel(w: WardRow): string {
    const name = w.wardName && w.wardName !== w.wardNumber ? ` · ${w.wardName}` : '';
    return `${this.i18n.t('ward')} ${w.wardNumber}${name} · ${moneyShort(w.balance)} still to collect`;
  }
}
