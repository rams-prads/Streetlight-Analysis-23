import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { WaterFault } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { MiniMapComponent, PJ_UI, PjSummaryRow } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { whenText } from '../../call-utils';
import { WaterFaultFormComponent } from '../../dialogs/losses/water-fault-form.component';
import { FAULT_WORDS, faultTag, wardOf } from '../../network-utils';

/** Leaks, bursts and illegal connections on the network, whoever found them (SRS WTR-FR-023). */
@Component({
  selector: 'app-water-faults',
  standalone: true,
  imports: [...PJ_UI, IconComponent, MiniMapComponent, PtxOutcomeComponent, WaterFaultFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Leaks and illegal connections">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search leaks and illegal connections" placeholder="Number, address or description" [(query)]="r.search" (search)="r.reload()" [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        @if (canRecord) { <button type="button" class="pj-btn pj-btn-main" (click)="adding.set(true)"><app-icon name="ri-add-line" [size]="18"></app-icon> Log one</button> }
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel">
          <pj-field label="What"><select class="pj-input" (change)="r.setFilter('kind', $any($event.target).value)"><option value="">Everything</option>@for (k of kinds; track k) { <option [value]="k" [selected]="r.filters().kind === k">{{ words[k] }}</option> }</select></pj-field>
          <pj-field label="State"><select class="pj-input" (change)="r.setFilter('state', $any($event.target).value)"><option value="">Any</option><option value="OPEN" [selected]="r.filters().state === 'OPEN'">Open</option><option value="DONE" [selected]="r.filters().state === 'DONE'">Done</option></select></pj-field>
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) { <pj-error-state heading="We could not load the list" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Leaks and illegal connections, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">What</th><th scope="col">Where</th><th scope="col" class="pj-col-lg">Pipe</th><th scope="col" class="pj-col-md">Found</th><th scope="col">State</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="6" [columns]="5" [hideFrom]="{ md: [3], lg: [2] }"></tbody> } @else {
              <tbody>
                @for (f of r.rows(); track f.faultNo) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.faultNo === f.faultNo">
                    <td><button type="button" class="pj-row-link" (click)="r.open(f)">{{ words[f.kind] }}</button><span class="pj-cell-sub">{{ f.faultNo }}</span></td>
                    <td>{{ f.address || wardOf(f) }}<span class="ptx-cell-note">{{ f.dma?.name || 'In no DMA' }}</span></td>
                    <td class="pj-col-lg">@if (f.pipe; as p) { {{ p.name }}@if (p.distanceM != null) { <span class="ptx-cell-note">{{ p.distanceM.toFixed(0) }} m away</span> } } @else { – }</td>
                    <td class="pj-col-md">{{ whenText(f.loggedAt) }}<span class="ptx-cell-note">{{ found(f) }}</span></td>
                    <td><pj-tag [tone]="tag(f).tone">{{ tag(f).text }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-drop-line" [heading]="r.narrowed() ? 'Nothing matches' : 'Nothing logged yet'" text="Leaks from complaints and the field app come here by themselves. Log what a survey or search finds." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="entry" many="entries" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow() ? words[r.panelRow()!.kind] : ''" (closed)="r.closePanel()">
      @if (r.panelRow(); as f) { <pj-tag pjPanelTag [tone]="tag(f).tone">{{ tag(f).text }}</pj-tag> }
      <pj-summary-list [rows]="facts()" />
      @if (r.panelOpen() && r.panelRow(); as f) { <pj-mini-map [lat]="f.latitude" [lng]="f.longitude" [label]="'Map of ' + f.faultNo" /> }
      <div pjPanelFoot class="pj-btn-row">@if (canWork) { <button type="button" class="pj-btn pj-btn-main" (click)="go()">{{ r.panelRow()?.caseNo ? 'Go to illegal connections' : 'Go to complaints' }}</button> }</div>
    </pj-side-panel>
    @if (adding()) { <app-water-fault-form [access]="access" (closed)="saved($event)" /> }
  `,
})
export class WaterFaultsComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  private router = inject(Router);
  readonly words = FAULT_WORDS;
  readonly tag = faultTag;
  readonly wardOf = wardOf;
  readonly whenText = whenText;
  readonly kinds = ['LEAK', 'BURST', 'ILLEGAL'] as const;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly adding = signal(false);
  readonly list = new PtxRegister<WaterFault, { kind: string; state: string }>((q) => this.water.get<Page<WaterFault>>('/losses/faults', q), { kind: '', state: 'OPEN' },
    { kind: (v) => FAULT_WORDS[v as keyof typeof FAULT_WORDS] || v, state: (v) => (v === 'OPEN' ? 'Open' : 'Done') });

  readonly facts = computed<PjSummaryRow[]>(() => {
    const f = this.list.panelRow();
    if (!f) return [];
    const row = (label: string, value: string | null | undefined, mono = false) => (value ? [{ label, value, mono }] : []);
    return [{ label: 'Number', value: f.faultNo, mono: true }, ...row(f.caseNo ? 'Case' : 'Complaint', f.caseNo || f.complaintNo, true), ...row('What was seen', f.description), { label: 'Where', value: f.address || wardOf(f) }, { label: 'Ward', value: wardOf(f) },
      { label: 'DMA', value: f.dma?.name || 'None' }, ...row('Pipe', f.pipe?.name), ...row('With', f.assignedTo), ...row('Repair by', f.open && f.dueAt ? whenText(f.dueAt) : ''), { label: 'Found', value: `${whenText(f.loggedAt)}, ${this.found(f)}` },
      ...row('Search', f.driveNo, true), ...row('Closed', f.closedAt ? whenText(f.closedAt) : '')];
  });

  ngOnInit(): void {
    this.list.load();
  }

  get canRecord(): boolean {
    return this.access.permissions.includes('losses.record');
  }

  get canWork(): boolean {
    return this.access.permissions.some((p) => p === 'complaint.work' || p === 'reports.view');
  }

  found(f: WaterFault): string {
    return ({ DRIVE: 'in a search', SURVEY: 'by a survey', COMPLAINT: 'from a complaint', FIELD: 'by field staff' } as Record<string, string>)[f.foundBy] || `by ${f.loggedBy}`;
  }

  go(): void {
    const f = this.list.panelRow()!;
    this.router.navigate(['/modules/wtr', 'complaints', f.caseNo ? 'illegal' : 'complaints'], { queryParams: { search: f.caseNo || f.complaintNo } });
  }

  saved(f: WaterFault | null): void {
    this.adding.set(false);
    if (!f) return;
    this.notice.set({ tone: 'ok', text: f.caseNo ? `${f.faultNo} is logged. Case ${f.caseNo} is open for inspection.` : `${f.faultNo} is logged. ${f.assignedTo ? `${f.assignedTo} has it` : 'It waits for a crew'}, as complaint ${f.complaintNo}.` });
    this.list.load();
  }
}
