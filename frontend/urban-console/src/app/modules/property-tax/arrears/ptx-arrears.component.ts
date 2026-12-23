import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { map, tap } from 'rxjs';
import { Ageing, Defaulter, Notice, Page, PtxAccess, RecoveryCase } from '../../../core/models/ptx.model';
import { PtxService } from '../../../core/services/ptx.service';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { DialogService } from '../../../core/services/dialog.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe, PjMoneyPipe, PjPluralPipe } from '../../../shared/format/pj-format.pipes';
import { moneyExact } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FigureComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent,
  TagComponent,
} from '../../../shared/ui';
import { PtxDocumentComponent } from '../shared/ptx-document.component';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister, wardText } from '../shared/ptx-register';
import { NoticeIssueDialogComponent } from './dialogs/notice-issue-dialog/notice-issue-dialog.component';
import { WaiverDialogComponent } from './dialogs/waiver-dialog/waiver-dialog.component';
import { NoticeServiceDialogComponent } from './dialogs/notice-service-dialog/notice-service-dialog.component';
import { DefaulterPanelComponent } from './dialogs/defaulter-panel/defaulter-panel.component';
import { NOTICE_TYPES, NoticePanelComponent, noticeTypeText, serviceTag } from './dialogs/notice-panel/notice-panel.component';
import { RecoveryPanelComponent, stageText } from './dialogs/recovery-panel/recovery-panel.component';
import { downloadCsv, errorText, todayIso } from '../ptx-utils';

type Tab = 'defaulters' | 'notices' | 'recovery' | 'runs';

/**
 * Arrears ageing and defaulters (PT-41, PT-63), notices and their service (PT-42, PT-43), and recovery cases (PT-44), each a
 * register (PUROJAS spec 7.2) with a record panel for the chosen row. The daily jobs keep their earlier layout.
 */
@Component({
  selector: 'app-ptx-arrears',
  standalone: true,
  imports: [
    IconComponent, PjMoneyPipe, PjDatePipe, PjPluralPipe, FilterBarComponent, FieldComponent, FigureComponent, TagComponent,
    SkeletonRowsComponent, EmptyStateComponent, ErrorStateComponent, PaginationComponent, PtxDocumentComponent, PtxOutcomeComponent,
    NoticeIssueDialogComponent, WaiverDialogComponent, NoticeServiceDialogComponent, DefaulterPanelComponent, NoticePanelComponent,
    RecoveryPanelComponent,
  ],
  templateUrl: './ptx-arrears.component.html',
})
export class PtxArrearsComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private dialog = inject(DialogService);
  private router = inject(Router);
  i18n = inject(PtxI18nService);
  noticeTypes = NOTICE_TYPES;
  noticeTypeText = noticeTypeText;
  serviceTag = serviceTag;
  stageText = stageText;
  readonly serviceOptions = [
    { value: 'PENDING', label: 'Not yet served' },
    { value: 'SERVED', label: 'Served' },
    { value: 'NOT_SERVED', label: 'Could not serve' },
  ];

  /** The part to show, chosen in the sidebar. */
  @Input() view = '';
  tab = signal<Tab>('defaulters');

  /** Unpaid tax by age and ward; it comes with each page of defaulters. */
  readonly ageing = signal<Ageing | null>(null);
  readonly defaulters = new PtxRegister(
    (q) => this.ptx.get<Ageing>('/arrears/ageing', q).pipe(tap((a) => this.ageing.set(a)), map((a): Page<Defaulter> => a.defaulters)),
    { wardId: '', minDue: '' },
    { wardId: (v) => wardText(this.access.wards, v, this.i18n.t('ward')), minDue: (v) => `Owes at least ${moneyExact(Number(v))}` },
  );
  readonly notices = new PtxRegister((q) => this.ptx.get<Page<Notice>>('/notices', q), { type: '', serviceStatus: '', wardId: '' }, {
    type: (v) => noticeTypeText(v),
    serviceStatus: (v) => this.serviceOptions.find((o) => o.value === v)?.label || v,
    wardId: (v) => wardText(this.access.wards, v, this.i18n.t('ward')),
  });
  // "any" status is sent as ALL: the list shows open cases when no status is given
  readonly recovery = new PtxRegister((q) => this.ptx.get<Page<RecoveryCase>>('/recovery', { ...q, status: q['status'] || 'ALL' }),
    { status: 'OPEN' }, { status: (v) => (v === 'OPEN' ? 'Open' : 'Closed') });

  shownNotice = signal<Notice | null>(null);
  issueFor = signal<{ upins: string[] } | null>(null);
  waiverFor = signal<string | null>(null);
  serveNotice = signal<Notice | null>(null);
  readonly outcome = signal<PtxOutcome | null>(null);
  busy = signal(false);

  ngOnInit(): void {
    this.setTab((['defaulters', 'notices', 'recovery', 'runs'] as Tab[]).includes(this.view as Tab) ? (this.view as Tab) : 'defaulters');
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  setTab(t: Tab): void {
    this.tab.set(t);
    if (t === 'defaulters') this.defaulters.load();
    if (t === 'notices') this.notices.load();
    if (t === 'recovery') this.recovery.load();
  }

  bandAmount(row: any, band: string): number {
    return row[band] || 0;
  }

  exportDefaulters(): void {
    downloadCsv(`ptx-defaulters-${todayIso()}`, this.defaulters.rows(), [
      { key: 'upin', label: 'UPIN' }, { key: 'ownerNames', label: 'Owner' }, { key: 'address', label: 'Address' }, { key: 'wardNumber', label: 'Ward' },
      { key: 'current', label: 'Current' }, { key: 'arrears', label: 'Arrears' }, { key: 'interest', label: 'Interest' }, { key: 'fees', label: 'Fees' },
      { key: 'totalDue', label: 'Total due' }, { key: 'disputed', label: 'Held in dispute' }, { key: 'recoverable', label: 'Can be recovered' }, { key: 'oldestAgeDays', label: 'Oldest (days)' }, { key: 'ageBand', label: 'Age band' },
    ]);
  }

  showNotice(no: string): void {
    this.ptx.get<Notice>(`/notices/${encodeURIComponent(no)}`).subscribe({
      next: (n) => this.shownNotice.set(n),
      error: (e) => this.outcome.set({ tone: 'error', text: `The notice could not be opened: ${errorText(e)}` }),
    });
  }

  /** Move a recovery case on, or close it. The panel closes first so the question is not hidden behind it. */
  async advance(c: RecoveryCase, close: boolean): Promise<void> {
    this.recovery.closePanel();
    const remark = await this.dialog.prompt({
      title: close ? `Close recovery case ${c.caseNo}?` : `Move ${c.caseNo} to the next stage?`,
      message: close ? 'Say why it is being closed, for example paid in full or stayed by a court.'
        : `It is now at: ${stageText(c.stage).toLowerCase()}. Record what was done.`,
      inputLabel: 'What was done', required: true,
    });
    if (!remark) return;
    this.ptx.post(`/recovery/${encodeURIComponent(c.caseNo)}/advance`, { remark, close }).subscribe({
      next: () => {
        this.outcome.set({ tone: 'ok', text: close ? `Recovery case ${c.caseNo} is closed.` : `Recovery case ${c.caseNo} has moved to the next stage.` });
        this.recovery.load();
      },
      error: (e) => this.outcome.set({ tone: 'error', text: `Recovery case ${c.caseNo} was not changed: ${errorText(e)}` }),
    });
  }

  /** To the show-cause notice this case waits for, or to preparing it. */
  toShowCause(c: RecoveryCase): void {
    this.recovery.closePanel();
    this.router.navigate(['/modules/ptx', 'orders', 'show-causes'], { queryParams: c.showCauseNo ? { no: c.showCauseNo } : { purpose: 'RECOVERY', ref: c.caseNo } });
  }

  async run(kind: 'interest' | 'reminders' | 'recovery' | 'daily'): Promise<void> {
    const text = {
      interest: 'Add interest for overdue bills up to today? Each month is charged only once, so running it again adds nothing extra.',
      reminders: 'Send SMS reminders for bills nearing or past their due date, as set for this city?',
      recovery: 'Open recovery cases for large or long-unpaid dues, and close cases that are now paid?',
      daily: 'Run all the daily jobs now (online payment checks, auto-finalise, interest, reminders, recovery, escalations)?',
    }[kind];
    if (!(await this.dialog.confirm({ title: 'Run now?', message: text, confirmText: 'Run' }))) return;
    const path = { interest: '/arrears/interest-run', reminders: '/arrears/reminders-run', recovery: '/recovery/run', daily: '/jobs/daily' }[kind];
    this.busy.set(true);
    this.ptx.post(path).subscribe({
      next: (r) => {
        this.busy.set(false);
        const msg = kind === 'interest' ? `Interest added on ${r.properties} propert(ies): ${r.charges} charge(s), ${moneyExact(r.amount)}.`
          : kind === 'reminders' ? `${r.remindersQueued} reminder(s) queued.`
          : kind === 'recovery' ? `${r.opened} recovery case(s) opened, ${r.closed} closed.`
          : `Done: ${r.casesFinalised ?? 0} case(s) finalised; interest on ${r.interest?.properties ?? 0} propert(ies); ${r.reminders?.remindersQueued ?? 0} reminder(s); ${r.recovery?.opened ?? 0} recovery case(s) opened.`;
        this.outcome.set({ tone: 'ok', text: msg });
        if (kind === 'recovery' && this.tab() === 'recovery') this.recovery.load();
      },
      error: (e) => {
        this.busy.set(false);
        this.outcome.set({ tone: 'error', text: `The run did not finish: ${errorText(e)}` });
      },
    });
  }

  onIssued(done: boolean): void {
    this.issueFor.set(null);
    if (done) {
      this.outcome.set({ tone: 'ok', text: 'The notices have been issued. They are listed here, waiting to be served.' });
      this.setTab('notices');
    }
  }

  onWaiverClosed(done: boolean): void {
    this.waiverFor.set(null);
    if (done) this.defaulters.load();
  }

  onServed(done: boolean): void {
    this.serveNotice.set(null);
    if (done) this.notices.load();
  }
}
