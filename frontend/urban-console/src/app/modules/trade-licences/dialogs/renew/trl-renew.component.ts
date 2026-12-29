import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlPaid, TrlRenewalQuote } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText } from '../../../../shared/format/pj-format';
import { SidePanelComponent, SkeletonComponent } from '../../../../shared/ui';
import { TrlPayBoxComponent } from '../../portal/trl-pay-box.component';
import { TrlSumComponent } from '../../shared/trl-sum.component';
import { TrlTotalComponent, rupees } from '../../shared/trl-total.component';
import { TrlYearsComponent } from '../../shared/trl-years.component';
import { errorText, lateReason, stepDay } from '../../trl-utils';

/**
 * Renewing a licence online (TRL-T07): the year's fee as a sum, the late fee if the year has started, the trader's word that
 * nothing has changed, and payment. The licence is renewed the moment it is paid.
 */
@Component({
  selector: 'app-trl-renew',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, SkeletonComponent, TrlPayBoxComponent, TrlSumComponent, TrlTotalComponent, TrlYearsComponent],
  template: `
    <pj-side-panel class="trl-wide-panel" [open]="open()" [heading]="'Renew ' + name()" (closed)="closed.emit()">
      @if (quote(); as q) {
        <div class="trl-panel">
          @if (!q.canRenew) {
            <p class="trl-now-line">{{ q.reason }}</p>
          } @else if (paid()) {
            <app-trl-pay-box [path]="path()" [amount]="choice()!.total" [years]="years()" [title]="name()" doneHeading="Your licence is renewed" (done)="onPaid($event)" />
          } @else {
            <p class="trl-note">Renews licence {{ licenceNo() }} to {{ date(choice()!.validTo) }}.</p>
            @if (q.payBy) { <p class="trl-how fast">This licence renewed by itself. Pay by {{ date(q.payBy) }} and there is no late fee.</p> }
            <app-trl-years [choices]="q.choices ?? []" [(value)]="years" />
            @if (q.working) { <app-trl-sum [working]="q.working" [answer]="'Fee for ' + q.yearLabel" /> }
            <app-trl-total [fee]="q.fee!" [lateFee]="q.lateFee!" [latePercent]="q.latePercent!" [gst]="q.gst ?? 0" [gstPercent]="q.gstPercent ?? 0" [ahead]="(q.ahead ?? []).slice(0, years() - 1)" />
            @if (years() > 1) { <p class="trl-note">The later years are kept as an advance. If the trade closes first, the city gives back the years not used.</p> }
            @if (q.latePercent) { <p class="trl-note">{{ lateReason(q.lateSteps, q.latePercent) }}@if (firstStep(q); as f) { Renew before {{ f }} next year and there is no late fee.}</p> }
            <fieldset class="trl-fieldset">
              <legend>Confirm nothing has changed</legend>
              <label class="pj-choice"><input type="checkbox" name="same1" [(ngModel)]="same[0]" /><span>The same trade and the same area as last year</span></label>
              <label class="pj-choice"><input type="checkbox" name="same2" [(ngModel)]="same[1]" /><span>No change in owners or partners</span></label>
            </fieldset>
            <p class="trl-note">If something has changed, renew first; then choose "Change, move or close" on the licence.</p>
            @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
            <p><button type="button" class="pj-btn pj-btn-main" (click)="next()">Next: pay {{ money(choice()!.total) }}</button></p>
          }
        </div>
      } @else if (problem()) {
        <p class="trl-problem" role="alert">{{ problem() }}</p>
      } @else {
        <div aria-busy="true"><pj-skeleton width="60%" /><pj-skeleton shape="block" height="140px" /></div>
      }
      <div pjPanelFoot class="trl-foot"><button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button></div>
    </pj-side-panel>
  `,
})
export class TrlRenewComponent {
  readonly open = input(false);
  readonly licenceNo = input.required<string>();
  readonly name = input<string>('');
  readonly closed = output<void>();
  readonly done = output<void>();
  private trl = inject(TrlService);
  readonly quote = signal<TrlRenewalQuote | null>(null);
  readonly paid = signal(false);
  readonly problem = signal('');
  readonly date = dateText;
  readonly money = rupees;
  readonly years = signal(1);
  readonly choice = computed(() => {
    const q = this.quote();
    return q?.choices?.find((c) => c.years === this.years()) ?? (q?.canRenew ? { years: 1, total: q.total!, validTo: q.validTo! } : null);
  });
  readonly lateReason = lateReason;
  /** The day the first late fee starts: before it, a renewal costs only the fee. */
  firstStep(q: TrlRenewalQuote): string {
    const first = q.lateSteps?.[0];
    return first ? stepDay(first.from) : '';
  }
  same = [false, false];

  readonly path = () => `/portal/licences/${encodeURIComponent(this.licenceNo())}/renew`;

  constructor() {
    effect(() => {
      const open = this.open();
      const no = this.licenceNo();
      untracked(() => {
        if (!open || !no) return;
        this.quote.set(null);
        this.paid.set(false);
        this.years.set(1);
        this.problem.set('');
        this.same = [false, false];
        this.trl.get<TrlRenewalQuote>(`/portal/licences/${encodeURIComponent(no)}/renewal`).subscribe({
          next: (q) => this.quote.set(q),
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  next(): void {
    if (this.same.some((x) => !x)) return this.problem.set('Confirm both, or choose "Change, move or close" instead.');
    this.problem.set('');
    this.paid.set(true);
  }

  onPaid(_: TrlPaid): void {
    this.done.emit();
  }
}
