import { Component, OnInit, computed, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterAccess } from '../../../../core/models/water.model';
import { SepticTank, TripService, TripSlots, WaterTrip } from '../../../../core/models/water-network.model';
import { moneyExact } from '../../../../shared/format/pj-format';
import { FieldComponent, MiniMapComponent } from '../../../../shared/ui';
import { dateText } from '../../call-utils';
import { TRIP_SERVICES, clockText, tripWord } from '../../network-utils';
import { errorText } from '../../water-utils';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** What is known of the person before the form opens. */
export interface TripFor { consumerNo?: string; name?: string; mobile?: string; address?: string }

/**
 * Book a tanker, a septic tank emptying or a sewer cleaning: the service, the size with its charge, and a free time (SRS WTR-FR-026, 027).
 * Staff book for anyone, a citizen for themself; with the same rules, so both see the same times and charges.
 */
@Component({
  selector: 'app-water-trip-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, MiniMapComponent, WaterDialogComponent],
  template: `
    <app-water-dialog [heading]="tank() ? L('Book the emptying of ' + tank()!.name + '’s tank', 'ట్యాంక్ శుభ్రత బుక్ చేయండి') : L('Book a vehicle', 'వాహనం బుక్ చేయండి')" [saveText]="saveText()" [errors]="errors()" [busy]="busy()" [backText]="L('', 'వెనక్కి')" (save)="save()" (closed)="closed.emit(null)">
      @if (!tank()) {
        <fieldset class="pj-choices"><legend>{{ L('What do you need?', 'మీకు ఏమి కావాలి?') }}</legend>
          @for (s of services; track s.code) { <label class="pj-choice"><input type="radio" name="service" [value]="s.code" [ngModel]="service()" (ngModelChange)="pick($event)" /><span>{{ L(s.en, s.te) }}<span class="ptx-cell-note">{{ L(s.subEn, s.subTe) }}</span></span></label> }
        </fieldset>
        @if (staff()) {
          <pj-field label="Consumer number" hint="Fills in the name, address and category" [optional]="true"><input class="pj-input" name="consumer" maxlength="40" [(ngModel)]="f.consumerNo" (change)="loadSlots()" autocomplete="off" /></pj-field>
          @if (service() !== 'TANKER') { <pj-field label="Complaint number" hint="When someone has already called about it. It closes with the trip" [optional]="true"><input class="pj-input" name="complaint" maxlength="40" [(ngModel)]="f.complaintNo" autocomplete="off" /></pj-field> }
        } @else if (who().consumerNo) { <p class="pj-citizen-note">{{ L('For your connection', 'మీ కనెక్షన్ కోసం') }} <b class="pj-mono">{{ who().consumerNo }}</b>@if (who().address) {, {{ who().address }} }</p> }
        @if (!f.consumerNo.trim() && !f.complaintNo.trim()) {
          <div class="wtr-form-grid">
            <pj-field [label]="L('Name', 'పేరు')" [error]="err('trip-name')"><input id="trip-name" class="pj-input" name="name" maxlength="150" autocomplete="name" [(ngModel)]="f.name" /></pj-field>
            <pj-field [label]="L('Mobile number', 'మొబైల్ నంబర్')" [error]="err('trip-mobile')"><input id="trip-mobile" class="pj-input" type="tel" name="mobile" maxlength="13" autocomplete="tel" [(ngModel)]="f.mobile" /></pj-field>
            <pj-field [label]="L('Ward', 'వార్డు')" [error]="err('trip-ward')"><select id="trip-ward" class="pj-input" name="ward" [(ngModel)]="f.wardId" (ngModelChange)="loadSlots()"><option value="">{{ L('Choose', 'ఎంచుకోండి') }}</option>@for (w of access().wards; track w.wardId) { <option [value]="w.wardId">{{ w.wardNumber }} · {{ w.wardName }}</option> }</select></pj-field>
            @if ((slots()?.categories?.length || 0) > 1) { <pj-field [label]="L('Used for', 'దేనికి')"><select class="pj-input" name="category" [ngModel]="category()" (ngModelChange)="category.set($event)">@for (c of slots()!.categories; track c.code) { <option [value]="c.code">{{ L(c.nameEn, c.nameTe) }}</option> }</select></pj-field> }
          </div>
          <pj-field [label]="L('Address', 'చిరునామా')" [error]="err('trip-address')"><textarea id="trip-address" class="pj-input" rows="2" name="address" maxlength="500" autocomplete="street-address" [(ngModel)]="f.address"></textarea></pj-field>
        }
      }
      @if (slots(); as s) {
        @if (!s.vehicles) { <p class="ptx-alert warn" role="status">{{ L('No vehicle is in service for this now. Call the water office.', 'ప్రస్తుతం వాహనం అందుబాటులో లేదు. నీటి కార్యాలయానికి ఫోన్ చేయండి.') }}</p> } @else {
          <fieldset class="pj-choices" id="trip-size" tabindex="-1"><legend>{{ L('Size', 'పరిమాణం') }}</legend>
            @for (z of s.sizes; track z.code) { <label class="pj-choice"><input type="radio" name="size" [value]="z.code" [ngModel]="size()" (ngModelChange)="size.set($event)" /><span>{{ L(z.en, z.te) }} <b>{{ s.freeBecause ? L('Free', 'ఉచితం') : charge(z.charges) }}</b></span></label> }
            @if (err('trip-size')) { <p class="wtr-error" role="alert">{{ err('trip-size') }}</p> }
          </fieldset>
          @if (s.freeBecause) { <p class="pj-citizen-note">{{ L(s.freeBecause + '.', 'ఇది ఉచితం.') }}</p> }
          <fieldset class="pj-choices" id="trip-slot" tabindex="-1"><legend>{{ L('Day and time', 'రోజు మరియు సమయం') }}</legend>
            <div class="wtr-days">@for (d of s.days; track d.date) { <button type="button" [attr.aria-pressed]="day() === d.date" [disabled]="!room(d)" (click)="day.set(d.date); slot.set('')">{{ dayText(d.date) }}<span>{{ room(d) ? L(room(d) + ' free', room(d) + ' ఖాళీ') : L('Full', 'నిండింది') }}</span></button> }</div>
            <div class="wtr-slots">@for (t of times(); track t.code) { <button type="button" [attr.aria-pressed]="slot() === t.code" [disabled]="!t.left" (click)="slot.set(t.code)">{{ clockText(t.from) }} {{ L('to', '-') }} {{ clockText(t.to) }}</button> }</div>
            @if (err('trip-slot')) { <p class="wtr-error" role="alert">{{ err('trip-slot') }}</p> }
          </fieldset>
        }
      } @else if (failed()) { <p class="ptx-alert error" role="alert">{{ failed() }} <button type="button" class="pj-btn pj-btn-tertiary" (click)="loadSlots()">{{ L('Try again', 'మళ్ళీ ప్రయత్నించండి') }}</button></p> } @else { <p class="ptx-muted">{{ L('Looking for free times…', 'ఖాళీ సమయాలు చూస్తున్నాం…') }}</p> }
      @if (!tank()) {
        <pj-field [label]="L('Where the vehicle should stop', 'వాహనం ఎక్కడ ఆగాలి (ఐచ్ఛికం)')" [hint]="f.latitude != null ? L('Marked.', 'గుర్తించారు.') : L('Click the map, so the driver finds you', 'డ్రైవర్ కోసం మ్యాప్‌పై గుర్తించండి')" [optional]="L('en', 'te') === 'en'">
          <pj-mini-map [picking]="true" [lat]="f.latitude" [lng]="f.longitude" [label]="L('Map of where the vehicle should stop', 'మ్యాప్')" [pickHint]="L('Click where the vehicle should stop', 'వాహనం ఆగే చోట క్లిక్ చేయండి')" (picked)="f.latitude = $event.lat; f.longitude = $event.lng" />
        </pj-field>
      }
    </app-water-dialog>
  `,
})
export class WaterTripFormComponent extends WaterForm<WaterTrip> implements OnInit {
  readonly access = input.required<WaterAccess>();
  readonly staff = input(true);
  readonly lang = input<'en' | 'te'>('en');
  readonly who = input<TripFor>({});
  readonly startService = input<TripService>('TANKER');
  /** A septic tank on the emptying cycle: who and where are known. */
  readonly tank = input<SepticTank | null>(null);
  readonly services = TRIP_SERVICES;
  readonly clockText = clockText;
  readonly service = signal<TripService>('TANKER');
  readonly slots = signal<TripSlots | null>(null);
  readonly failed = signal('');
  readonly size = signal('');
  readonly day = signal('');
  readonly slot = signal('');
  readonly category = signal('DOMESTIC');
  readonly times = computed(() => this.slots()?.days.find((d) => d.date === this.day())?.slots || []);
  readonly saveText = computed(() => {
    const s = this.slots();
    if (s && !s.vehicles) return '';
    const z = s?.sizes.find((x) => x.code === this.size());
    const word = tripWord(this.service(), this.lang());
    return s?.freeBecause || !z || Number(this.priceOf(z.charges)) === 0 ? this.L(`Book the ${word.toLowerCase()}`, 'బుక్ చేయండి') : this.L(this.staff() ? 'Book it' : 'Book and pay', this.staff() ? 'బుక్ చేయండి' : 'బుక్ చేసి చెల్లించండి');
  });
  f: any = { consumerNo: '', complaintNo: '', name: '', mobile: '', wardId: '', address: '', latitude: null, longitude: null };
  private asked = 0;

  L = (en: string, te: string) => (this.lang() === 'te' ? te : en);

  ngOnInit(): void {
    const w = this.who();
    Object.assign(this.f, { consumerNo: w.consumerNo || this.tank()?.consumerNo || '', name: w.name || '', mobile: w.mobile || '', address: w.address || '' });
    this.category.set(this.tank()?.categoryCode || 'DOMESTIC');
    this.pick(this.tank() ? 'DESLUDGING' : this.startService());
  }

  pick(s: TripService): void {
    this.service.set(s);
    this.size.set('');
    this.slot.set('');
    if (s === 'TANKER') this.f.complaintNo = '';
    this.slots.set(null);
    this.loadSlots();
  }

  loadSlots(): void {
    const turn = ++this.asked;
    this.failed.set('');
    this.water.get<TripSlots>('/trips/slots', { service: this.service(), consumerNo: this.f.consumerNo.trim() || undefined, wardId: this.tank()?.wardId || this.f.wardId || undefined }).subscribe({
      next: (s) => {
        if (turn !== this.asked) return;
        this.slots.set(s);
        if (!s.days.some((d) => d.date === this.day() && this.room(d))) this.day.set(s.days.find((d) => this.room(d))?.date || '');
        if (!this.size() && s.sizes.length === 1) this.size.set(s.sizes[0].code);
      },
      error: (e) => turn === this.asked && this.failed.set(errorText(e)),
    });
  }

  room(d: TripSlots['days'][number]): number {
    return d.slots.reduce((n, s) => n + s.left, 0);
  }

  dayText(d: string): string {
    return dateText(d).replace(/ \d{4}$/, '');
  }

  /** The charge for the category; from a consumer number the server knows it, so the range is shown until then. */
  private priceOf(charges: Record<string, string>): string {
    return charges[this.category()] ?? Object.values(charges)[0];
  }

  charge(charges: Record<string, string>): string {
    const all = [...new Set(Object.values(charges).map(Number))].sort((a, b) => a - b);
    if (this.staff() && this.f.consumerNo.trim() && all.length > 1 && !this.tank()) return `${moneyExact(all[0])} to ${moneyExact(all[all.length - 1])}, by category`;
    return moneyExact(Number(this.priceOf(charges)));
  }

  save(): void {
    const f = this.f;
    const open = !this.tank() && !f.consumerNo.trim() && !f.complaintNo.trim();
    if (!this.fine([[open && f.name.trim().length < 2, 'trip-name', this.L('Enter the name', 'పేరు నమోదు చేయండి')], [open && !/^(\+91)?[6-9]\d{9}$/.test(f.mobile.trim()), 'trip-mobile', this.L('Enter a 10-digit mobile number', '10 అంకెల మొబైల్ నంబర్ ఇవ్వండి')],
      [open && !f.wardId, 'trip-ward', this.L('Choose the ward', 'వార్డు ఎంచుకోండి')], [open && f.address.trim().length < 5, 'trip-address', this.L('Enter the address', 'చిరునామా ఇవ్వండి')],
      [!this.size(), 'trip-size', this.L('Choose the size', 'పరిమాణం ఎంచుకోండి')], [!this.day() || !this.slot(), 'trip-slot', this.L('Choose a day and a time', 'రోజు, సమయం ఎంచుకోండి')]])) return;
    const own = !this.tank();
    this.send(this.water.post('/trips', {
      service: this.service(), sizeCode: this.size(), slotDate: this.day(), slotCode: this.slot(), channel: this.staff() ? 'PHONE' : 'PORTAL', tankId: this.tank()?.id || null, consumerNo: own ? f.consumerNo.trim() || null : null,
      complaintNo: own ? f.complaintNo.trim() || null : null, latitude: own ? f.latitude : null, longitude: own ? f.longitude : null, mobile: own ? f.mobile.trim() || null : null,
      ...(open ? { name: f.name.trim(), address: f.address.trim(), wardId: f.wardId, categoryCode: this.category() } : {}),
    }), 'trip-slot');
  }
}
