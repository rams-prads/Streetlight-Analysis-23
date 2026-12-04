import { HttpClient, HttpHeaders, HttpParams } from '@angular/common/http';
import { Component, OnInit, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { environment } from '../../../environments/environment';
import { dateText, moneyExact } from '../../shared/format/pj-format';
import { EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent } from '../../shared/ui';

/**
 * The published accounts of a city (FIN-F27), open to anyone without signing in. The city comes from the link; only accounts
 * the city has published are ever returned.
 */
@Component({
  selector: 'app-public-accounts',
  standalone: true,
  imports: [FilterBarComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent, ErrorStateComponent],
  template: `
    <main class="pa" id="pj-content">
      <header>
        <h1>Published accounts</h1>
        <p>Provisional and audited accounts of {{ tenant }}. No sign-in is needed.</p>
      </header>
      <section aria-label="Published accounts">
        <pj-filter-bar searchLabel="Search by year" placeholder="Financial year, as 2025-26" [(query)]="list.search" (search)="list.reload()" [showFilters]="false" [updatedAt]="list.loadedAt()" (refresh)="list.load()" />
        @if (list.failed()) {
          <pj-error-state heading="We could not load the published accounts" (retry)="list.load()" />
        } @else {
          <div class="pj-table-wrap">
            <table class="pj-table" [attr.aria-busy]="list.loading()">
              <caption class="pj-sr-only">Published accounts</caption>
              <thead><tr><th scope="col">Accounts</th><th scope="col">Published</th><th scope="col">Audit</th></tr></thead>
              @if (list.loading()) { <tbody pjSkeletonRows [rows]="3" [columns]="3"></tbody> }
              @else {
                <tbody>
                  @for (p of list.rows(); track p.id) {
                    <tr>
                      <td>@if (p.elsewhere) { <a class="pj-link" [href]="p.externalUrl" target="_blank" rel="noopener noreferrer">{{ p.yearCode }} · {{ p.kindName }}</a> } @else { <button type="button" class="pj-row-link" (click)="open(p.id)">{{ p.yearCode }} · {{ p.kindName }}</button> }</td>
                      <td>{{ date(p.publishedOn) }}</td>
                      <td>{{ p.auditor ? p.auditor + ': ' + p.opinionName : 'Not audited' }}</td>
                    </tr>
                  }
                </tbody>
              }
            </table>
            @if (!list.loading() && !list.rows().length) { <pj-empty-state icon="ri-file-chart-line" [heading]="list.narrowed() ? 'No year matches' : 'No accounts are published yet'" /> }
            <pj-pagination [loading]="list.loading()" [total]="list.total()" [skip]="list.skip()" [limit]="list.limit()" one="entry" many="entries" (skipChange)="list.setSkip($event)" (limitChange)="list.setLimit($event)" />
          </div>
        }
      </section>
      @if (problem()) { <p role="alert">{{ problem() }}</p> }
      @if (chosen(); as c) {
        <section [attr.aria-label]="c.yearCode + ' ' + c.kindName">
          <h2>{{ c.yearCode }} · {{ c.kindName }}</h2>
          @if (c.statements[0]?.sample) { <p>Sample chart of accounts: these demo figures are not official accounts.</p> }
          <p><a class="pj-btn pj-btn-secondary" [href]="file(c.id)">Download (CSV)</a></p>
          @for (s of c.statements; track s.title) {
            <div class="pj-table-wrap">
              <table class="pj-table">
                <caption>{{ s.title }}</caption>
                <thead><tr><th scope="col">Particulars</th><th scope="col" class="pj-num">{{ s.columns[0] }}</th><th scope="col" class="pj-num">{{ s.columns[1] }}</th></tr></thead>
                @for (section of s.sections; track section.key) {
                  <tbody>
                    <tr><th scope="rowgroup" colspan="3">{{ section.label }}</th></tr>
                    @for (r of section.rows; track $index) { <tr><td>{{ r.name }}</td><td class="pj-num">{{ money(r.current) }}</td><td class="pj-num">{{ money(r.previous) }}</td></tr> }
                    <tr class="total"><td>{{ section.total.label }}</td><td class="pj-num">{{ money(section.total.current) }}</td><td class="pj-num">{{ money(section.total.previous) }}</td></tr>
                  </tbody>
                }
                @if (s.totals.length) { <tbody>@for (t of s.totals; track t.label) { <tr class="total"><td>{{ t.label }}</td><td class="pj-num">{{ money(t.current) }}</td><td class="pj-num">{{ money(t.previous) }}</td></tr> }</tbody> }
              </table>
            </div>
          }
        </section>
      }
    </main>
  `,
  styles: `
    .pa { display: flex; flex-direction: column; gap: var(--pj-space-5); padding: var(--pj-space-4); min-height: 100vh; background: var(--pj-canvas); color: var(--pj-navy); }
    section { display: flex; flex-direction: column; gap: var(--pj-space-3); min-width: 0; }
    h1, h2, p { margin: 0; }
    caption { text-align: left; padding: var(--pj-space-3) var(--pj-space-4); font-weight: var(--pj-weight-bold); }
    tbody th { text-align: left; background: var(--pj-canvas); }
    tr.total td { font-weight: var(--pj-weight-bold); }
    @media (min-width: 1024px) { .pa { padding: var(--pj-space-6); } }
  `,
})
export class PublicAccountsComponent implements OnInit {
  private http = inject(HttpClient);
  private route = inject(ActivatedRoute);
  private base = `${environment.apiUrl}/fin/public/accounts`;
  private headers = new HttpHeaders({ 'X-Silent-Request': 'true' });

  tenant = environment.defaultTenantId;
  money = moneyExact;
  date = (value: string) => dateText(value);
  readonly chosen = signal<any>(null);
  readonly problem = signal('');
  readonly list = new PjRegister<any>((q) => this.http.get<PjPage<any>>(this.base, { headers: this.headers, params: this.params(q) }), {});

  ngOnInit(): void {
    this.tenant = this.route.snapshot.queryParamMap.get('tenant') || this.tenant;
    this.list.limit.set(10);
    this.list.load();
  }

  private params(values: { [key: string]: any }): HttpParams {
    let p = new HttpParams().set('tenant', this.tenant);
    for (const [k, v] of Object.entries(values)) if (v !== undefined && v !== null && v !== '') p = p.set(k, String(v));
    return p;
  }

  open(id: string): void {
    this.problem.set('');
    this.http.get(`${this.base}/${id}`, { headers: this.headers, params: this.params({}) }).subscribe({
      next: (c) => this.chosen.set(c),
      error: () => this.problem.set('We could not open those accounts. Try again.'),
    });
  }

  file(id: string): string {
    return `${this.base}/${id}/export?tenant=${encodeURIComponent(this.tenant)}`;
  }
}
