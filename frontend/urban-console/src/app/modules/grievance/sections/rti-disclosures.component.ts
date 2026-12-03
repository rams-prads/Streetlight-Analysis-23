import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, RtiDisclosure, RtiSetup } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PJ_UI } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { dayText } from '../grv-utils';
import { RtiDisclosureEditComponent } from '../parts/rti-disclosure-edit.component';

/**
 * The proactive disclosure register, Section 4(1)(b) of the RTI Act (GRV-G25). Staff who keep it see every item with its yearly
 * review, and edit one in the record panel; citizens read the published items, each with its latest copy or link.
 */
@Component({
  selector: 'app-rti-disclosures',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, RtiDisclosureEditComponent],
  template: `
    @let r = list;
    @if (!manager) {
      <div class="pj-citizen">
        <div>
          <h1 class="pj-citizen-title">{{ L('What the corporation publishes', 'కార్పొరేషన్ ప్రచురించే సమాచారం') }}</h1>
          <p class="pj-citizen-lead">{{ L('Published without being asked, under Section 4 of the RTI Act. Look here before applying: it may already be here.', 'RTI చట్టం సెక్షన్ 4 కింద అడగకుండానే ప్రచురించినది. దరఖాస్తు చేసే ముందు ఇక్కడ చూడండి.') }}</p>
        </div>
        <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
        <pj-filter-bar [searchLabel]="L('Search what is published', 'ప్రచురించినది వెతకండి')" [placeholder]="L('Words in the title or text', 'శీర్షిక లేదా పాఠంలో పదాలు')" [(query)]="r.search" (search)="r.reload()" [filters]="[]" [showFilters]="false" />
        @if (r.failed()) {
          <pj-error-state [heading]="L('We could not load the register', 'రిజిస్టర్ లోడ్ కాలేదు')" (retry)="r.load()" />
        } @else {
          <ul class="rti-disclosures">
            @for (d of r.rows(); track d.id) {
              <li class="ptx-home-panel">
                <span class="ptx-cell-note pj-mono">{{ d.clause }}</span>
                <h2>{{ i18n.L(d.titleEn, d.titleTe) }}</h2>
                <p>{{ d.summary }}</p>
                <div class="pj-btn-row">
                  @if (d.documentRef) { <button type="button" class="pj-btn pj-btn-secondary" (click)="download(d)"><app-icon name="ri-download-2-line" [size]="18"></app-icon> {{ L('Latest copy', 'తాజా ప్రతి') }}</button> }
                  @if (d.link) { <a class="pj-btn pj-btn-tertiary" [href]="d.link" target="_blank" rel="noopener">{{ L('Open the link', 'లింక్ తెరవండి') }}</a> }
                </div>
                <span class="ptx-cell-note">{{ L('Updated', 'నవీకరణ') }} {{ dayText(d.updatedAt) }}@if (d.unitEn) { · {{ i18n.L(d.unitEn, d.unitTe) }} }</span>
              </li>
            } @empty {
              @if (!r.loading()) { <pj-empty-state icon="ri-file-search-line" [heading]="L('Nothing matches', 'ఏదీ సరిపోలలేదు')" /> }
            }
          </ul>
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" [one]="L('item', 'అంశం')" [many]="L('items', 'అంశాలు')"
            (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        }
      </div>
    } @else {
      <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
      <section class="ptx-register" aria-label="Section 4 disclosures">
        <div class="ptx-register-bar">
          <pj-filter-bar searchLabel="Search the register" placeholder="Clause, title or text" [(query)]="r.search" (search)="r.reload()"
            [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        </div>
        @if (r.filtersOpen()) {
          <div class="ptx-filter-panel" role="group" aria-label="Filters">
            <pj-field label="Show">
              <select class="pj-input" (change)="r.setFilter('view', $any($event.target).value)">
                <option value="" [selected]="!r.filters()['view']">Every item</option>
                <option value="review_due" [selected]="r.filters()['view'] === 'review_due'">Due for review</option>
              </select>
            </pj-field>
            <div class="ptx-filter-panel-actions">
              <button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button>
            </div>
          </div>
        }
        @if (r.failed()) {
          <pj-error-state heading="We could not load the register" (retry)="r.load()" />
        } @else {
          <div class="pj-table-wrap">
            <table class="pj-table" [attr.aria-busy]="r.loading()">
              <caption class="pj-sr-only">Section 4 items, {{ r.total() }} found</caption>
              <thead><tr><th scope="col">Item</th><th scope="col" class="pj-col-md">Kept by</th><th scope="col">Last reviewed</th><th scope="col">Status</th></tr></thead>
              @if (r.loading()) {
                <tbody pjSkeletonRows [rows]="10" [columns]="4" [hideFrom]="{ md: [1], lg: [] }"></tbody>
              } @else {
                <tbody>
                  @for (d of r.rows(); track d.id) {
                    <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.id === d.id">
                      <td><button type="button" class="pj-row-link" (click)="r.open(d)">{{ d.titleEn }}</button><span class="pj-cell-sub pj-mono">{{ d.clause }}</span></td>
                      <td class="pj-col-md">{{ d.unitEn || '–' }}</td>
                      <td><span [class.grv-late]="d.reviewDue">{{ dayText(d.updatedAt) }}</span><span class="ptx-cell-note">Next review {{ dayText(d.reviewDueAt) }}</span></td>
                      <td>
                        @if (d.reviewDue) { <pj-tag tone="problem">Review due</pj-tag> }
                        @else if (d.published === false) { <pj-tag tone="neutral">Not published</pj-tag> }
                        @else { <pj-tag tone="done">Published</pj-tag> }
                      </td>
                    </tr>
                  }
                </tbody>
              }
            </table>
            @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-file-search-line" heading="No items match" /> }
            <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="item" many="items"
              (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
          </div>
        }
      </section>
      <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.titleEn || ''" (closed)="r.closePanel()">
        @if (r.panelRow(); as d) { <pj-tag pjPanelTag [tone]="d.reviewDue ? 'problem' : 'done'">{{ d.reviewDue ? 'Review due' : 'Up to date' }}</pj-tag> }
        @if (r.panelRow(); as d) {
          <p class="ptx-cell-note"><span class="pj-mono">{{ d.clause }}</span> · last updated {{ dayText(d.updatedAt) }}@if (d.updatedByName) { by {{ d.updatedByName }} }</p>
          <app-rti-disclosure-edit [item]="d" [units]="setup()?.units || []" [cityWide]="cityWide" (saved)="saved($event)" />
        }
      </pj-side-panel>
    }
  `,
})
export class RtiDisclosuresComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);
  readonly dayText = dayText;
  readonly setup = signal<RtiSetup | null>(null);
  readonly notice = signal<PtxOutcome | null>(null);
  list!: PtxRegister<RtiDisclosure>;
  manager = false;
  cityWide = false;

  ngOnInit(): void {
    this.manager = this.access.permissions.includes('rti.disclosure_manage');
    this.cityWide = this.access.permissions.includes('rti.view_all');
    if (this.manager) this.grv.get<RtiSetup>('/rti/setup').subscribe({ next: (s) => this.setup.set(s) });
    this.list = new PtxRegister<RtiDisclosure>((q) => this.grv.get<Page<RtiDisclosure>>('/rti/disclosures', q), { view: '' },
      { view: () => 'Due for review' });
    this.list.limit.set(50);
    this.list.load();
  }

  saved(d: RtiDisclosure): void {
    this.notice.set({ tone: 'ok', text: `${d.clause} saved${d.reviewDue ? '' : '; next review ' + dayText(d.reviewDueAt)}.` });
    this.list.closePanel();
    this.list.load();
  }

  download(d: RtiDisclosure): void {
    this.grv.photo(d.documentRef!).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = `${d.clause}.pdf`;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 10000);
      },
      error: () => this.notice.set({ tone: 'error', text: this.L('The copy could not be opened.', 'ప్రతి తెరవలేదు.') }),
    });
  }
}
