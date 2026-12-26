import { Component, OnInit, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FinAccess, FinCodeName, FinYear } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe } from '../../../shared/format/pj-format.pipes';
import { moneyExact } from '../../../shared/format/pj-format';
import { EmptyStateComponent, ErrorStateComponent, FieldComponent, PjPage, SkeletonComponent } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { errorText, saveBlob, signed } from '../fin-utils';
import { FinConsolidation, officeBars } from '../offices/fin-offices';
import { FinTabsComponent } from './fin-tabs.component';

/** Every office's accounts side by side, what they owe each other taken out, and the city's (FIN-FR-001, 024). */
@Component({
  selector: 'app-fin-consolidation',
  standalone: true,
  imports: [IconComponent, PjDatePipe, FieldComponent, SkeletonComponent, EmptyStateComponent, ErrorStateComponent, PtxOutcomeComponent, FinTabsComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="fin-switches no-print">
      <app-fin-tabs [tabs]="tabs" [(value)]="kind" label="Which statement" />
      <div class="pj-btn-row">
        <pj-field label="Financial year">
          <select class="pj-input" (change)="yearId.set($any($event.target).value)">
            @for (y of years(); track y.id) { <option [value]="y.id" [selected]="y.id === (yearId() || report()?.yearId)">{{ y.code }}</option> }
          </select>
        </pj-field>
        <pj-field label="Fund">
          <select class="pj-input" (change)="fundId.set($any($event.target).value)">
            <option value="" [selected]="!fundId()">All funds together</option>
            @for (f of funds(); track f.id) { <option [value]="f.id" [selected]="f.id === fundId()">{{ f.name }}</option> }
          </select>
        </pj-field>
        <button type="button" class="pj-btn pj-btn-secondary" [disabled]="!report()?.offices?.length" (click)="download()"><app-icon name="ri-download-2-line" [size]="18"></app-icon> Download</button>
      </div>
    </div>
    @if (problem()) {
      <pj-error-state heading="We could not put the offices together" [todo]="problem()" (retry)="load()" />
    } @else if (report(); as r) {
      @if (!r.offices.length) {
        <div class="ptx-home-panel">
          <pj-empty-state icon="ri-community-line" heading="The city keeps one set of books" text="Offices appear here side by side once they keep their own accounts.">
            <button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('offices')">Set up offices</button>
          </pj-empty-state>
        </div>
      } @else {
        <section class="fb-check" [class.fb-differs]="!r.ok" role="status">
          <h2><app-icon [name]="r.ok ? 'ri-checkbox-circle-fill' : 'ri-error-warning-fill'" [size]="24"></app-icon> {{ r.ok ? 'The offices add up to the city' : 'The offices do not add up' }}</h2>
          @if (r.kind === 'balance-sheet') { <p>{{ r.eliminated ? money(r.eliminated) + ' owed between offices is taken out' : 'No office owes another anything' }}</p> }
          <small>{{ r.fundName }}, {{ r.yearCode }} up to {{ r.to | pjDate }}</small>
        </section>
        @if (bars().length) {
          <section class="fo-owing" aria-labelledby="fo-owing-h">
            <h2 id="fo-owing-h">What the offices owe each other</h2>
            <p>An office owes the others when they paid for it or it collected for them. The two sides are always equal.</p>
            <ul>
              @for (b of bars(); track b.name) {
                <li><b>{{ b.name }}</b>
                  <div class="fo-track" aria-hidden="true">@if (b.owes) { <i class="fo-owes" [style.width.%]="b.width"></i> }@if (b.owed) { <i class="fo-owed" [style.width.%]="b.width"></i> }</div>
                  <span>{{ b.owes ? 'Owes ' + money(b.owes) : b.owed ? 'Is owed ' + money(b.owed) : 'Nothing either way' }}</span></li>
              }
            </ul>
            <p class="fo-key" aria-hidden="true"><span><i class="fo-owes"></i> Owes the others</span><span><i class="fo-owed"></i> Is owed by the others</span></p>
          </section>
        }
        <div class="pj-table-wrap fo-wide" tabindex="0" role="region" [attr.aria-label]="r.title + ' by office'">
          <table class="pj-table fin-statement fo-side">
            <caption class="pj-sr-only">{{ r.title }} by office, {{ r.yearCode }}</caption>
            <thead><tr><th scope="col">Particulars</th>@for (o of r.offices; track o.id) { <th scope="col" class="pj-num">{{ o.name }}</th> }
              @if (r.kind === 'balance-sheet') { <th scope="col" class="pj-num">Taken out</th> }<th scope="col" class="pj-num fo-city">The city</th></tr></thead>
            @for (s of r.sections; track s.key) {
              <tbody>
                @if (s.label) { <tr class="fin-group"><th scope="colgroup" [attr.colspan]="r.offices.length + (r.kind === 'balance-sheet' ? 3 : 2)">{{ s.label }}</th></tr> }
                @for (row of s.rows; track row.code + row.name) {
                  <tr [class.fo-between]="row.between"><td>{{ row.name }}</td>@for (v of row.values; track $index) { <td class="pj-num">{{ cell(v) }}</td> }
                    @if (r.kind === 'balance-sheet') { <td class="pj-num">{{ cell(row.eliminated) }}</td> }<td class="pj-num fo-city">{{ cell(row.total) }}</td></tr>
                }
                <tr class="fin-total"><td>{{ s.total.label || 'Total ' + s.label.toLowerCase() }}</td>@for (v of s.total.values; track $index) { <td class="pj-num">{{ signed(v) }}</td> }
                  @if (r.kind === 'balance-sheet') { <td class="pj-num">{{ cell(s.total.eliminated) }}</td> }<td class="pj-num fo-city">{{ signed(s.total.total) }}</td></tr>
              </tbody>
            }
          </table>
        </div>
      }
    } @else {
      <pj-skeleton shape="block" height="20rem" />
    }
  `,
})
export class FinConsolidationComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  readonly navigate = output<string>();
  private fin = inject(FinService);

  readonly tabs = [{ id: 'balance-sheet', label: 'Balance sheet' }, { id: 'income-expenditure', label: 'Income and expenditure' }];
  readonly kind = signal('balance-sheet');
  readonly years = signal<FinYear[]>([]);
  readonly funds = signal<FinCodeName[]>([]);
  readonly yearId = signal('');
  readonly fundId = signal('');
  readonly report = signal<FinConsolidation | null>(null);
  readonly problem = signal('');
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly bars = computed(() => officeBars(this.report()));
  private request = 0;

  money = moneyExact;
  signed = signed;
  cell = (v: number) => (v ? signed(v) : '–');

  constructor() {
    effect(() => {
      this.kind();
      this.yearId();
      this.fundId();
      untracked(() => this.load());
    });
  }

  ngOnInit(): void {
    const today = new Date().toISOString().slice(0, 10);
    this.fin.get<PjPage<FinYear>>('/years', { limit: 100 }).subscribe({ next: (p) => this.years.set(p.items.filter((y) => y.startDate <= today)) });
    this.fin.funds().subscribe({ next: (f) => this.funds.set(f) });
  }

  private query() {
    return { kind: this.kind(), yearId: this.yearId(), fundId: this.fundId() };
  }

  load(): void {
    const id = ++this.request;
    this.report.set(null);
    this.problem.set('');
    this.fin.get<FinConsolidation>('/offices/consolidation', this.query()).subscribe({
      next: (r) => { if (id === this.request) this.report.set(r); },
      error: (e) => { if (id === this.request) this.problem.set(errorText(e)); },
    });
  }

  download(): void {
    this.fin.download('/offices/consolidation/export', this.query()).subscribe({
      next: (b) => saveBlob(b, `offices-${this.kind()}-${this.report()?.yearCode}.csv`),
      error: (e) => this.outcome.set({ tone: 'error', text: errorText(e) }),
    });
  }
}
