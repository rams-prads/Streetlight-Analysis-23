import { Component, ElementRef, HostListener, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FinAccess, FinAhead, FinDashboard } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../../shared/frame/page-header.component';
import { PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import { moneyShort, plural } from '../../../shared/format/pj-format';
import { EmptyStateComponent, ErrorStateComponent, FigureComponent, PjTask, SkeletonComponent, TaskListComponent } from '../../../shared/ui';
import { AheadPlan, dayShort, isoOf } from '../ahead/ahead-plan';
import { FinMonthColumnsComponent } from '../ahead/fin-month-columns.component';
import { FinRunwayChartComponent } from '../ahead/fin-runway-chart.component';
import { FinAheadChangeComponent } from '../dialogs/ahead-change/fin-ahead-change.component';
import { FinAheadDatesComponent } from '../dialogs/ahead-dates/fin-ahead-dates.component';
import { FinAheadMonthComponent } from '../dialogs/ahead-month/fin-ahead-month.component';
import { FinAheadSetupComponent } from '../dialogs/ahead-setup/fin-ahead-setup.component';
import { monthName } from '../fin-utils';

/** Which panel is open beside the graph: a change to try, a month (by column), what is late, or what needs this person. */
type Panel = { kind: 'change' } | { kind: 'month'; index: number } | { kind: 'dates' } | { kind: 'work' };

/**
 * Finance home. For people who see the cash book it answers one question in words ("how much will be left?"), draws the
 * balance line from the past into the coming months with the months lined up under it, and gives three short answers:
 * what needs this person, what goes out this month, and what is late. Everything else opens in a panel beside the graph.
 * Others get the list of what needs them (PUROJAS spec 7.1).
 */
@Component({
  selector: 'app-fin-home',
  standalone: true,
  imports: [IconComponent, PageHeaderComponent, TaskListComponent, FigureComponent, EmptyStateComponent, ErrorStateComponent, SkeletonComponent,
    PjMoneyPipe, FinRunwayChartComponent, FinMonthColumnsComponent, FinAheadChangeComponent, FinAheadMonthComponent, FinAheadDatesComponent,
    FinAheadSetupComponent],
  providers: [AheadPlan],
  templateUrl: './fin-home.component.html',
})
export class FinHomeComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  readonly greeting = input('');
  readonly roleLine = input('');
  readonly navigate = output<string>();

  private fin = inject(FinService);
  private host = inject<ElementRef<HTMLElement>>(ElementRef);
  readonly plan = inject(AheadPlan);
  readonly dash = signal<FinDashboard | null>(null);
  readonly failed = signal(false);
  /** The money graph could not be read (no year open, for instance): the list of work is shown instead. */
  readonly aheadFailed = signal(false);
  readonly panel = signal<Panel | null>(null);
  readonly setupOpen = signal(false);
  private opener: HTMLElement | null = null;

  readonly canMoney = computed(() => this.access().permissions.includes('cashbook.view'));
  readonly calm = computed(() => this.canMoney() && !this.aheadFailed());
  readonly ready = computed(() => !!this.dash() && (!this.calm() || !!this.plan.data()));
  readonly f = this.plan.forecast;

  readonly tasks = computed<(PjTask & { go: string })[]>(() => {
    const d = this.dash();
    if (!d) return [];
    const w = d.work;
    const out: (PjTask & { go: string })[] = [];
    if (d.setup.hasChart && !d.setup.yearCode) out.push({ id: 'year', label: 'Open the current financial year', go: 'years', tag: 'Needed', tone: 'problem' });
    else if (d.setup.yearCode && !d.setup.openingPosted) {
      out.push({ id: 'opening', label: `Opening balances for ${d.setup.yearCode} are not in the books`, go: 'years', tag: 'Needed', tone: 'pending' });
    }
    const m = d.incoming;
    if (m?.suspense) out.push({ id: 'suspense', label: 'Module entries waiting in suspense', count: m.suspense, go: 'postings?tab=suspense', tag: 'Map', tone: 'problem' });
    if (m?.toPost) out.push({ id: 'post', label: 'Module entries not yet posted', count: m.toPost, go: 'postings' });
    if (m?.closesToBank) out.push({ id: 'bank', label: 'Counted day closings to take to the bank', count: m.closesToBank, go: 'banking' });
    if (m?.depositsToConfirm) out.push({ id: 'confirm', label: 'Bank deposits to confirm', count: m.depositsToConfirm, go: 'banking?tab=deposits' });
    const p = d.outgoing;
    if (p?.billsToPass) out.push({ id: 'pass', label: 'Bills waiting to be passed', count: p.billsToPass, go: 'bills?status=SUBMITTED' });
    if (p?.paymentsToApprove) out.push({ id: 'payok', label: 'Payment orders waiting for your approval', count: p.paymentsToApprove, go: 'payments?tab=orders&status=PREPARED' });
    if (p?.advancesToApprove) out.push({ id: 'advok', label: 'Advances waiting for your approval', count: p.advancesToApprove, go: 'advances?status=REQUESTED' });
    if (p?.budgetsToApprove) out.push({ id: 'budget', label: 'Budget estimates waiting for an approval', count: p.budgetsToApprove, go: 'budget?tab=estimates' });
    if (p?.movesToApprove) out.push({ id: 'moves', label: 'Budget moves waiting for your approval', count: p.movesToApprove, go: 'budget?tab=moves' });
    if (p?.payeesToVerify) out.push({ id: 'payees', label: 'Payees waiting to be verified', count: p.payeesToVerify, go: 'vendors?status=PENDING' });
    if (p?.billsReturned) out.push({ id: 'returned', label: 'Your bills sent back to you', count: p.billsReturned, go: 'bills?status=RETURNED', tag: 'Correct', tone: 'problem' });
    if (p?.billsToPay) out.push({ id: 'topay', label: 'Passed bills to be paid', count: p.billsToPay, go: 'payments' });
    if (p?.paymentsAtBank) out.push({ id: 'atbank', label: 'Payments with the bank, result to record', count: p.paymentsAtBank, go: 'payments?tab=orders&status=APPROVED' });
    if (w?.toApprove) out.push({ id: 'approve', label: 'Vouchers waiting for your approval', count: w.toApprove, go: 'approvals' });
    if (w?.myRejected) out.push({ id: 'rejected', label: 'Your vouchers sent back to you', count: w.myRejected, go: 'vouchers?status=REJECTED', tag: 'Correct', tone: 'problem' });
    if (w?.myDrafts) out.push({ id: 'drafts', label: 'Your drafts not yet sent', count: w.myDrafts, go: 'vouchers?status=DRAFT' });
    if (w?.mySent) out.push({ id: 'sent', label: 'Your vouchers waiting for someone else', count: w.mySent, go: 'vouchers?status=SUBMITTED' });
    const c = d.closing;
    if (c?.yearClosesToApprove) out.push({ id: 'yearok', label: 'Year-end close waiting for your approval', count: c.yearClosesToApprove, go: 'closing?tab=year' });
    if (c?.reconciliationsToApprove) out.push({ id: 'recok', label: 'Bank reconciliations waiting for your approval', count: c.reconciliationsToApprove, go: 'reconciliation' });
    if (c?.payrollToPass) out.push({ id: 'payroll', label: 'Payroll runs waiting to be passed', count: c.payrollToPass, go: 'payroll' });
    if (c?.staffClaimsToApprove) out.push({ id: 'staffdue', label: 'Pension and leave claims waiting for your approval', count: c.staffClaimsToApprove, go: 'staff-liabilities' });
    if (c?.certificatesToApprove) out.push({ id: 'uc', label: 'Utilisation certificates waiting for your approval', count: c.certificatesToApprove, go: 'grants' });
    if (c?.auditToAnswer) out.push({ id: 'auditq', label: 'Audit queries waiting for a reply', count: c.auditToAnswer, go: 'audit' });
    if (c?.auditRepliesToReview) out.push({ id: 'auditr', label: 'Audit replies to review', count: c.auditRepliesToReview, go: 'audit' });
    if (c?.accountsToPublish) out.push({ id: 'publish', label: 'Accounts waiting to be published', count: c.accountsToPublish, go: 'publication' });
    if (c?.statementLinesToMatch) out.push({ id: 'match', label: 'Bank statement lines not yet in the books', count: c.statementLinesToMatch, go: 'reconciliation' });
    if (d.monthsToClose?.length) {
      out.push({ id: 'close', label: `Months to close, from ${monthName(d.monthsToClose[0])}`, count: d.monthsToClose.length, go: 'closing', tag: 'Late', tone: 'pending' });
    }
    return out;
  });

  /** How many things need this person: a task with a count is that many things. */
  readonly workCount = computed(() => this.tasks().reduce((s, t) => s + (t.count ?? 1), 0));

  readonly answer = computed(() => {
    const d = this.dash();
    if (!d) return this.roleLine();
    const parts: string[] = [];
    if (d.money) parts.push(`${moneyShort(d.money.held)} held in cash and at banks.`);
    const n = this.tasks().length;
    parts.push(n ? `${plural(n, 'thing needs', 'things need')} your attention.` : 'Nothing is waiting for you.');
    return parts.join(' ');
  });

  readonly actions = computed(() => {
    const can = (p: string) => this.access().permissions.includes(p);
    const list: { label: string; icon: string; go: string }[] = [];
    if (can('voucher.approve') && this.dash()?.work?.toApprove) list.push({ label: 'Approve vouchers', icon: 'ri-checkbox-circle-line', go: 'approvals' });
    if (can('bills.prepare') && !can('voucher.prepare')) list.push({ label: 'New bill', icon: 'ri-add-line', go: 'bills/new' });
    if (can('voucher.prepare')) list.push({ label: 'New voucher', icon: 'ri-add-line', go: 'vouchers/new' });
    return list.slice(0, 2);
  });

  // ---- the money answer -------------------------------------------------------------------------------------------------
  readonly endLabel = computed(() => {
    const f = this.f();
    return f ? dayShort(isoOf(f.to)) : '';
  });
  readonly free = computed(() => this.plan.view() === 'free');

  /** What still goes out this month, counted as the line counts it. */
  readonly thisMonth = computed(() => {
    const d = this.plan.data();
    if (!d) return { total: 0, count: 0, next: '', end: '' };
    const end = d.horizons[0].to;
    const out = this.plan.events().filter((e) => this.plan.counted(e) && e.date <= end && this.plan.effectOf(e) < 0);
    return { total: -out.reduce((s, e) => s + this.plan.effectOf(e), 0), count: out.length, next: out[0]?.date ?? '', end };
  });

  readonly late = computed(() => (this.plan.data()?.dates ?? []).filter((x) => x.late));
  readonly nextDate = computed(() => (this.plan.data()?.dates ?? []).find((x) => !x.late) ?? null);

  readonly pickedColumn = computed(() => {
    const p = this.panel();
    return p?.kind === 'month' ? p.index : null;
  });

  /** Panels that change the line sit beside the graph on a wide screen, so the line can be watched. */
  readonly docked = computed(() => !!this.panel());

  /**
   * The graph takes the room a taller screen gives, so the page fills it instead of leaving empty space below: the page is
   * laid out to fit a 768px laptop screen, and every extra pixel of height goes to the graph, up to a readable limit.
   */
  private readonly viewHeight = signal(typeof window === 'undefined' ? 768 : window.innerHeight);
  readonly chartHeight = computed(() => {
    const extra = Math.max(0, this.viewHeight() - 768);
    return Math.min((this.docked() ? 312 : 266) + extra, 720);
  });

  @HostListener('window:resize')
  resized(): void {
    this.viewHeight.set(window.innerHeight);
  }

  readonly head = computed(() => {
    const p = this.panel(), f = this.f();
    if (!p || !f) return null;
    if (p.kind === 'change') return { title: 'Try a change', amount: `${moneyShort(f.end)} on ${this.endLabel()}`, text: 'The graph follows as you change things. Nothing here is recorded.' };
    if (p.kind === 'month') {
      const c = this.plan.columns()[p.index];
      return c ? { title: c.period.long, amount: `Ends with ${moneyShort(c.ends)}`, text: 'Untick or move something to see what changes.' } : null;
    }
    if (p.kind === 'dates') return { title: 'Late and coming up', amount: this.late().length ? `${this.late().length} late` : 'Nothing late', text: 'Open one to act on it.' };
    return { title: 'Needs your attention', amount: plural(this.workCount(), 'thing'), text: 'Open one to deal with it.' };
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.fin.get<FinDashboard>('/dashboard').subscribe({ next: (d) => this.dash.set(d), error: () => this.failed.set(true) });
    if (this.canMoney()) this.loadAhead();
  }

  loadAhead(): void {
    this.aheadFailed.set(false);
    this.fin.get<FinAhead>('/ahead').subscribe({ next: (a) => this.plan.load(a), error: () => this.aheadFailed.set(true) });
  }

  short(n: number): string {
    return moneyShort(n);
  }

  day(iso: string): string {
    return iso ? dayShort(iso) : '';
  }

  dayAt(t: number): string {
    return dayShort(isoOf(t));
  }

  openTask(row: PjTask): void {
    const t = this.tasks().find((x) => x.id === row.id);
    if (t) this.navigate.emit(t.go);
  }

  open(p: Panel, hot: string | null = null): void {
    if (!this.panel()) this.opener = document.activeElement as HTMLElement | null;
    this.plan.hot.set(hot);
    this.panel.set(p);
    setTimeout(() => {
      this.host.nativeElement.querySelector<HTMLElement>('.fa-dock h2')?.focus({ preventScroll: true });
      if (hot) this.host.nativeElement.querySelector<HTMLElement>(`.fa-dock [data-event="${CSS.escape(hot)}"]`)?.scrollIntoView({ block: 'nearest' });
    });
  }

  openColumn(e: { index: number; id: string | null }): void {
    this.open({ kind: 'month', index: e.index }, e.id);
  }

  /** A dot on the graph opens the month it falls in, at that day's first movement. */
  pickDay(iso: string): void {
    const index = this.plan.periodOf(iso);
    const hit = this.plan.forecast()?.events.find((e) => e.date === iso);
    if (index > 0) this.open({ kind: 'month', index }, hit?.id ?? null);
  }

  openThisMonth(): void {
    const index = this.plan.periodOf(this.plan.tomorrow());
    this.open({ kind: 'month', index: Math.max(index, 1) });
  }

  close(): void {
    if (!this.panel()) return;
    this.panel.set(null);
    this.plan.hot.set(null);
    const back = this.opener;
    this.opener = null;
    if (back?.isConnected) back.focus({ preventScroll: true });
  }

  go(section: string): void {
    this.close();
    this.navigate.emit(section);
  }

  @HostListener('document:keydown.escape')
  escape(): void {
    if (!this.setupOpen()) this.close();
  }

  /** A click anywhere but the panel and what opens panels closes it. */
  @HostListener('document:click', ['$event'])
  outside(event: MouseEvent): void {
    const t = event.target as HTMLElement | null;
    if (!this.panel() || this.setupOpen() || !t?.isConnected) return;
    if (t.closest('.fa-dock, .fa-keep, dialog')) return;
    this.close();
  }
}
