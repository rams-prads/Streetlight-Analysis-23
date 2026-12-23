import { Component, computed, effect, inject, input, output, signal } from '@angular/core';
import { Router } from '@angular/router';
import { PropertyDetail, PropertySummary, PtxAccess } from '../../../../../core/models/ptx.model';
import { PtxService } from '../../../../../core/services/ptx.service';
import { PtxI18nService } from '../../../../../core/services/ptx-i18n.service';
import { dateText, inAdvance, moneyExact } from '../../../../../shared/format/pj-format';
import { PjSummaryRow, PjTone, SidePanelComponent, SkeletonComponent, SummaryListComponent, TagComponent } from '../../../../../shared/ui';
import { errorText } from '../../../ptx-utils';

/** The status tag of a property: closed numbers first, otherwise how its tax stands. */
export function propertyTag(p: Pick<PropertySummary, 'status' | 'paymentStatus'>): { tone: PjTone; key: string } {
  if (p.status === 'RETIRED') return { tone: 'neutral', key: 'RETIRED' };
  if (p.paymentStatus === 'ARREARS') return { tone: 'problem', key: 'ARREARS' };
  if (p.paymentStatus === 'DUE') return { tone: 'pending', key: 'DUE' };
  return { tone: 'done', key: 'PAID' };
}

/**
 * Record panel for the property register (PUROJAS spec 5 and 7.2): opens from the right over the list with the owner, the
 * status tag, the key facts as a summary list (the amount due exact to the paisa), one main action and a link to the full
 * record. Esc, the close button or a click outside closes it, and focus goes back to the row.
 */
@Component({
  selector: 'app-property-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent, SkeletonComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="title()" (closed)="closed.emit()">
      <!-- the tag sits alone in its block so it is projected into the panel's header slot -->
      @if (row()) { <pj-tag pjPanelTag [tone]="tag().tone">{{ i18n.t(tag().key) }}</pj-tag> }
      @if (row(); as r) {
        @if (r.status === 'RETIRED') {
          <p class="ptx-panel-note">This number is closed{{ detail()?.retiredReason ? ': ' + detail()?.retiredReason : '' }}. Bills and payments use the new number.</p>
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
        <button type="button" class="pj-btn pj-btn-secondary" (click)="fullRecord.emit(row()!.upin)" [disabled]="!row()">Full record</button>
        @if (row()?.latitude != null) {
          <button type="button" class="pj-btn pj-btn-tertiary" (click)="viewOnMap()">View on map</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class PropertyPanelComponent {
  readonly access = input.required<PtxAccess>();
  /** The row the panel shows; kept after closing so the panel does not empty while it slides away. */
  readonly row = input<PropertySummary | null>(null);
  readonly open = input<boolean>(false);
  readonly closed = output<void>();
  /** The person asked for the full record of this property number. */
  readonly fullRecord = output<string>();

  private ptx = inject(PtxService);
  private router = inject(Router);
  i18n = inject(PtxI18nService);

  readonly detail = signal<PropertyDetail | null>(null);
  readonly loading = signal(false);
  readonly failed = signal('');
  private loadedFor: string | null = null;

  readonly tag = computed(() => propertyTag(this.row() ?? { status: 'ACTIVE', paymentStatus: 'PAID' }));
  readonly title = computed(() => this.row()?.ownerNames || this.row()?.upin || '');

  /** The key facts: the number, where it is, and what is owed (from the full record once it arrives). */
  readonly facts = computed<PjSummaryRow[]>(() => {
    const r = this.row();
    if (!r) return [];
    const d = this.detail()?.upin === r.upin ? this.detail() : null;
    const rows: PjSummaryRow[] = [{ label: 'Property number (UPIN)', value: r.upin, mono: true }];
    if (r.oldAssessmentNo) rows.push({ label: 'Old number', value: r.oldAssessmentNo, mono: true });
    rows.push({ label: 'Address', value: [r.doorNo, r.address].filter((x) => x).join(', ') });
    rows.push({ label: this.i18n.t('ward'), value: `${r.wardNumber} · ${r.wardName}` });
    rows.push({ label: 'Type', value: r.propertyType === 'VACANT_LAND' ? 'Vacant land' : 'Building' });
    const due = d ? d.dues.totalDue : r.totalDue;
    const payBy = d?.dues.lastDueDate && due > 0 ? ` · pay by ${dateText(d.dues.lastDueDate)}` : '';
    rows.push({ label: 'Amount due', value: `${moneyExact(due)}${payBy}` });
    if (d) {
      if (d.dues.current) rows.push({ label: 'This half-year', value: moneyExact(d.dues.current) });
      if (d.dues.arrears) rows.push({ label: 'Older dues', value: moneyExact(d.dues.arrears) });
      if (d.dues.interest || d.dues.fees) rows.push({ label: 'Interest and fees', value: moneyExact(d.dues.interest + d.dues.fees) });
      if (d.dues.advanceHeld) rows.push({ label: 'Paid ahead', value: inAdvance(d.dues.advanceHeld) });
      if (d.assessment) rows.push({ label: 'Tax for the year', value: moneyExact(d.assessment.annualTax) });
    }
    if (d?.dispute) {
      rows.push({ label: d.dispute.stayOrderNo ? 'Stayed by order' : 'In dispute', value: d.dispute.stayOrderNo ? `${d.dispute.stayOrderNo}, ${moneyExact(d.dispute.held)} held` : moneyExact(d.dispute.held) });
    }
    if (d?.openShowCauses?.length) rows.push({ label: 'Show-cause notice', value: `${d.openShowCauses.map((s) => s.caseNo).join(', ')}, not yet decided` });
    if (r.locationPending) rows.push({ label: 'Map location', value: 'Still to capture' });
    return rows;
  });

  readonly canTakePayment = computed(() => {
    const r = this.row();
    if (!r) return false;
    const d = this.detail();
    const due = d && d.upin === r.upin ? d.dues.totalDue : r.totalDue;
    return r.status === 'ACTIVE' && due > 0 && this.access().permissions.includes('payment.collect');
  });

  constructor() {
    // the full record holds the split of the dues; fetch it once for each property the panel opens on
    effect(() => {
      const r = this.row();
      if (!this.open() || !r || r.upin === this.loadedFor) return;
      this.loadedFor = r.upin;
      this.loading.set(true);
      this.failed.set('');
      this.ptx.property(r.upin).subscribe({
        next: (d) => {
          if (this.row()?.upin !== d.upin) return;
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

  takePayment(): void {
    const upin = this.row()?.upin;
    if (upin) this.router.navigate(['/modules/ptx', 'collection'], { queryParams: { upin } });
  }

  /** The property on the City Map, with its water connection and complaints beside its tax. */
  viewOnMap(): void {
    const upin = this.row()?.upin;
    if (upin) this.router.navigate(['/gis'], { queryParams: { focus: `property:${upin}` } });
  }
}
