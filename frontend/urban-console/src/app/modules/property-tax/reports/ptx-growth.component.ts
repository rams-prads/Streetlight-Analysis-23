import { Component, Input, OnChanges, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { PtxService } from '../../../core/services/ptx.service';
import { dateText, moneyExact, moneyShort, percent } from '../../../shared/format/pj-format';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PJ_UI } from '../../../shared/ui';
import { CsvColumn, downloadCsv, errorText, todayIso } from '../ptx-utils';

interface Growth {
  rows: { financialYear: string; demand: number; collection: number; growthPercent: number | null; stateGrowthPercent: number | null; yearsAveraged: number | null; partial: boolean; result: 'MET' | 'NOT_MET' | null }[];
  stateGrowthSet: boolean;
  note: string;
}

interface Added {
  from: string;
  to: string;
  wards: { wardNumber: number; wardName: string; added: number; annualTax: number }[];
  sources: { source: string; added: number; annualTax: number }[];
  added: number;
  annualTax: number;
}

const SOURCE: Record<string, string> = {
  ASSESSMENT: 'Applications and surveys', APARTMENT: 'Apartment buildings', MIGRATION: 'The old system', SUBDIVISION: 'Split properties', AMALGAMATION: 'Merged properties', BUILDER_SALE: 'Flats sold by builders',
};

/** Growth of the tax against the state's own growth, and the properties added in a period (SRS PTX-FR-032 and the 15th Finance Commission condition). */
@Component({
  selector: 'app-ptx-growth',
  standalone: true,
  imports: [...PJ_UI, FormsModule, IconComponent],
  template: `
    @if (failed()) { <pj-error-state heading="We could not load this report" safeText="" [todo]="failed()" (retry)="load()" /> }
    @if (view === 'growth') {
      @if (growth(); as g) {
        <p class="ptx-panel-note">{{ g.note }}</p>
        <div class="pj-table-wrap">
          <table class="pj-table"><caption class="pj-sr-only">Growth of the tax collected, by year</caption>
            <thead><tr><th scope="col">Year</th><th scope="col" class="pj-num pj-col-md">Demand</th><th scope="col" class="pj-num">Collection</th><th scope="col" class="pj-num">Growth</th><th scope="col" class="pj-num">State growth</th><th scope="col">Condition</th></tr></thead>
            <tbody>
              @for (r of g.rows; track r.financialYear) {
                <tr><td>{{ r.financialYear }}@if (r.partial) { <span class="ptx-cell-note">Year not over</span> }</td><td class="pj-num pj-col-md">{{ exact(r.demand) }}</td><td class="pj-num">{{ exact(r.collection) }}</td>
                  <td class="pj-num">{{ r.growthPercent === null ? '–' : pct(r.growthPercent) }}</td>
                  <td class="pj-num">{{ r.stateGrowthPercent === null ? '–' : pct(r.stateGrowthPercent) }}@if (r.yearsAveraged && r.yearsAveraged > 1) { <span class="ptx-cell-note">Average of {{ r.yearsAveraged }} years</span> }</td>
                  <td>@if (r.result) { <pj-tag [tone]="r.result === 'MET' ? 'done' : 'problem'">{{ r.result === 'MET' ? 'Met' : 'Not met' }}</pj-tag> } @else { – }</td></tr>
              } @empty { <tr><td colspan="6">No year has collections yet.</td></tr> }
            </tbody>
          </table>
        </div>
        @if (!g.stateGrowthSet) { <p class="ptx-muted">The state’s growth rates are not entered yet. Add them under Settings to see whether each year meets the condition.</p> }
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" [disabled]="!g.rows.length" (click)="exportGrowth(g)"><app-icon name="ri-download-2-line" [size]="18"></app-icon> Download</button></div>
      } @else if (!failed()) { <p class="ptx-muted" role="status">Loading…</p> }
    } @else {
      <div class="ptx-form-grid ptx-period">
        <pj-field label="From"><input class="pj-input" type="date" [(ngModel)]="from" (change)="load()" /></pj-field>
        <pj-field label="To"><input class="pj-input" type="date" [(ngModel)]="to" (change)="load()" /></pj-field>
      </div>
      @if (added(); as a) {
        <div class="ptx-figures"><pj-figure label="Properties added" [value]="a.added.toLocaleString('en-IN')" /><pj-figure label="Tax a year they bring" [value]="short(a.annualTax)" [exact]="exact(a.annualTax)" /></div>
        <div class="ptx-two">
          <div class="pj-table-wrap"><table class="pj-table"><caption>By ward</caption><thead><tr><th scope="col">Ward</th><th scope="col" class="pj-num">Added</th><th scope="col" class="pj-num">Tax a year</th></tr></thead>
            <tbody>@for (w of a.wards; track w.wardNumber) { <tr><td>{{ w.wardNumber }} · {{ w.wardName }}</td><td class="pj-num">{{ w.added }}</td><td class="pj-num">{{ exact(w.annualTax) }}</td></tr> } @empty { <tr><td colspan="3">None in this period.</td></tr> }</tbody></table></div>
          <div class="pj-table-wrap"><table class="pj-table"><caption>By how they were found</caption><thead><tr><th scope="col">From</th><th scope="col" class="pj-num">Added</th><th scope="col" class="pj-num">Tax a year</th></tr></thead>
            <tbody>@for (s of a.sources; track s.source) { <tr><td>{{ source(s.source) }}</td><td class="pj-num">{{ s.added }}</td><td class="pj-num">{{ exact(s.annualTax) }}</td></tr> } @empty { <tr><td colspan="3">None in this period.</td></tr> }</tbody></table></div>
        </div>
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" [disabled]="!a.wards.length" (click)="exportAdded(a)"><app-icon name="ri-download-2-line" [size]="18"></app-icon> Download</button></div>
      } @else if (!failed()) { <p class="ptx-muted" role="status">Loading…</p> }
    }
  `,
})
export class PtxGrowthComponent implements OnChanges {
  @Input({ required: true }) view = 'growth';
  private ptx = inject(PtxService);
  readonly exact = moneyExact;
  readonly short = moneyShort;
  readonly pct = (n: number) => percent(n);
  readonly date = dateText;
  readonly failed = signal('');
  readonly growth = signal<Growth | null>(null);
  readonly added = signal<Added | null>(null);
  to = todayIso();
  from = `${Number(this.to.slice(5, 7)) >= 4 ? this.to.slice(0, 4) : Number(this.to.slice(0, 4)) - 1}-04-01`;

  ngOnChanges(): void {
    this.load();
  }

  load(): void {
    this.failed.set('');
    if (this.view === 'growth') this.ptx.get<Growth>('/reports/growth').subscribe({ next: (g) => this.growth.set(g), error: (e) => this.failed.set(errorText(e)) });
    else if (this.from && this.to) this.ptx.get<Added>('/reports/assessments-added', { from: this.from, to: this.to }).subscribe({ next: (a) => this.added.set(a), error: (e) => { this.added.set(null); this.failed.set(errorText(e)); } });
  }

  source(code: string): string {
    return SOURCE[code] || code.replaceAll('_', ' ').toLowerCase().replace(/^./, (c) => c.toUpperCase());
  }

  exportGrowth(g: Growth): void {
    const columns: CsvColumn[] = [{ key: 'financialYear', label: 'Year' }, { key: 'demand', label: 'Demand' }, { key: 'collection', label: 'Collection' }, { key: 'growthPercent', label: 'Growth %' }, { key: 'stateGrowthPercent', label: 'State growth %' }, { key: 'condition', label: 'Condition' }];
    downloadCsv('property-tax-growth', g.rows.map((r) => ({ ...r, condition: r.result === 'MET' ? 'Met' : r.result ? 'Not met' : '' })), columns);
  }

  exportAdded(a: Added): void {
    downloadCsv(`properties-added-${a.from}-to-${a.to}`, a.wards, [{ key: 'wardNumber', label: 'Ward' }, { key: 'wardName', label: 'Name' }, { key: 'added', label: 'Added' }, { key: 'annualTax', label: 'Tax a year' }]);
  }
}
