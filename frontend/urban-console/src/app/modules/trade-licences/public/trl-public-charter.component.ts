import { HttpClient } from '@angular/common/http';
import { Component, OnInit, ViewEncapsulation, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { environment } from '../../../../environments/environment';
import { TrlVendCharter } from '../../../core/models/trl.model';
import { dateText, plural } from '../../../shared/format/pj-format';
import { EmptyStateComponent, ErrorStateComponent } from '../../../shared/ui';

/** The charter for street vendors (TRL-FR-020), open to anyone without signing in: what the city promises, and how soon. */
@Component({
  selector: 'app-trl-public-charter',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [EmptyStateComponent, ErrorStateComponent],
  styleUrls: ['../trade-licences.scss'],
  template: `
    <main class="trl-public" id="pj-content" [attr.aria-busy]="loading()">
      <header class="trl-public-head">
        <h1>Charter for street vendors</h1>
        <p>What {{ city() || 'the city' }} does for people who sell in the street, and how soon.</p>
      </header>
      @if (failed()) { <pj-error-state heading="We could not load the charter" (retry)="load()" /> }
      @else if (charter(); as c) {
        <section class="trl-card" aria-label="Promises">
          <ul class="trl-promises">@for (i of c.items; track $index) { <li><span>{{ i.promise }}</span>@if (i.days != null) { <b>{{ i.days ? 'Within ' + plural(i.days, 'day') : 'The same day' }}</b> }</li> }</ul>
          <p class="trl-note">Published on {{ date(c.publishedOn) }}.</p>
        </section>
      } @else if (!loading()) { <pj-empty-state icon="ri-store-3-line" heading="No charter published yet" text="Ask at the licensing counter how your request is handled." /> }
    </main>
  `,
})
export class TrlPublicCharterComponent implements OnInit {
  private route = inject(ActivatedRoute);
  private http = inject(HttpClient);
  readonly charter = signal<TrlVendCharter | null>(null);
  readonly city = signal('');
  readonly loading = signal(true);
  readonly failed = signal(false);
  readonly date = dateText;
  readonly plural = plural;

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.loading.set(true);
    const tenant = (this.route.snapshot.queryParamMap.get('tenant') || environment.defaultTenantId || '').toUpperCase();
    this.http.get<{ charter: TrlVendCharter | null; city: string }>(`${environment.apiUrl}/trl/public/vending-charter`, { params: { tenant } }).subscribe({
      next: (r) => { this.loading.set(false); this.charter.set(r.charter); this.city.set(r.city); },
      error: () => { this.loading.set(false); this.failed.set(true); },
    });
  }
}
