import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FinAccess, FinDashboard } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../../shared/frame/page-header.component';
import { PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import { moneyShort, plural } from '../../../shared/format/pj-format';
import { EmptyStateComponent, ErrorStateComponent, FigureComponent, PjTask, SkeletonComponent, TaskListComponent } from '../../../shared/ui';
import { monthName } from '../fin-utils';

interface Action {
  label: string;
  icon: string;
  go: string;
}

/**
 * Finance home (PUROJAS spec 7.1): a one-sentence answer under the greeting, the main action on the right, the work waiting for
 * this person, then at most three figures about the money held and moving.
 */
@Component({
  selector: 'app-fin-home',
  standalone: true,
  imports: [IconComponent, PageHeaderComponent, TaskListComponent, FigureComponent, EmptyStateComponent, ErrorStateComponent, SkeletonComponent,
    PjMoneyPipe],
  templateUrl: './fin-home.component.html',
})
export class FinHomeComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  readonly greeting = input('');
  readonly roleLine = input('');
  readonly navigate = output<string>();

  private fin = inject(FinService);
  readonly dash = signal<FinDashboard | null>(null);
  readonly failed = signal(false);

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

  readonly answer = computed(() => {
    const d = this.dash();
    if (!d) return this.roleLine();
    const parts: string[] = [];
    if (d.money) parts.push(`${moneyShort(d.money.held)} held in cash and at banks.`);
    const n = this.tasks().length;
    parts.push(n ? `${plural(n, 'thing needs', 'things need')} your attention.` : 'Nothing is waiting for you.');
    return parts.join(' ');
  });

  readonly actions = computed<Action[]>(() => {
    const can = (p: string) => this.access().permissions.includes(p);
    const list: Action[] = [];
    if (can('voucher.approve') && this.dash()?.work?.toApprove) list.push({ label: 'Approve vouchers', icon: 'ri-checkbox-circle-line', go: 'approvals' });
    if (can('bills.prepare') && !can('voucher.prepare')) list.push({ label: 'New bill', icon: 'ri-add-line', go: 'bills/new' });
    if (can('voucher.prepare')) list.push({ label: 'New voucher', icon: 'ri-add-line', go: 'vouchers/new' });
    if (can('cashbook.view')) list.push({ label: 'Cash and bank book', icon: 'ri-bank-line', go: 'cashbook' });
    return list.slice(0, 2);
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.fin.get<FinDashboard>('/dashboard').subscribe({ next: (d) => this.dash.set(d), error: () => this.failed.set(true) });
  }

  openTask(row: PjTask): void {
    const t = this.tasks().find((x) => x.id === row.id);
    if (t) this.navigate.emit(t.go);
  }
}
