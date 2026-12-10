import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, RtiAppeal } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxRegister } from '../../property-tax/shared/ptx-register';
import { dayText, whenText } from '../grv-utils';
import { decisionText, rtiAppealTag } from '../rti-utils';
import { RtiDrawerComponent } from '../parts/rti-drawer.component';

/**
 * First and second RTI appeals (GRV-G23, G24): the appellate authority's list of appeals to hear and decide, and the RTI cell's
 * view of the ones with the State Information Commission. A row opens the application, where the appeal is acted on.
 */
@Component({
  selector: 'app-rti-appeals',
  standalone: true,
  imports: [...PJ_UI, RtiDrawerComponent],
  template: `
    @let r = list;
    <section class="ptx-register" aria-label="RTI appeals">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search appeals" placeholder="Appeal or application number, subject or applicant" [(query)]="r.search"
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
          <pj-field label="Appeal">
            <select class="pj-input" (change)="r.setFilter('level', $any($event.target).value)">
              <option value="" [selected]="!r.filters()['level']">First and second</option>
              <option value="1" [selected]="r.filters()['level'] === '1'">First appeals</option>
              <option value="2" [selected]="r.filters()['level'] === '2'">Second appeals</option>
            </select>
          </pj-field>
          <div class="ptx-filter-panel-actions">
            @if (r.chips().length) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="r.clear()">Clear filters</button> }
            <button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button>
          </div>
        </div>
      }
      @if (r.failed()) {
        <pj-error-state heading="We could not load the appeals" (retry)="r.load()" />
      } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">RTI appeals, {{ r.total() }} found</caption>
            <thead><tr>
              <th scope="col">Application and appeal</th><th scope="col" class="pj-col-md">Appellant</th>
              <th scope="col" class="pj-col-lg">Heard by</th><th scope="col">Decide by</th><th scope="col">Status</th>
            </tr></thead>
            @if (r.loading()) {
              <tbody pjSkeletonRows [rows]="r.limit() > 10 ? 10 : r.limit()" [columns]="5" [hideFrom]="{ md: [1], lg: [2] }"></tbody>
            } @else {
              <tbody>
                @for (p of r.rows(); track p.id) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.id === p.id">
                    <td><button type="button" class="pj-row-link" (click)="r.open(p)">{{ p.subject }}</button>
                      <span class="pj-cell-sub"><span class="pj-mono">{{ p.appealNo }}</span> · {{ p.level === 1 ? 'first' : 'second' }} appeal on <span class="pj-mono">{{ p.rtiNo }}</span></span></td>
                    <td class="pj-col-md">{{ p.applicantName }}<span class="ptx-cell-note">Filed {{ dayText(p.filedAt) }}</span></td>
                    <td class="pj-col-lg">{{ p.level === 1 ? p.authorityName || '–' : 'Information Commission' }}@if (p.sicReference) { <span class="ptx-cell-note pj-mono">{{ p.sicReference }}</span> }</td>
                    <td><span [class.grv-late]="p.late">{{ p.status === 'DECIDED' ? 'Decided ' + dayText(p.decidedAt) : p.level === 2 ? (p.sicStatus || '–') : dayText(p.dueAt) }}</span>
                      @if (p.hearingAt && p.status === 'HEARING') { <span class="ptx-cell-note">Hearing {{ whenText(p.hearingAt) }}</span> }</td>
                    <td><pj-tag [tone]="tag(p).tone">{{ tag(p).text }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) {
            <pj-empty-state icon="ri-scales-3-line" [heading]="r.narrowed() ? 'No appeals match' : 'No appeals'"
              [text]="r.narrowed() ? 'Try a different number or word, or remove the filters.' : 'Appeals against replies, or against no reply, appear here.'">
              @if (r.narrowed()) { <button type="button" class="pj-btn pj-btn-secondary" (click)="r.clear()">Clear the search and filters</button> }
            </pj-empty-state>
          }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="appeal" many="appeals"
            (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>

    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.subject || ''" (closed)="r.closePanel()">
      @if (r.panelRow(); as p) { <pj-tag pjPanelTag [tone]="tag(p).tone">{{ tag(p).text }}</pj-tag> }
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="open(r.panelRow()!.rtiNo)" [disabled]="!r.panelRow()">Open the application</button>
      </div>
    </pj-side-panel>

    @if (opened()) { <app-rti-drawer [rtiNo]="opened()" [access]="access" (closed)="opened.set('')" (changed)="r.load()" /> }
  `,
})
export class RtiAppealsComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly dayText = dayText;
  readonly whenText = whenText;
  readonly tag = (p: RtiAppeal) => rtiAppealTag(p, this.i18n.lang());
  readonly views = [
    { value: 'open', label: 'Still open' }, { value: 'mine', label: 'For me to decide' }, { value: 'late', label: 'Past the time to decide' },
    { value: 'decided', label: 'Decided' }, { value: '', label: 'Any' },
  ];
  list!: PtxRegister<RtiAppeal>;
  readonly opened = signal('');

  ngOnInit(): void {
    const mine = this.access.permissions.includes('rti.appeal_decide');
    this.list = new PtxRegister<RtiAppeal>(
      (q) => this.grv.get<Page<RtiAppeal>>('/rti/appeals', q),
      { view: mine ? 'mine' : 'open', level: '' },
      { view: (v) => this.views.find((o) => o.value === v)?.label || v, level: (v) => (v === '1' ? 'First appeals' : 'Second appeals') },
    );
    this.list.load();
  }

  readonly facts = computed<PjSummaryRow[]>(() => {
    const p = this.list?.panelRow();
    if (!p) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Appeal', value: `${p.appealNo} (${p.level === 1 ? 'first' : 'second'})`, mono: true },
      { label: 'Application', value: p.rtiNo, mono: true },
      { label: 'Grounds', value: p.grounds },
      { label: 'Filed', value: `${dayText(p.filedAt)}${p.filedByName ? ` by ${p.filedByName}` : ''}` },
    ];
    if (p.level === 1) rows.push({ label: 'Heard by', value: p.authorityName || '–' });
    else rows.push({ label: 'Commission', value: `${p.sicReference} · ${p.sicStatus || ''}` });
    if (p.hearingAt) rows.push({ label: 'Hearing', value: whenText(p.hearingAt) });
    if (p.decision) rows.push({ label: 'Decision', value: `${decisionText(p.decision, 'en', true)}: ${p.orderText}` });
    else if (p.level === 1) rows.push({ label: 'Decide by', value: dayText(p.dueAt) + (p.extended ? ' (extended)' : '') });
    return rows;
  });

  open(no: string): void {
    this.list.closePanel();
    this.opened.set(no);
  }
}
