import { Component, computed, inject, input, output } from '@angular/core';
import { Router } from '@angular/router';
import { PropertyDetail, PtxAccess } from '../../../../core/models/ptx.model';
import { RoadFact } from '../../../../core/models/ptx-more.model';
import { PtxI18nService } from '../../../../core/services/ptx-i18n.service';
import { dateText, moneyExact } from '../../../../shared/format/pj-format';
import { PJ_UI } from '../../../../shared/ui';
import { feet, floorName, sqft, sqyd } from '../../assessment/floor-words';
import { PURPOSES, SHOW_CAUSE_STEPS } from '../../orders/order-words';

/** What is kept beside a property: what holds its recovery, its numbers, its road, its part uses, its reliefs and its years before this system. */
@Component({
  selector: 'app-property-more',
  standalone: true,
  imports: [...PJ_UI],
  template: `
    @let p = property();
    @if (p.dispute || p.openShowCauses?.length) {
      <div class="ptx-card">
        <h3>Notices and disputes</h3>
        <ul class="ptx-units">
          @if (p.dispute; as d) {
            <li><span><b>{{ d.stayOrderNo ? 'Recovery is stayed by order ' + d.stayOrderNo : exact(d.held) + ' is in dispute' }}</b>
              <span class="ptx-cell-note">{{ d.stayUntil ? 'Until ' + date(d.stayUntil) + '. ' : '' }}{{ exact(d.recoverable) }} can be recovered now</span></span>
              @if (can('dispute.manage')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="go('orders', 'disputes', { no: d.disputeNos[0] })">Open</button> }</li>
          }
          @for (s of p.openShowCauses || []; track s.caseNo) {
            <li><span><b>{{ purpose(s.purpose) }}</b><span class="ptx-cell-note">Show-cause notice {{ s.caseNo }}: {{ step(s.status) }}</span></span>
              @if (can('showcause.manage') || can('showcause.decide')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="go('orders', 'show-causes', { no: s.caseNo })">Open</button> }</li>
          }
        </ul>
      </div>
    }
    @if (p.identity; as n) {
      <div class="ptx-card ptx-kv">
        <div><span>Parcel{{ n.provisional ? ' (temporary number)' : ' (ULPIN)' }}</span>{{ n.parcelNo || 'Not numbered yet' }}</div>
        @if (n.unitCode) { <div><span>Unit on the parcel</span>{{ n.unitCode }}</div> }
        <div><span>State number</span>{{ n.stateNumber || '-' }}</div>
        @if (n.landShareSqyd !== null) { <div><span>Share of the land</span>{{ sqyd(n.landShareSqyd) }}{{ n.landSharePercent !== null ? ' (' + n.landSharePercent + '%)' : '' }}</div> }
        @if (n.earlierNumbers.length) { <div style="grid-column: 1 / -1"><span>Earlier numbers</span>{{ earlier() }}</div> }
        @if (p.road?.inUse; as r) { <div style="grid-column: 1 / -1"><span>Road in front, as the tax uses it</span>{{ road(r) }}</div> }
        @if (p.road?.proposed; as r) { <div style="grid-column: 1 / -1"><span>Road measured since, not in use</span>{{ road(r) }}@if (can('road.manage')) { <button type="button" class="pj-link" (click)="go('assess', 'roads', { upin: p.upin })">Review it</button> }</div> }
      </div>
    }
    @if (p.segments?.length || canAdd('segment.manage')) {
      <div class="ptx-card">
        <div class="ptx-card-head"><h3>Part uses</h3>@if (can('segment.manage') && p.status === 'ACTIVE') { <button type="button" class="pj-btn pj-btn-secondary" (click)="go('assess', 'part-uses', { upin: p.upin })">Add or change</button> }</div>
        <ul class="ptx-units">
          @for (s of p.segments || []; track s.segmentNo) {
            <li><span><b>{{ s.occupant }}</b><span class="ptx-cell-note">{{ use(s.kind === 'ROOFTOP' ? 'ROOFTOP_TYPE' : 'USAGE', s.kind === 'ROOFTOP' ? s.rooftopType! : s.usageCode) }}, {{ s.kind === 'ROOFTOP' ? 'on the roof' : floor(s.floorNo).toLowerCase() }}, {{ sqft(s.areaSqft) }}</span></span>
              <span>{{ s.annualTax === null ? '' : exact(s.annualTax) + ' a year' }}</span></li>
          } @empty { <li><span class="ptx-muted">The whole building is taxed for its recorded use.</span></li> }
        </ul>
      </div>
    }
    @if (p.concessions?.length || p.rainwater || canAdd('concession.manage')) {
      <div class="ptx-card">
        <div class="ptx-card-head"><h3>Concessions and rebates</h3>@if (can('concession.manage') && p.status === 'ACTIVE') { <button type="button" class="pj-btn pj-btn-secondary" (click)="go('assess', 'concessions', { upin: p.upin })">Add or change</button> }</div>
        <ul class="ptx-units">
          @for (c of p.concessions || []; track c.concessionNo) { <li><span><b>{{ c.name }}</b><span class="ptx-cell-note">{{ c.stateText }}</span></span><span>{{ c.percent }}% off</span></li> }
          @if (p.rainwater; as w) { <li><span><b>Rainwater harvesting</b><span class="ptx-cell-note">{{ w.statusText }}</span></span></li> }
          @if (!p.concessions?.length && !p.rainwater) { <li><span class="ptx-muted">None recorded.</span></li> }
        </ul>
      </div>
    }
    @if (p.earlierYears?.length) {
      <div class="ptx-card">
        <h3>Years before this system</h3>
        <div class="pj-table-wrap"><table class="pj-table"><caption class="pj-sr-only">Demand and collection in earlier years</caption>
          <thead><tr><th scope="col">Year</th><th scope="col" class="pj-num">Demand</th><th scope="col" class="pj-num">Collected</th><th scope="col" class="pj-num">Left unpaid</th></tr></thead>
          <tbody>@for (y of p.earlierYears; track y.financialYear) { <tr><td>{{ y.financialYear }}</td><td class="pj-num">{{ exact(y.demand) }}</td><td class="pj-num">{{ exact(y.collection) }}</td><td class="pj-num">{{ exact(y.balance) }}</td></tr> }</tbody></table></div>
      </div>
    }
  `,
})
export class PropertyMoreComponent {
  readonly property = input.required<PropertyDetail>();
  readonly access = input.required<PtxAccess>();
  /** The person went to another page from here. */
  readonly left = output<void>();
  private router = inject(Router);
  private i18n = inject(PtxI18nService);
  readonly exact = moneyExact;
  readonly date = dateText;
  readonly sqyd = sqyd;
  readonly sqft = sqft;
  readonly floor = floorName;
  readonly earlier = computed(() => (this.property().identity?.earlierNumbers || []).map((n) => n.number).join(', '));

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  /** An empty list is worth showing only to someone who can add to it, on a building in use. */
  canAdd(p: string): boolean {
    return this.can(p) && this.property().status === 'ACTIVE' && this.property().propertyType !== 'VACANT_LAND';
  }

  use(list: keyof PtxAccess['codes'], code: string): string {
    return this.i18n.name(this.access().codes[list]?.find((c) => c.code === code), code);
  }

  purpose(code: string): string {
    return PURPOSES.find((p) => p.value === code)?.label || code;
  }

  step(status: string): string {
    return (SHOW_CAUSE_STEPS.find((s) => s.value === status)?.label || status).toLowerCase();
  }

  road(r: RoadFact): string {
    return [r.roadName, `${feet(r.widthFt)} wide`, r.roadClass && this.use('ROAD_CLASS', r.roadClass), r.corner && `corner plot${r.secondRoad ? ` with ${r.secondRoad}` : ''}`, r.approximate && 'from a sample map position']
      .filter(Boolean).join(', ');
  }

  go(section: string, view: string, queryParams: Record<string, string>): void {
    this.left.emit();
    this.router.navigate(['/modules/ptx', section, view], { queryParams });
  }
}
