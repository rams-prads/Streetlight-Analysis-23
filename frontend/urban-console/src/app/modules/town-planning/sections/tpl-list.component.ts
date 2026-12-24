import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { TplOptions } from '../../../core/models/tpl.model';
import { TplService } from '../../../core/services/tpl.service';
import { WorkRegisterComponent } from '../../../shared/register';
import { UchHistoryComponent, UchPapersComponent } from '../../user-charges/parts/uch-parts';
import { TplLoadComponent } from '../parts/tpl-load.component';
import { TplMapComponent } from '../parts/tpl-map.component';
import { TplToolsComponent } from '../parts/tpl-tools.component';
import { TplAreaKind, TplList, tplSpec } from '../tpl-registers';

/** Any list of the module: its search, buttons and forms come from {@link tplSpec}. A record that lies on the ground shows on the planning map, among what is around it. */
@Component({
  selector: 'app-tpl-list',
  standalone: true,
  imports: [TplLoadComponent, TplMapComponent, TplToolsComponent, UchHistoryComponent, UchPapersComponent, WorkRegisterComponent],
  template: `
    <app-tpl-tools #tools [o]="o()" (changed)="reload()" (navigate)="navigate.emit($event)" />
    <ng-template #more let-x>
      @if (x.geometry) { <div class="uch-more"><app-tpl-map [marked]="[mark(x)]" [browse]="true" [start]="{ landUse: false, areas: kind() === 'areas', roads: true }" [label]="'Map of ' + spec().title(x)" height="300px" /></div> }
      @if (x.papers?.length) { <section class="uch-more"><h3>Papers</h3><app-uch-papers [papers]="x.papers" /></section> }
      @if (x.earlier?.length) { <section class="uch-more"><h3>Before this</h3><app-uch-history [rows]="earlier(x)" /></section> }
      @if (x.history?.length) { <section class="uch-more"><h3>What happened</h3><app-uch-history [rows]="x.history" /></section> }
    </ng-template>
    <ng-template #map><app-tpl-map [browse]="true" [start]="layers()" [label]="'Map of ' + spec().many" height="min(68vh, 620px)" /></ng-template>
    <pj-work-register [spec]="spec()" [api]="api" [more]="more" [mapView]="onGround() ? map : null" />
    <app-tpl-load #load what="areas" [kinds]="kinds()" (loaded)="reload()" />
  `,
})
export class TplListComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly kind = input.required<TplList>();
  readonly navigate = output<string>();
  readonly api = inject(TplService);
  private tools = viewChild.required(TplToolsComponent);
  private load = viewChild.required(TplLoadComponent);
  private register = viewChild.required(WorkRegisterComponent);
  readonly kinds = signal<TplAreaKind[]>([]);
  readonly spec = computed(() => {
    const kinds = this.kinds();
    return tplSpec(this.kind(), this.o(), { pay: (no) => this.tools().pay(no), paper: (kind, no) => this.tools().paper(kind, no), go: (key) => this.navigate.emit(key), areaKinds: () => kinds, loadFile: () => this.load().show() });
  });
  readonly onGround = computed(() => ['areas', 'roads'].includes(this.kind()));
  readonly layers = computed(() => ({ landUse: false, roads: this.kind() === 'roads', areas: this.kind() === 'areas' }));

  ngOnInit(): void {
    if (this.kind() === 'areas') this.api.get<TplAreaKind[]>('/area-kinds').subscribe({ next: (k) => this.kinds.set(k), error: () => undefined });
  }

  mark(x: any) {
    return { ...x, id: x.areaNo || x.id };
  }

  earlier(x: any) {
    return x.earlier.map((e: any) => ({ text: e.reason || e.name, at: e.validFrom || e.validTo }));
  }

  reload(): void {
    this.register().list.load();
  }
}
