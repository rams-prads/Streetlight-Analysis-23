import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, RtiPenalty } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { dayText } from '../grv-utils';
import { penaltyTag, rupees } from '../rti-utils';
import { RtiDrawerComponent } from '../parts/rti-drawer.component';
import { RtiPenaltyStatusComponent } from '../parts/rti-penalty-status.component';

/** Penalties the Information Commission put on officers (Section 20, SRS GRV-FR-023), and what became of each. */
@Component({
  selector: 'app-rti-penalties-list',
  standalone: true,
  imports: [...PJ_UI, PtxOutcomeComponent, RtiDrawerComponent, RtiPenaltyStatusComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Penalties from the Information Commission">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search penalties" placeholder="Order, appeal or application number, or subject" [(query)]="r.search"
          (search)="r.reload()" [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)"
          [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel" role="group" aria-label="Filters">
          <pj-field label="Show">
            <select class="pj-input" (change)="r.setFilter('view', $any($event.target).value)">
              @for (o of views; track o.value) { <option [value]="o.value" [selected]="r.filters()['view'] === o.value">{{ o.label }}</option> }
            </select>
          </pj-field>
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) {
        <pj-error-state heading="We could not load the penalties" (retry)="r.load()" />
      } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Penalties, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Officer</th><th scope="col" class="pj-col-md">Application</th><th scope="col" class="pj-col-lg">Order</th><th scope="col" class="pj-num">Penalty</th><th scope="col">Status</th></tr></thead>
            @if (r.loading()) {
              <tbody pjSkeletonRows [rows]="r.limit() > 10 ? 10 : r.limit()" [columns]="5" [hideFrom]="{ md: [1], lg: [2] }"></tbody>
            } @else {
              <tbody>
                @for (n of r.rows(); track n.id) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.id === n.id">
                    <td><button type="button" class="pj-row-link" (click)="r.open(n)">{{ n.officerName }}</button></td>
                    <td class="pj-col-md">{{ n.subject }}<span class="ptx-cell-note pj-mono">{{ n.rtiNo }}</span></td>
                    <td class="pj-col-lg pj-mono">{{ n.orderRef }}<span class="ptx-cell-note">{{ dayText(n.orderDate) }}</span></td>
                    <td class="pj-num">{{ n.amount ? rupees(n.amount) : '–' }}</td>
                    <td><pj-tag [tone]="tag(n).tone">{{ tag(n).text }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) {
            <pj-empty-state icon="ri-auction-line" [heading]="r.narrowed() ? 'No penalties match' : 'No penalties'"
              text="A penalty is recorded from the application, once the Information Commission’s order on the second appeal comes." />
          }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="penalty" many="penalties"
            (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>

    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.officerName || ''" (closed)="r.closePanel()">
      @if (r.panelRow(); as n) { <pj-tag pjPanelTag [tone]="tag(n).tone">{{ tag(n).text }}</pj-tag> }
      <pj-summary-list [rows]="facts()" />
      @if (r.panelRow(); as n) { @if (n.canUpdate) { @for (one of [n]; track one.id) { <app-rti-penalty-status [penalty]="one" (saved)="changed($event)" /> } } }
      <div pjPanelFoot class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="openApplication()">Open the application</button></div>
    </pj-side-panel>

    @if (opened()) { <app-rti-drawer [rtiNo]="opened()" [access]="access" (closed)="opened.set('')" (changed)="r.load()" /> }`,
})
export class RtiPenaltiesListComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  readonly dayText = dayText;
  readonly rupees = rupees;
  readonly tag = penaltyTag;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly opened = signal('');
  readonly views = [{ value: '', label: 'Any' }, { value: 'imposed', label: 'To be recovered' }, { value: 'recovered', label: 'Recovered' }, { value: 'stayed', label: 'Stayed' }, { value: 'set_aside', label: 'Set aside' }];
  list = new PtxRegister<RtiPenalty>((q) => this.grv.get<Page<RtiPenalty>>('/rti/penalties', q), { view: '' }, { view: (v) => this.views.find((o) => o.value === v)?.label || v });

  ngOnInit(): void {
    this.list.load();
  }

  readonly facts = computed<PjSummaryRow[]>(() => {
    const n = this.list.panelRow();
    if (!n) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Penalty', value: n.amount ? `${rupees(n.amount)}${n.days ? ` for ${n.days} days` : ''}` : 'None' },
      { label: 'Order', value: `${n.orderRef}, ${dayText(n.orderDate)}` },
      { label: 'Why', value: n.reason },
      { label: 'Application', value: n.rtiNo, mono: true },
      { label: 'Second appeal', value: n.appealNo, mono: true },
    ];
    if (n.disciplinary) rows.splice(1, 0, { label: 'Service rules', value: 'Disciplinary action recommended' });
    if (n.statusRef) rows.push({ label: penaltyTag(n).text, value: `${dayText(n.statusDate)}, ${n.statusRef}` });
    return rows;
  });

  changed(n: RtiPenalty): void {
    this.list.closePanel();
    this.notice.set({ tone: 'ok', text: `Saved: ${penaltyTag(n).text.toLowerCase()}. ${n.officerName} is told.` });
    this.list.load();
  }

  openApplication(): void {
    const n = this.list.panelRow();
    if (n) this.opened.set(n.rtiNo);
  }
}
