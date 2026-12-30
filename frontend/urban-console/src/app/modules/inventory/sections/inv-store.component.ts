import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { InvOptions, InvStore } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { plural } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { UchCityMapComponent, UchMark } from '../../user-charges/parts/uch-city-map.component';
import { UchHistoryComponent } from '../../user-charges/parts/uch-parts';
import { InvSheetsComponent } from '../parts/inv-sheets.component';
import { InvLabel, openingFileAsk, sendAsk, shelfAsk, storeAsk } from '../inv-registers';
import { can, count, rupees } from '../inv-utils';

/** One store (SRS INV-FR-002): its shelves with their labels, where it is, who keeps it and what it holds. */
@Component({
  selector: 'app-inv-store',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, InvSheetsComponent, UchCityMapComponent, UchHistoryComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('stores')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All stores</button>
    <app-inv-sheets #sheets />
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this store" (retry)="load()" /> }
    @else if (d(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ x.name }}</h1><p>{{ x.kindText }}@if (x.wardNumber) {, ward {{ x.wardNumber }}} <span class="pj-mono">{{ x.code }}</span></p></div>
        @if (!x.isActive) { <pj-tag tone="neutral">Closed</pj-tag> }
        <div class="pj-btn-row">
          <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('stock?store=' + x.code)">See what it holds</button>
          @if (works() && may('stock.move')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(send(x))">Send stock</button> }
          @if (may('opening.load')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(opening(x))">Take in opening stock</button> }
          @if (may('stores.manage')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(change(x))">Change</button> }
        </div>
      </header>
      <div class="inv-item">
        <section class="uch-card" aria-labelledby="is-shelves"><div class="uch-block-head"><h2 id="is-shelves">Shelves</h2>
            <div class="uch-line-acts">@if (may('stores.manage')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(shelf(x))">Add a shelf</button> }@if (open().length) { <button type="button" class="pj-btn pj-btn-secondary" (click)="sheets.labels(labels())">Print every label</button> }</div></div>
          <ul class="inv-shelves">@for (b of x.bins; track b.code) {
            <li [class.off]="!b.isActive"><button type="button" class="inv-shelf-open" (click)="navigate.emit('stock?store=' + x.code + '&bin=' + b.code)"><span class="inv-shelf">{{ b.code }}</span><span><b>{{ b.name || 'Shelf ' + b.code }}</b><small>{{ !b.isActive ? 'Not used' : b.items ? plural(b.items, 'item') : 'Empty' }}</small></span></button>
              <div class="uch-line-acts">@if (b.isActive) { <button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-label]="'Label of shelf ' + b.code" (click)="sheets.labels([label(x, b)])">Label</button> }@if (may('stores.manage')) { <button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-label]="'Change shelf ' + b.code" (click)="asking.set(shelf(x, b))">Change</button> }</div></li>
          } @empty { <li class="none"><pj-empty-state icon="ri-archive-stack-line" heading="No shelves yet" text="Add the shelves, then print a label for each." /></li> }</ul>
          @if (x.withoutShelf) { <p class="ptx-muted">{{ plural(x.withoutShelf, 'lot') }} not put on a shelf yet.</p> }</section>
        <div class="uch-side">
          @if (marks().length) { <app-uch-city-map [marks]="marks()" [label]="'Map of ' + x.name" height="260px" (go)="navigate.emit($event)" /> }
          <section class="uch-card" aria-labelledby="is-about"><h2 id="is-about">About it</h2><pj-summary-list [rows]="about()" /></section>
          @if (x.history?.length) { <section class="uch-card" aria-labelledby="is-hist"><h2 id="is-hist">What happened</h2><app-uch-history [rows]="x.history!" /></section> }
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="120px" /><pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class InvStoreComponent implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly code = input.required<string>();
  readonly navigate = output<string>();
  readonly api = inject(InvService);
  readonly sheets = viewChild.required(InvSheetsComponent);
  readonly d = signal<InvStore | null>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly plural = plural;
  readonly works = computed(() => this.o().stores.some((s) => s.mine && s.code === this.code()));
  readonly open = computed(() => (this.d()?.bins || []).filter((b) => b.isActive));
  readonly labels = computed(() => this.open().map((b) => this.label(this.d()!, b)));
  readonly marks = computed<UchMark[]>(() => { const x = this.d()!; return x.latitude == null ? [] : [{ id: x.code, kind: 'booking', icon: 'ri-store-3-line', lat: x.latitude, lng: x.longitude!, title: x.name, text: x.address || x.kindText, go: `stores/${x.code}` }]; });
  readonly about = computed<PjSummaryRow[]>(() => {
    const x = this.d()!, out: PjSummaryRow[] = [], add = (label: string, value: any, mono = false) => value != null && value !== '' && out.push({ label, value: String(value), mono });
    add('Kept by', x.keeperNames.join(', ') || 'The stores officer'); add('Mobile', x.phone, true); add('Address', x.address); add('The work it serves', x.jobRef); add('Items in stock', count(x.items)); add('Set apart', x.setApart ? count(x.setApart) : '');
    if (x.value != null) add('Worth', rupees(x.value));
    return out;
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<InvStore>(`/stores/${encodeURIComponent(this.code())}`).subscribe({ next: (x) => this.d.set(x), error: () => this.failed.set(!this.d()) });
  }

  may(...k: string[]): boolean {
    return can(this.o(), ...k);
  }

  label(x: InvStore, b: { code: string; name: string | null }): InvLabel {
    return { path: `b/${x.code}/${b.code}`, name: b.name || `Shelf ${b.code}`, code: b.code, note: x.name };
  }

  readonly shelf = (x: InvStore, b?: { code: string; name: string | null; isActive: boolean }): Ask => shelfAsk(x, b);
  readonly send = (x: InvStore): Ask => sendAsk(this.o(), this.api, x.code);
  readonly opening = (x: InvStore): Ask => openingFileAsk(this.o(), x.code);
  readonly change = (x: InvStore): Ask => storeAsk(this.o(), x);

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }
}
