import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { WaterAccess } from '../../../../core/models/water.model';
import { AssetKind, WaterNetworkMap } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { PJ_UI, PjSummaryRow } from '../../../../shared/ui';
import { dateText } from '../../call-utils';
import { ASSET_LOOK, assetTag, FAULT_WORDS, faultTag, isLine, wardOf } from '../../network-utils';
import { MapPick, WaterNetMapComponent } from '../../parts/water-net-map.component';

/** The network on the map, with a key that is also the switch for each layer, and what was clicked beside it (SRS WTR-FR-001, 023). */
@Component({
  selector: 'app-water-network-map',
  standalone: true,
  imports: [...PJ_UI, IconComponent, WaterNetMapComponent],
  template: `
    @if (failed()) { <pj-error-state heading="We could not load the network" (retry)="load()" /> } @else {
      <div class="wtr-map-page">
        <app-water-net-map [data]="data()" [hidden]="hidden()" [selected]="picked()" (picked)="picked.set($event)" />
        <aside class="wtr-map-side" aria-label="Map key">
          @if (picked(); as p) {
            <section class="ptx-home-panel wtr-section" aria-live="polite">
              <div class="wtr-section-head"><h2 class="wtr-block-title">{{ heading() }}</h2><button type="button" class="pj-btn pj-btn-tertiary pj-btn-icon" (click)="picked.set(null)" aria-label="Close"><app-icon name="ri-close-line" [size]="20"></app-icon></button></div>
              <pj-summary-list [rows]="facts()" />
              @if (go(); as g) { <button type="button" class="pj-btn pj-btn-secondary" (click)="open(g.path)">{{ g.text }}</button> }
            </section>
          }
          <section class="ptx-home-panel wtr-section">
            <h2 class="wtr-block-title">Show on the map</h2>
            <ul class="wtr-key">
              @for (k of key(); track k.id) {
                <li><label class="pj-choice"><input type="checkbox" [checked]="!hidden().has(k.id)" (change)="flip(k.id)" /><span class="wtr-key-row"><i [class]="'wtr-key-mark ' + k.shape" [style.--mark]="'var(' + k.token + ')'" aria-hidden="true">{{ k.letter }}</i>{{ k.text }}<b>{{ k.count }}</b></span></label></li>
              }
            </ul>
            <p class="ptx-muted">A hollow red mark does not work.</p>
          </section>
        </aside>
      </div>
    }
  `,
})
export class WaterNetworkMapComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  private router = inject(Router);
  readonly data = signal<WaterNetworkMap | null>(null);
  readonly failed = signal(false);
  readonly hidden = signal<ReadonlySet<string>>(new Set());
  readonly picked = signal<MapPick | null>(null);

  readonly key = computed(() => {
    const d = this.data();
    const count = (k: string) => (d?.assets || []).filter((a) => a.kind === k && a.status !== 'RETIRED').length;
    const names: Record<AssetKind, string> = { PIPE: 'Pipes', VALVE: 'Valves', BULK_METER: 'Bulk meters', SAMPLING_POINT: 'Sampling points', HYDRANT: 'Fire hydrants', RESERVOIR: 'Reservoirs', FILLING_POINT: 'Tanker filling points', PLANT: 'Treatment plants', SEWER_LINE: 'Sewer lines', MANHOLE: 'Manholes' };
    return [
      { id: 'AREAS', text: 'Zones and DMAs', letter: '', shape: 'area', token: '--pj-water', count: d?.areas.length || 0 },
      ...(Object.keys(names) as AssetKind[]).map((k) => ({ id: k, text: names[k], letter: ASSET_LOOK[k].letter, shape: isLine(k) ? 'line' : 'dot', token: ASSET_LOOK[k].token, count: count(k) })).filter((k) => k.count),
      { id: 'FAULTS', text: 'Open leaks and bursts', letter: '!', shape: 'square', token: '--pj-problem-ink', count: d?.faults.length || 0 },
    ];
  });

  private readonly asset = computed(() => (this.picked()?.what === 'asset' ? this.data()?.assets.find((a) => a.assetNo === this.picked()!.id) : undefined));
  private readonly fault = computed(() => (this.picked()?.what === 'fault' ? this.data()?.faults.find((f) => f.faultNo === this.picked()!.id) : undefined));
  private readonly area = computed(() => (this.picked()?.what === 'area' ? this.data()?.areas.find((a) => a.id === this.picked()!.id) : undefined));

  readonly heading = computed(() => this.asset()?.name || this.area()?.name || (this.fault() ? FAULT_WORDS[this.fault()!.kind] : ''));
  readonly facts = computed<PjSummaryRow[]>(() => {
    const a = this.asset();
    const f = this.fault();
    const z = this.area();
    if (a) return [{ label: 'What', value: a.kindEn }, { label: 'State', value: assetTag(a.status).text + (a.statusNote && a.status !== 'WORKING' ? `: ${a.statusNote}` : '') }, { label: 'DMA', value: a.dma?.name || 'None' }, ...(a.sizeMm ? [{ label: 'Size', value: `${a.sizeMm} mm` }] : []), { label: 'Last checked', value: a.checkedOn ? dateText(a.checkedOn) : 'Never' }];
    if (f) return [{ label: 'State', value: faultTag(f).text }, { label: 'Where', value: f.address || wardOf(f) }, { label: 'Pipe', value: f.pipe?.name || 'None near it' }, { label: 'Repair by', value: f.dueAt ? dateText(f.dueAt) : '–' }];
    if (z) return [{ label: 'Kind', value: z.kind === 'DMA' ? 'DMA' : 'Pressure zone' }, { label: 'Connections', value: String(z.connections) }, { label: 'Bulk meters', value: String(z.bulkMeters) }, { label: 'Outline', value: z.isApproximate ? 'Approximate' : 'Surveyed' }];
    return [];
  });
  readonly go = computed(() => (this.fault() && this.access.permissions.includes('losses.view') ? { path: 'losses/faults', text: 'Open leaks and bursts' } : null));

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.water.get<WaterNetworkMap>('/network/map').subscribe({ next: (d) => this.data.set(d), error: () => this.failed.set(true) });
  }

  flip(id: string): void {
    this.hidden.update((h) => { const n = new Set(h); if (!n.delete(id)) n.add(id); return n; });
  }

  open(path: string): void {
    this.router.navigate(['/modules/wtr', ...path.split('/')]);
  }
}
