import { Component, computed, inject, input, output } from '@angular/core';
import { Router } from '@angular/router';
import { Defaulter } from '../../../../../core/models/ptx.model';
import { PtxI18nService } from '../../../../../core/services/ptx-i18n.service';
import { moneyExact, plural } from '../../../../../shared/format/pj-format';
import { PjSummaryRow, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../../shared/ui';

/**
 * Record panel for the defaulters register (PUROJAS spec 5 and 7.2): what the owner owes, split into tax, interest and fees
 * exact to the paisa, and how long the oldest part has been unpaid. Issuing a notice is the main action.
 */
@Component({
  selector: 'app-defaulter-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row()?.ownerNames || row()?.upin" (closed)="closed.emit()">
      @if (row()) { <pj-tag pjPanelTag tone="problem">Unpaid for {{ row()!.ageBand }}</pj-tag> }
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">
        @if (canNotice()) {
          <button type="button" class="pj-btn pj-btn-main" (click)="notice.emit(row()!.upin)" [disabled]="!row()">Issue a notice</button>
        }
        @if (canWaive()) {
          <button type="button" class="pj-btn pj-btn-secondary" (click)="waive.emit(row()!.upin)" [disabled]="!row()">Waiver or write-off</button>
        }
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="openProperty()" [disabled]="!row()">Open the property</button>
      </div>
    </pj-side-panel>
  `,
})
export class DefaulterPanelComponent {
  readonly row = input<Defaulter | null>(null);
  readonly open = input<boolean>(false);
  readonly canNotice = input<boolean>(false);
  readonly canWaive = input<boolean>(false);
  readonly closed = output<void>();
  readonly notice = output<string>();
  readonly waive = output<string>();
  private router = inject(Router);
  i18n = inject(PtxI18nService);

  readonly facts = computed<PjSummaryRow[]>(() => {
    const d = this.row();
    if (!d) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Property number (UPIN)', value: d.upin, mono: true },
      { label: 'Address', value: d.address },
      { label: this.i18n.t('ward'), value: String(d.wardNumber) },
    ];
    if (d.current) rows.push({ label: 'This half-year', value: moneyExact(d.current) });
    if (d.arrears) rows.push({ label: 'Older dues', value: moneyExact(d.arrears) });
    if (d.interest) rows.push({ label: 'Interest for late payment', value: moneyExact(d.interest) });
    if (d.fees) rows.push({ label: 'Fees', value: moneyExact(d.fees) });
    rows.push({ label: 'Total owed', value: moneyExact(d.totalDue) });
    if (d.disputed) {
      rows.push({ label: d.stay ? 'Held by a stay order' : 'Held in a dispute', value: moneyExact(d.disputed) });
      rows.push({ label: 'Can be recovered now', value: moneyExact(d.recoverable) });
    }
    rows.push({ label: 'Oldest unpaid', value: `${plural(d.oldestAgeDays, 'day')} (${d.ageBand})` });
    return rows;
  });

  /** The property's record, in the property register. */
  openProperty(): void {
    const upin = this.row()?.upin;
    if (upin) this.router.navigate(['/modules/ptx', 'properties'], { queryParams: { upin } });
  }
}
