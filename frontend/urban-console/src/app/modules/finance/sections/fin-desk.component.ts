import { Component, HostListener, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { forkJoin, of } from 'rxjs';
import { catchError, map } from 'rxjs/operators';
import { FinAccess, FinAdvance, FinBill, FinBillRow, FinPayment, FinPaymentRow, FinVoucher, FinVoucherRow } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { moneyExact, moneyShort } from '../../../shared/format/pj-format';
import { EmptyStateComponent, ErrorStateComponent, PjPage, SkeletonComponent } from '../../../shared/ui';
import { VOUCHER_TYPE, day, errorText, who } from '../fin-utils';

type Kind = 'VOUCHER' | 'BILL' | 'PAYMENT' | 'ADVANCE';
const KIND_NAME: Record<Kind, string> = { VOUCHER: 'Voucher', BILL: 'Bill', PAYMENT: 'Payment order', ADVANCE: 'Advance' };
const YES: Record<Kind, string> = { VOUCHER: 'Approve and post', BILL: 'Pass the bill', PAYMENT: 'Approve the payment', ADVANCE: 'Approve the advance' };
/** A file waiting this long is shown as late. */
const LATE_DAYS = 7;

interface DeskFile {
  kind: Kind;
  id: string;
  number: string;
  title: string;
  sub: string;
  amount: number;
  since: string;
  days: number;
  by: string;
  decided?: { back: boolean; by: string; at: string; note: string };
}

type Paper =
  | { kind: 'VOUCHER'; v: FinVoucher }
  | { kind: 'BILL'; v: FinBill }
  | { kind: 'PAYMENT'; v: FinPayment }
  | { kind: 'ADVANCE'; v: FinAdvance };

interface Note { by: string; at: string; text: string }

/**
 * The approvals desk: every file waiting for this person's decision in one tray (vouchers, bills to pass, payment orders,
 * advances), the file itself in the middle, and the note sheet on the right with who did what and the decision. Approving
 * stamps the file and moves to the next. A file always goes to a second person: nobody decides what they prepared.
 */
@Component({
  selector: 'app-fin-desk',
  standalone: true,
  imports: [EmptyStateComponent, ErrorStateComponent, SkeletonComponent],
  templateUrl: './fin-desk.component.html',
})
export class FinDeskComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  readonly navigate = output<string>();

  private fin = inject(FinService);
  readonly files = signal<DeskFile[] | null>(null);
  readonly failed = signal(false);
  readonly at = signal<string | null>(null);
  readonly paper = signal<Paper | null>(null);
  readonly paperFailed = signal('');
  readonly note = signal('');
  readonly ticks = signal<string[]>([]);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly name = KIND_NAME;
  readonly yes = YES;
  readonly voucherType = VOUCHER_TYPE;

  readonly current = computed(() => this.files()?.find((f) => this.key(f) === this.at()) ?? null);
  readonly waiting = computed(() => (this.files() ?? []).filter((f) => !f.decided));
  readonly late = computed(() => this.waiting().filter((f) => f.days > LATE_DAYS).length);
  readonly total = computed(() => this.waiting().reduce((s, f) => s + f.amount, 0));

  /** The trail on the note sheet: who prepared it, who sent it, earlier remarks, and the decision once made. */
  readonly notes = computed<Note[]>(() => {
    const p = this.paper(), f = this.current();
    if (!p || !f) return [];
    const out: Note[] = [];
    if (p.kind === 'VOUCHER' || p.kind === 'BILL') {
      for (const h of p.v.history ?? []) out.push({ by: who(h.by), at: h.at, text: this.historyText(h.action, h.detail) });
    } else if (p.kind === 'PAYMENT') {
      out.push({ by: who(p.v.preparedBy), at: p.v.preparedAt, text: `Prepared the payment order for ${p.v.count} ${p.v.count === 1 ? 'payee' : 'payees'}.` });
    } else {
      out.push({ by: who(p.v.requestedBy), at: f.since, text: `Asked for the advance: ${p.v.purpose}` });
    }
    if (f.decided) out.push({ by: who(f.decided.by), at: f.decided.at, text: (f.decided.back ? 'Sent back: ' : 'Approved. ') + (f.decided.note || '') });
    return out;
  });

  readonly checklist = computed(() => {
    const p = this.paper();
    return p?.kind === 'BILL' ? p.v.checklist : [];
  });

  readonly blocker = computed(() => {
    const p = this.paper();
    if (!p) return null;
    return ('blocker' in p.v ? p.v.blocker : null) ?? null;
  });

  ngOnInit(): void {
    this.load();
  }

  private can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  key(f: DeskFile): string {
    return `${f.kind}:${f.id}`;
  }

  load(): void {
    this.failed.set(false);
    const me = this.access().username;
    const page = { status: '', limit: 100 };
    const none = of([] as DeskFile[]);
    const since = (iso: string | null) => Math.max(0, Math.floor((Date.now() - Date.parse(iso || new Date().toISOString())) / 86_400_000));
    forkJoin({
      vouchers: this.can('voucher.approve')
        ? this.fin.get<PjPage<FinVoucherRow>>('/vouchers', { ...page, status: 'SUBMITTED' }).pipe(map((r) => r.items.filter((v) => v.preparedBy !== me).map((v) => ({
            kind: 'VOUCHER' as Kind, id: v.id, number: v.draftNo, title: v.narration, sub: `${VOUCHER_TYPE[v.voucherType]} voucher, ${v.fundCode}`,
            amount: v.total, since: v.submittedAt ?? v.voucherDate, days: since(v.submittedAt), by: v.preparedBy }))))
        : none,
      bills: this.can('bills.pass')
        ? this.fin.get<PjPage<FinBillRow>>('/bills', { ...page, status: 'SUBMITTED' }).pipe(map((r) => r.items.filter((b) => b.preparedBy !== me).map((b) => ({
            kind: 'BILL' as Kind, id: b.id, number: b.billNo, title: b.vendorName, sub: `${b.typeName} bill: ${b.narration}`,
            amount: b.net, since: b.receivedDate, days: b.daysWaiting, by: b.preparedBy }))))
        : none,
      payments: this.can('payments.approve')
        ? this.fin.get<PjPage<FinPaymentRow>>('/payments', { ...page, status: 'PREPARED' }).pipe(map((r) => r.items.filter((p) => p.preparedBy !== me).map((p) => ({
            kind: 'PAYMENT' as Kind, id: p.id, number: p.paymentNo, title: p.payees || p.narration, sub: `Payment order from ${p.bankLabel}`,
            amount: p.total, since: p.preparedAt, days: since(p.preparedAt), by: p.preparedBy }))))
        : none,
      advances: this.can('advances.approve')
        ? this.fin.get<PjPage<FinAdvance>>('/advances', { ...page, status: 'REQUESTED' }).pipe(map((r) => r.items.filter((a) => a.requestedBy !== me).map((a) => ({
            kind: 'ADVANCE' as Kind, id: a.id, number: a.number, title: a.vendorName, sub: `${a.kindName}: ${a.purpose}`,
            amount: a.amount, since: '', days: 0, by: a.requestedBy }))))
        : none,
    }).pipe(catchError(() => {
      this.failed.set(true);
      return of(null);
    })).subscribe((r) => {
      if (!r) return;
      const all = [...r.vouchers, ...r.bills, ...r.payments, ...r.advances]
        .sort((a, b) => Number(b.days > LATE_DAYS) - Number(a.days > LATE_DAYS) || b.days - a.days || b.amount - a.amount);
      this.files.set(all);
      if (all.length) this.open(all[0]);
    });
  }

  open(f: DeskFile): void {
    this.at.set(this.key(f));
    this.paper.set(null);
    this.paperFailed.set('');
    this.problem.set('');
    this.note.set('');
    this.ticks.set([]);
    const path = { VOUCHER: '/vouchers/', BILL: '/bills/', PAYMENT: '/payments/', ADVANCE: '/advances/' }[f.kind] + f.id;
    this.fin.get<any>(path).subscribe({
      next: (v) => {
        if (this.at() === this.key(f)) this.paper.set({ kind: f.kind, v } as Paper);
      },
      error: (e) => this.paperFailed.set(errorText(e)),
    });
  }

  step(by: number): void {
    const list = this.files() ?? [];
    const i = list.findIndex((f) => this.key(f) === this.at());
    const next = list[i + by];
    if (next) this.open(next);
  }

  nextWaiting(): void {
    const list = this.files() ?? [];
    const i = list.findIndex((f) => this.key(f) === this.at());
    const next = [...list.slice(i + 1), ...list.slice(0, i)].find((f) => !f.decided);
    if (next) this.open(next);
  }

  tick(item: string, on: boolean): void {
    this.ticks.update((t) => (on ? [...t, item] : t.filter((x) => x !== item)));
  }

  decide(back: boolean): void {
    const f = this.current(), p = this.paper();
    if (!f || !p || this.busy()) return;
    const note = this.note().trim();
    if (back && note.length < 5) {
      this.problem.set('Write on the note sheet why it goes back, so the person who prepared it knows what to correct.');
      return;
    }
    if (!back && f.kind === 'BILL' && this.ticks().length < this.checklist().length) {
      this.problem.set('Tick each pre-audit point before passing the bill.');
      return;
    }
    const base = { VOUCHER: '/vouchers/', BILL: '/bills/', PAYMENT: '/payments/', ADVANCE: '/advances/' }[f.kind] + f.id;
    const action = back ? (f.kind === 'BILL' ? '/return' : '/reject') : f.kind === 'BILL' ? '/pass' : '/approve';
    const body = back ? { reason: note } : f.kind === 'BILL' ? { confirmed: this.ticks(), remark: note || null } : { remark: note || null };
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<any>(base + action, body).subscribe({
      next: (v) => {
        this.busy.set(false);
        const decided = { back, by: this.access().username, at: new Date().toISOString(), note };
        this.files.update((list) => (list ?? []).map((x) => (this.key(x) === this.key(f) ? { ...x, decided } : x)));
        this.paper.set({ kind: f.kind, v } as Paper);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  stamp(f: DeskFile): string {
    if (!f.decided) return '';
    const d = new Date(f.decided.at);
    return `${f.decided.back ? 'Sent back' : f.kind === 'BILL' ? 'Passed' : 'Approved'} · ${who(f.decided.by)} · ${d.getDate()} ${d.toLocaleString('en-IN', { month: 'short' })} ${d.getFullYear()}`;
  }

  postedNumber(): string | null {
    const p = this.paper();
    if (!p) return null;
    if (p.kind === 'VOUCHER') return p.v.voucherNo;
    if (p.kind === 'BILL') return p.v.voucher?.number ?? null;
    if (p.kind === 'PAYMENT') return p.v.postedVoucherNo ?? null;
    return null;
  }

  private historyText(action: string, detail: any): string {
    const words: Record<string, string> = {
      CREATED: 'Prepared it.', VOUCHER_CREATED: 'Prepared it.', SUBMITTED: 'Sent it for approval.', VOUCHER_SUBMITTED: 'Sent it for approval.',
      BILL_CREATED: 'Entered the bill.', BILL_SUBMITTED: 'Sent it for pre-audit.', BILL_RETURNED: 'Sent it back.', RETURNED: 'Sent it back.',
      VOUCHER_REJECTED: 'Sent it back.', REJECTED: 'Sent it back.', VOUCHER_RECALLED: 'Took it back.', UPDATED: 'Changed it.', VOUCHER_UPDATED: 'Changed it.',
      BILL_UPDATED: 'Changed it.', POSTED: 'Approved and posted.', VOUCHER_POSTED: 'Approved and posted.', BILL_PASSED: 'Passed it.',
    };
    const why = detail && typeof detail === 'object' ? detail.reason || detail.remark : null;
    const text = words[action] ?? action.toLowerCase().replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()) + '.';
    return why ? `${text} “${why}”` : text;
  }

  money(n: number): string {
    return moneyShort(n);
  }

  exact(n: number): string {
    return moneyExact(n);
  }

  date(iso: string | null | undefined): string {
    return iso ? day(iso.slice(0, 10)) : '';
  }

  person(u: string | null | undefined): string {
    return who(u);
  }

  /** j and k (or the arrow keys) move through the tray when nobody is typing. */
  @HostListener('document:keydown', ['$event'])
  keys(e: KeyboardEvent): void {
    const t = e.target as HTMLElement;
    if (e.ctrlKey || e.metaKey || e.altKey || t.closest('input, textarea, select, [contenteditable], dialog')) return;
    if (e.key === 'j' || e.key === 'ArrowDown') { e.preventDefault(); this.step(1); }
    else if (e.key === 'k' || e.key === 'ArrowUp') { e.preventDefault(); this.step(-1); }
  }
}
