import { Component, ViewEncapsulation, inject } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { environment } from '../../../../environments/environment';
import { TrlCheckComponent } from '../portal/trl-check.component';

/**
 * Check a trade licence (TRL-T01), open to anyone without signing in: where the code on a licence leads. The city comes from
 * the link; the licence number from the address, when the code was scanned.
 */
@Component({
  selector: 'app-trl-public-check',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [TrlCheckComponent],
  styleUrls: ['../trade-licences.scss'],
  template: `
    <main class="trl-public" id="pj-content">
      <header class="trl-public-head">
        <h1>Check a trade licence</h1>
        <p>Type the number printed on the licence, or scan its code. No sign-in is needed, and nothing personal is shown.</p>
      </header>
      <app-trl-check [tenantId]="tenant" [initial]="number" />
    </main>
  `,
})
export class TrlPublicCheckComponent {
  private route = inject(ActivatedRoute);
  readonly tenant = (this.route.snapshot.queryParamMap.get('tenant') || environment.defaultTenantId || '').toUpperCase();
  readonly number = this.route.snapshot.paramMap.get('no') || '';
}
