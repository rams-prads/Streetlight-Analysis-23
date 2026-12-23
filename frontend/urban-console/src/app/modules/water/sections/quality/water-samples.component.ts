import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { QualityTest, WaterSample } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { PJ_UI, PjSummaryRow } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { plural, whenText } from '../../call-utils';
import { WaterResultsFormComponent } from '../../dialogs/quality/water-results-form.component';
import { WaterIncidentDrawerComponent } from '../../dialogs/incident-drawer/water-incident-drawer.component';
import { sampleTag } from '../../network-utils';
import { errorText, saveBlob } from '../../water-utils';

/** Every water sample and what the laboratory found (SRS WTR-FR-024). */
@Component({
  selector: 'app-water-samples',
  standalone: true,
  imports: [...PJ_UI, PtxOutcomeComponent, WaterIncidentDrawerComponent, WaterResultsFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Water samples">
      <div class="ptx-register-bar"><pj-filter-bar searchLabel="Search samples" placeholder="Sample, point, incident or complaint" [(query)]="r.search" (search)="r.reload()" [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" /></div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel">
          <pj-field label="Result"><select class="pj-input" (change)="r.setFilter('status', $any($event.target).value)">@for (o of states; track o.value) { <option [value]="o.value" [selected]="r.filters().status === o.value">{{ o.label }}</option> }</select></pj-field>
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) { <pj-error-state heading="We could not load the samples" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Water samples, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Sample</th><th scope="col">Taken at</th><th scope="col" class="pj-col-md">Why</th><th scope="col" class="pj-col-lg">Laboratory</th><th scope="col">Result</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="6" [columns]="5" [hideFrom]="{ md: [2], lg: [3] }"></tbody> } @else {
              <tbody>
                @for (s of r.rows(); track s.sampleNo) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.sampleNo === s.sampleNo">
                    <td><button type="button" class="pj-row-link pj-mono" (click)="r.open(s)">{{ s.sampleNo }}</button><span class="ptx-cell-note">by {{ s.takenBy }}</span></td>
                    <td>{{ s.pointName }}<span class="ptx-cell-note">{{ whenText(s.takenAt) }}</span></td>
                    <td class="pj-col-md">{{ why(s) }}</td><td class="pj-col-lg">{{ s.lab || '–' }}</td>
                    <td><pj-tag [tone]="tag(s.status).tone">{{ tag(s.status).text }}</pj-tag>@if (s.failed.length) { <span class="ptx-cell-note">{{ s.failed.join(', ') }}</span> }</td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-test-tube-line" [heading]="r.narrowed() ? 'No samples match' : 'No samples yet'" text="Take one from the list of sampling points." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="sample" many="samples" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.pointName || ''" (closed)="r.closePanel()">
      @if (r.panelRow(); as s) { <pj-tag pjPanelTag [tone]="tag(s.status).tone">{{ tag(s.status).text }}</pj-tag> }
      <pj-summary-list [rows]="facts()" />
      @if (r.panelRow()?.results?.length) {
        <h3 class="wtr-block-title">What the laboratory found</h3>
        <ul class="wtr-lines">@for (x of r.panelRow()!.results; track x.code) { <li><span>{{ x.name }}<span class="ptx-cell-note">Limit: {{ x.limitText }}</span></span><b>{{ x.value }}{{ x.unit && x.unit !== 'count' ? ' ' + x.unit : '' }}</b><pj-tag [tone]="x.ok ? 'done' : 'problem'">{{ x.ok ? 'Within' : 'Outside' }}</pj-tag></li> }</ul>
      }
      <div pjPanelFoot class="pj-btn-row">
        @if (r.panelRow()?.status === 'AT_LAB' && can('quality.result')) { <button type="button" class="pj-btn pj-btn-main" (click)="enter()" [disabled]="!tests().length">Enter the results</button> }
        @if (r.panelRow()?.incidentNo && can('incident.view')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="incident.set(r.panelRow()!.incidentNo!); r.closePanel()">Open the incident</button> }
        @if (r.panelRow()?.reportRef; as ref) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="report(ref)">Laboratory report</button> }
      </div>
    </pj-side-panel>
    @if (entering(); as s) { <app-water-results-form [sample]="s" [tests]="tests()" (closed)="saved($event)" /> }
    @if (incident(); as no) { <app-water-incident-drawer [incidentNo]="no" [canManage]="can('incident.manage')" (closed)="incident.set('')" (changed)="r.load()" /> }
  `,
})
export class WaterSamplesComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly tag = sampleTag;
  readonly whenText = whenText;
  readonly states = [{ value: '', label: 'Any' }, { value: 'AT_LAB', label: 'At the laboratory' }, { value: 'FAILED', label: 'Failed' }, { value: 'PASSED', label: 'Safe' }];
  readonly notice = signal<PtxOutcome | null>(null);
  readonly tests = signal<QualityTest[]>([]);
  readonly entering = signal<WaterSample | null>(null);
  readonly incident = signal('');
  readonly list = new PtxRegister<WaterSample, { status: string }>((q) => this.water.get<Page<WaterSample>>('/quality/samples', q), { status: '' }, { status: (v) => this.states.find((s) => s.value === v)?.label || v });
  readonly facts = computed<PjSummaryRow[]>(() => {
    const s = this.list.panelRow();
    if (!s) return [];
    const row = (label: string, value: string | null | undefined, mono = false) => (value ? [{ label, value, mono }] : []);
    return [{ label: 'Sample', value: s.sampleNo, mono: true }, { label: 'Taken', value: `${whenText(s.takenAt)} by ${s.takenBy}` }, { label: 'Why', value: this.why(s) }, { label: 'DMA', value: s.dma?.name || 'None' }, ...row('Note', s.note), ...row('Laboratory', s.lab),
      ...row('Results entered', s.resultAt ? `${whenText(s.resultAt)} by ${s.resultBy}` : ''), ...row('Incident', s.incidentNo, true)];
  });

  ngOnInit(): void {
    this.list.load();
    this.water.get<QualityTest[]>('/quality/tests').subscribe({ next: (t) => this.tests.set(t), error: () => this.notice.set({ tone: 'error', text: 'The list of tests could not be loaded. Reload the page to enter results.' }) });
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  why(s: WaterSample): string {
    return s.reason === 'RETEST' ? `To test ${s.retestOf || 'a failed sample'} again` : s.reason === 'COMPLAINT' ? `Complaint ${s.complaintNo}` : 'It was due';
  }

  enter(): void {
    this.list.closePanel();
    this.entering.set(this.list.panelRow());
  }

  report(ref: string): void {
    this.water.getBlob(`/uploads/${encodeURIComponent(ref)}`).subscribe({ next: (b) => saveBlob(b, `laboratory-report-${ref}`), error: (e) => this.notice.set({ tone: 'error', text: `The report could not be opened: ${errorText(e)}` }) });
  }

  saved(s: (WaterSample & { message: string; told: number }) | null): void {
    this.entering.set(null);
    if (!s) return;
    this.notice.set(s.status === 'FAILED' ? { tone: 'warn', text: `${s.sampleNo} failed. Incident ${s.incidentNo} is open and ${s.told ? `${plural(s.told, 'person is', 'people are')} told not to drink the water` : 'the area had already been warned'}.` }
      : { tone: 'ok', text: `${s.sampleNo} is within every limit.` });
    this.list.load();
  }
}
