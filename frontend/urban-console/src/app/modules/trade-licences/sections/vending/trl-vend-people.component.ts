import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { TrlAccess, TrlMobileUnit, TrlVendingSummary, TrlVendorRow, TrlZone } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText } from '../../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, PjTone, SkeletonRowsComponent,
  TagComponent,
} from '../../../../shared/ui';
import { TrlUnitComponent } from '../../dialogs/unit/trl-unit.component';
import { TrlVendorComponent } from '../../dialogs/vendor/trl-vendor.component';

const VIEWS = [
  { key: 'CERTIFIED', label: 'Certified', noun: ['certified vendor', 'certified vendors'] },
  { key: 'WAITING', label: 'Waiting for a spot', noun: ['vendor waiting', 'vendors waiting'] },
  { key: 'NOT_ELIGIBLE', label: 'Not eligible', noun: ['vendor not eligible', 'vendors not eligible'] },
  { key: '', label: 'All', noun: ['vendor', 'vendors'] },
] as const;

/**
 * Vendors and the committee (TRL-T22, T24, T25): the survey in one bar, the register of vendors opening to each ID card, food
 * trucks and night markets with their gas checks, and the Town Vending Committee with what it decided.
 */
@Component({
  selector: 'app-trl-vend-people',
  standalone: true,
  imports: [EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, TagComponent,
    TrlVendorComponent, TrlUnitComponent],
  template: `
    <div class="trl-ren">
      <div class="trl-record-main">
        <section class="trl-card" aria-labelledby="trl-survey-h">
          <div class="trl-card-head">
            <h2 id="trl-survey-h" class="trl-h">Survey of street vendors, {{ summary().surveyYear }}</h2>
            <span class="trl-note">Once every five years; the next in {{ summary().nextSurvey }}</span>
          </div>
          <p class="trl-note">{{ n(summary().counted) }} vendors were counted. Each certified vendor holds a certificate of vending and an ID card; the rest wait in order for a spot.</p>
          <div class="trl-survey" role="img" [attr.aria-label]="surveySpoken()">
            <i class="ok" [style.flex]="summary().certified"></i><i class="wait" [style.flex]="summary().waiting"></i><i class="none" [style.flex]="summary().notEligible"></i>
          </div>
          <ul class="trl-survey-keys">
            <li><i class="ok"></i>Certified<b>{{ n(summary().certified) }}</b></li>
            <li><i class="wait"></i>Waiting for a spot<b>{{ n(summary().waiting) }}</b></li>
            <li><i class="none"></i>Not eligible<b>{{ n(summary().notEligible) }}</b></li>
          </ul>
          <div class="trl-grid2">
            <dl class="pj-summary trl-tight">
              @for (k of summary().byKind; track k.kind) { <div class="pj-summary-row"><dt>{{ k.text }}</dt><dd>{{ n(k.count) }}</dd></div> }
            </dl>
            <dl class="pj-summary trl-tight">
              @for (g of summary().groups; track g.label) { <div class="pj-summary-row"><dt>{{ g.label }}</dt><dd>{{ n(g.count) }}</dd></div> }
            </dl>
          </div>
        </section>

        @let r = vendors;
        <section class="ptx-register" aria-labelledby="trl-vendors-h">
          <h2 id="trl-vendors-h" class="trl-h">Vendors</h2>
          <div class="trl-quick" role="group" aria-label="Show">
            @for (v of views; track v.key) { <button type="button" [attr.aria-pressed]="view() === v.key" (click)="setView(v.key)">{{ v.label }}</button> }
          </div>
          <div class="ptx-register-bar">
            <pj-filter-bar searchLabel="Search vendors" placeholder="Name, goods, certificate or survey number" [(query)]="r.search" (search)="r.reload()"
              [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
          </div>
          @if (r.filtersOpen()) {
            <div class="ptx-filter-panel" role="group" aria-label="Filters">
              <pj-field label="Zone">
                <select class="pj-input" (change)="r.setFilter('zone', $any($event.target).value)">
                  <option value="" [selected]="!r.filters().zone">Any zone</option>
                  @for (z of zones(); track z.code) { <option [value]="z.code" [selected]="r.filters().zone === z.code">{{ z.name }}</option> }
                </select>
              </pj-field>
              <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
            </div>
          }
          @if (r.failed()) {
            <pj-error-state heading="We could not load the vendors" (retry)="r.load()" />
          } @else {
            <div class="pj-table-wrap">
              <table class="pj-table" [attr.aria-busy]="r.loading()">
                <caption class="pj-sr-only">Vendors, {{ r.total() }}</caption>
                <thead><tr><th scope="col">Vendor</th><th scope="col" class="pj-col-md">Goods</th><th scope="col">Zone</th><th scope="col">State</th></tr></thead>
                @if (r.loading()) {
                  <tbody pjSkeletonRows [rows]="8" [columns]="4" [hideFrom]="{ md: [1], lg: [] }"></tbody>
                } @else {
                  <tbody>
                    @for (v of r.rows(); track v.id) {
                      <tr class="pj-row">
                        <td><button type="button" class="pj-row-link" (click)="openNo.set(v.covNo || v.surveyNo)">{{ v.name }}</button><span class="trl-sub pj-mono">{{ v.covNo || v.surveyNo }}</span></td>
                        <td class="pj-col-md">{{ v.goods }}<span class="trl-sub">{{ v.kindText }}</span></td>
                        <td>{{ v.zone?.name || '' }}@if (v.spotNo) { <span class="trl-sub">Spot {{ v.spotNo }}</span> } @else if (v.waitingRank) { <span class="trl-sub">Number {{ v.waitingRank }} waiting</span> }</td>
                        <td><pj-tag [tone]="tone(v)">{{ v.statusText }}</pj-tag></td>
                      </tr>
                    }
                  </tbody>
                }
              </table>
              @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-user-3-line" [heading]="r.narrowed() ? 'No vendor matches' : 'No vendors here'" [text]="r.narrowed() ? 'Try a shorter word.' : ''" /> }
              <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" [one]="noun()[0]" [many]="noun()[1]"
                (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
            </div>
          }
        </section>

        @let u = units;
        <section class="ptx-register" aria-labelledby="trl-units-h">
          <h2 id="trl-units-h" class="trl-h">Food trucks and night markets</h2>
          <p class="trl-note">Licensed for a place or a route and their hours; their gas is checked every six weeks.</p>
          <div class="ptx-register-bar">
            <pj-filter-bar searchLabel="Search food trucks and markets" placeholder="Name, licence, place or operator" [(query)]="u.search" (search)="u.reload()"
              [showFilters]="false" [updatedAt]="u.loadedAt()" (refresh)="u.load()" />
          </div>
          <div class="pj-table-wrap">
            <table class="pj-table" [attr.aria-busy]="u.loading()">
              <caption class="pj-sr-only">Food trucks and night markets, {{ u.total() }}</caption>
              <thead><tr><th scope="col">Licence</th><th scope="col" class="pj-col-md">Where and when</th><th scope="col">Gas and fire check</th></tr></thead>
              @if (u.loading()) {
                <tbody pjSkeletonRows [rows]="4" [columns]="3" [hideFrom]="{ md: [1], lg: [] }"></tbody>
              } @else {
                <tbody>
                  @for (x of u.rows(); track x.licenceNo) {
                    <tr class="pj-row">
                      <td><button type="button" class="pj-row-link" (click)="unit.set(x)">{{ x.name }}</button><span class="trl-sub"><span class="pj-mono">{{ x.licenceNo }}</span>, {{ x.kindText.toLowerCase() }}</span></td>
                      <td class="pj-col-md">{{ x.place }}<span class="trl-sub">{{ x.hours }}</span></td>
                      <td><pj-tag [tone]="gasTone(x)">{{ gasText(x) }}</pj-tag></td>
                    </tr>
                  }
                </tbody>
              }
            </table>
            @if (!u.loading() && !u.rows().length) { <pj-empty-state icon="ri-truck-line" [heading]="u.narrowed() ? 'No food truck matches' : 'No food trucks or markets yet'" /> }
            <pj-pagination [loading]="u.loading()" [total]="u.total()" [skip]="u.skip()" [limit]="u.limit()" one="food truck or market" many="food trucks and markets"
              (skipChange)="u.setSkip($event)" (limitChange)="u.setLimit($event)" />
          </div>
        </section>
      </div>

      <aside class="trl-record-side">
        <section class="trl-card trl-next" aria-labelledby="trl-tvc-h">
          <h2 id="trl-tvc-h" class="trl-h">Town Vending Committee</h2>
          <dl class="pj-summary">
            <div class="pj-summary-row"><dt>Members, chaired by the {{ summary().committee.chair || 'Commissioner' }}</dt><dd>{{ summary().committee.members }}</dd></div>
            <div class="pj-summary-row"><dt>Elected by vendors</dt><dd>{{ summary().committee.vendorMembers }}, {{ summary().committee.vendorWomen }} women</dd></div>
            @if (summary().committee.nextMeeting) { <div class="pj-summary-row"><dt>Next meeting</dt><dd>{{ date(summary().committee.nextMeeting) }}</dd></div> }
            @if (summary().committee.lastAudit) { <div class="pj-summary-row"><dt>Last social audit</dt><dd>{{ date(summary().committee.lastAudit) }}</dd></div> }
            @if (summary().committee.nextAudit) { <div class="pj-summary-row"><dt>Next social audit due</dt><dd>{{ date(summary().committee.nextAudit) }}</dd></div> }
          </dl>
        </section>
        <section class="trl-card" aria-labelledby="trl-tvcd-h">
          <h2 id="trl-tvcd-h" class="trl-h">What the committee decided</h2>
          <ol class="trl-timeline">
            @for (d of decisions(); track d.refNo) {
              <li [class.warn]="d.kind === 'ZONE' || d.kind === 'RELOCATION'"><time [attr.datetime]="d.on">{{ date(d.on) }}</time>{{ d.text }}</li>
            } @empty { <li>No decisions recorded yet.</li> }
          </ol>
        </section>
      </aside>
    </div>
    <app-trl-vendor [open]="!!openNo()" [vendorNo]="openNo()" [tenantId]="access().tenantId" [permissions]="access().permissions" (closed)="openNo.set('')"
      (changed)="vendors.load(); changed.emit()" />
    <app-trl-unit [open]="!!unit()" [unit]="unit()" [permissions]="access().permissions" (closed)="unit.set(null)" (changed)="units.load(); changed.emit()" />
  `,
})
export class TrlVendPeopleComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  readonly summary = input.required<TrlVendingSummary>();
  readonly changed = output<void>();
  private trl = inject(TrlService);
  readonly views = VIEWS;
  readonly view = signal<string>('CERTIFIED');
  readonly openNo = signal('');
  readonly unit = signal<TrlMobileUnit | null>(null);
  readonly zones = signal<TrlZone[]>([]);
  readonly decisions = signal<{ refNo: string; on: string; kind: string; text: string }[]>([]);
  readonly date = dateText;
  readonly n = (v: number) => (v ?? 0).toLocaleString('en-IN');
  private zoneLabels: Record<string, string> = {};
  readonly vendors = new PjRegister<TrlVendorRow, { zone: string }>(
    (q) => this.trl.get<PjPage<TrlVendorRow>>('/vending/vendors', { ...q, status: this.view() }), { zone: '' }, { zone: (v) => this.zoneLabels[v] || v },
  );
  readonly units = new PjRegister<TrlMobileUnit>((q) => this.trl.get<PjPage<TrlMobileUnit>>('/vending/units', q), {});
  readonly noun = computed(() => (VIEWS.find((v) => v.key === this.view())?.noun ?? VIEWS[3].noun) as readonly [string, string]);
  readonly surveySpoken = computed(() => {
    const s = this.summary();
    return `${s.certified} certified, ${s.waiting} waiting for a spot, ${s.notEligible} not eligible`;
  });

  ngOnInit(): void {
    this.vendors.load();
    this.units.load();
    this.trl.get<PjPage<TrlZone>>('/vending/zones', { limit: 100 }).subscribe({
      next: (p) => {
        this.zones.set(p.items);
        this.zoneLabels = Object.fromEntries(p.items.map((z) => [z.code, z.name]));
      },
    });
    this.trl.get<PjPage<{ refNo: string; on: string; kind: string; text: string }>>('/vending/decisions', { limit: 6 }).subscribe({ next: (p) => this.decisions.set(p.items) });
  }

  setView(key: string): void {
    this.view.set(key);
    this.vendors.skip.set(0);
    this.vendors.reload();
  }

  tone(v: TrlVendorRow): PjTone {
    return ({ CERTIFIED: 'done', WAITING: 'pending', NOT_ELIGIBLE: 'neutral', CANCELLED: 'problem' } as Record<string, PjTone>)[v.status];
  }

  gasTone(x: TrlMobileUnit): PjTone {
    return ({ OK: 'done', DUE: 'pending', OVERDUE: 'problem', FAILED: 'problem' } as Record<string, PjTone>)[x.gasState];
  }

  gasText(x: TrlMobileUnit): string {
    if (x.gasState === 'FAILED') return `Failed ${dateText(x.gasCheckedOn)}`;
    if (x.gasState === 'OK') return `Checked ${dateText(x.gasCheckedOn)}`;
    return `${x.gasState === 'OVERDUE' ? 'Was due' : 'Due'} ${dateText(x.gasDue)}`;
  }
}
