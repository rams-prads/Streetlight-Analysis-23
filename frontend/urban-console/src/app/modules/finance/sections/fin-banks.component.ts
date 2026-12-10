import { Component, OnInit, inject, input, signal } from '@angular/core';
import { FinAccess, FinBankAccount } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import {
  EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinBankFormComponent } from '../dialogs/bank-form/fin-bank-form.component';

/** The city's bank accounts and the ledger account that carries each one's balance (FIN-F02). */
@Component({
  selector: 'app-fin-banks',
  standalone: true,
  imports: [IconComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent, ErrorStateComponent, TagComponent,
    PtxOutcomeComponent, FinBankFormComponent],
  template: `
    @let r = list;
    <section class="ptx-register" aria-label="Bank accounts">
      <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search bank accounts" placeholder="Bank, branch, IFSC or account" [(query)]="r.search" (search)="r.reload()" [showFilters]="false"
          [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        @if (can('bankaccounts.manage')) {
          <button type="button" class="pj-btn pj-btn-main" (click)="show(null)"><app-icon name="ri-add-line" [size]="18"></app-icon> Add a bank account</button>
        }
      </div>
      @if (r.failed()) {
        <pj-error-state heading="We could not load the bank accounts" (retry)="r.load()" />
      } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Bank accounts, {{ r.total() }}</caption>
            <thead><tr><th scope="col">Bank and account</th><th scope="col" class="pj-col-md">Ledger account</th><th scope="col" class="pj-col-lg">Fund</th><th scope="col">Status</th></tr></thead>
            @if (r.loading()) {
              <tbody pjSkeletonRows [rows]="3" [columns]="4" [hideFrom]="{ md: [1], lg: [2] }"></tbody>
            } @else {
              <tbody>
                @for (b of r.rows(); track b.id) {
                  <tr class="pj-row">
                    <td><button type="button" class="pj-row-link" (click)="show(b)">{{ b.bankName }}</button><span class="pj-cell-sub">{{ b.accountNumber }} · {{ b.ifsc }}</span></td>
                    <td class="pj-col-md">{{ b.accountName }}<span class="pj-cell-sub">{{ b.accountCode }}</span></td>
                    <td class="pj-col-lg">{{ b.fundName }}</td>
                    <td><pj-tag [tone]="b.isActive ? 'done' : 'neutral'">{{ b.isActive ? 'In use' : 'Closed' }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) {
            <pj-empty-state icon="ri-bank-line" [heading]="r.narrowed() ? 'No accounts match' : 'No bank accounts yet'"
              [text]="r.narrowed() ? 'Try different words.' : 'Add the city’s accounts so deposits and settlements can name them.'" />
          }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="bank account" many="bank accounts"
            (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <app-fin-bank-form [open]="formOpen()" [account]="editing()" [canEdit]="can('bankaccounts.manage')" (closed)="formOpen.set(false)" (saved)="saved($event)" />
  `,
})
export class FinBanksComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);
  readonly list = new PjRegister<FinBankAccount>((q) => this.fin.get<PjPage<FinBankAccount>>('/bank-accounts', q), {});
  readonly editing = signal<FinBankAccount | null>(null);
  readonly formOpen = signal(false);
  readonly outcome = signal<PtxOutcome | null>(null);

  ngOnInit(): void {
    this.list.limit.set(20);
    this.list.load();
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  show(b: FinBankAccount | null): void {
    this.editing.set(b);
    this.formOpen.set(true);
  }

  saved(b: FinBankAccount): void {
    this.formOpen.set(false);
    this.outcome.set({ tone: 'ok', text: `${b.bankName} ${b.accountNumber} is saved.` });
    this.list.load();
  }
}
