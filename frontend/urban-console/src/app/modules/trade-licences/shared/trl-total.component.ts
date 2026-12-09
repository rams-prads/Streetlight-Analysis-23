import { Component, computed, input } from '@angular/core';
import { moneyWhole } from '../../../shared/format/pj-format';

/** What a renewal costs, as a sum: the licence fee, plus the late fee once the year has started, makes what is paid. */
@Component({
  selector: 'app-trl-total',
  standalone: true,
  template: `
    <div class="trl-sum" role="group" [attr.aria-label]="spoken()">
      <div class="trl-sum-box" [class.total]="!lateFee()" aria-hidden="true"><small>Licence fee{{ year() ? ' for ' + year() : '' }}</small><b>{{ money(fee()) }}</b></div>
      @if (lateFee()) {
        <span class="trl-sum-op" aria-hidden="true">+</span>
        <div class="trl-sum-box" aria-hidden="true"><small>Late fee, {{ latePercent() }}%</small><b>{{ money(lateFee()) }}</b></div>
        <span class="trl-sum-op" aria-hidden="true">=</span>
        <div class="trl-sum-box total" aria-hidden="true"><small>To pay</small><b>{{ money(fee() + lateFee()) }}</b></div>
      }
    </div>
  `,
})
export class TrlTotalComponent {
  readonly fee = input.required<number>();
  readonly lateFee = input<number>(0);
  readonly latePercent = input<number>(0);
  readonly year = input<string>('');
  readonly money = moneyWhole;
  readonly spoken = computed(() =>
    this.lateFee()
      ? `Licence fee ${moneyWhole(this.fee())}, plus late fee of ${this.latePercent()}% ${moneyWhole(this.lateFee())}, equals ${moneyWhole(this.fee() + this.lateFee())} to pay`
      : `Licence fee ${moneyWhole(this.fee())}`,
  );
}
