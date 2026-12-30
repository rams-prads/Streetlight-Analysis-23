import { Component, computed, inject, input, output, viewChild } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { InvOptions, InvStore } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { WorkRegisterComponent } from '../../../shared/register';
import { UchCityMapComponent, UchMark } from '../../user-charges/parts/uch-city-map.component';
import { UchHistoryComponent, UchPapersComponent } from '../../user-charges/parts/uch-parts';
import { InvSheetsComponent } from '../parts/inv-sheets.component';
import { InvList, invSpec } from '../inv-registers';
import { count, qty } from '../inv-utils';

/** Any list of the module: its search, buttons and forms come from {@link invSpec}. */
@Component({
  selector: 'app-inv-list',
  standalone: true,
  imports: [InvSheetsComponent, UchCityMapComponent, UchHistoryComponent, UchPapersComponent, WorkRegisterComponent],
  template: `
    <app-inv-sheets #sheets />
    @if (shelf(); as s) { <p class="inv-only"><span>Only shelf <b>{{ s.bin }}</b> of {{ s.name }}</span><button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('stock')">Show every shelf</button></p> }
    <ng-template #more let-x>
      @if (x.lines?.length) {
        <section class="uch-more"><h3>{{ kind() === 'moves' ? 'What was sent' : 'What was given' }}</h3><ul class="uch-lines">
          @for (l of x.lines; track l.id) {
            <li><div><b>{{ l.name }}</b><small>{{ about(l) }}</small></div><span>{{ n(l.quantity ?? l.sent, l.unit) }}</span></li>
          }</ul></section>
      }
      @if (x.papers?.length) { <section class="uch-more"><h3>Photos and papers</h3><app-uch-papers [papers]="x.papers" /></section> }
      @if (x.history?.length) { <section class="uch-more"><h3>What happened</h3><app-uch-history [rows]="x.history" /></section> }
    </ng-template>
    <ng-template #map let-rows><app-uch-city-map [marks]="places(rows)" label="Map of the stores" height="min(68vh, 620px)" (go)="navigate.emit($event)" /></ng-template>
    <pj-work-register [spec]="spec()" [api]="api" [more]="more" [mapView]="kind() === 'stores' ? map : null" (saved)="saved.emit($event)" />
  `,
})
export class InvListComponent {
  readonly o = input.required<InvOptions>();
  readonly kind = input.required<InvList>();
  readonly navigate = output<string>();
  readonly saved = output<any>();
  readonly api = inject(InvService);
  private route = inject(ActivatedRoute, { optional: true });
  private sheets = viewChild.required(InvSheetsComponent);
  private register = viewChild.required(WorkRegisterComponent);
  readonly n = qty;

  /** A shelf's label opens the list on that shelf alone. */
  readonly shelf = computed(() => {
    const q = this.route?.snapshot.queryParamMap, store = q?.get('store'), bin = q?.get('bin');
    return this.kind() === 'stock' && store && bin ? { store, bin, name: this.o().stores.find((s) => s.code === store)?.name || store } : null;
  });
  readonly spec = computed(() => {
    const s = invSpec(this.kind(), this.o(), { go: (key) => this.navigate.emit(key), labels: (rows) => this.sheets().labels(rows), paper: (kind, no) => this.sheets().paper(kind, no), api: this.api });
    const on = this.shelf();
    return on ? { ...s, query: { store: on.store, bin: on.bin }, filters: s.filters?.filter((f) => f.key !== 'store') } : s;
  });

  about(l: any): string {
    const parts = this.kind() === 'moves'
      ? [l.received ? `${qty(l.received, l.unit)} received` : '', l.missing && l.received ? `${qty(l.missing, l.unit)} missing` : '', l.lost ? `${qty(l.lost, l.unit)} written off` : '', l.note]
      : [l.bin ? `Shelf ${l.bin}` : '', l.lotNo ? `lot ${l.lotNo}` : '', l.used ? `${qty(l.used, l.unit)} used` : '', l.returned ? `${qty(l.returned, l.unit)} returned` : '', l.out ? `${qty(l.out, l.unit)} still out` : ''];
    return parts.filter(Boolean).join(', ');
  }

  places(rows: InvStore[]): UchMark[] {
    return rows.filter((x) => x.latitude != null).map((x) => ({ id: x.code, kind: 'booking', icon: 'ri-store-3-line', lat: x.latitude!, lng: x.longitude!, title: x.name, text: `${x.kindText}, ${count(x.items)} ${x.items === 1 ? 'item' : 'items'}`, go: `stores/${x.code}` }));
  }

  reload(): void {
    this.register().list.load();
  }
}
