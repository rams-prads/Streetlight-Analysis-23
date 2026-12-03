import { Component, input, output } from '@angular/core';

/** One label and value row. `mono` sets identifiers (property, consumer, receipt numbers) in the mono face. */
export interface PjSummaryRow {
  label: string;
  value: string;
  mono?: boolean;
  /** Shows a "Change" link on this row ("Check your answers"); the id comes back through (change). */
  changeId?: string;
}

/**
 * Summary list (spec section 5, the GOV.UK pattern): label and value rows for a record's details, and for the "Check your
 * answers" step of a step-by-step form, where each row can carry a Change link.
 *
 *   <pj-summary-list [rows]="[{ label: 'Owner', value: owner }, { label: 'Property number', value: upin, mono: true }]" />
 */
@Component({
  selector: 'pj-summary-list',
  standalone: true,
  template: `
    <dl class="pj-summary">
      @for (row of rows(); track row.label) {
        <div class="pj-summary-row">
          <dt>{{ row.label }}</dt>
          <dd [class.mono]="row.mono">{{ row.value || '—' }}</dd>
          @if (row.changeId) {
            <dd class="pj-summary-change">
              <button type="button" class="pj-link" (click)="change.emit(row.changeId!)">
                Change<span class="pj-sr-only"> {{ row.label.toLowerCase() }}</span>
              </button>
            </dd>
          }
        </div>
      }
    </dl>
  `,
})
export class SummaryListComponent {
  readonly rows = input.required<PjSummaryRow[]>();
  readonly change = output<string>();
}
