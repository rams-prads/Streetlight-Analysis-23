import { HttpClient } from '@angular/common/http';
import { Component, OnInit, ViewEncapsulation, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { environment } from '../../../../environments/environment';
import { dateText } from '../../../shared/format/pj-format';
import { FieldComponent } from '../../../shared/ui';
import { rupees } from '../uch-utils';

interface Check { genuine: boolean; what: string | null; status: string | null; amount: string | null; date: string | null }

/** Checks a receipt or a road permit, open to anyone without signing in: where the code printed on it leads. */
@Component({
  selector: 'app-uch-public-check',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [FieldComponent, FormsModule],
  styleUrls: ['../uch.scss'],
  template: `
    <main class="uch-public" id="pj-content">
      <header><h1>Check a receipt or permit</h1><p>Type the number and the code printed on it, or scan it. No sign-in is needed, and nothing personal is shown.</p></header>
      <form (submit)="$event.preventDefault(); check()" novalidate>
        <pj-field label="Number"><input class="pj-input" name="no" maxlength="40" autocomplete="off" [(ngModel)]="no" /></pj-field>
        <pj-field label="Code"><input class="pj-input" name="code" maxlength="40" autocomplete="off" [(ngModel)]="code" /></pj-field>
        <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()">Check</button>
      </form>
      <div aria-live="polite">
        @if (problem()) { <p>{{ problem() }}</p> }
        @if (result(); as r) { <section [class]="good(r) ? 'ok' : 'bad'"><h2>{{ heading(r) }}</h2>@if (r.genuine) { <p>{{ details(r) }}</p> } @else { <p>Check the number and the code again. If they are right, tell the city’s office.</p> }</section> }
      </div>
    </main>
  `,
})
export class UchPublicCheckComponent implements OnInit {
  private http = inject(HttpClient);
  private route = inject(ActivatedRoute).snapshot;
  private tenant = (this.route.queryParamMap.get('tenant') || environment.defaultTenantId || '').toUpperCase();
  no = this.route.paramMap.get('no') || '';
  code = this.route.queryParamMap.get('code') || '';
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly result = signal<Check | null>(null);

  ngOnInit(): void {
    if (this.no && this.code) this.check();
  }

  check(): void {
    this.result.set(null);
    this.problem.set(this.no.trim() && this.code.trim() ? '' : 'Type both the number and the code.');
    if (this.problem()) return;
    this.busy.set(true);
    this.http.get<Check>(`${environment.apiUrl}/uch/public/verify`, { params: { no: this.no.trim(), code: this.code.trim() }, headers: { 'X-Tenant-ID': this.tenant } }).subscribe({
      next: (r) => { this.busy.set(false); this.result.set(r); }, error: () => { this.busy.set(false); this.problem.set('The check could not be made just now. Try again in a minute.'); },
    });
  }

  good(r: Check): boolean {
    return r.genuine && !['CANCELLED', 'BOUNCED', 'RETURNED', 'REVERSED'].includes(r.status || '');
  }

  heading(r: Check): string {
    if (!r.genuine) return 'This does not match our records';
    const what = (r.what || '').toLowerCase();
    return this.good(r) ? `This ${what} is genuine` : `This ${what} was genuine but no longer stands`;
  }

  details(r: Check): string {
    return r.what === 'Permit' ? `For ${dateText(r.date)}.` : `${rupees(r.amount)} received on ${dateText(r.date)}.`;
  }
}
