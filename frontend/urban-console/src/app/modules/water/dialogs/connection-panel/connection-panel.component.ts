import { Component, computed, effect, inject, input, output, signal } from '@angular/core';
import { Router } from '@angular/router';
import { ConnectionDetail, ConnectionSummary, WaterAccess } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { dateText, inAdvance, moneyExact } from '../../../../shared/format/pj-format';
import { PjSummaryRow, PjTone, SidePanelComponent, SkeletonComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';
import { errorText } from '../../water-utils';

/** The address as written, with the door number in front only when the address does not already carry it. */
export function addressText(c: Pick<ConnectionSummary, 'doorNo' | 'address'>): string {
  const address = c.address || '';
  return c.doorNo && !address.includes(c.doorNo) ? `${c.doorNo}, ${address}` : address;
}

/** The status tag of a connection: a cut or closed supply first, otherwise how its bill stands. */
export function connectionTag(c: Pick<ConnectionSummary, 'status' | 'paymentStatus'>): { tone: PjTone; text?: string; key?: string } {
  if (c.status === 'CLOSED') return { tone: 'neutral', text: 'Closed' };
  if (c.status === 'DISCONNECTED') return { tone: 'problem', text: 'Disconnected' };
  if (c.status === 'TEMP_DISCONNECTED') return { tone: 'pending', text: 'Disconnected for now' };
  if (c.paymentStatus === 'ARREARS') return { tone: 'problem', key: 'ARREARS' };
  if (c.paymentStatus === 'DUE') return { tone: 'pending', key: 'DUE' };
  return { tone: 'done', key: 'PAID' };
}

/**
 * Record panel for the connection register (PUROJAS spec 5 and 7.2), as in Property Tax: opens from the right over the list
 * with the consumer's name, the status tag, the key facts (the amount due exact to the paisa, split once the full record
 * arrives), one main action and the full record beside it. Esc, the close button or a click outside closes it.
 */
@Component({
  selector: 'app-connection-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent, SkeletonComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="title()" (closed)="closed.emit()">
      <!-- the tag sits alone in its block so it is projected into the panel's header slot -->
      @if (row()) { <pj-tag pjPanelTag [tone]="tag().tone">{{ tagText() }}</pj-tag> }
      @if (row(); as r) {
        @if (r.status === 'CLOSED') {
          <p class="ptx-panel-note">This connection is closed. Its bills and payments stay on the record.</p>
        }
        <pj-summary-list [rows]="facts()" />
        @if (loading()) {
          <div class="ptx-panel-loading" aria-hidden="true"><pj-skeleton width="60%" /><pj-skeleton width="45%" /><pj-skeleton width="55%" /></div>
        }
        @if (failed()) { <p class="ptx-panel-note" role="alert">{{ failed() }}</p> }
      }

      <div pjPanelFoot class="pj-btn-row">
        @if (canTakePayment()) {
          <button type="button" class="pj-btn pj-btn-main" (click)="takePayment()">Take payment</button>
        }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="fullRecord.emit(row()!.consumerNo)" [disabled]="!row()">Full record</button>
        @if (row()?.latitude != null) {
          <button type="button" class="pj-btn pj-btn-tertiary" (click)="viewOnMap()">View on map</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class ConnectionPanelComponent {
  readonly access = input.required<WaterAccess>();
  /** The row the panel shows; kept after closing so the panel does not empty while it slides away. */
  readonly row = input<ConnectionSummary | null>(null);
  readonly open = input<boolean>(false);
  readonly closed = output<void>();
  /** The person asked for the full record of this consumer number. */
  readonly fullRecord = output<string>();

  private water = inject(WaterService);
  private router = inject(Router);
  i18n = inject(WaterI18nService);

  readonly detail = signal<ConnectionDetail | null>(null);
  readonly loading = signal(false);
  readonly failed = signal('');
  private loadedFor: string | null = null;

  readonly tag = computed(() => connectionTag(this.row() ?? { status: 'ACTIVE', paymentStatus: 'PAID' }));
  readonly tagText = computed(() => this.tag().text ?? this.i18n.t(this.tag().key!));
  readonly title = computed(() => this.row()?.consumerName || this.row()?.consumerNo || '');

  /** The key facts: the number, where it is, what kind of connection, and what is owed. */
  readonly facts = computed<PjSummaryRow[]>(() => {
    const r = this.row();
    if (!r) return [];
    const d = this.detail()?.consumerNo === r.consumerNo ? this.detail() : null;
    const rows: PjSummaryRow[] = [{ label: 'Consumer number', value: r.consumerNo, mono: true }];
    if (r.oldConsumerNo) rows.push({ label: 'Old number', value: r.oldConsumerNo, mono: true });
    rows.push({ label: this.i18n.t('address'), value: addressText(r) });
    if (r.wardNumber != null) rows.push({ label: this.i18n.t('ward'), value: r.wardName ? `${r.wardNumber} · ${r.wardName}` : String(r.wardNumber) });
    rows.push({ label: 'Connection', value: `${this.categoryName(r.categoryCode)}, ${r.pipeSizeMm} mm pipe, ${r.isMetered ? 'with a meter' : 'no meter'}` });
    if (r.mobileMasked) rows.push({ label: this.i18n.t('mobile'), value: r.mobileMasked, mono: true });
    const due = d ? d.dues.totalDue : r.totalDue;
    const payBy = d?.dues.lastBillDueDate && due > 0 ? ` · pay by ${dateText(d.dues.lastBillDueDate)}` : '';
    rows.push({ label: 'Amount due', value: `${moneyExact(due)}${payBy}` });
    if (d) {
      if (d.dues.current) rows.push({ label: 'This bill', value: moneyExact(d.dues.current) });
      if (d.dues.arrears) rows.push({ label: 'Older dues', value: moneyExact(d.dues.arrears) });
      if (d.dues.penalty || d.dues.fees) rows.push({ label: 'Late fee and charges', value: moneyExact(d.dues.penalty + d.dues.fees) });
      if (d.dues.advanceHeld) rows.push({ label: 'Paid ahead', value: inAdvance(d.dues.advanceHeld) });
      if (d.upin) rows.push({ label: 'Property number (UPIN)', value: d.upin, mono: true });
      if (d.rainwater) rows.push({ label: 'Rainwater harvesting', value: d.rainwater.ok ? `Certified until ${dateText(d.rainwater.validTo!)}` : 'No certificate in force' });
      if (d.meter) rows.push({ label: 'Meter', value: `${d.meter.serialNo}${d.meter.status === 'FAULTY' ? ', not working' : ''}`, mono: d.meter.status !== 'FAULTY' });
    }
    if (r.locationPending) rows.push({ label: 'Map location', value: 'Still to capture' });
    return rows;
  });

  readonly canTakePayment = computed(() => {
    const r = this.row();
    if (!r) return false;
    const d = this.detail();
    const due = d && d.consumerNo === r.consumerNo ? d.dues.totalDue : r.totalDue;
    return r.status !== 'CLOSED' && due > 0 && this.access().permissions.includes('payment.collect');
  });

  constructor() {
    // the full record holds the split of the dues; fetch it once for each connection the panel opens on
    effect(() => {
      const r = this.row();
      if (!this.open() || !r || r.consumerNo === this.loadedFor) return;
      this.loadedFor = r.consumerNo;
      this.loading.set(true);
      this.failed.set('');
      this.water.connection(r.consumerNo).subscribe({
        next: (d) => {
          if (this.row()?.consumerNo !== d.consumerNo) return;
          this.detail.set(d);
          this.loading.set(false);
        },
        error: (e) => {
          this.loadedFor = null;
          this.loading.set(false);
          this.failed.set(`The full dues could not be loaded: ${errorText(e)}`);
        },
      });
    });
  }

  private categoryName(code: string): string {
    const c = this.access().categories.find((x) => x.code === code);
    return c ? (this.i18n.lang() === 'te' ? c.nameTe : c.nameEn) : code;
  }

  takePayment(): void {
    const no = this.row()?.consumerNo;
    if (no) this.router.navigate(['/modules/wtr', 'collection', 'counter'], { queryParams: { consumerNo: no } });
  }

  /** The connection on the City Map, beside the property it is on and its tax. */
  viewOnMap(): void {
    const no = this.row()?.consumerNo;
    if (no) this.router.navigate(['/gis'], { queryParams: { focus: `connection:${no}` } });
  }
}
