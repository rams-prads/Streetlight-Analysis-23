import { Component, OnInit, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { FinAccess, FinBankEntry, FinBankLine, FinBankMatchGroup, FinReconAccount, FinReconPosition, FinReconciliation, FinStatement } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe, PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import { moneyExact } from '../../../shared/format/pj-format';
import {
  ConfirmDialogComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister,
  SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinBankEntryComponent } from '../dialogs/bank-entry/fin-bank-entry.component';
import { FinReconPanelComponent } from '../dialogs/recon-panel/fin-recon-panel.component';
import { FinStatementLoadComponent } from '../dialogs/statement-load/fin-statement-load.component';
import { FinVoucherPanelComponent } from '../dialogs/voucher-panel/fin-voucher-panel.component';
import { MATCH_RULE, day, errorText, reconTag, signed, who } from '../fin-utils';
import { FinTabsComponent } from './fin-tabs.component';

const paise = (n: number) => Math.round(n * 100);

/** Bank reconciliation (FIN-F22): each bank account's statements, what is still unmatched, and the signed-off reconciliations. */
@Component({
  selector: 'app-fin-recon',
  standalone: true,
  imports: [IconComponent, PjDatePipe, PjMoneyPipe, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent,
    EmptyStateComponent, ErrorStateComponent, TagComponent, ConfirmDialogComponent, PtxOutcomeComponent, FinTabsComponent, FinStatementLoadComponent,
    FinBankEntryComponent, FinReconPanelComponent, FinVoucherPanelComponent],
  templateUrl: './fin-recon.component.html',
})
export class FinReconComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  readonly navigate = output<string>();
  private fin = inject(FinService);
  private route = inject(ActivatedRoute);

  readonly account = signal<FinReconAccount | null>(null);
  readonly tab = signal('match');
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly busy = signal(false);

  readonly accounts = new PjRegister<FinReconAccount>((q) => this.fin.get<PjPage<FinReconAccount>>('/recon/accounts', q), {});
  readonly lines = new PjRegister<FinBankLine>((q) => this.fin.get<PjPage<FinBankLine>>('/recon/lines', this.of(q)), {});
  readonly entries = new PjRegister<FinBankEntry>((q) => this.fin.get<PjPage<FinBankEntry>>('/recon/entries', this.of(q)), {});
  readonly matches = new PjRegister<FinBankMatchGroup>((q) => this.fin.get<PjPage<FinBankMatchGroup>>('/recon/matches', this.of(q)), {});
  readonly statements = new PjRegister<FinStatement>((q) => this.fin.get<PjPage<FinStatement>>('/recon/statements', this.of(q)), {});
  readonly reconciliations = new PjRegister<FinReconciliation>((q) => this.fin.get<PjPage<FinReconciliation>>('/recon/reconciliations', this.of(q)), {});

  // what is ticked on each side; kept while paging and searching
  readonly pickedLines = signal<FinBankLine[]>([]);
  readonly pickedEntries = signal<FinBankEntry[]>([]);
  readonly lineTotal = computed(() => this.pickedLines().reduce((s, x) => s + paise(x.amount), 0) / 100);
  readonly entryTotal = computed(() => this.pickedEntries().reduce((s, x) => s + paise(x.amount), 0) / 100);
  readonly matchHint = computed(() => {
    const l = this.pickedLines().length, e = this.pickedEntries().length;
    if (l && e) return paise(this.lineTotal()) === paise(this.entryTotal()) ? '' : `They differ by ${moneyExact(Math.abs(this.lineTotal() - this.entryTotal()))}.`;
    if (l) return l > 1 && paise(this.lineTotal()) === 0 ? '' : 'Choose the entries too, or statement lines that cancel each other.';
    const start = this.account()?.statementsFrom || '';
    if (this.pickedEntries().every((x) => x.date < start)) return '';
    return e > 1 && paise(this.entryTotal()) === 0 ? '' : 'Choose the statement lines too, or entries that cancel each other.';
  });

  // the reconciliation as at a date
  readonly asOf = signal('');
  readonly position = signal<FinReconPosition | null>(null);
  readonly positionProblem = signal('');

  readonly loadOpen = signal(false);
  readonly entryLine = signal<FinBankLine | null>(null);
  readonly entryOpen = signal(false);
  readonly recId = signal('');
  readonly recOpen = signal(false);
  readonly removing = signal<FinStatement | null>(null);
  readonly voucherId = signal('');
  readonly voucherOpen = signal(false);

  readonly tabs = computed(() => [
    { id: 'match', label: 'To match', count: this.account()?.unmatchedLines }, { id: 'matched', label: 'Matched' },
    { id: 'position', label: 'Reconciliation' }, { id: 'statements', label: 'Statements' },
  ]);

  money = moneyExact;
  signed = signed;
  rule = MATCH_RULE;
  tagOf = reconTag;
  who = who;
  date = day;

  constructor() {
    effect(() => {
      const tab = this.tab();
      const id = this.account()?.id;
      untracked(() => {
        if (!id) return;
        if (tab === 'match') { this.lines.load(); this.entries.load(); }
        if (tab === 'matched') this.matches.load();
        if (tab === 'statements') this.statements.load();
        if (tab === 'position') { this.reconciliations.load(); this.loadPosition(); }
      });
    });
  }

  ngOnInit(): void {
    this.accounts.limit.set(20);
    for (const r of [this.lines, this.entries, this.matches, this.statements, this.reconciliations]) r.limit.set(10);
    this.accounts.load();
    const id = this.route.snapshot.queryParamMap.get('account');
    if (id) this.fin.get<FinReconAccount>(`/recon/accounts/${id}`).subscribe({ next: (a) => this.choose(a), error: () => {} });
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  private of(q: { [key: string]: any }): { [key: string]: any } {
    return { ...q, bankAccountId: this.account()?.id };
  }

  choose(a: FinReconAccount): void {
    for (const r of [this.lines, this.entries, this.matches, this.statements, this.reconciliations]) { r.search.set(''); r.skip.set(0); }
    this.clearPicks();
    this.outcome.set(null);
    this.position.set(null);
    this.asOf.set(a.statementsTo || '');
    this.tab.set(a.statementsTo ? 'match' : 'statements');
    this.account.set(a);
  }

  back(): void {
    this.account.set(null);
    this.accounts.load();
  }

  /** After anything changes: the account's figures and the list on screen. */
  refresh(): void {
    const a = this.account();
    if (!a) return;
    this.clearPicks();
    this.fin.get<FinReconAccount>(`/recon/accounts/${a.id}`).subscribe({
      next: (x) => {
        if (!this.asOf() || (a.statementsTo === this.asOf() && x.statementsTo)) this.asOf.set(x.statementsTo || '');
        this.account.set(x); // the effect reloads the part on screen
      },
      error: (e) => this.outcome.set({ tone: 'error', text: errorText(e) }),
    });
  }

  clearPicks(): void {
    this.pickedLines.set([]);
    this.pickedEntries.set([]);
  }

  hasLine(id: string): boolean {
    return this.pickedLines().some((x) => x.id === id);
  }

  hasEntry(id: string): boolean {
    return this.pickedEntries().some((x) => x.id === id);
  }

  pickLine(x: FinBankLine, on: boolean): void {
    this.pickedLines.update((l) => (on ? [...l, x] : l.filter((y) => y.id !== x.id)));
  }

  pickEntry(x: FinBankEntry, on: boolean): void {
    this.pickedEntries.update((l) => (on ? [...l, x] : l.filter((y) => y.id !== x.id)));
  }

  private act(request: ReturnType<FinService['post']>, done: (result: any) => string): void {
    this.busy.set(true);
    this.outcome.set(null);
    request.subscribe({
      next: (result) => {
        this.busy.set(false);
        this.outcome.set({ tone: 'ok', text: done(result) });
        this.refresh();
      },
      error: (e) => {
        this.busy.set(false);
        this.outcome.set({ tone: 'error', text: errorText(e) });
      },
    });
  }

  match(): void {
    this.act(this.fin.post('/recon/match', {
      bankAccountId: this.account()!.id, statementLineIds: this.pickedLines().map((x) => x.id), entryIds: this.pickedEntries().map((x) => x.id),
    }), () => 'Matched.');
  }

  matchAgain(): void {
    this.act(this.fin.post(`/recon/accounts/${this.account()!.id}/auto-match`),
      (r) => (r.matchedLines ? `${r.matchedLines} more statement lines matched.` : 'Nothing more could be matched with certainty.'));
  }

  undo(g: FinBankMatchGroup): void {
    this.act(this.fin.post(`/recon/matches/${g.groupId}/undo`), () => 'The match was undone.');
  }

  remove(): void {
    const s = this.removing();
    this.removing.set(null);
    if (s) this.act(this.fin.remove(`/recon/statements/${s.id}`), () => 'The statement was removed.');
  }

  enter(x: FinBankLine): void {
    this.entryLine.set(x);
    this.entryOpen.set(true);
  }

  entered(number: string): void {
    this.outcome.set({ tone: 'ok', text: `Voucher ${number} was sent for approval. It matches the line once approved.` });
    this.lines.load();
  }

  loaded(s: FinStatement): void {
    this.outcome.set({ tone: 'ok', text: `Statement loaded: ${s.lines} lines, ${s.matchedLines} matched by themselves.` });
    this.asOf.set(s.to);
    this.tab.set('match');
    this.refresh();
  }

  loadPosition(): void {
    const a = this.account();
    this.positionProblem.set('');
    if (!a?.statementsTo || !this.asOf()) {
      this.position.set(null);
      return;
    }
    this.fin.get<FinReconPosition>('/recon/position', { bankAccountId: a.id, asOf: this.asOf() }).subscribe({
      next: (p) => this.position.set(p),
      error: (e) => { this.position.set(null); this.positionProblem.set(errorText(e)); },
    });
  }

  setAsOf(value: string): void {
    this.asOf.set(value);
    this.loadPosition();
  }

  prepare(): void {
    this.act(this.fin.post('/recon/reconciliations', { bankAccountId: this.account()!.id, asOf: this.asOf() }),
      (r) => `Reconciliation ${r.number} was sent for approval.`);
  }

  openReconciliation(id: string): void {
    this.recId.set(id);
    this.recOpen.set(true);
  }

  openVoucher(id: string): void {
    this.recOpen.set(false);
    this.voucherId.set(id);
    this.voucherOpen.set(true);
  }
}
