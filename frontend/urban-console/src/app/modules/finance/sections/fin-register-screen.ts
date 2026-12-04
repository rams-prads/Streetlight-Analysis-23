import { Directive, computed, inject, input, signal } from '@angular/core';
import { map } from 'rxjs/operators';
import { FinAccess, FinCodeName } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { moneyExact } from '../../../shared/format/pj-format';
import { PjPage, PjRegister, PjTone } from '../../../shared/ui';
import { PtxOutcome } from '../../property-tax/shared/ptx-register';
import { FinForm } from '../dialogs/form-panel/fin-form-panel.component';
import { FinPick } from '../dialogs/pick-panel/fin-pick-panel.component';
import { day, errorText, todayIso, who } from '../fin-utils';

type Choice = { value: string; label: string };

/**
 * What the screens of the phase 5 registers share: the outcome line, one form panel, one pick panel, one record panel and the
 * voucher panel, the lists of funds, functions and bank accounts, and the words for a voucher's state.
 */
@Directive()
export abstract class FinRegisterScreen {
  readonly access = input.required<FinAccess>();
  protected fin = inject(FinService);

  readonly outcome = signal<PtxOutcome | null>(null);
  readonly form = signal<FinForm | null>(null);
  readonly formOpen = signal(false);
  readonly pick = signal<FinPick | null>(null);
  readonly pickOpen = signal(false);
  readonly recordPath = signal('');
  readonly recordOpen = signal(false);
  readonly version = signal(0);
  readonly voucherId = signal('');
  readonly voucherOpen = signal(false);

  private readonly fundList = signal<FinCodeName[]>([]);
  private readonly functionList = signal<FinCodeName[]>([]);
  private readonly bankList = signal<any[]>([]);
  readonly funds = computed<Choice[]>(() => this.fundList().map((f) => ({ value: f.id, label: f.name })));
  readonly functions = computed<Choice[]>(() => this.functionList().map((f) => ({ value: f.id, label: f.name })));
  readonly banks = computed<Choice[]>(() => this.bankList().map((b) => ({ value: b.id, label: b.label })));

  money = moneyExact;
  date = day;
  who = who;
  today = todayIso();

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  protected loadChoices(): void {
    this.fin.funds().subscribe({ next: (f) => this.fundList.set(f) });
    this.fin.functions().subscribe({ next: (f) => this.functionList.set(f) });
    this.fin.get<PjPage<any>>('/bank-accounts', { activeOnly: true, limit: 100 }).subscribe({ next: (p) => this.bankList.set(p.items) });
  }

  protected register<T = any>(path: string, query: () => { [key: string]: any } = () => ({}), limit = 20): PjRegister<T> {
    const r = new PjRegister<T>((q) => this.fin.get<PjPage<T>>(path, { ...q, ...query() }), {});
    r.limit.set(limit);
    return r;
  }

  protected post(path: string, body: unknown = {}) {
    return this.fin.post(path, body);
  }

  protected put(path: string, body: unknown) {
    return this.fin.put(path, body).pipe(map((x) => x));
  }

  openForm(form: FinForm): void {
    this.outcome.set(null);
    this.formOpen.set(false);
    this.form.set(form);
    this.formOpen.set(true);
  }

  openPick(pick: FinPick): void {
    this.outcome.set(null);
    this.pick.set(pick);
    this.pickOpen.set(true);
  }

  openRecord(path: string): void {
    this.recordPath.set(path);
    this.recordOpen.set(true);
  }

  openVoucher(id: string): void {
    this.recordOpen.set(false);
    this.voucherId.set(id);
    this.voucherOpen.set(true);
  }

  /** After a form or choice saves: say so, and read again what is on screen. */
  saved(text: string): void {
    this.outcome.set({ tone: 'ok', text });
    this.version.update((v) => v + 1);
    this.refresh();
  }

  failed(e: unknown): void {
    this.outcome.set({ tone: 'error', text: errorText(e) });
  }

  abstract refresh(): void;

  /** "Waiting for approval" while the voucher behind something is not yet in the books. */
  stateTag(state: string): { tone: PjTone; text: string } {
    if (state === 'posted') return { tone: 'done', text: 'In the books' };
    if (state === 'waiting') return { tone: 'pending', text: 'Waiting for approval' };
    return { tone: 'neutral', text: 'Undone' };
  }

  payTag(status: string | null | undefined): { tone: PjTone; text: string } {
    if (status === 'PAID') return { tone: 'done', text: 'Paid' };
    if (status === 'PENDING') return { tone: 'pending', text: 'On a payment order' };
    if (status === 'FAILED') return { tone: 'problem', text: 'Not paid' };
    return { tone: 'neutral', text: 'To be paid' };
  }
}
