import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { forkJoin } from 'rxjs';
import { FinCodeName, FinHead, FinVoucher, FinVoucherType, FinWard } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../../../shared/frame/page-header.component';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, ErrorStateComponent, ErrorSummaryComponent, FieldComponent, PjFormError, SkeletonComponent } from '../../../../shared/ui';
import { errorText, todayIso } from '../../fin-utils';
import { FinCodeRules, FinOffice, officeByItself } from '../../offices/fin-offices';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

interface Line {
  key: number;
  head: FinHead | null;
  functionId: string;
  wardId: string;
  functionaryId: string;
  /** Empty: worked out from the bank account or the ward. */
  officeId: string;
  debit: number | null;
  credit: number | null;
}

const paiseOf = (v: number | null) => Math.round((Number(v) || 0) * 100);

/** A cash or bank account with what it holds today. */
interface MoneyAccount { id: string; code: string; name: string; kind: string; balance: { amount: number; side: 'Dr' | 'Cr' } }
/** The plain way to record a payment or receipt: the debit and credit are worked out from it. */
interface Easy { amount: number | null; moneyId: string; head: FinHead | null; functionId: string; wardId: string; functionaryId: string }

/**
 * Prepares or corrects a voucher (FIN-F06). A new payment or receipt is written plainly: the amount, the cash or bank account
 * it moves through, and what it is for; the debit and credit are worked out and said in words, with the balance after it.
 * Anything else is written as lines with a debit or a credit, added up as you type; they must be equal before it can be sent.
 * Sending it ends on a confirmation with its number.
 */
@Component({
  selector: 'app-fin-voucher-form',
  standalone: true,
  imports: [FormsModule, IconComponent, FieldComponent, FinHeadPickerComponent, ConfirmationComponent, ErrorSummaryComponent, ErrorStateComponent,
    SkeletonComponent, PageHeaderComponent],
  templateUrl: './fin-voucher-form.component.html',
})
export class FinVoucherFormComponent implements OnInit {
  /** A draft or rejected voucher to correct; empty for a new one. */
  readonly editId = input<string>('');
  /** Leave the form; the id of a voucher to open, if any. */
  readonly closed = output<string>();

  private fin = inject(FinService);

  readonly funds = signal<FinCodeName[]>([]);
  readonly functions = signal<FinCodeName[]>([]);
  readonly wards = signal<FinWard[]>([]);
  readonly ready = signal(false);
  readonly failed = signal('');
  readonly busy = signal(false);
  readonly errors = signal<PjFormError[]>([]);
  readonly saved = signal<FinVoucher | null>(null);
  /** Plain entry (new payments and receipts) or debit and credit lines. */
  readonly simple = signal(true);
  readonly moneyAccounts = signal<MoneyAccount[]>([]);
  readonly easy = signal<Easy>({ amount: null, moneyId: '', head: null, functionId: '', wardId: '', functionaryId: '' });
  readonly rules = signal<FinCodeRules | null>(null);
  readonly offices = signal<FinOffice[]>([]);
  readonly people = signal<FinCodeName[]>([]);
  /** What the plain entry does to the books, in words, and to the account the money moves through. */
  readonly effect = computed(() => {
    const e = this.easy(), pay = this.form.voucherType === 'PAYMENT', money = this.moneyAccounts().find((m) => m.id === e.moneyId);
    const amount = paiseOf(e.amount) / 100;
    if (!money || !amount) return null;
    const held = money.balance.side === 'Dr' ? money.balance.amount : -money.balance.amount;
    const after = pay ? held - amount : held + amount;
    const other = e.head?.name;
    const words = other
      ? pay ? `Debit ${other} and credit ${money.name}, ${moneyExact(amount)} each.` : `Debit ${money.name} and credit ${other}, ${moneyExact(amount)} each.`
      : '';
    return { money: money.name, held, after, words, short: after < 0 };
  });

  readonly types: { value: FinVoucherType; label: string; hint: string }[] = [
    { value: 'PAYMENT', label: 'Payment', hint: 'Money goes out of cash or a bank account' },
    { value: 'RECEIPT', label: 'Receipt', hint: 'Money comes into cash or a bank account' },
    { value: 'CONTRA', label: 'Cash and bank transfer', hint: 'Money moves between cash and bank accounts' },
    { value: 'JOURNAL', label: 'Journal', hint: 'Anything else: dues, expenses not yet paid, corrections' },
  ];
  form = { voucherType: 'PAYMENT' as FinVoucherType, fundId: '', voucherDate: todayIso(), reference: '', narration: '' };
  private nextKey = 0;
  readonly lines = signal<Line[]>([this.blank(), this.blank()]);
  readonly today = todayIso();

  readonly totals = computed(() => {
    const debit = this.lines().reduce((sum, l) => sum + paiseOf(l.debit), 0);
    const credit = this.lines().reduce((sum, l) => sum + paiseOf(l.credit), 0);
    return { debit: debit / 100, credit: credit / 100, difference: Math.abs(debit - credit) / 100, equal: debit === credit && debit > 0 };
  });

  money = moneyExact;

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set('');
    forkJoin({ funds: this.fin.funds(), functions: this.fin.functions(), wards: this.fin.wards(), rules: this.fin.codeRules(), people: this.fin.functionaries(),
      offices: this.fin.officesInUse() }).subscribe({
      next: (r) => {
        this.funds.set(r.funds);
        this.functions.set(r.functions);
        this.wards.set(r.wards);
        this.rules.set(r.rules);
        this.people.set(r.people);
        this.offices.set(r.offices);
        this.fin.get<{ items: MoneyAccount[] }>('/books/cash-accounts', { limit: 100 }).subscribe({
          next: (c) => {
            this.moneyAccounts.set(c.items);
            const bank = c.items.find((m) => m.kind === 'BANK') ?? c.items[0];
            if (bank && !this.easy().moneyId) this.setEasy({ moneyId: bank.id });
          },
          error: () => this.simple.set(false), // without the cash book, write debits and credits
        });
        if (this.editId()) {
          this.simple.set(false);
          this.loadVoucher();
        }
        else {
          this.form.fundId = r.funds[0]?.id || '';
          this.ready.set(true);
        }
      },
      error: (e) => this.failed.set(errorText(e)),
    });
  }

  private loadVoucher(): void {
    this.fin.get<FinVoucher>(`/vouchers/${this.editId()}`).subscribe({
      next: (v) => {
        this.form = { voucherType: v.voucherType, fundId: v.fundId, voucherDate: v.voucherDate, reference: v.reference || '', narration: v.narration };
        this.lines.set(v.lines.map((l) => ({
          key: ++this.nextKey,
          head: { id: l.accountHeadId, code: l.accountCode, name: l.accountName, kind: l.accountKind } as FinHead,
          functionId: l.functionId, wardId: l.wardId || '', functionaryId: l.functionaryId || '',
          officeId: l.officeId && l.officeId !== officeByItself(this.offices(), l.accountHeadId, l.wardId)?.id ? l.officeId : '', debit: l.debit || null, credit: l.credit || null,
        })));
        this.ready.set(true);
      },
      error: (e) => this.failed.set(errorText(e)),
    });
  }

  private blank(functionId = ''): Line {
    return { key: ++this.nextKey, head: null, functionId, wardId: '', functionaryId: '', officeId: '', debit: null, credit: null };
  }

  setEasy(patch: Partial<Easy>): void {
    this.easy.update((e) => ({ ...e, ...patch }));
  }

  /** Payment or receipt, written plainly; or a voucher of any kind as debit and credit lines. */
  choose(kind: 'PAYMENT' | 'RECEIPT' | 'LINES'): void {
    if (kind === 'LINES') {
      this.toLines();
      return;
    }
    this.form.voucherType = kind;
    this.simple.set(true);
    this.errors.set([]);
    this.easy.update((e) => ({ ...e })); // the words under the form follow the kind
  }

  /** The plain entry becomes two lines, so nothing typed is lost. */
  private toLines(): void {
    const e = this.easy(), money = this.moneyAccounts().find((m) => m.id === e.moneyId), pay = this.form.voucherType === 'PAYMENT';
    const amount = paiseOf(e.amount) / 100 || null;
    if (money || e.head || amount) {
      const moneyHead = money ? ({ id: money.id, code: money.code, name: money.name, kind: money.kind } as FinHead) : null;
      const what = { ...this.blank(e.functionId), head: e.head, wardId: e.wardId, functionaryId: e.functionaryId };
      const cash = { ...this.blank(e.functionId), head: moneyHead };
      this.lines.set(pay ? [{ ...what, debit: amount }, { ...cash, credit: amount }] : [{ ...cash, debit: amount }, { ...what, credit: amount }]);
    }
    this.simple.set(false);
    this.errors.set([]);
  }

  /** Offices keep their own accounts on the voucher's date. */
  withOffices(): boolean {
    const from = this.rules()?.officesFrom;
    return !!from && this.form.voucherDate >= from;
  }

  withPeople(): boolean {
    return (this.rules()?.functionary ?? 'OFF') !== 'OFF';
  }

  /** The office a line goes to if nobody names one. */
  itsOffice(l: Line): string {
    return officeByItself(this.offices(), l.head?.id, l.wardId)?.name ?? 'Head office';
  }

  /** What the city made compulsory, asked only of income and spending. */
  private missing(head: FinHead | null, wardId: string, functionaryId: string): { functionary: boolean; ward: boolean } {
    const asked = head?.headType === 'INCOME' || head?.headType === 'EXPENSE', r = this.rules();
    return { functionary: asked && r?.functionary === 'REQUIRED' && !functionaryId, ward: asked && r?.ward === 'REQUIRED' && !wardId };
  }

  typeHint(): string {
    return this.types.find((t) => t.value === this.form.voucherType)?.hint || '';
  }

  change(key: number, patch: Partial<Line>): void {
    this.lines.update((all) => all.map((l) => (l.key === key ? { ...l, ...patch } : l)));
  }

  /** A new line starts with the function of the line above, and the amount still missing on the short side. */
  addLine(): void {
    const last = this.lines()[this.lines().length - 1];
    const t = this.totals();
    const line = this.blank(last?.functionId || '');
    if (t.difference) {
      if (t.debit > t.credit) line.credit = t.difference;
      else line.debit = t.difference;
    }
    this.lines.update((all) => [...all, line]);
  }

  removeLine(key: number): void {
    this.lines.update((all) => all.filter((l) => l.key !== key));
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  private check(): PjFormError[] {
    const errors: PjFormError[] = [];
    if (!this.form.fundId) errors.push({ fieldId: 'fv-fund', text: 'Choose the fund.' });
    if (!this.form.voucherDate) errors.push({ fieldId: 'fv-date', text: 'Give the date of the voucher.' });
    if (this.form.narration.trim().length < 5) errors.push({ fieldId: 'fv-narration', text: 'Say what this voucher is for (at least 5 letters).' });
    if (this.simple()) {
      const e = this.easy(), pay = this.form.voucherType === 'PAYMENT';
      if (!(paiseOf(e.amount) > 0)) errors.push({ fieldId: 'fe-amount', text: 'Enter the amount.' });
      if (!e.moneyId) errors.push({ fieldId: 'fe-money', text: pay ? 'Choose where it is paid from.' : 'Choose where it is received into.' });
      if (!e.head) errors.push({ fieldId: 'fe-head', text: pay ? 'Choose what it is paid for.' : 'Choose what it is received as.' });
      if (!e.functionId) errors.push({ fieldId: 'fe-function', text: 'Choose the service it belongs to.' });
      const miss = this.missing(e.head, e.wardId, e.functionaryId);
      if (miss.functionary) errors.push({ fieldId: 'fe-functionary', text: 'Choose who answers for this money.' });
      if (miss.ward) errors.push({ fieldId: 'fe-ward', text: 'Choose the ward this money is for.' });
      return errors;
    }
    this.lines().forEach((l, i) => {
      if (!l.head) errors.push({ fieldId: `fv-head-${l.key}`, text: `Line ${i + 1}: choose an account.` });
      if (!l.functionId) errors.push({ fieldId: `fv-function-${l.key}`, text: `Line ${i + 1}: choose a function.` });
      const miss = this.missing(l.head, l.wardId, l.functionaryId);
      if (miss.functionary) errors.push({ fieldId: `fv-functionary-${l.key}`, text: `Line ${i + 1}: choose who answers for this money.` });
      if (miss.ward) errors.push({ fieldId: `fv-ward-${l.key}`, text: `Line ${i + 1}: choose the ward.` });
      if (!!paiseOf(l.debit) === !!paiseOf(l.credit)) errors.push({ fieldId: `fv-debit-${l.key}`, text: `Line ${i + 1}: enter an amount in Debit or in Credit.` });
    });
    if (!errors.length && !this.totals().equal) {
      errors.push({ fieldId: `fv-debit-${this.lines()[0].key}`, text: `Debits and credits differ by ${moneyExact(this.totals().difference)}. They must be equal.` });
    }
    return errors;
  }

  save(send: boolean): void {
    const errors = this.check();
    this.errors.set(errors);
    if (errors.length || this.busy()) return;
    if (this.simple()) {
      const keep = this.form.voucherType;
      this.toLines();
      this.form.voucherType = keep;
      this.simple.set(true);
    }
    const body = {
      ...this.form,
      reference: this.form.reference.trim() || null,
      submit: send,
      lines: this.lines().map((l) => ({
        accountHeadId: l.head!.id, functionId: l.functionId, wardId: l.wardId || null, functionaryId: l.functionaryId || null,
        officeId: (this.withOffices() && l.officeId) || null, debit: paiseOf(l.debit) / 100, credit: paiseOf(l.credit) / 100,
      })),
    };
    this.busy.set(true);
    const request = this.editId() ? this.fin.put<FinVoucher>(`/vouchers/${this.editId()}`, body) : this.fin.post<FinVoucher>('/vouchers', body);
    request.subscribe({
      next: (v) => {
        this.busy.set(false);
        if (send) this.saved.set(v);
        else this.closed.emit(v.id);
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'fv-narration', text: errorText(e) }]);
      },
    });
  }

  another(): void {
    this.saved.set(null);
    this.form = { ...this.form, reference: '', narration: '' };
    this.lines.set([this.blank(), this.blank()]);
    this.setEasy({ amount: null, head: null });
    this.fin.get<{ items: MoneyAccount[] }>('/books/cash-accounts', { limit: 100 }).subscribe({ next: (c) => this.moneyAccounts.set(c.items), error: () => undefined });
  }
}
