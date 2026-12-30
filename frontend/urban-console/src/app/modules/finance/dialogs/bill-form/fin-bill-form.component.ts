import { Component, DestroyRef, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { Subject, forkJoin, of } from 'rxjs';
import { catchError, debounceTime, map, switchMap } from 'rxjs/operators';
import {
  FinAccess, FinAdvance, FinBill, FinBillPreview, FinBillType, FinCodeName, FinCommitment, FinGoods, FinHead, FinRule, FinVendor, FinWard,
} from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../../../shared/frame/page-header.component';
import { dateText, moneyExact } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, ErrorStateComponent, FieldComponent, PjPage, SkeletonComponent } from '../../../../shared/ui';
import { errorText, todayIso } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';
import { FinVendorPickerComponent } from '../vendor-picker/fin-vendor-picker.component';

interface Line {
  key: number;
  head: FinHead | null;
  functionId: string;
  wardId: string;
  amount: number | null;
  description: string;
}

const TYPES: { value: FinBillType; label: string }[] = [
  { value: 'WORKS', label: 'Works running-account bill' }, { value: 'SUPPLY', label: 'Supply bill' }, { value: 'LEGAL', label: 'Legal fees' },
  { value: 'ENERGY', label: 'Electricity and energy' }, { value: 'SCHEME', label: 'Scheme disbursement' }, { value: 'IMPREST', label: 'Imprest recoupment' },
  { value: 'OTHER', label: 'Other expense' },
];

/**
 * Enters or corrects a bill (FIN-F11). What the rules would deduct, what comes back from advances, what will be paid and how
 * the budget stands are worked out by the server as the figures are typed.
 */
@Component({
  selector: 'app-fin-bill-form',
  standalone: true,
  imports: [FormsModule, IconComponent, PageHeaderComponent, ConfirmationComponent, ErrorStateComponent, FieldComponent, SkeletonComponent,
    FinHeadPickerComponent, FinVendorPickerComponent],
  templateUrl: './fin-bill-form.component.html',
})
export class FinBillFormComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  readonly editId = input('');
  readonly closed = output<string>();

  private fin = inject(FinService);
  private destroyRef = inject(DestroyRef);

  readonly ready = signal(false);
  readonly failed = signal('');
  readonly funds = signal<FinCodeName[]>([]);
  readonly functions = signal<FinCodeName[]>([]);
  readonly wards = signal<FinWard[]>([]);
  readonly otherRules = signal<FinRule[]>([]);
  readonly orders = signal<FinCommitment[]>([]);
  readonly imprests = signal<FinAdvance[]>([]);
  /** Goods the stores accepted on this order and nobody has billed; null when the order is not one the stores placed. */
  readonly goods = signal<FinGoods[] | null>(null);
  readonly vendor = signal<FinVendor | null>(null);
  readonly lines = signal<Line[]>([]);
  readonly preview = signal<FinBillPreview | null>(null);
  readonly previewProblem = signal('');
  readonly problem = signal('');
  readonly busy = signal(false);
  readonly saved = signal<FinBill | null>(null);
  /** Figures the preparer changed, by deduction rule and by advance; empty means as the rules work them out. */
  readonly changedDeductions = signal<Record<string, number>>({});
  readonly changedRecoveries = signal<Record<string, number>>({});
  readonly today = todayIso();
  private nextKey = 0;
  private figures$ = new Subject<void>();

  form = this.blank();
  penaltyRule = '';
  penaltyAmount: number | null = null;
  money = moneyExact;
  date = dateText;

  readonly types = computed(() => TYPES.filter((t) => t.value !== 'IMPREST' || this.access().permissions.includes('advances.view')));
  readonly gross = computed(() => Math.round(this.lines().reduce((s, l) => s + (l.amount || 0), 0) * 100) / 100);
  readonly adjusted = computed(() => !!this.preview()?.changed);
  readonly overBudget = computed(() => !!this.preview()?.budget.some((b) => b.short > 0));

  needsOrder(): boolean {
    return this.form.billType === 'WORKS' || this.form.billType === 'SUPPLY';
  }

  ngOnInit(): void {
    this.figures$.pipe(
      debounceTime(350),
      switchMap(() => {
        const body = this.figures();
        if (!body) return of(null);
        return this.fin.post<FinBillPreview>(`/bills/preview${this.editId() ? '?billId=' + this.editId() : ''}`, body).pipe(
          map((p) => ({ p, problem: '' })), catchError((e) => of({ p: null as FinBillPreview | null, problem: errorText(e) })));
      }),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe((r) => {
      const g = r?.p?.goods;
      if (g?.ruleId && g.ruleId === this.penaltyRule) {  // the stores work this one out: it is not entered by hand as well
        this.penaltyRule = '';
        this.penaltyAmount = null;
      }
      this.preview.set(r?.p || null);
      this.previewProblem.set(r?.problem || '');
    });
    this.load();
  }

  load(): void {
    this.failed.set('');
    this.ready.set(false);
    forkJoin({
      funds: this.fin.funds(), functions: this.fin.functions(), wards: this.fin.wards(),
      rules: this.fin.get<PjPage<FinRule>>('/deduction-rules', { category: 'OTHER', activeOnly: true, limit: 100 }),
      bill: this.editId() ? this.fin.get<FinBill>(`/bills/${this.editId()}`) : of(null),
    }).subscribe({
      next: (r) => {
        this.funds.set(r.funds);
        this.functions.set(r.functions);
        this.wards.set(r.wards);
        this.otherRules.set(r.rules.items);
        if (r.bill) this.fill(r.bill);
        else {
          this.form.fundId = r.funds[0]?.id || '';
          this.lines.set([this.line()]);
        }
        this.ready.set(true);
        this.figuresChanged();
      },
      error: (e) => this.failed.set(errorText(e)),
    });
  }

  private blank() {
    return {
      billType: 'OTHER' as FinBillType, fundId: '', commitmentId: '', imprestId: '', invoiceNo: '', invoiceDate: todayIso(), receivedDate: todayIso(),
      narration: '', grnRef: '', documentRef: '', gstAmount: null as number | null, adjustReason: '', overBudgetReason: '',
    };
  }

  private fill(b: FinBill): void {
    this.form = {
      billType: b.billType, fundId: b.fundId, commitmentId: b.commitmentId || '', imprestId: b.imprestId || '', invoiceNo: b.invoiceNo,
      invoiceDate: b.invoiceDate, receivedDate: b.receivedDate, narration: b.narration, grnRef: b.grnRef || '', documentRef: b.documentRef || '',
      gstAmount: b.gstAmount || null, adjustReason: b.adjustReason || '', overBudgetReason: b.overBudgetReason || '',
    };
    this.vendor.set(b.vendor);
    this.lines.set(b.lines.map((l) => this.line({
      head: { id: l.accountHeadId, code: l.accountCode, name: l.accountName } as FinHead, functionId: l.functionId, wardId: l.wardId || '',
      amount: l.amount, description: l.description || '',
    })));
    const other = b.deductions.find((d) => d.category === 'OTHER');
    this.penaltyRule = other?.ruleId || '';
    this.penaltyAmount = other?.amount || null;
    this.changedDeductions.set(Object.fromEntries(b.deductions.filter((d) => d.category !== 'OTHER' && d.amount !== d.computed).map((d) => [d.ruleId, d.amount])));
    this.loadGoods();
    if (b.adjustReason) this.changedRecoveries.set(Object.fromEntries(b.recoveries.map((x) => [x.advanceId, x.amount])));
    this.loadChoices();
  }

  private line(values: Partial<Line> = {}): Line {
    return { key: ++this.nextKey, head: null, functionId: this.functions()[0]?.id || '', wardId: '', amount: null, description: '', ...values };
  }

  addLine(): void {
    const order = this.order();
    this.lines.update((l) => [...l, this.line(order ? this.fromOrder(order) : {})]);
  }

  removeLine(key: number): void {
    this.lines.update((l) => l.filter((x) => x.key !== key));
    this.figuresChanged();
  }

  change(key: number, values: Partial<Line>): void {
    this.lines.update((l) => l.map((x) => (x.key === key ? { ...x, ...values } : x)));
    this.figuresChanged();
  }

  pickVendor(v: FinVendor | null): void {
    this.vendor.set(v);
    this.form.commitmentId = this.form.imprestId = '';
    this.noGoods();
    this.changedDeductions.set({});
    this.changedRecoveries.set({});
    this.loadChoices();
    this.figuresChanged();
  }

  pickType(): void {
    this.form.commitmentId = this.form.imprestId = '';
    this.noGoods();
    this.changedDeductions.set({});
    this.loadChoices();
    this.figuresChanged();
  }

  /** The orders and the imprest this payee has, for the kinds of bill that are paid against them. */
  private loadChoices(): void {
    const v = this.vendor();
    this.orders.set([]);
    this.imprests.set([]);
    if (!v) return;
    this.fin.get<PjPage<FinCommitment>>('/commitments', { vendorId: v.id, status: 'OPEN', limit: 100 })
      .subscribe((p) => this.orders.set(p.items));
    if (this.form.billType === 'IMPREST') {
      this.fin.get<PjPage<FinAdvance>>('/advances', { vendorId: v.id, kind: 'IMPREST', status: 'APPROVED', limit: 100 }).subscribe((p) => {
        this.imprests.set(p.items.filter((a) => a.state === 'OUTSTANDING'));
        this.form.imprestId ||= this.imprests()[0]?.id || '';
        this.figuresChanged();
      });
    }
  }

  order(): FinCommitment | null {
    return this.orders().find((o) => o.id === this.form.commitmentId) || null;
  }

  private fromOrder(o: FinCommitment): Partial<Line> {
    return { head: { id: o.accountHeadId, code: o.accountCode, name: o.accountName } as FinHead, functionId: o.functionId };
  }

  pickOrder(id: string): void {
    this.form.commitmentId = id;
    const o = this.order();
    if (o) {
      this.form.fundId = o.fundId;
      this.lines.update((l) => l.map((x) => ({ ...x, ...this.fromOrder(o) })));
    }
    this.noGoods();
    this.loadGoods(true);
    this.figuresChanged();
  }

  private noGoods(): void {
    if (this.goods()) this.form.grnRef = '';
    this.goods.set(null);
  }

  /** `take`: with one delivery to pay for, there is nothing to choose. */
  private loadGoods(take = false): void {
    const id = this.form.commitmentId;
    if (this.form.billType !== 'SUPPLY' || !id) return;
    this.fin.get<{ order: string | null; receipts: FinGoods[] }>('/bills/goods', { commitmentId: id, ...(this.editId() ? { billId: this.editId() } : {}) }).pipe(catchError(() => of(null))).subscribe((r) => {
      if (this.form.commitmentId !== id) return;
      this.goods.set(r?.order ? r.receipts : null);
      if (take && r?.order && r.receipts.length === 1) this.pickGoods(r.receipts[0].receiptNo);
    });
  }

  chosen(no: string): boolean {
    return this.form.grnRef.split(', ').includes(no);
  }

  /** The invoice is expected to come to what was accepted, so the amounts are filled in; they can still be corrected. */
  pickGoods(no: string): void {
    const now = this.form.grnRef.split(', ').filter((x) => /^GRN-/.test(x)), all = now.includes(no) ? now.filter((x) => x !== no) : [...now, no];
    const taken = (this.goods() || []).filter((g) => all.includes(g.receiptNo)), sum = (of: (g: FinGoods) => number) => Math.round(taken.reduce((s, g) => s + of(g), 0) * 100) / 100;
    this.form.grnRef = taken.map((g) => g.receiptNo).join(', ');
    this.form.gstAmount = sum((g) => g.gst) || null;
    if (this.lines().length === 1) this.lines.update((l) => l.map((x) => ({ ...x, amount: sum((g) => g.value) || null })));
    this.figuresChanged();
  }

  setDeduction(ruleId: string, value: number): void {
    this.changedDeductions.update((c) => ({ ...c, [ruleId]: value || 0 }));
    this.figuresChanged();
  }

  setRecovery(advanceId: string, value: number): void {
    this.changedRecoveries.update((c) => ({ ...c, [advanceId]: value || 0 }));
    this.figuresChanged();
  }

  asRules(): void {
    this.changedDeductions.set({});
    this.changedRecoveries.set({});
    this.penaltyRule = '';
    this.penaltyAmount = null;
    this.figuresChanged();
  }

  figuresChanged(): void {
    this.figures$.next();
  }

  /** What the server works the bill out from; null until there is enough to ask. */
  private figures(): any | null {
    const lines = this.lines().filter((l) => l.head && l.functionId && (l.amount || 0) > 0);
    if (!this.vendor() || !this.form.fundId || !lines.length || lines.length !== this.lines().length) return null;
    if (this.needsOrder() && !this.form.commitmentId) return null;
    if (this.form.billType === 'IMPREST' && !this.form.imprestId) return null;
    const changed = this.changedDeductions();
    const penalty = this.penaltyRule && (this.penaltyAmount || 0) > 0;
    // only what the preparer changed is sent; the server works out the rest, whatever the figures now are
    const deductions = Object.entries(changed).map(([ruleId, amount]) => ({ ruleId, amount }));
    if (penalty) deductions.push({ ruleId: this.penaltyRule, amount: this.penaltyAmount! });
    const recoveries = Object.entries(this.changedRecoveries()).map(([advanceId, amount]) => ({ advanceId, amount }));
    return {
      billType: this.form.billType, vendorId: this.vendor()!.id, commitmentId: this.form.commitmentId || null, imprestId: this.form.imprestId || null,
      fundId: this.form.fundId, gstAmount: this.form.gstAmount || 0, grnRef: this.form.grnRef || null,
      lines: lines.map((l) => ({ accountHeadId: l.head!.id, functionId: l.functionId, wardId: l.wardId || null, amount: l.amount, description: l.description || null })),
      deductions: deductions.length ? deductions : null, recoveries: recoveries.length ? recoveries : null,
    };
  }

  save(submit: boolean): void {
    const figures = this.figures();
    if (!figures || !this.form.invoiceNo.trim() || this.form.narration.trim().length < 5) {
      this.problem.set('Give the payee, the invoice number, what it is for, and an account and amount on every line.' + (this.needsOrder() ? ' Choose the order too.' : ''));
      return;
    }
    const body = {
      ...figures, invoiceNo: this.form.invoiceNo, invoiceDate: this.form.invoiceDate, receivedDate: this.form.receivedDate, narration: this.form.narration,
      grnRef: this.form.grnRef || null, documentRef: this.form.documentRef || null, adjustReason: this.form.adjustReason || null,
      overBudgetReason: this.form.overBudgetReason || null, submit,
    };
    this.busy.set(true);
    this.problem.set('');
    (this.editId() ? this.fin.put<FinBill>(`/bills/${this.editId()}`, body) : this.fin.post<FinBill>('/bills', body)).subscribe({
      next: (b) => {
        this.busy.set(false);
        if (submit) this.saved.set(b);
        else this.closed.emit(b.id);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  another(): void {
    this.saved.set(null);
    this.form = this.blank();
    this.vendor.set(null);
    this.goods.set(null);
    this.preview.set(null);
    this.changedDeductions.set({});
    this.changedRecoveries.set({});
    this.penaltyRule = '';
    this.penaltyAmount = null;
    this.form.fundId = this.funds()[0]?.id || '';
    this.lines.set([this.line()]);
  }
}
