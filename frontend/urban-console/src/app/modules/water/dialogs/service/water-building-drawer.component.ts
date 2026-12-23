import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { BulkDetail, BulkUnit } from '../../../../core/models/water-service.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { moneyExact, plural } from '../../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../../shared/register';
import { TagComponent } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../../property-tax/shared/ptx-register';
import { errorText } from '../../water-utils';
import { SPLIT_WORDS, buildingAsk } from './building-ask';

interface PropertyUnit { label: string; upin: string; holderName: string; mobileNumber: string | null; areaSqft: number | null; added: boolean }

/** One building: its association, its homes, and what each sub-meter shows this month (SRS WTR-FR-005). */
@Component({
  selector: 'app-water-building-drawer',
  standalone: true,
  imports: [AskDialogComponent, IconComponent, PtxOutcomeComponent, TagComponent],
  template: `
    <div class="wtr-drawer-backdrop" (click)="close()"></div>
    <aside class="wtr-drawer" role="dialog" aria-modal="true" aria-label="Building" (keydown.escape)="!asking() && close()">
      <div class="wtr-drawer-head">
        <div><h2>{{ b()?.association || b()?.consumerName || 'Building' }}</h2><span class="pj-cell-sub">{{ consumerNo() }}</span>@if (b(); as x) { <span class="wtr-drawer-tags"><pj-tag [tone]="x.status === 'ACTIVE' ? 'done' : 'problem'">{{ x.status === 'ACTIVE' ? 'Supply on' : 'Supply off' }}</pj-tag></span> }</div>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="close()" [disabled]="busy()">Close</button>
      </div>
      <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
      @if (failed()) { <div class="ptx-alert error">{{ failed() }} <button type="button" class="pj-btn pj-btn-tertiary" (click)="load()">Try again</button></div> }
      @if (b(); as x) {
        <section class="ptx-home-panel wtr-section" aria-label="The association">
          <dl class="wtr-kv">
            <div><dt>Address</dt><dd>{{ x.address }}</dd></div>
            <div><dt>Bill goes to</dt><dd>{{ x.billTo === 'UNITS' ? 'Each home' : 'The association' }}@if (x.billTo === 'UNITS') { <span class="ptx-cell-note">Shared {{ split[x.splitBy].toLowerCase() }}</span> }</dd></div>
            <div><dt>Contact</dt><dd>{{ x.contactName || '–' }}@if (x.contactMobile) { <span class="ptx-cell-note"><a class="pj-link" [href]="'tel:' + x.contactMobile">{{ x.contactMobile }}</a></span> }</dd></div>
            <div><dt>Owed on the bulk connection</dt><dd>{{ money(x.due) }}</dd></div>
          </dl>
          @if (can('connection.edit')) { <button type="button" class="pj-btn pj-btn-secondary wtr-fit" (click)="asking.set(change(x))">Change this</button> }
        </section>
        <section class="ptx-home-panel wtr-section" aria-labelledby="bld-homes">
          <div class="wtr-section-head">
            <h3 id="bld-homes" class="wtr-block-title">{{ plural(x.units.length, 'home') }}</h3>
            @if (can('connection.edit')) {
              <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(unitAsk(null))"><app-icon name="ri-add-line" [size]="18"></app-icon> Add a home</button>
                <button type="button" class="pj-btn pj-btn-tertiary" (click)="look()" [disabled]="busy()">Add from Property Tax</button></div>
            }
          </div>
          @if (found(); as list) {
            <div class="wtr-inline-form" style="max-width: none">
              @if (list.length) {
                <fieldset class="pj-choices"><legend>Flats of this building in Property Tax</legend>
                  @for (u of list; track u.upin) { <label class="pj-choice"><input type="checkbox" [disabled]="u.added" [checked]="u.added || picked().includes(u.upin)" (change)="pick(u.upin)" /><span>{{ u.label }}, {{ u.holderName }}<small class="pj-choice-help">{{ u.added ? 'Already added' : u.areaSqft ? u.areaSqft + ' sq ft' : 'Area not known' }}</small></span></label> }
                </fieldset>
              } @else { <p class="ptx-muted">Property Tax has no flats at this address.</p> }
              <div class="pj-btn-row">@if (list.length) { <button type="button" class="pj-btn pj-btn-main" (click)="addPicked()" [disabled]="busy() || !picked().length">Add {{ picked().length ? plural(picked().length, 'home') : 'the homes chosen' }}</button> }<button type="button" class="pj-btn pj-btn-tertiary" (click)="found.set(null)">Go back</button></div>
            </div>
          }
          @if (x.billTo === 'UNITS' && x.splitBy === 'AREA' && x.withoutArea) { <p class="wtr-hint">{{ plural(x.withoutArea, 'home has', 'homes have') }} no floor area, so the bill cannot be shared by area yet.</p> }
          @if (reading()) { <p class="ptx-muted">Sub-meters for {{ x.cycle }}: {{ x.toRead ? plural(x.toRead, 'home') + ' left to read' : 'all are read' }}.</p> }
          @if (x.units.length) {
            <div class="pj-table-wrap"><table class="pj-table">
              <caption class="pj-sr-only">Homes in the building</caption>
              <thead><tr><th scope="col">Home</th><th scope="col" class="pj-num">Area</th>@if (x.splitBy === 'METER') { <th scope="col" class="pj-num">Reading</th> }<th scope="col" class="pj-num">Owed</th>@if (can('connection.edit')) { <th scope="col"><span class="pj-sr-only">Actions</span></th> }</tr></thead>
              <tbody>
                @for (u of x.units; track u.consumerNo) {
                  <tr>
                    <td>{{ u.label }}, {{ u.holderName }}<span class="pj-cell-sub">{{ u.consumerNo }}</span></td>
                    <td class="pj-num">{{ u.areaSqft ? u.areaSqft + ' sq ft' : '–' }}@if (u.areaPercent) { <span class="ptx-cell-note">{{ u.areaPercent }}%</span> }</td>
                    @if (x.splitBy === 'METER') {
                      <td class="pj-num">
                        @if (reading()) { <input class="pj-input short" type="number" min="0" step="any" [attr.aria-label]="'Reading of ' + u.label" [value]="typed()[u.consumerNo] ?? u.reading ?? ''" (input)="type(u.consumerNo, $any($event.target).value)" /> } @else { {{ u.reading ?? '–' }} }
                        <span class="ptx-cell-note">Last {{ u.lastReading ?? 0 }}{{ u.consumptionKl != null ? ', used ' + u.consumptionKl + ' kL' : '' }}</span>
                      </td>
                    }
                    <td class="pj-num">{{ money(u.due) }}</td>
                    @if (can('connection.edit')) { <td><div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(unitAsk(u))">Change</button><button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(removeAsk(u))">Take off</button></div></td> }
                  </tr>
                }
              </tbody>
            </table></div>
            @if (reading()) { <button type="button" class="pj-btn pj-btn-main wtr-fit" (click)="saveReadings()" [disabled]="busy() || !ready().length">Save {{ ready().length ? plural(ready().length, 'reading') : 'the readings' }}</button> }
          } @else { <p class="ptx-muted">No homes are added yet.</p> }
        </section>
      } @else if (!failed()) { <p class="ptx-muted">Opening the building…</p> }
    </aside>
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="water" (closed)="answered($event)" /> }
  `,
})
export class WaterBuildingDrawerComponent implements OnInit {
  readonly consumerNo = input.required<string>();
  readonly permissions = input.required<string[]>();
  readonly closed = output<void>();
  readonly changed = output<void>();
  readonly water = inject(WaterService);
  readonly split = SPLIT_WORDS;
  readonly money = moneyExact;
  readonly plural = plural;
  readonly change = buildingAsk;
  readonly b = signal<BulkDetail | null>(null);
  readonly failed = signal('');
  readonly notice = signal<PtxOutcome | null>(null);
  readonly busy = signal(false);
  readonly asking = signal<Ask | null>(null);
  readonly found = signal<PropertyUnit[] | null>(null);
  readonly picked = signal<string[]>([]);
  readonly typed = signal<Record<string, string>>({});
  /** The month's sub-meters can still be entered. */
  readonly reading = computed(() => this.can('bulk.read') && this.b()?.splitBy === 'METER' && !this.b()?.cycleBillNo);
  readonly ready = computed(() => Object.entries(this.typed()).filter(([, v]) => v.trim() !== '' && Number(v) >= 0).map(([consumerNo, value]) => ({ consumerNo, value })));

  ngOnInit(): void {
    this.load();
  }

  can(p: string): boolean {
    return this.permissions().includes(p);
  }

  private at(step = ''): string {
    return `/bulk/${encodeURIComponent(this.consumerNo())}${step}`;
  }

  load(): void {
    this.failed.set('');
    this.water.get<BulkDetail>(this.at()).subscribe({ next: (x) => { this.b.set(x); this.typed.set({}); }, error: (e) => this.failed.set(errorText(e)) });
  }

  type(no: string, value: string): void {
    this.typed.update((t) => ({ ...t, [no]: value }));
  }

  unitAsk(u: BulkUnit | null): Ask {
    const x = u;
    return {
      heading: x ? `Change ${x.label}` : 'Add a home', saveText: x ? 'Save' : 'Add it', method: x ? 'put' : 'post', path: x ? this.at(`/units/${encodeURIComponent(x.consumerNo)}`) : this.at('/units'),
      fields: [{ key: 'label', label: 'Flat or shop', kind: 'text', value: x?.label || '' }, { key: 'holderName', label: 'Name', kind: 'text', min: 2, value: x?.holderName || '' },
        { key: 'mobileNumber', label: 'Mobile', kind: 'mobile', optional: true, hint: x?.mobileMasked ? `Now ${x.mobileMasked}; leave empty to keep it` : '' }, { key: 'areaSqft', label: 'Floor area (sq ft)', kind: 'number', min: 1, optional: true, value: x?.areaSqft ?? '' },
        { key: 'subMeterNo', label: 'Sub-meter number', kind: 'text', optional: true, value: x?.subMeterNo || '' }, ...(x ? [] : [{ key: 'openingReading', label: 'Reading on it now', kind: 'number' as const, min: 0, optional: true }]), { key: 'upin', label: 'Property number', kind: 'text', optional: true, value: x?.upin || '' }],
      body: (v) => (x ? v : { units: [v] }), done: () => (x ? `${x.label} is changed.` : 'The home is added.'),
    };
  }

  removeAsk(u: BulkUnit): Ask {
    return { heading: `Take ${u.label} off the building`, danger: true, saveText: 'Take it off', path: this.at(`/units/${encodeURIComponent(u.consumerNo)}/remove`), fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 5 }], done: () => `${u.label} is taken off.` };
  }

  look(): void {
    this.busy.set(true);
    this.picked.set([]);
    this.water.get<{ units: PropertyUnit[] }>(this.at('/property-units')).subscribe({ next: (r) => { this.busy.set(false); this.found.set(r.units); }, error: (e) => this.lost(e) });
  }

  pick(upin: string): void {
    this.picked.update((l) => (l.includes(upin) ? l.filter((x) => x !== upin) : [...l, upin]));
  }

  addPicked(): void {
    const units = this.found()!.filter((u) => this.picked().includes(u.upin)).map(({ added, ...u }) => u);
    this.send(this.water.post(this.at('/units'), { units }), `${plural(units.length, 'home is', 'homes are')} added.`);
  }

  saveReadings(): void {
    this.send(this.water.post(this.at('/readings'), { readings: this.ready() }), `${plural(this.ready().length, 'reading is', 'readings are')} saved.`);
  }

  private send(call: ReturnType<WaterService['post']>, done: string): void {
    this.busy.set(true);
    call.subscribe({ next: () => { this.busy.set(false); this.found.set(null); this.saved(done); }, error: (e) => this.lost(e) });
  }

  private lost(e: unknown): void {
    this.busy.set(false);
    this.notice.set({ tone: 'error', text: `Nothing was changed: ${errorText(e)}` });
  }

  private saved(text: string): void {
    this.notice.set({ tone: 'ok', text });
    this.changed.emit();
    this.load();
  }

  answered(done: { text: string } | null): void {
    this.asking.set(null);
    if (done) this.saved(done.text);
  }

  close(): void {
    if (!this.busy()) this.closed.emit();
  }
}
