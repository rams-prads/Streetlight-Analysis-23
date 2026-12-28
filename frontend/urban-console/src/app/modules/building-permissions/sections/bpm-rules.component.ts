import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { BpmService } from '../../../core/services/bpm.service';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { plural } from '../../../shared/format/pj-format';
import { BpmSetup, dayText, errorText, routeIcon, routeText, rupees } from '../bpm-utils';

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

      <div class="bpm-rule-cards">
        @for (c of cards(); track c.heading) {
          <section class="ptx-home-panel fnc-panel">
            <div class="ptx-section-head"><h2>{{ c.heading }}</h2>@if (c.sample) { <span class="bpm-src">Sample</span> }</div>
            <pj-summary-list [rows]="c.rows" />
          </section>
        }
        <section class="ptx-home-panel fnc-panel bpm-rules-wide">
          <div class="ptx-section-head"><h2>What the owner signs</h2></div>
          <ol class="bpm-signs">@for (u of s.undertakings; track u.code) { <li>{{ u.en }}</li> }</ol>
        </section>
      </div>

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

  /** The rules for visits, changes, rain, trees and waste, each as a short list. */
  readonly cards = computed(() => {
    const s = this.s();
    if (!s) return [];
    const days = (n: number) => plural(n, 'day'), above = (n: number, unit = 'sq m') => `More than ${n.toLocaleString('en-IN')} ${unit}`, ways = (l: { fromHeightM: number; least: number; widthM: number }[]) => l.map((w) => `${w.fromHeightM ? `from ${w.fromHeightM} m tall, ` : ''}${w.least} at least ${w.widthM} m wide`).join('; ').replace(/^./, (c) => c.toUpperCase()), use = (c: string) => (s.uses.find((u) => u.code === c)?.en || c).toLowerCase();
    return [
      { heading: 'Visits and stages', sample: s.visits.isSample, rows: [{ label: 'Visit before the permit', value: `Within ${days(s.visits.siteDays)} of paying` }, { label: 'Visit at a stage of the works', value: `Within ${days(s.visits.stageDays)} of the notice` }, { label: 'Recorded at most this far from the plot', value: `${s.visits.radiusM} m` },
        { label: 'Always visited', value: `${s.visits.risk.heightFromM} m or taller, or ${s.visits.risk.builtUpFromSqm.toLocaleString('en-IN')} sq m or more` }, { label: 'Others, picked by lot', value: `${s.visits.risk.byLotPct}%` }] },
      { heading: 'Changes to a permit', sample: s.changes.isSample, rows: [{ label: 'Decided within', value: days(s.changes.days) }, { label: 'Revised plan', value: `${rupees(s.changes.reviseFlat)} and the fee for what is added` }, { label: 'New owner', value: rupees(s.changes.transferFlat) },
        { label: 'More time', value: `${plural(s.changes.extend.years, 'year')} for ${s.changes.extend.pctOfPermitFee}% of the permit fee, at most ${s.changes.extend.times === 2 ? 'twice' : plural(s.changes.extend.times, 'time')}` }, { label: 'When to ask for more time', value: `From ${days(s.changes.extend.openDaysBefore)} before the permit ends to ${days(s.changes.extend.lateDays)} after` }] },
      { heading: 'Rainwater', sample: s.rain.isSample, rows: [{ label: 'Needed for', value: `${above(s.rain.aboveBuiltUpSqm)} built up` }, { label: 'Has to hold', value: `${s.rain.designRainMm} mm of rain on the roof` }, { label: 'Rain in a year', value: `${s.rain.yearRainMm} mm` }, { label: 'Inspected within', value: days(s.rain.inspectDays) }, { label: 'Certificate good for', value: plural(s.rain.validYears, 'year') },
        { label: 'Checked before the rains', value: `Every year from ${dayText(`${new Date().getFullYear()}-${s.rain.seasonFrom}`).replace(/ \d{4}$/, '')}` }] },
      { heading: 'Trees and ground water', sample: s.trees.isSample, rows: [{ label: 'New trees for one felled', value: String(s.trees.plantPerFelled) }, { label: 'New trees for one moved', value: String(s.trees.plantPerMoved) }, { label: 'Deposit for one felled', value: rupees(s.trees.depositPerFelled) }, { label: 'Deposit for one moved', value: rupees(s.trees.depositPerMoved) },
        { label: 'Leave to fell lasts', value: days(s.trees.leaveDays) }, { label: 'Ground Water Department is asked', value: above(s.groundWater.aboveM3Day, 'cubic metres a day') }] },
      { heading: 'Green features', sample: s.green.isSample, rows: [...s.green.features.map((f) => ({ label: f.en, value: `${f.rebatePct}% off, or ${f.floorAreaPct}% more floor area` })), { label: 'At most, in all', value: `${s.green.maxRebatePct}% off, or ${s.green.maxFloorAreaPct}% more floor area` }] },
      { heading: 'RERA and building waste', sample: s.waste.isSample, rows: [{ label: 'RERA registration needed', value: `For sale, on a plot of more than ${s.rera.plotAboveSqm} sq m or with more than ${s.rera.homesAbove} homes` }, { label: 'Kinds of building', value: s.rera.uses.map(use).join('; ').replace(/^./, (c) => c.toUpperCase()) }, { label: 'Waste plan needed', value: `${above(s.waste.aboveBuiltUpSqm)} built up` },
        { label: 'Waste expected', value: `${s.waste.newTonnesPerSqm} tonnes for each sq m built, ${s.waste.demolishTonnesPerSqm} for each pulled down` }] },
      { heading: 'What is read from a drawing', sample: s.drawing.isSample, rows: [{ label: 'File', value: 'DXF' }, { label: 'Layers it needs', value: s.drawing.layers.filter((l) => l.need).map((l) => l.name).join(', ') }, { label: 'Layers read where they are drawn', value: s.drawing.layers.filter((l) => !l.need).map((l) => l.name).join(', ') },
        { label: 'Staircases', value: ways(s.drawing.rules.stairs) }, { label: 'Ways out', value: ways(s.drawing.rules.exits) }, { label: 'Smallest parking space', value: `${s.drawing.rules.baySqm} sq m` }, { label: 'Charging points', value: `${s.drawing.rules.ev.pct}% of the spaces, from ${s.drawing.rules.ev.fromSlots} spaces` },
        { label: 'Solar panels', value: `${s.drawing.rules.solar.roofPct}% of the roof, from ${s.drawing.rules.solar.fromBuiltUpSqm.toLocaleString('en-IN')} sq m built up` }] },
      { heading: 'Surveys from above', sample: s.survey.isSample, rows: [{ label: 'Smallest building compared', value: `${s.survey.leastSqm} sq m` }, { label: 'A wall may be out by, from a drone', value: `${s.survey.DRONE.accuracyM} m` }, { label: 'A wall may be out by, from a satellite', value: `${s.survey.SATELLITE.accuracyM} m` },
        { label: 'What follows', value: 'An officer decides on each building. Nothing is charged on a picture alone.' }] },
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
