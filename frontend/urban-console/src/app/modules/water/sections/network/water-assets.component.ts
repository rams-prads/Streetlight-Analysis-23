import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { WaterAsset, WaterAssetKind } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { MiniMapComponent, PJ_UI, PjSummaryRow } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { dateText, plural } from '../../call-utils';
import { WaterAssetFormComponent } from '../../dialogs/network/water-asset-form.component';
import { WaterAssetStatusComponent } from '../../dialogs/network/water-asset-status.component';
import { WaterNetworkImportComponent } from '../../dialogs/network/water-network-import.component';
import { assetTag, wardOf } from '../../network-utils';

/** Everything on the water network, with where it is and whether it works (SRS WTR-FR-001, 034). */
@Component({
  selector: 'app-water-assets',
  standalone: true,
  imports: [...PJ_UI, IconComponent, MiniMapComponent, PtxOutcomeComponent, WaterAssetFormComponent, WaterAssetStatusComponent, WaterNetworkImportComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <div class="wtr-kinds" role="group" aria-label="What to show">
      <button type="button" [attr.aria-pressed]="!r.filters().kind" (click)="r.setFilter('kind', '')">All</button>
      @for (k of kinds(); track k.kind) { <button type="button" [attr.aria-pressed]="r.filters().kind === k.kind" (click)="r.setFilter('kind', k.kind)">{{ many(k) }} <b>{{ k.count }}</b>@if (k.notWorking) { <span class="wtr-late">{{ k.notWorking }} not working</span> }</button> }
    </div>
    <section class="ptx-register" aria-label="Pipes and equipment">
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search the network" placeholder="Name, number or material" [(query)]="r.search" (search)="r.reload()" [filters]="r.chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="refresh()" />
        @if (can('network.manage')) {
          <button type="button" class="pj-btn pj-btn-secondary" (click)="importing.set(true)"><app-icon name="ri-upload-2-line" [size]="18"></app-icon> Load a file</button>
          <button type="button" class="pj-btn pj-btn-main" (click)="edit(null)"><app-icon name="ri-add-line" [size]="18"></app-icon> Add</button>
        }
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel">
          <pj-field label="State"><select class="pj-input" (change)="r.setFilter('status', $any($event.target).value)">@for (o of states; track o.value) { <option [value]="o.value" [selected]="r.filters().status === o.value">{{ o.label }}</option> }</select></pj-field>
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) { <pj-error-state heading="We could not load the network" (retry)="refresh()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Pipes and equipment, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Name</th><th scope="col" class="pj-col-md">DMA and zone</th><th scope="col" class="pj-col-lg">Details</th><th scope="col" class="pj-col-md">Last checked</th><th scope="col">State</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="8" [columns]="5" [hideFrom]="{ md: [1, 3], lg: [2] }"></tbody> } @else {
              <tbody>
                @for (a of r.rows(); track a.assetNo) {
                  <tr class="pj-row" [class.selected]="r.panelOpen() && r.panelRow()?.assetNo === a.assetNo">
                    <td><button type="button" class="pj-row-link" (click)="r.open(a)">{{ a.name }}</button><span class="pj-cell-sub">{{ a.assetNo }}</span><span class="ptx-cell-note">{{ a.kindEn }}</span></td>
                    <td class="pj-col-md">{{ a.dma?.name || 'In no DMA' }}<span class="ptx-cell-note">{{ a.pressureZone?.name || '' }}</span></td>
                    <td class="pj-col-lg">{{ detail(a) || '–' }}</td>
                    <td class="pj-col-md">{{ a.checkedOn ? dateText(a.checkedOn) : 'Never' }}</td>
                    <td><pj-tag [tone]="tag(a.status).tone">{{ tag(a.status).text }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-node-tree" [heading]="r.narrowed() ? 'Nothing matches' : 'The network is empty'" text="Add items one by one, or load the city’s surveyed network from a GeoJSON file." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="item" many="items" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <pj-side-panel [open]="r.panelOpen()" [heading]="r.panelRow()?.name || ''" (closed)="r.closePanel()">
      @if (r.panelRow(); as a) { <pj-tag pjPanelTag [tone]="tag(a.status).tone">{{ tag(a.status).text }}</pj-tag> }
      @if (r.panelRow(); as a) {
        <pj-summary-list [rows]="facts()" />
        @if (r.panelOpen()) { <pj-mini-map [lat]="a.latitude" [lng]="a.longitude" [label]="'Map of ' + a.name" /> }
      }
      <div pjPanelFoot class="pj-btn-row">
        @if (can('network.check') && r.panelRow()?.status !== 'RETIRED') { <button type="button" class="pj-btn pj-btn-main" (click)="check()">Record a check</button> }
        @if (can('network.manage')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="edit(r.panelRow())">Change it</button> }
      </div>
    </pj-side-panel>
    @if (editing(); as e) { <app-water-asset-form [kinds]="kinds()" [asset]="e.asset" [startKind]="r.filters().kind" (closed)="saved($event)" /> }
    @if (checking(); as a) { <app-water-asset-status [asset]="a" [canRetire]="can('network.manage')" (closed)="checked($event)" /> }
    @if (importing()) { <app-water-network-import [kinds]="kinds()" (closed)="importing.set(false); $event && refresh()" /> }
  `,
})
export class WaterAssetsComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly dateText = dateText;
  readonly tag = assetTag;
  readonly states = [{ value: '', label: 'Any' }, { value: 'WORKING', label: 'Working' }, { value: 'NOT_WORKING', label: 'Not working' }, { value: 'RETIRED', label: 'Taken out' }];
  readonly notice = signal<PtxOutcome | null>(null);
  readonly kinds = signal<WaterAssetKind[]>([]);
  readonly editing = signal<{ asset: WaterAsset | null } | null>(null);
  readonly checking = signal<WaterAsset | null>(null);
  readonly importing = signal(false);
  readonly list = new PtxRegister<WaterAsset, { kind: string; status: string }>((q) => this.water.get<Page<WaterAsset>>('/network/assets', q), { kind: '', status: '' },
    { kind: (v) => this.kinds().find((k) => k.kind === v)?.nameEn || v, status: (v) => this.states.find((s) => s.value === v)?.label || v });

  readonly facts = computed<PjSummaryRow[]>(() => {
    const a = this.list.panelRow();
    if (!a) return [];
    const row = (label: string, value: string | number | null | undefined) => (value ? [{ label, value: String(value) }] : []);
    return [
      { label: 'Number', value: a.assetNo, mono: true }, { label: 'What', value: a.kindEn }, ...row('Problem', a.status === 'WORKING' ? '' : a.statusNote), { label: 'Ward', value: wardOf(a) }, { label: 'DMA', value: a.dma?.name || 'None' },
      ...row('Pressure zone', a.pressureZone?.name), ...row('Measures into', a.intoArea?.name), ...row('Water comes from', a.fromArea?.name), ...row('Size', a.sizeMm && `${a.sizeMm} mm`), ...row('Material', a.material),
      ...row('Length', a.lengthM && `${Math.round(a.lengthM).toLocaleString('en-IN')} m`), ...row('Year', a.laidYear), ...row('Sample every', a.sampleEveryDays && plural(a.sampleEveryDays, 'day')),
      { label: 'Last checked', value: a.checkedOn ? `${dateText(a.checkedOn)}${a.checkedBy ? ` by ${a.checkedBy}` : ''}` : 'Never' },
    ];
  });

  ngOnInit(): void {
    this.refresh();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  many(k: WaterAssetKind): string {
    return k.nameEn.endsWith('s') ? k.nameEn : `${k.nameEn}s`;
  }

  detail(a: WaterAsset): string {
    const parts = [a.sizeMm ? `${a.sizeMm} mm` : '', a.material || '', a.lengthM ? `${Math.round(a.lengthM).toLocaleString('en-IN')} m` : '', a.intoArea ? `into ${a.intoArea.name}` : '', a.sampleEveryDays ? `sample every ${plural(a.sampleEveryDays, 'day')}` : '',
      a.laidYear ? `${a.laidYear}` : ''];
    return parts.filter(Boolean).join(', ');
  }

  refresh(): void {
    this.list.load();
    this.water.get<WaterAssetKind[]>('/network/kinds').subscribe({ next: (k) => this.kinds.set(k), error: () => this.notice.set({ tone: 'error', text: 'The kinds of equipment could not be loaded. Reload the page.' }) });
  }

  edit(asset: WaterAsset | null): void {
    this.list.closePanel();
    this.editing.set({ asset });
  }

  check(): void {
    this.list.closePanel();
    this.checking.set(this.list.panelRow());
  }

  saved(a: WaterAsset | null): void {
    this.editing.set(null);
    if (!a) return;
    this.notice.set({ tone: 'ok', text: `${a.name} (${a.assetNo}) is saved${a.dma ? ` in ${a.dma.name}` : ''}.` });
    this.refresh();
  }

  checked(a: WaterAsset | null): void {
    this.checking.set(null);
    if (!a) return;
    this.notice.set({ tone: 'ok', text: `The check of ${a.name} is saved: ${assetTag(a.status).text.toLowerCase()}.` });
    this.refresh();
  }
}
