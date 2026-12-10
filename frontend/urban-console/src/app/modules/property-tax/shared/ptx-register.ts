import { Component, input, output } from '@angular/core';

// The register state itself lives in shared/ui, used by every module; Property Tax and Water keep these names.
export { PjRegister as PtxRegister } from '../../../shared/ui/register';
export type { RegisterFilters } from '../../../shared/ui/register';

/** An outcome that concerns money or a record: it stays on the page until dismissed or replaced, never in a toast (spec 5). */
export interface PtxOutcome {
  tone: 'ok' | 'warn' | 'error';
  text: string;
}

/** Shows a {@link PtxOutcome} above a register, with a Dismiss button. Errors are announced at once; the rest politely. */
@Component({
  selector: 'app-ptx-outcome',
  standalone: true,
  template: `
    @if (outcome(); as o) {
      <div [class]="'ptx-alert ptx-notice ' + o.tone" [attr.role]="o.tone === 'error' ? 'alert' : 'status'">
        <span>{{ o.text }}</span>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="dismiss.emit()">Dismiss</button>
      </div>
    }
  `,
})
export class PtxOutcomeComponent {
  readonly outcome = input<PtxOutcome | null>(null);
  readonly dismiss = output<void>();
}

/** A ward as people say it: "Ward 12 · Hanamkonda". */
export function wardText(wards: { wardId: string; wardNumber: number; wardName: string }[], wardId: string, word = 'Ward'): string {
  const w = wards.find((x) => x.wardId === wardId);
  return w ? `${word} ${w.wardNumber} · ${w.wardName}` : word;
}
