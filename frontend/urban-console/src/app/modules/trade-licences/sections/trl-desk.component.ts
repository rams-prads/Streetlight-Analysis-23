import { Component, OnInit, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { TrlAccess, TrlApplication, TrlApplicationRow, TrlDeskSummary } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonComponent, TagComponent } from '../../../shared/ui';
import { appStatusOf, clockText, errorText } from '../trl-utils';
import { TrlNotesComponent } from './desk/trl-notes.component';
import { TrlSheetComponent } from './desk/trl-sheet.component';

/** The tray's views: what waits for a decision, and what has moved on from the desk. */
const VIEWS = [
  { key: 'WITH_DESK', label: 'Waiting', one: 'application waiting', many: 'applications waiting' },
  { key: 'PAYMENT_DUE', label: 'Fee to pay', one: 'application with a fee to pay', many: 'applications with a fee to pay' },
  { key: 'RETURNED', label: 'Sent back', one: 'application sent back', many: 'applications sent back' },
  { key: 'ISSUED', label: 'Issued', one: 'licence issued', many: 'licences issued' },
  { key: 'REJECTED', label: 'Rejected', one: 'application rejected', many: 'applications rejected' },
  { key: '', label: 'All', one: 'application', many: 'applications' },
] as const;

/**
 * Applications (TRL-T01 to T04, T16, T17, T21), the licensing desk: a tray of applications fewest days left first, the one open
 * as a sheet of paper, and its note sheet with the decision. A general trade's application never comes here: it is issued
 * the moment it is paid.
 */
@Component({
  selector: 'app-trl-desk',
  standalone: true,
  imports: [EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, SkeletonComponent, TagComponent, TrlSheetComponent,
    TrlNotesComponent],
  templateUrl: './trl-desk.component.html',
})
export class TrlDeskComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  /** The application to open, from the address. */
  readonly view = input<string>('');
  readonly navigate = output<string>();
  private trl = inject(TrlService);

  readonly views = VIEWS;
  readonly tray = signal<string>('WITH_DESK');
  readonly summary = signal<TrlDeskSummary | null>(null);
  readonly list = new PjRegister<TrlApplicationRow>((q) => this.trl.get<PjPage<TrlApplicationRow>>('/applications', { ...q, status: this.tray() }), {});
  readonly open = signal<TrlApplication | null>(null);
  readonly openFailed = signal('');
  readonly clockText = clockText;
  readonly statusOf = appStatusOf;

  readonly noun = computed(() => VIEWS.find((v) => v.key === this.tray()) ?? VIEWS[0]);
  /** The page's answer in one sentence. */
  readonly answer = computed(() => {
    const s = this.summary();
    if (!s) return '';
    if (!s.withDesk) return `Nothing waits for a decision. ${s.issuedThisYear.toLocaleString('en-IN')} licences issued this year, ${s.issuedAtOnce.toLocaleString('en-IN')} of them the moment the fee was paid.`;
    const parts = [`${s.withDesk} ${s.withDesk === 1 ? 'application waits' : 'applications wait'} for a decision`];
    if (s.late) parts.push(`${s.late} past ${s.late === 1 ? 'its' : 'their'} service time`);
    if (s.dueSoon) parts.push(`${s.dueSoon} due within two days`);
    return parts.join('; ') + '.';
  });
  readonly selectedNo = computed(() => this.open()?.applicationNo ?? '');

  constructor() {
    // with no application in the address, the desk opens the first one in the tray
    effect(() => {
      const first = this.list.rows()[0];
      untracked(() => {
        if (first && !this.view() && !this.open() && !this.openFailed()) this.show(first.applicationNo);
      });
    });
  }

  ngOnInit(): void {
    this.list.limit.set(10);
    this.list.load();
    this.loadSummary();
    if (this.view()) this.show(this.view());
  }

  private loadSummary(): void {
    this.trl.get<TrlDeskSummary>('/applications/summary').subscribe({ next: (s) => this.summary.set(s), error: () => this.summary.set(null) });
  }

  setTray(key: string): void {
    this.tray.set(key);
    this.list.reload();
  }

  count(key: string): string {
    const s = this.summary();
    if (!s) return '';
    const n = { WITH_DESK: s.withDesk, PAYMENT_DUE: s.paymentDue, RETURNED: s.returned, ISSUED: s.issued, REJECTED: s.rejected, '': s.total }[key] ?? 0;
    return n.toLocaleString('en-IN');
  }

  pick(row: TrlApplicationRow): void {
    this.navigate.emit(`applications/${row.applicationNo}`);
  }

  show(no: string): void {
    this.openFailed.set('');
    this.trl.get<TrlApplication>(`/applications/${encodeURIComponent(no)}`).subscribe({
      next: (a) => this.open.set(a),
      error: (e) => this.openFailed.set(errorText(e)),
    });
  }

  /** After a note or a decision: the sheet shows what changed, and the tray and counts catch up. */
  changed(a: TrlApplication): void {
    this.open.set(a);
    this.list.load();
    this.loadSummary();
  }

  /** The next waiting application after this one, for "Open the next application". */
  readonly nextNo = computed(() => {
    const rows = this.list.rows().filter((r) => r.status === 'WITH_DESK' && r.applicationNo !== this.selectedNo());
    return rows[0]?.applicationNo ?? '';
  });

  openNext(): void {
    if (this.nextNo()) this.navigate.emit(`applications/${this.nextNo()}`);
  }
}
