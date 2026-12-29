import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { TrlRenewalQuote } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, SidePanelComponent, SkeletonComponent } from '../../../../shared/ui';
import { TrlSumComponent } from '../../shared/trl-sum.component';
import { TrlTotalComponent, rupees } from '../../shared/trl-total.component';
import { TrlYearsComponent } from '../../shared/trl-years.component';
import { errorText, lateReason } from '../../trl-utils';

const MODES = [
  { code: 'CASH', label: 'Cash' },
  { code: 'UPI', label: 'UPI' },
  { code: 'CARD', label: 'Card' },
];

/**
 * Renewing a licence at the licensing counter (TRL-T07): the year's fee as a sum, the late fee if the year has started, how
 * the trader pays, and the receipt. Cash goes into the officer's day-end close.
 */
@Component({
  selector: 'app-trl-counter-renew',
  standalone: true,
  imports: [ConfirmationComponent, SidePanelComponent, SkeletonComponent, TrlSumComponent, TrlTotalComponent, TrlYearsComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="'Renew ' + (name() || licenceNo())" (closed)="closed.emit()">
      @if (paid(); as p) {
        <pj-confirmation heading="Renewed" refLabel="Receipt number" [reference]="p.receiptNo">
          <p>{{ money(p.amount) }} taken {{ modeWords(p.mode) }}. Licence {{ licenceNo() }} is in force to {{ date(p.validTo) }}.</p>
          @if (p.mode === 'CASH') { <p>The cash goes into your day-end close.</p> }
        </pj-confirmation>
      } @else if (quote(); as q) {
        <div class="trl-panel">
          @if (!q.canRenew) {
            <p class="trl-now-line">{{ q.reason }}</p>
          } @else {
            <p class="trl-note">Renews licence {{ licenceNo() }} to {{ date(choice()!.validTo) }}.</p>
            @if (q.payBy) { <p class="trl-how fast">It renewed by itself. There is no late fee until {{ date(q.payBy) }}.</p> }
            <app-trl-years [choices]="q.choices ?? []" [(value)]="years" />
            @if (q.working) { <app-trl-sum [working]="q.working" [answer]="'Fee for ' + q.yearLabel" /> }
            <app-trl-total [fee]="q.fee!" [lateFee]="q.lateFee!" [latePercent]="q.latePercent!" [gst]="q.gst ?? 0" [gstPercent]="q.gstPercent ?? 0" [ahead]="(q.ahead ?? []).slice(0, years() - 1)" />
            @if (q.latePercent) { <p class="trl-note">{{ lateReason(q.lateSteps, q.latePercent) }}</p> }
            <h3 class="trl-h3">How the trader pays</h3>
            <div class="trl-quick" role="group" aria-label="How the trader pays">
              @for (m of modes; track m.code) {
                <button type="button" [attr.aria-pressed]="mode() === m.code" (click)="mode.set(m.code)">{{ m.label }}</button>
              }
            </div>
          }
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
        </div>
      } @else if (problem()) {
        <p class="trl-problem" role="alert">{{ problem() }}</p>
      } @else {
        <div aria-busy="true"><pj-skeleton width="60%" /><pj-skeleton shape="block" height="120px" /></div>
      }
      <div pjPanelFoot class="trl-foot">
        @if (!paid() && quote()?.canRenew) {
          <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="take()">Take {{ money(choice()!.total) }}</button>
        }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlCounterRenewComponent {
  readonly open = input(false);
  readonly licenceNo = input.required<string>();
  readonly name = input<string>('');
  readonly closed = output<void>();
  readonly done = output<void>();
  private trl = inject(TrlService);
  readonly modes = MODES;
  readonly mode = signal('CASH');
  readonly quote = signal<TrlRenewalQuote | null>(null);
  readonly paid = signal<{ receiptNo: string; amount: number; mode: string; validTo: string } | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly money = rupees;
  readonly years = signal(1);
  readonly choice = computed(() => {
    const q = this.quote();
    return q?.choices?.find((c) => c.years === this.years()) ?? (q?.canRenew ? { years: 1, total: q.total!, validTo: q.validTo! } : null);
  });
  readonly date = dateText;
  readonly lateReason = lateReason;
  private key = '';

  constructor() {
    effect(() => {
      const open = this.open();
      const no = this.licenceNo();
      untracked(() => {
        if (!open || !no) return;
        this.quote.set(null);
        this.paid.set(null);
        this.problem.set('');
        this.mode.set('CASH');
        this.years.set(1);
        this.key = crypto.randomUUID();
        this.trl.get<TrlRenewalQuote>(`/establishments/${encodeURIComponent(no)}/renewal`).subscribe({
          next: (q) => this.quote.set(q),
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  modeWords(mode: string): string {
    return { CASH: 'in cash', UPI: 'by UPI', CARD: 'by card' }[mode] ?? '';
  }

  take(): void {
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ receiptNo: string; amount: number; mode: string; validTo: string }>(`/establishments/${encodeURIComponent(this.licenceNo())}/renew`,
      { mode: this.mode(), idempotencyKey: this.key, years: this.years() }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.paid.set(r);
        this.done.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
