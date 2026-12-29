import { Component, computed, input } from '@angular/core';
import { moneyWhole } from '../../../shared/format/pj-format';
import { TrlWorking } from '../../../core/models/trl.model';
import { quantityText, rateText } from '../trl-utils';

interface Box { label: string; value: string; total?: boolean }
type Part = Box | string;

/**
 * A fee shown as the sum the licence prints: area x rate = fee, with the class and road band named, the smallest fee when the
 * sum comes to less, and the MSME concession when it applies. Used on the trade record and in the calculator, so traders and
 * officers see why, not just how much.
 */
@Component({
  selector: 'app-trl-sum',
  standalone: true,
  template: `
    <div class="trl-sum" role="group" [attr.aria-label]="spoken()">
      @for (p of parts(); track $index) {
        @if (isText(p)) {
          <span class="trl-sum-op" aria-hidden="true">{{ p }}</span>
        } @else {
          <div class="trl-sum-box" [class.total]="p.total" aria-hidden="true"><small>{{ p.label }}</small><b>{{ p.value }}</b></div>
        }
      }
    </div>
  `,
})
export class TrlSumComponent {
  readonly working = input.required<TrlWorking>();
  readonly className = input<string>('');
  readonly unit = input<string | null>(null);
  /** Words over the answer, such as "Fee a year". */
  readonly answer = input<string>('Fee a year');

  readonly parts = computed<Part[]>(() => {
    const w = this.working();
    const basis = [this.className(), w.stepLabel ? w.stepLabel.charAt(0).toLowerCase() + w.stepLabel.slice(1) : ''].filter(Boolean).join(', ');
    const out: Part[] = [
      { label: 'Licensed for', value: quantityText(w, this.unit()) }, '×', { label: basis || 'Rate', value: rateText(w.rate, w.basis, this.unit()) },
    ];
    const off = !!w.concessionPercent && Number(w.total) < Number(w.fee); // the smallest fee is never lowered, so there may be nothing to take off
    const last = !off;
    if (w.raisedToMinimum) {
      out.push('=', { label: 'Works out to', value: moneyWhole(w.worksOut) }, '→', { label: 'Smallest fee', value: moneyWhole(w.fee), total: last });
    } else {
      out.push('=', { label: last ? this.answer() : 'Fee', value: moneyWhole(w.fee), total: last });
    }
    if (off) {
      out.push('−', { label: 'MSME concession', value: `${w.concessionPercent}%` }, '=', { label: this.answer(), value: moneyWhole(w.total), total: true });
    }
    return out;
  });

  readonly spoken = computed(() =>
    this.parts().map((p) => (typeof p === 'string' ? { '×': 'times', '=': 'equals', '→': 'raised to', '−': 'less' }[p] ?? p : `${p.label} ${p.value}`)).join(', '),
  );

  isText(p: Part): p is string {
    return typeof p === 'string';
  }
}
