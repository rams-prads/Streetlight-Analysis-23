import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { TrlAccess, TrlVendingSummary } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { ErrorStateComponent, SkeletonComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';
import { TrlVendCommitteeComponent } from './trl-vend-committee.component';
import { TrlVendEnforceComponent } from './trl-vend-enforce.component';
import { TrlVendPeopleComponent } from './trl-vend-people.component';
import { TrlVendZonesComponent } from './trl-vend-zones.component';

type Tab = 'zones' | 'people' | 'committee' | 'enforce';
const TABS: { key: Tab; label: string }[] = [
  { key: 'zones', label: 'Zones and lottery' },
  { key: 'people', label: 'Vendors' },
  { key: 'committee', label: 'Committee and charter' },
  { key: 'enforce', label: 'Enforcement' },
];

/**
 * Street vending (TRL-T22 to T26): one sentence on how many vend and how many the Act allows, then four tabs: the zones the
 * Town Vending Committee set and the lottery for their spots; the vendors, food trucks and night markets; the committee,
 * its meetings, audits and charter; and enforcement in the street.
 */
@Component({
  selector: 'app-trl-vending',
  standalone: true,
  imports: [ErrorStateComponent, SkeletonComponent, TrlVendZonesComponent, TrlVendPeopleComponent, TrlVendCommitteeComponent, TrlVendEnforceComponent],
  template: `
    @if (failed()) {
      <pj-error-state heading="We could not load street vending" [todo]="failed()" (retry)="load()" />
    } @else if (s(); as k) {
      <p class="trl-answer">{{ answer() }}</p>
      <div class="trl-tabs" role="tablist" aria-label="Street vending" (keydown)="tabKey($event)">
        @for (t of tabs; track t.key) {
          <button type="button" role="tab" [id]="'trl-vtab-' + t.key" aria-controls="trl-vpanel" [attr.aria-selected]="tab() === t.key"
            [attr.tabindex]="tab() === t.key ? 0 : -1" (click)="tab.set(t.key)">{{ t.label }}
            @if (t.key === 'enforce' && (k.finesDue + k.goodsHeld)) { <span class="trl-quick-n">{{ k.finesDue + k.goodsHeld }}</span> }</button>
        }
      </div>
      <div id="trl-vpanel" role="tabpanel" [attr.aria-labelledby]="'trl-vtab-' + tab()">
        @switch (tab()) {
          @case ('zones') { <app-trl-vend-zones [access]="access()" [summary]="k" (changed)="load()" /> }
          @case ('people') { <app-trl-vend-people [access]="access()" [summary]="k" (changed)="load()" /> }
          @case ('committee') { <app-trl-vend-committee [access]="access()" [summary]="k" (changed)="load()" /> }
          @case ('enforce') { <app-trl-vend-enforce [access]="access()" [summary]="k" [start]="start" (changed)="load()" /> }
        }
      </div>
    } @else {
      <div class="trl-card" aria-busy="true"><pj-skeleton width="55%" height="28px" /><pj-skeleton shape="block" height="260px" /></div>
    }
  `,
})
export class TrlVendingComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  private trl = inject(TrlService);
  readonly tabs = TABS;
  readonly tab = signal<Tab>('zones');
  private route = inject(ActivatedRoute);
  /** The place the City Map hands over to record an action: ?record=1&lat=…&lng=…&vendor=… */
  start: { lat: number; lng: number; vendor: string } | null = null;
  readonly s = signal<TrlVendingSummary | null>(null);
  readonly failed = signal('');
  readonly n = (v: number) => (v ?? 0).toLocaleString('en-IN');

  readonly answer = computed(() => {
    const k = this.s()!;
    return `${this.n(k.certified)} certified vendors in ${this.n(k.spots)} spots across ${k.zones} zones set by the Town Vending Committee; ` +
      `${this.n(k.waiting)} wait for a spot. The Act plans for up to ${k.capPercent}% of the city's people: ${this.n(k.cap)} vendors.`;
  });

  ngOnInit(): void {
    const q = this.route.snapshot.queryParamMap;
    const lat = Number(q.get('lat')), lng = Number(q.get('lng'));
    if (q.get('record') && q.get('lat') && q.get('lng') && Number.isFinite(lat) && Number.isFinite(lng)) {
      this.start = { lat, lng, vendor: q.get('vendor') ?? '' };
      this.tab.set('enforce');
    }
    this.load();
  }

  load(): void {
    this.failed.set('');
    this.trl.get<TrlVendingSummary>('/vending/summary').subscribe({ next: (s) => this.s.set(s), error: (e) => this.failed.set(errorText(e)) });
  }

  tabKey(event: KeyboardEvent): void {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
    event.preventDefault();
    const i = TABS.findIndex((t) => t.key === this.tab());
    const next = TABS[(i + (event.key === 'ArrowRight' ? 1 : TABS.length - 1)) % TABS.length].key;
    this.tab.set(next);
    document.getElementById(`trl-vtab-${next}`)?.focus();
  }
}
