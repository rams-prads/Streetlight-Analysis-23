import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { RtiReturnDetail } from '../../../core/models/grv.model';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { GrvService } from '../../../core/services/grv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { PJ_UI } from '../../../shared/ui';
import { printArea, saveBlob } from '../../property-tax/ptx-utils';
import { dayText } from '../grv-utils';
import { UNIT_COLUMNS, returnCsv, returnParts, returnTag } from '../rti-return-utils';
import { rupees } from '../rti-utils';
import { RtiReturnFileComponent } from './rti-return-file.component';

/** One RTI return (GRV-FR-024), laid out as it is sent: to check, print or save as PDF, download, and mark as filed. */
@Component({
  selector: 'app-rti-return-view',
  standalone: true,
  imports: [...PJ_UI, IconComponent, RtiReturnFileComponent],
  template: `
    <div class="rti-return-bar no-print">
      <button type="button" class="pj-btn pj-btn-tertiary" (click)="back.emit()"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All returns</button>
      @if (r(); as r) {
        <div class="pj-btn-row">
          <button type="button" class="pj-btn pj-btn-secondary" (click)="download()"><app-icon name="ri-download-line" [size]="18"></app-icon> Download</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="print()"><app-icon name="ri-printer-line" [size]="18"></app-icon> Print</button>
          @if (r.canFile) { <button type="button" class="pj-btn pj-btn-main" (click)="filing.set(true)">Mark as filed</button> }
        </div>
      }
    </div>
    @if (failed()) {
      <pj-error-state heading="We could not load the return" (retry)="load()" />
    } @else if (r(); as r) {
      <article class="ptx-home-panel wtr-section rti-return ptx-print-area" aria-labelledby="rti-return-h">
        <header class="rti-return-head">
          <div>
            <p class="rti-return-body">{{ ctx.cityName() }}</p>
            <h2 id="rti-return-h">RTI return, {{ r.label }}</h2>
            <p class="ptx-muted">{{ dayText(r.from) }} to {{ dayText(r.to) }}. {{ state() }}</p>
          </div>
          <pj-tag [tone]="tag(r).tone">{{ tag(r).text }}</pj-tag>
        </header>
        <div class="rti-return-parts">
          @for (p of parts(); track p.heading) {
            <section>
              <h3 class="wtr-block-title">{{ p.heading }}</h3>
              <dl class="rti-return-lines">
                @for (x of p.rows; track x.label) { <div [class.nil]="!x.value"><dt>{{ x.label }}</dt><dd>{{ x.money ? rupees(x.value) : x.value }}</dd></div> }
              </dl>
            </section>
          }
          <section>
            <h3 class="wtr-block-title">Sections information was refused under</h3>
            @if (r.figures.grounds.length) {
              <dl class="rti-return-lines">@for (g of r.figures.grounds; track g.code) { <div><dt>Section {{ g.code }}</dt><dd>{{ g.count }}</dd></div> }</dl>
            } @else { <p class="ptx-muted">Nothing was refused.</p> }
          </section>
        </div>
        <h3 class="wtr-block-title">Unit by unit</h3>
        @if (r.figures.units.length) {
          <div class="pj-table-wrap" role="region" aria-label="Applications, unit by unit" tabindex="0">
            <table class="pj-table">
              <thead><tr><th scope="col">Unit</th>@for (c of columns; track c.key) { <th scope="col" class="pj-num">{{ c.label }}</th> }</tr></thead>
              <tbody>@for (u of r.figures.units; track u.code) { <tr><th scope="row">{{ i18n.name(u) }}</th>@for (c of columns; track c.key) { <td class="pj-num">{{ u[c.key] }}</td> }</tr> }</tbody>
            </table>
          </div>
        } @else { <p class="ptx-muted">No unit had an application in this period.</p> }
        @if (r.remarks) { <p><b>Remarks:</b> {{ r.remarks }}</p> }
      </article>
    } @else {
      <div class="ptx-home-panel" aria-hidden="true"><pj-skeleton width="40%" height="1.6rem" />@for (n of [1, 2, 3, 4, 5, 6]; track n) { <pj-skeleton width="80%" /> }</div>
    }
    <pj-side-panel [open]="filing()" [heading]="'File the return, ' + (r()?.label || '')" (closed)="filing.set(false)">
      @if (filing() && r(); as one) { <app-rti-return-file [ret]="one" (saved)="done($event)" /> }
    </pj-side-panel>`,
})
export class RtiReturnViewComponent implements OnInit {
  readonly period = input.required<string>();
  readonly back = output<void>();
  readonly filed = output<RtiReturnDetail>();
  private grv = inject(GrvService);
  readonly i18n = inject(GrvI18nService);
  readonly ctx = inject(FrameContextService);
  readonly columns = UNIT_COLUMNS;
  readonly tag = returnTag;
  readonly dayText = dayText;
  readonly rupees = rupees;
  readonly r = signal<RtiReturnDetail | null>(null);
  readonly failed = signal(false);
  readonly filing = signal(false);
  readonly parts = computed(() => (this.r() ? returnParts(this.r()!.figures) : []));
  readonly state = computed(() => {
    const r = this.r();
    if (!r) return '';
    if (r.status === 'FILED') return `Filed on ${dayText(r.filedOn)} by ${r.filedByName}, ${r.reference}.`;
    return r.status === 'RUNNING' ? 'The period has not ended, so the figures still change.' : `To be filed by ${dayText(r.dueOn)}.`;
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.grv.get<RtiReturnDetail>(`/rti/returns/${this.period()}`).subscribe({ next: (r) => this.r.set(r), error: () => this.failed.set(true) });
  }

  done(r: RtiReturnDetail): void {
    this.filing.set(false);
    this.r.set(r);
    this.filed.emit(r);
  }

  print(): void {
    printArea();
  }

  download(): void {
    const r = this.r();
    if (r) saveBlob(new Blob([returnCsv(r)], { type: 'text/csv;charset=utf-8' }), `rti-return-${r.period}.csv`);
  }
}
