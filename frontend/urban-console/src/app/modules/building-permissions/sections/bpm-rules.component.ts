import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { BpmService } from '../../../core/services/bpm.service';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { BpmSetup, errorText, routeIcon, routeText, rupees } from '../bpm-utils';

/**
 * The rules in force (BPM-B02, B06): the three TS-bPASS routes, the building rules the plan check applies, the NOCs other
 * departments give, the fees and the deviation penalty, each marked official or sample, so nobody mistakes a sample for the law.
 */
@Component({
  selector: 'app-bpm-rules',
  standalone: true,
  imports: [...PJ_UI, IconComponent],
  template: `
    @if (failed()) {
      <pj-error-state heading="We could not load the rules" (retry)="load()" />
    } @else if (s(); as s) {
      <section class="ptx-home-panel fnc-panel" aria-labelledby="bpm-r-src">
        <div class="ptx-section-head"><h2 id="bpm-r-src">Where each rule comes from</h2>
          <span class="bpm-src-key"><span class="bpm-src official">Official</span> {{ count('official') }} <span class="bpm-src reported">Reported</span> {{ count('reported') }} <span class="bpm-src">Sample</span> {{ count('sample') }}</span></div>
        <p class="bpm-why">Official: from the Act or notification itself. Reported: from the department's FAQ or the press; the government order was not seen. Sample: a placeholder the city must replace with its own values.</p>
        <ul class="bpm-sources">
          @for (x of s.sources; track x.code) {
            <li>
              <span class="bpm-src" [class.official]="x.status === 'official'" [class.reported]="x.status === 'reported'">{{ statusWord(x.status) }}</span>
              <span class="bpm-src-main"><strong>{{ x.en }}</strong><span>{{ x.value }}</span>
                <small>@if (x.url) { <a [href]="x.url" target="_blank" rel="noopener">{{ x.source }}</a> } @else { {{ x.source }} }</small></span>
            </li>
          }
        </ul>
      </section>

      <section class="ptx-home-panel fnc-panel" aria-labelledby="bpm-r-routes">
        <div class="ptx-section-head"><h2 id="bpm-r-routes">Approval routes</h2><span class="bpm-src official">{{ s.routes.source }}</span></div>
        <div class="bpm-route-cards">
          @for (r of routeCards(); track r.code) {
            <div class="bpm-route-card" [class]="'bpm-route-card r-' + r.code">
              <app-icon [name]="routeIcon(r.code)" [size]="26"></app-icon>
              <strong>{{ routeText(r.code) }}</strong>
              <span>{{ r.when }}</span>
              <p>{{ r.how }}</p>
            </div>
          }
        </div>
      </section>

      <div class="fnc-grid">
        <section class="ptx-home-panel fnc-panel" aria-labelledby="bpm-r-set">
          <div class="ptx-section-head"><h2 id="bpm-r-set">Setbacks by height</h2><span class="bpm-src" [class.official]="!s.rules.isSample">{{ s.rules.isSample ? 'Sample' : 'Official' }}</span></div>
          <table class="pj-table bpm-mini-table">
            <thead><tr><th scope="col">Height up to</th><th scope="col">Front</th><th scope="col">Rear</th><th scope="col">Sides</th></tr></thead>
            <tbody>@for (r of s.rules.setbacks; track $index) { <tr><td>{{ r[0] >= 999 ? 'Above' : r[0] + ' m' }}</td><td>{{ r[1] }} m</td><td>{{ r[2] }} m</td><td>{{ r[3] }} m</td></tr> }</tbody>
          </table>
          <p class="bpm-sample">{{ s.rules.source }}</p>
        </section>
        <section class="ptx-home-panel fnc-panel" aria-labelledby="bpm-r-h">
          <div class="ptx-section-head"><h2 id="bpm-r-h">Height and coverage</h2><span class="bpm-src" [class.official]="!s.rules.isSample">{{ s.rules.isSample ? 'Sample' : 'Official' }}</span></div>
          <table class="pj-table bpm-mini-table">
            <thead><tr><th scope="col">Road width up to</th><th scope="col">Tallest building</th></tr></thead>
            <tbody>@for (r of s.rules.maxHeightByRoad; track $index) { <tr><td>{{ r[0] >= 999 ? 'Wider' : r[0] + ' m' }}</td><td>{{ r[1] }} m</td></tr> }</tbody>
          </table>
          <table class="pj-table bpm-mini-table">
            <thead><tr><th scope="col">Plot up to</th><th scope="col">Ground coverage</th></tr></thead>
            <tbody>@for (r of s.rules.maxCoverage; track $index) { <tr><td>{{ r[0] > 100000 ? 'Larger' : r[0].toLocaleString('en-IN') + ' sq m' }}</td><td>{{ r[1] }}%</td></tr> }</tbody>
          </table>
        </section>
      </div>

      <div class="fnc-grid">
        <section class="ptx-home-panel fnc-panel" aria-labelledby="bpm-r-noc">
          <div class="ptx-section-head"><h2 id="bpm-r-noc">NOCs from other departments</h2></div>
          <ul class="bpm-nocs">
            @for (n of s.nocs; track n.code) {
              <li><app-icon name="ri-file-copy-2-line" [size]="20"></app-icon><span><strong>{{ n.en }}</strong><small>{{ nocWhen(n) }}</small></span>
                <span class="bpm-src" [class.official]="n.status === 'official'" [class.reported]="n.status === 'reported'">{{ statusWord(n.status || 'sample') }}</span></li>
            }
          </ul>
          <h3 class="fnc-sub">Parking</h3>
          <ul class="fnc-bars bpm-parking">
            @for (u of s.uses; track u.code) { <li><span>{{ u.en }}</span><strong>{{ u.parkingPer100Sqm ? u.parkingPer100Sqm + ' per 100 sq m' : 'none' }}</strong></li> }
          </ul>
        </section>
        <section class="ptx-home-panel fnc-panel" aria-labelledby="bpm-r-fee">
          <div class="ptx-section-head"><h2 id="bpm-r-fee">Fees and penalties</h2><span class="bpm-src" [class.official]="!s.fees.isSample">{{ s.fees.isSample ? 'Sample' : 'Official' }}</span></div>
          <ul class="bpm-fees">
            <li><span>Registration, small houses<small>TS-bPASS Act, 2020</small></span><strong>{{ rupees(s.fees.exemptRegistration) }}</strong></li>
            @for (u of s.uses; track u.code) { <li><span>Permit fee: {{ u.en }}<small>per sq m built up</small></span><strong>{{ rupees(s.fees.permitPerSqm[u.code]) }}</strong></li> }
            @if (s.fees.labourCessPct) { <li><span>Labour welfare cess (official rate)<small>of the construction cost, estimated at {{ rupees(s.fees.constructionCostPerSqm) }} per sq m (sample)</small></span><strong>{{ s.fees.labourCessPct }}%</strong></li> }
            <li><span>Development charge<small>per sq m built up</small></span><strong>{{ rupees(s.fees.developmentPerSqm) }}</strong></li>
            <li><span>Betterment charge<small>per sq m of plot</small></span><strong>{{ rupees(s.fees.bettermentPerSqmPlot) }}</strong></li>
            <li><span>Scrutiny fee<small>single window only</small></span><strong>{{ rupees(s.fees.scrutinyFlat) }}</strong></li>
            <li><span>Deviation penalty<small>per sq m beyond {{ s.deviation.tolerancePct }}% over the plan</small></span><strong>{{ rupees(s.deviation.compoundingPerSqm) }}</strong></li>
          </ul>
          <p class="bpm-sample">{{ s.fees.source }}</p>
        </section>
      </div>
    } @else {
      <div class="ptx-home-panel" aria-hidden="true"><pj-skeleton width="50%" /><pj-skeleton width="80%" /></div>
    }
  `,
})
export class BpmRulesComponent implements OnInit {
  private bpm = inject(BpmService);
  readonly s = signal<BpmSetup | null>(null);
  readonly failed = signal(false);
  readonly routeText = routeText;
  readonly routeIcon = routeIcon;
  readonly rupees = rupees;

  readonly routeCards = computed(() => {
    const r = this.s()?.routes;
    if (!r) return [];
    return [
      { code: 'EXEMPT', when: `Houses on plots up to ${r.exemptMaxPlotSqm} sq m (75 sq yd), ground or ground + 1`, how: 'No permission needed: the house is registered for Re 1.' },
      { code: 'INSTANT', when: `Houses on plots up to ${r.instantMaxPlotSqm} sq m (about 600 sq yd), up to ${r.instantMaxHeightM} m tall`, how: `The permit is issued as soon as the fee is paid, on the owner's self-certification. The city checks it on site afterwards, within about ${r.postCheckDays ?? 14} days.` },
      { code: 'SINGLE_WINDOW', when: 'Bigger houses and every other building', how: `The plan is scrutinised, the site visited and NOCs collected. If no decision is made within ${r.singleWindowDays} days of payment, the permit is granted by law; the Commissioner can revoke it within ${r.deemedRevokeDays ?? 21} days if it was got by misrepresentation.` },
    ];
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.bpm.get<BpmSetup>('/setup').subscribe({
      next: (s) => this.s.set(s),
      error: (e) => {
        console.warn(errorText(e));
        this.failed.set(true);
      },
    });
  }

  count(status: string): number {
    return (this.s()?.sources ?? []).filter((x) => x.status === status).length;
  }

  statusWord(status: string): string {
    return { official: 'Official', reported: 'Reported', sample: 'Sample' }[status] || status;
  }

  nocWhen(n: any): string {
    const p: string[] = [];
    if (n.residentialFromM) p.push(`residential, ${n.residentialFromM} m or taller`);
    if (n.otherAboveM) p.push(`other buildings taller than ${n.otherAboveM} m`);
    if (n.heightAboveM) p.push(`taller than ${n.heightAboveM} m`);
    if (n.usesFromSqm) p.push(Object.entries(n.usesFromSqm).map(([u, a]) => `${(this.s()?.uses.find((x) => x.code === u)?.en || u).toLowerCase()} from ${a} sq m`).join(', '));
    if (n.builtUpFromSqm) p.push(`built up from ${Number(n.builtUpFromSqm).toLocaleString('en-IN')} sq m`);
    if (n.nearWaterBody) p.push('near a lake, tank or nala');
    return 'Needed for buildings ' + p.join(', or ');
  }
}
