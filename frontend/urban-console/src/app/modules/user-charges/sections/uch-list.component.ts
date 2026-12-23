import { Component, computed, inject, input, output, viewChild } from '@angular/core';
import { UchOptions } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { WorkRegisterComponent } from '../../../shared/register';
import { TagComponent } from '../../../shared/ui';
import { ShapeBeside, ShapeMapComponent } from '../../../shared/ui/shape-map.component';
import { UchHistoryComponent, UchPapersComponent, UchPhotoComponent } from '../parts/uch-parts';
import { UchToolsComponent } from '../parts/uch-tools.component';
import { UchList, uchSpec } from '../uch-registers';
import { stateTag } from '../uch-utils';

/**
 * Any list of the module: its search, buttons and forms come from {@link uchSpec}. Under a record's facts are its place or route
 * on the map with whatever is in the way, each department's answer, its photo, its papers and what happened to it.
 */
@Component({
  selector: 'app-uch-list',
  standalone: true,
  imports: [WorkRegisterComponent, ShapeMapComponent, TagComponent, UchHistoryComponent, UchPapersComponent, UchPhotoComponent, UchToolsComponent],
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
    </ng-template>
    <pj-work-register [spec]="spec()" [api]="api" [more]="more" (saved)="saved.emit($event)" />
  `,
})
export class UchListComponent {
  readonly o = input.required<UchOptions>();
  readonly kind = input.required<UchList>();
  readonly navigate = output<string>();
  readonly saved = output<any>();
  readonly api = inject(UchService);
  private tools = viewChild.required(UchToolsComponent);
  private register = viewChild.required(WorkRegisterComponent);
  readonly spec = computed(() => uchSpec(this.kind(), this.o(), this.api, {
    pay: (type, no) => this.tools().pay(type, no), paper: (kind, no) => this.tools().paper(kind, no), go: (key) => this.navigate.emit(key),
  }));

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
