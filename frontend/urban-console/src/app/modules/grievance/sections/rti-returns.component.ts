import { Component, OnInit, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { RtiReturn, RtiReturnDetail } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { PJ_UI } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { dayText } from '../grv-utils';
import { returnTag } from '../rti-return-utils';
import { RtiReturnViewComponent } from '../parts/rti-return-view.component';

/** Quarterly and annual RTI returns (Section 25, SRS GRV-FR-024): what is to be filed, by when, and what was filed. */
@Component({
  selector: 'app-rti-returns',
  standalone: true,
  imports: [...PJ_UI, PtxOutcomeComponent, RtiReturnViewComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    @if (opened()) {
      <app-rti-return-view [period]="opened()" (back)="opened.set('')" (filed)="filed($event)" />
    } @else {
      <section class="ptx-register" aria-label="RTI returns">
        <div class="ptx-register-bar">
          <pj-filter-bar searchLabel="Search returns" placeholder="Period or reference" [(query)]="r.search"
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
          <pj-error-state heading="We could not load the returns" (retry)="r.load()" />
        } @else {
          <div class="pj-table-wrap">
            <table class="pj-table" [attr.aria-busy]="r.loading()">
              <caption class="pj-sr-only">RTI returns, {{ r.total() }} found</caption>
              <thead><tr><th scope="col">Period</th><th scope="col" class="pj-col-md">Kind</th><th scope="col">File by</th><th scope="col" class="pj-col-lg">Reference</th><th scope="col">Status</th></tr></thead>
              @if (r.loading()) {
                <tbody pjSkeletonRows [rows]="r.limit() > 10 ? 10 : r.limit()" [columns]="5" [hideFrom]="{ md: [1], lg: [3] }"></tbody>
              } @else {
                <tbody>
                  @for (p of r.rows(); track p.period) {
                    <tr class="pj-row">
                      <td><button type="button" class="pj-row-link" (click)="opened.set(p.period)">{{ p.label }}</button></td>
                      <td class="pj-col-md">{{ p.kind === 'YEAR' ? 'Annual' : 'Quarterly' }}</td>
                      <td>{{ dayText(p.dueOn) }}</td>
                      <td class="pj-col-lg">@if (p.reference) { {{ p.reference }}<span class="ptx-cell-note">{{ dayText(p.filedOn) }}</span> } @else { – }</td>
                      <td><pj-tag [tone]="tag(p).tone">{{ tag(p).text }}</pj-tag></td>
                    </tr>
                  }
                </tbody>
              }
            </table>
            @if (!r.loading() && !r.rows().length) {
              <pj-empty-state icon="ri-file-chart-line" [heading]="r.narrowed() ? 'No returns match' : 'No returns yet'"
                text="A return appears for each quarter and year from the first RTI application." />
            }
            <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="return" many="returns"
              (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
          </div>
        }
      </section>
    }`,
})
export class RtiReturnsComponent implements OnInit {
  private grv = inject(GrvService);
  readonly dayText = dayText;
  readonly tag = returnTag;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly opened = signal('');
  readonly views = [{ value: '', label: 'Any' }, { value: 'to_file', label: 'To file' }, { value: 'filed', label: 'Filed' }];
  list = new PtxRegister<RtiReturn>((q) => this.grv.get<Page<RtiReturn>>('/rti/returns', q), { view: '' }, { view: (v) => this.views.find((o) => o.value === v)?.label || v });

  ngOnInit(): void {
    this.list.load();
  }

  filed(r: RtiReturnDetail): void {
    this.notice.set({ tone: 'ok', text: `Filed: ${r.label}. Its figures are kept as they were sent.` });
    this.list.load();
  }
}
