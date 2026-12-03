import { Component, computed, inject, input, output } from '@angular/core';
import { Router } from '@angular/router';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { PjSummaryRow, PjTone, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';

/** One connection that owes money, as the arrears ageing lists it. */
export interface WaterDefaulter {
  consumerNo: string;
  consumerName?: string;
  wardNumber?: number;
  wardName?: string;
  status: string;
  penalty: number;
  fees: number;
  arrears: number;
  current: number;
  totalDue: number;
  oldestAgeDays: number;
  ageBand?: string;
}

/** How long the oldest unpaid bill has been due. */
export function ageTag(d: Pick<WaterDefaulter, 'oldestAgeDays'>): { tone: PjTone; text: string } {
  const days = d.oldestAgeDays || 0;
  if (days > 365) return { tone: 'problem', text: 'Over a year' };
  if (days > 90) return { tone: 'problem', text: `${days} days` };
  if (days > 30) return { tone: 'pending', text: `${days} days` };
  return { tone: 'neutral', text: `${days} days` };
}

/**
 * Record panel for the defaulter list (WB-41; PUROJAS spec 5 and 7.2): what is owed, split exact to the paisa, and how old
 * the oldest bill is. From here: take a payment, open the connection, or ask for a waiver.
 */
@Component({
  selector: 'app-water-defaulter-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row()?.consumerName || row()?.consumerNo" (closed)="closed.emit()">
      @if (row()) { <pj-tag pjPanelTag [tone]="tag().tone">{{ tag().text }}</pj-tag> }
      @if (row()?.status === 'DISCONNECTED') { <p class="ptx-panel-note">The supply is cut for these dues.</p> }
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">
        @if (canCollect()) { <button type="button" class="pj-btn pj-btn-main" (click)="go('collection')">Take payment</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="go('connections')" [disabled]="!row()">Open the connection</button>
        @if (canWaive()) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="waive.emit(row()!)">Ask for a waiver</button> }
      </div>
    </pj-side-panel>
  `,
})
export class WaterDefaulterPanelComponent {
  readonly row = input<WaterDefaulter | null>(null);
  readonly open = input<boolean>(false);
  readonly canCollect = input<boolean>(false);
  readonly canWaive = input<boolean>(false);
  readonly closed = output<void>();
  readonly waive = output<WaterDefaulter>();
  private router = inject(Router);
  i18n = inject(WaterI18nService);

  readonly tag = computed(() => ageTag(this.row() ?? { oldestAgeDays: 0 }));

  readonly facts = computed<PjSummaryRow[]>(() => {
    const d = this.row();
    if (!d) return [];
    const rows: PjSummaryRow[] = [{ label: 'Consumer number', value: d.consumerNo, mono: true }];
    if (d.wardNumber != null) rows.push({ label: this.i18n.t('ward'), value: d.wardName ? `${d.wardNumber} · ${d.wardName}` : String(d.wardNumber) });
    rows.push({ label: 'Owed in all', value: moneyExact(d.totalDue) });
    if (d.current) rows.push({ label: 'This bill', value: moneyExact(d.current) });
    if (d.arrears) rows.push({ label: 'Older dues', value: moneyExact(d.arrears) });
    if (d.penalty) rows.push({ label: 'Late fee', value: moneyExact(d.penalty) });
    if (d.fees) rows.push({ label: 'Other charges', value: moneyExact(d.fees) });
    rows.push({ label: 'Oldest unpaid bill', value: `${d.oldestAgeDays} days past its due date` });
    return rows;
  });

  go(where: 'collection' | 'connections'): void {
    const no = this.row()?.consumerNo;
    if (!no) return;
    const path = where === 'collection' ? ['/modules/wtr', 'collection', 'counter'] : ['/modules/wtr', 'connections'];
    this.router.navigate(path, { queryParams: { consumerNo: no } });
  }
}
