import { Component, computed, input } from '@angular/core';
import { moneyExact, moneyWhole } from '../../../shared/format/pj-format';

interface Part { label: string; value: number }

/** Money in whole rupees, or to the paisa when there are paise (a fee with GST on it). */
export function rupees(amount: number | null | undefined): string {
  return amount != null && Math.round(amount * 100) % 100 ? moneyExact(amount) : moneyWhole(amount);
}

/** What is paid, as a sum: the licence fee, then the late fee, GST and later years when there are any, make what is paid. */
@Component({
  selector: 'app-trl-total',
  standalone: true,
  template: `
    <div class="trl-sum" role="group" [attr.aria-label]="spoken()">
      @for (p of parts(); track p.label; let first = $first) {
        @if (!first) { <span class="trl-sum-op" aria-hidden="true">+</span> }
        <div class="trl-sum-box" [class.total]="parts().length === 1" aria-hidden="true"><small>{{ p.label }}</small><b>{{ money(p.value) }}</b></div>
      }
      @if (parts().length > 1) {
        <span class="trl-sum-op" aria-hidden="true">=</span>
        <div class="trl-sum-box total" aria-hidden="true"><small>To pay</small><b>{{ money(total()) }}</b></div>
      }
    </div>
  `,
})
export class TrlTotalComponent {
  readonly fee = input.required<number>();
  readonly lateFee = input<number>(0);
  readonly latePercent = input<number>(0);
  readonly gst = input<number>(0);
  readonly gstPercent = input<number>(0);
  /** Later years paid for in the same payment. */
  readonly ahead = input<{ yearLabel: string; fee: number; gst: number }[]>([]);
  readonly year = input<string>('');
  readonly money = rupees;
  readonly parts = computed<Part[]>(() => [
    { label: `Licence fee${this.year() ? ' for ' + this.year() : ''}`, value: this.fee() },
    ...(this.lateFee() ? [{ label: `Late fee, ${this.latePercent()}%`, value: this.lateFee() }] : []),
    ...(this.gst() ? [{ label: `GST, ${this.gstPercent()}%`, value: this.gst() }] : []),
    ...this.ahead().map((a) => ({ label: `Fee for ${a.yearLabel}`, value: a.fee + a.gst })),
  ]);
  readonly total = computed(() => this.parts().reduce((n, p) => Math.round((n + p.value) * 100) / 100, 0));
  readonly spoken = computed(() => {
    const said = this.parts().map((p) => `${p.label} ${rupees(p.value)}`).join(', plus ');
    return this.parts().length > 1 ? `${said}, equals ${rupees(this.total())} to pay` : said;
  });
}
