import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { TplOptions, TplShape } from '../../../core/models/tpl.model';
import { TplService } from '../../../core/services/tpl.service';
import { WorkRegisterComponent } from '../../../shared/register';
import { allRows } from '../../../shared/register/register-export';
import { UchHistoryComponent, UchPapersComponent } from '../../user-charges/parts/uch-parts';
import { TplLoadComponent } from '../parts/tpl-load.component';
import { TplLrsListComponent } from '../parts/tpl-lrs-list.component';
import { TplMapComponent } from '../parts/tpl-map.component';
import { TplToolsComponent } from '../parts/tpl-tools.component';
import { TplAreaKind, TplList, tplSpec } from '../tpl-registers';

/** Any list of the module: its search, buttons and forms come from {@link tplSpec}. A record that lies on the ground shows on the planning map, among what is around it. */
@Component({
  selector: 'app-tpl-list',
  standalone: true,
  imports: [TplLoadComponent, TplLrsListComponent, TplMapComponent, TplToolsComponent, UchHistoryComponent, UchPapersComponent, WorkRegisterComponent],
  template: `
    <app-tpl-tools #tools [o]="o()" (changed)="reload()" (navigate)="navigate.emit($event)" />
    <ng-template #more let-x>
      @if (x.geometry) { <div class="uch-more"><app-tpl-map [marked]="marks(x)" [browse]="true" [start]="{ landUse: false, areas: kind() === 'areas', roads: true }" [label]="'Map of ' + spec().title(x)" height="300px" /></div> }
      @if (x.toNumber?.length) { <section class="uch-more"><h3>Numbers these doors will get</h3><ul class="uch-lines">@for (d of x.toNumber; track d.upin) { <li><div><b>{{ d.doorNo }}</b><small>{{ d.upin }}@if (d.oldDoorNo) {, was {{ d.oldDoorNo }}}</small></div><span>{{ d.side === 'LEFT' ? 'Left' : 'Right' }}</span></li> }</ul></section> }
      @if (x.numbered?.length) { <section class="uch-more"><h3>Doors numbered</h3><ul class="uch-lines">@for (d of x.numbered; track d.upin) { <li><div><b>{{ d.doorNo }}</b><small>{{ d.upin }}@if (d.oldDoorNo) {, was {{ d.oldDoorNo }}}</small></div><span>{{ d.side === 'LEFT' ? 'Left' : 'Right' }}</span></li> }</ul></section> }
      @if (x.papers?.length) { <section class="uch-more"><h3>Papers</h3><app-uch-papers [papers]="x.papers" /></section> }
      @if (x.earlier?.length) { <section class="uch-more"><h3>Before this</h3><app-uch-history [rows]="earlier(x)" /></section> }
      @if (x.history?.length) { <section class="uch-more"><h3>What happened</h3><app-uch-history [rows]="x.history" /></section> }
    </ng-template>
    <ng-template #map let-rows><app-tpl-map [browse]="true" [marked]="points(rows)" [start]="layers()" (chosen)="pick($event, rows)" [label]="'Map of ' + spec().many" height="min(68vh, 620px)" /></ng-template>
    <pj-work-register [spec]="spec()" [api]="api" [more]="more" [mapView]="onGround() ? map : null" />
    <app-tpl-load #load what="areas" [kinds]="kinds()" (loaded)="reload()" />
    <app-tpl-lrs-list #lrs (loaded)="reload()" />
  `,
})
export class TplListComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly kind = input.required<TplList>();
  readonly navigate = output<string>();
  readonly api = inject(TplService);
  private tools = viewChild.required(TplToolsComponent);
  private load = viewChild.required(TplLoadComponent);
  private lrs = viewChild.required(TplLrsListComponent);
  private register = viewChild.required(WorkRegisterComponent);
  readonly kinds = signal<TplAreaKind[]>([]);
  readonly spec = computed(() => {
    const kinds = this.kinds();
    return tplSpec(this.kind(), this.o(), { pay: (no) => this.tools().pay(no), paper: (kind, no) => this.tools().paper(kind, no), go: (key) => this.navigate.emit(key), areaKinds: () => kinds, loadFile: () => this.load().show(), loadList: () => this.lrs().show(),
      roads: () => allRows((p) => this.api.get<any>('/plan-pieces', { layer: 'ROAD', ...p })) });
  });
  readonly onGround = computed(() => ['areas', 'roads', 'sites', 'layouts'].includes(this.kind()));
  readonly layers = computed(() => ({ landUse: false, roads: this.kind() === 'roads', areas: this.kind() === 'areas' }));

  ngOnInit(): void {
    if (this.kind() === 'areas') this.api.get<TplAreaKind[]>('/area-kinds').subscribe({ next: (k) => this.kinds.set(k), error: () => undefined });
  }

  /** What the record is on the map: its own shape, and the doors of a street. */
  marks(x: any): TplShape[] {
    const doors = [...(x.toNumber || []), ...(x.numbered || [])].filter((d: any) => d.latitude != null);
    return [{ ...x, id: x.areaNo || x.streetNo || x.id, label: x.streetNo ? x.name : x.label }, ...doors.map((d: any) => ({ id: d.upin, label: `${d.doorNo}, ${d.upin}`, geometry: { type: 'Point', coordinates: [d.longitude, d.latitude] } }))];
  }

  /** A list of places, not of shapes the plan already draws. */
  points(rows: any[]): TplShape[] {
    if (!['sites', 'layouts'].includes(this.kind())) return [];
    return rows.filter((x) => x.latitude != null).map((x) => ({ id: this.spec().id(x), label: `${this.spec().title(x)}: ${this.spec().tag(x).text}`, geometry: { type: 'Point', coordinates: [x.longitude, x.latitude] } }));
  }

  pick(id: string, rows: any[]): void {
    const row = rows.find((x) => this.spec().id(x) === id);
    if (row) this.register().open(row);
  }

  earlier(x: any) {
    return x.earlier.map((e: any) => ({ text: e.reason || e.name, at: e.validFrom || e.validTo }));
  }

  reload(): void {
    this.register().list.load();
  }
}
