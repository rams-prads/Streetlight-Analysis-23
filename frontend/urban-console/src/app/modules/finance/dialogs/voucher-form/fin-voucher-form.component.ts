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
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

interface Line {
  key: number;
  head: FinHead | null;
  functionId: string;
  wardId: string;
  debit: number | null;
  credit: number | null;
}

const paiseOf = (v: number | null) => Math.round((Number(v) || 0) * 100);

/**
 * Prepares or corrects a voucher (FIN-F06): what happened, then a line for each account with a debit or a credit. The two sides
 * are added up as you type and must be equal before it can be sent. Sending it ends on a confirmation with its number.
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
    forkJoin({ funds: this.fin.funds(), functions: this.fin.functions(), wards: this.fin.wards() }).subscribe({
      next: (r) => {
        this.funds.set(r.funds);
        this.functions.set(r.functions);
        this.wards.set(r.wards);
        if (this.editId()) this.loadVoucher();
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
          functionId: l.functionId, wardId: l.wardId || '', debit: l.debit || null, credit: l.credit || null,
        })));
        this.ready.set(true);
      },
      error: (e) => this.failed.set(errorText(e)),
    });
  }

  private blank(functionId = ''): Line {
    return { key: ++this.nextKey, head: null, functionId, wardId: '', debit: null, credit: null };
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
    this.lines().forEach((l, i) => {
      if (!l.head) errors.push({ fieldId: `fv-head-${l.key}`, text: `Line ${i + 1}: choose an account.` });
      if (!l.functionId) errors.push({ fieldId: `fv-function-${l.key}`, text: `Line ${i + 1}: choose a function.` });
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
    const body = {
      ...this.form,
      reference: this.form.reference.trim() || null,
      submit: send,
      lines: this.lines().map((l) => ({
        accountHeadId: l.head!.id, functionId: l.functionId, wardId: l.wardId || null, debit: paiseOf(l.debit) / 100, credit: paiseOf(l.credit) / 100,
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
  }
}
