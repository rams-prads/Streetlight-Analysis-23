import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { UchMoney, UchOptions } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { WorkRegisterComponent, refusalText } from '../../../shared/register';
import { allRows } from '../../../shared/register/register-export';
import { moneyShort, plural } from '../../../shared/format/pj-format';
import { FigureComponent, PjPage, SidePanelComponent, TagComponent } from '../../../shared/ui';
import { ShapeBeside, ShapeMapComponent } from '../../../shared/ui/shape-map.component';
import { UchBayLabelsComponent } from '../parts/uch-bay-labels.component';
import { UchCityMapComponent, UchMark } from '../parts/uch-city-map.component';
import { UchHistoryComponent, UchPapersComponent, UchPhotoComponent, UchStoryComponent } from '../parts/uch-parts';
import { UchToolsComponent } from '../parts/uch-tools.component';
import { printArea } from '../../property-tax/ptx-utils';
import { UCH_STORIES, UchList, uchSpec } from '../uch-registers';
import { can, num, rupees, stateTag } from '../uch-utils';

/**
 * Any list of the module: its search, buttons and forms come from {@link uchSpec}. Under a record's facts are its place or route
 * on the map with whatever is in the way, each department's answer, its photo, its papers and what happened to it.
 */
@Component({
  selector: 'app-uch-list',
  standalone: true,
  imports: [FigureComponent, UchCityMapComponent, WorkRegisterComponent, ShapeMapComponent, SidePanelComponent, TagComponent, UchBayLabelsComponent, UchHistoryComponent, UchStoryComponent, UchPapersComponent, UchPhotoComponent, UchToolsComponent],
  template: `
    <app-uch-tools #tools [o]="o()" (changed)="reload()" (navigate)="navigate.emit($event)" />
    <ng-template #more let-x>
      @if (x.nocs?.length) {
        <section class="uch-more"><h3>Departments asked</h3><ul class="uch-nocs">@for (n of x.nocs; track n.code) { <li><span>{{ n.name }}@if (n.no || n.note) { <small>{{ n.no || n.note }}</small> }</span><pj-tag [tone]="tag(n).tone">{{ tag(n).text }}</pj-tag></li> }</ul></section>
      }
      @if (x.clashes?.length) { <section class="uch-more"><h3>In the way</h3><ul class="uch-clashes">@for (c of x.clashes; track $index) { <li [class.serious]="c.serious">{{ c.text }}</li> }</ul></section> }
      @if (x.geometry) { <pj-shape-map [shape]="x.geometry" [beside]="beside(x)" [label]="'Map of ' + (x.place || x.name)" /> }
      @if (x.orders?.length) { <section class="uch-more"><h3>Work this needs</h3><ul class="uch-nocs">@for (w of x.orders; track w.orderNo) { <li><span>{{ w.work }}<small>{{ w.departmentText }}</small></span><pj-tag [tone]="tag(w).tone">{{ tag(w).text }}</pj-tag></li> }</ul></section> }
      @if (x.photoRef) { <app-uch-photo [ref]="x.photoRef" alt="Photo taken there" /> }
      @if (x.papers?.length) { <section class="uch-more"><h3>Papers and photos</h3><app-uch-papers [papers]="x.papers" /></section> }
      @if (x.history?.length) { <section class="uch-more"><h3>What happened</h3><app-uch-history [rows]="x.history" /></section> }
      @else if (stories.has(kind())) { <app-uch-story [kind]="kind()" [no]="spec().id(x)" /> }
    </ng-template>
    <ng-template #map let-rows>
      <app-uch-city-map [marks]="marks(rows)" [label]="'Map of ' + spec().many" height="min(62vh, 560px)" (go)="show($event, rows)" />
      <ul class="uch-key"><li><i class="parking"></i>Bays taken now</li><li><i class="full"></i>Nearly full</li></ul>
    </ng-template>
    @if (kind() === 'accounts') {
      <div class="pj-figures uch-figures">
        <pj-figure label="Accounts in use" [value]="sums() ? count(sums().OWES + sums().CLEAR) : '–'" [context]="sums() ? sums().CLOSED ? count(sums().CLOSED) + ' closed' : 'None closed' : ' '" />
        <pj-figure label="Owed in total" [value]="sums() ? short(owedInAll()) : '–'" [exact]="sums() ? rupees(owedInAll()) : ''" [context]="sums() ? plural(sums().OWES, 'account') + ' owe' : ' '" />
        <pj-figure label="Overdue" [value]="late() ? short(late()!.owedInAll) : '–'" [exact]="late() ? rupees(late()!.owedInAll) : ''" [context]="late() ? plural(late()!.total, 'account') + ' past the last day to pay' : ' '" />
      </div>
    }
    <pj-work-register [spec]="spec()" [api]="api" [more]="more" [mapView]="kind() === 'parking' ? map : null" (saved)="saved.emit($event)" />
    <pj-side-panel [open]="labelling()" heading="QR labels for parking places" (closed)="labelling.set(false)">
      <p>Print these and fix one at each place. A driver scans it with a phone, and that place opens to pay for.</p>
      <app-uch-bay-labels [places]="labels()" />
      <div pjPanelFoot class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="print()">Print {{ labels().length === 1 ? 'the label' : labels().length + ' labels' }}</button><button type="button" class="pj-btn pj-btn-secondary" (click)="labelling.set(false)">Close</button></div>
    </pj-side-panel>
    @if (labelling()) { <div class="ptx-print-area uch-print-only"><app-uch-bay-labels [places]="labels()" /></div> }
  `,
})
export class UchListComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly kind = input.required<UchList>();
  readonly navigate = output<string>();
  readonly saved = output<any>();
  readonly api = inject(UchService);
  private tools = viewChild.required(UchToolsComponent);
  private register = viewChild.required(WorkRegisterComponent);
  readonly spec = computed(() => uchSpec(this.kind(), this.o(), this.api, {
    pay: (type, no) => this.tools().pay(type, no), paper: (kind, no) => this.tools().paper(kind, no), go: (key) => this.navigate.emit(key), labels: (places) => this.openLabels(places),
  }));
  readonly stories = UCH_STORIES;
  readonly labels = signal<{ code: string; name: string }[]>([]);
  readonly labelling = signal(false);

  readonly rupees = rupees;
  readonly plural = plural;
  readonly short = (v: UchMoney) => moneyShort(num(v));
  readonly count = (n: number) => n.toLocaleString('en-IN');
  readonly late = signal<{ total: number; owedInAll: UchMoney } | null>(null);
  readonly sums = computed(() => this.register().page()?.standings);
  readonly owedInAll = computed<UchMoney>(() => this.register().page()?.owedInAll ?? 0);

  ngOnInit(): void {
    if (this.kind() === 'accounts' && can(this.o(), 'bills.view')) this.api.get<any>('/overdue', { limit: 1 }).subscribe({ next: (p) => this.late.set(p), error: () => {} });
  }

  marks(rows: any[]): UchMark[] {
    return rows.map((p) => {
      const city = p.runBy === 'CITY';
      return { id: p.code, kind: 'parking', lat: p.latitude, lng: p.longitude, geometry: p.geometry, title: p.name, go: p.code, short: city ? `${p.insideAll}/${p.allBays}` : undefined, full: city && p.insideAll >= p.allBays * 0.9,
        text: `${city ? `${p.insideAll} of ${p.allBays} bays taken` : `${p.allBays} bays, counted by the contractor`}. ${p.zoneName}` };
    });
  }

  show(code: string, rows: any[]): void {
    const x = rows.find((p) => p.code === code);
    if (x) this.register().open(x);
  }

  /** One place's label, or one for every place in use that the city runs: a contractor takes the money at the gate. */
  openLabels(places?: { code: string; name: string }[]): void {
    const show = (list: { code: string; name: string }[]) => { this.labels.set(list); this.labelling.set(true); };
    if (places) return show(places);
    allRows((p) => this.api.get<PjPage<any>>('/parking/places', { ...p, runBy: 'CITY' })).subscribe({ next: (all) => show(all.filter((x) => x.isActive)), error: (e) => this.register().say(refusalText(e), 'error') });
  }

  print(): void {
    printArea();
  }

  reload(): void {
    this.register().list.load();
  }

  tag(x: { state: string; stateText: string; late?: boolean }) {
    return stateTag(x.state === 'WAITING' ? 'WAITING' : x.state, x.stateText, !!x.late);
  }

  beside(x: any): ShapeBeside[] {
    return (x.clashes || []).filter((c: any) => c.latitude != null).map((c: any) => ({ geometry: { type: 'Point', coordinates: [c.longitude, c.latitude] }, problem: c.serious }));
  }
}
