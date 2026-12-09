import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { tap } from 'rxjs/operators';
import { TrlAccess, TrlCounterToday, TrlDayClose } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { dateText, moneyExact, moneyWhole, timeText } from '../../../shared/format/pj-format';
import {
  ConfirmationComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister,
  SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { TrlVerifyCloseComponent } from '../dialogs/verify-close/trl-verify-close.component';
import { errorText } from '../trl-utils';

/**
 * Counter (TRL-T07, T19): what the licensing officer has taken at the counter today and the day-end close of its cash, and,
 * for the cashier, the closes to check before Finance banks the cash.
 */
@Component({
  selector: 'app-trl-counter',
  standalone: true,
  imports: [FormsModule, ConfirmationComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent,
    SkeletonRowsComponent, TagComponent, TrlVerifyCloseComponent],
  template: `
    @if (canCollect()) {
      @if (today(); as t) {
        <p class="trl-answer">{{ todayText(t) }}</p>
      }
      <section class="ptx-register" aria-labelledby="trl-today-h">
        <h2 id="trl-today-h" class="trl-h">Taken today</h2>
        @let r = receipts;
        <div class="ptx-register-bar">
          <pj-filter-bar searchLabel="Search today's receipts" placeholder="Receipt number or payer" [(query)]="r.search" (search)="r.reload()" [showFilters]="false"
            [updatedAt]="r.loadedAt()" (refresh)="refresh()" />
        </div>
        @if (r.failed()) {
          <pj-error-state heading="We could not load today's receipts" (retry)="r.load()" />
        } @else {
          <div class="pj-table-wrap">
            <table class="pj-table" [attr.aria-busy]="r.loading()">
              <caption class="pj-sr-only">Receipts taken today, {{ r.total() }}</caption>
              <thead><tr><th scope="col">Receipt</th><th scope="col">Payer</th><th scope="col" class="pj-col-md">Licence</th><th scope="col">Paid</th><th scope="col" class="pj-num">Amount</th></tr></thead>
              @if (r.loading()) {
                <tbody pjSkeletonRows [rows]="3" [columns]="5" [hideFrom]="{ md: [2], lg: [] }"></tbody>
              } @else {
                <tbody>
                  @for (x of r.rows(); track x.receiptNo) {
                    <tr><td class="pj-mono">{{ x.receiptNo }}</td><td>{{ x.payer }}</td><td class="pj-col-md pj-mono">{{ x.licenceNo }}</td>
                      <td>{{ modeText(x.mode) }}<span class="trl-sub">{{ time(x.at) }}</span></td><td class="pj-num">{{ money(x.amount) }}</td></tr>
                  }
                </tbody>
              }
            </table>
            @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-safe-2-line" heading="Nothing taken yet today" [text]="r.narrowed() ? 'Try a shorter word.' : ''" /> }
            <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="receipt" many="receipts"
              (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
          </div>
        }
        @if (closedNow(); as c) {
          <pj-confirmation heading="Your counter is closed" refLabel="Receipts" [reference]="c.receiptCount + ''">
            <p>{{ money(c.declaredCash) }} in cash goes to the cashier, against {{ money(c.systemCash) }} on the receipts{{ c.declaredCash !== c.systemCash ? ': ' + money(diff(c)) + (c.declaredCash < c.systemCash ? ' short.' : ' over.') : '.' }}</p>
          </pj-confirmation>
        } @else if (today()?.count && !today()?.closed) {
          <form class="trl-close-form" (submit)="$event.preventDefault(); closeDay()" novalidate>
            <pj-field label="Cash you counted" [hint]="'The receipts say ' + money(today()!.cash)">
              <input class="pj-input short" type="number" min="0" step="0.01" name="declared" [(ngModel)]="declared" />
            </pj-field>
            <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()">Close my counter for today</button>
            @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
          </form>
        }
      </section>
    }

    <section class="ptx-register" aria-labelledby="trl-closes-h">
      <h2 id="trl-closes-h" class="trl-h">{{ canVerify() ? 'Day-end closes to check' : 'Your day-end closes' }}</h2>
      @if (done()) { <p class="trl-done" role="status">{{ done() }}</p> }
      @let c = closes;
      <div class="trl-quick" role="group" aria-label="Show">
        @for (v of views; track v.key) { <button type="button" [attr.aria-pressed]="closeView() === v.key" (click)="setCloseView(v.key)">{{ v.label }}</button> }
      </div>
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search day-end closes" placeholder="Officer's name" [(query)]="c.search" (search)="c.reload()" [showFilters]="false"
          [updatedAt]="c.loadedAt()" (refresh)="c.load()" />
      </div>
      @if (c.failed()) {
        <pj-error-state heading="We could not load the day-end closes" (retry)="c.load()" />
      } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="c.loading()">
            <caption class="pj-sr-only">Day-end closes, {{ c.total() }}</caption>
            <thead><tr><th scope="col">Day</th><th scope="col">Counter</th><th scope="col" class="pj-num">Cash on receipts</th><th scope="col" class="pj-num pj-col-md">Counted</th>
              <th scope="col">State</th>@if (canVerify()) { <th scope="col"><span class="pj-sr-only">Actions</span></th> }</tr></thead>
            @if (c.loading()) {
              <tbody pjSkeletonRows [rows]="3" [columns]="canVerify() ? 6 : 5" [hideFrom]="{ md: [3], lg: [] }"></tbody>
            } @else {
              <tbody>
                @for (d of c.rows(); track d.id) {
                  <tr>
                    <td class="trl-nowrap">{{ date(d.closeDate) }}</td>
                    <td>{{ d.collectorName }}<span class="trl-sub">{{ d.receiptCount }} {{ d.receiptCount === 1 ? 'receipt' : 'receipts' }}</span></td>
                    <td class="pj-num">{{ money(d.systemCash) }}</td>
                    <td class="pj-num pj-col-md">{{ money(d.declaredCash) }}</td>
                    <td><pj-tag [tone]="d.status === 'VERIFIED' ? (d.variance ? 'pending' : 'done') : 'info'">{{ d.status === 'VERIFIED' ? (d.variance ? money(abs(d.variance)) + (d.variance < 0 ? ' short' : ' over') : 'Checked') : 'To check' }}</pj-tag>
                      @if (d.banked) { <span class="trl-sub">banked</span> }</td>
                    @if (canVerify()) { <td class="trl-row-actions">@if (d.status === 'SUBMITTED') { <button type="button" class="pj-btn pj-btn-tertiary" (click)="checking.set(d)">Check the cash</button> }</td> }
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!c.loading() && !c.rows().length) { <pj-empty-state icon="ri-safe-2-line" [heading]="c.narrowed() ? 'No close matches' : closeView() === 'SUBMITTED' ? 'Nothing left to check' : 'No day-end closes yet'" [text]="c.narrowed() ? 'Try a shorter word.' : ''" /> }
          <pj-pagination [loading]="c.loading()" [total]="c.total()" [skip]="c.skip()" [limit]="c.limit()" one="day-end close" many="day-end closes"
            (skipChange)="c.setSkip($event)" (limitChange)="c.setLimit($event)" />
        </div>
      }
    </section>
    <app-trl-verify-close [open]="!!checking()" [close]="checking()" (closed)="checking.set(null)" (done)="checking.set(null); done.set($event); closes.load()" />
  `,
})
export class TrlCounterComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  private trl = inject(TrlService);
  readonly today = signal<TrlCounterToday | null>(null);
  readonly closedNow = signal<TrlDayClose | null>(null);
  readonly checking = signal<TrlDayClose | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly done = signal('');
  readonly closeView = signal<string>('SUBMITTED');
  readonly views = [{ key: 'SUBMITTED', label: 'To check' }, { key: 'VERIFIED', label: 'Checked' }, { key: '', label: 'All' }];
  readonly money = moneyExact;

  /** The counter's day in one sentence, in whole rupees: "Today you have taken ₹50,700, all in cash." */
  todayText(t: TrlCounterToday): string {
    if (t.closed) return `Your counter is closed for today: ${t.closed.receiptCount} ${t.closed.receiptCount === 1 ? 'receipt' : 'receipts'}.`;
    if (!t.count) return "Nothing taken at your counter today. Renewals are taken from Renewals or a trade's record.";
    const all = moneyWhole(t.cash + t.nonCash);
    if (!t.nonCash) return `Today you have taken ${all}, all in cash.`;
    if (!t.cash) return `Today you have taken ${all}, all by UPI or card.`;
    return `Today you have taken ${all}: ${moneyWhole(t.cash)} in cash and ${moneyWhole(t.nonCash)} by UPI or card.`;
  }
  readonly date = dateText;
  readonly time = timeText;
  readonly abs = Math.abs;
  declared: number | null = null;

  readonly canCollect = computed(() => this.access().permissions.includes('counter.collect'));
  readonly canVerify = computed(() => this.access().permissions.includes('dayclose.verify'));
  readonly receipts = new PjRegister<TrlCounterToday['items'][number]>(
    (q) => this.trl.get<TrlCounterToday>('/counter/today', q).pipe(tap((t) => this.today.set(t))), {});
  readonly closes = new PjRegister<TrlDayClose>((q) => this.trl.get<PjPage<TrlDayClose>>('/counter/day-closes', { ...q, status: this.closeView() }), {});

  ngOnInit(): void {
    if (!this.canVerify()) this.closeView.set('');
    this.refresh();
  }

  refresh(): void {
    if (this.canCollect()) this.receipts.load();
    this.closes.load();
  }

  setCloseView(key: string): void {
    this.closeView.set(key);
    this.closes.reload();
  }

  modeText(mode: string): string {
    return { CASH: 'Cash', UPI: 'UPI', CARD: 'Card', NETBANKING: 'Net banking' }[mode] ?? mode;
  }

  diff(c: TrlDayClose): number {
    return Math.abs(c.declaredCash - c.systemCash);
  }

  closeDay(): void {
    if (this.declared === null || this.declared < 0) return this.problem.set('Count the cash and give the total.');
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<TrlDayClose>('/counter/day-close', { declaredCash: Number(this.declared) }).subscribe({
      next: (c) => {
        this.busy.set(false);
        this.closedNow.set(c);
        this.refresh();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
