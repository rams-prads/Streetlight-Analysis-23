import { Component, OnDestroy, OnInit, computed, effect, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { UchMoney, UchOptions, UchPage, UchParkPlace, UchTicket } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { refusalText } from '../../../shared/register';
import { PJ_UI, PjFormError, PjRegister } from '../../../shared/ui';
import { newKey } from '../../water/water-utils';
import { UchToolsComponent } from '../parts/uch-tools.component';
import { cityWhen, modeOptions, num, rupees, stateTag } from '../uch-utils';

const PLACE_KEY = 'urban_uch_place';
/** As the server checks it: a state plate, or a national one such as 22BH1234AA. */
const PLATE = /^([A-Z]{2}[0-9]{1,2}[A-Z]{0,3}[0-9]{4}|[0-9]{2}BH[0-9]{4}[A-Z]{1,2})$/;
const plate = (v: string) => v.replace(/[^A-Za-z0-9]/g, '').toUpperCase();

/** The attendant's page (UCH-FR-018), for a phone in the street: a ticket in four taps, and a vehicle let out by its number. */
@Component({
  selector: 'app-uch-attend',
  standalone: true,
  imports: [...PJ_UI, FormsModule, UchToolsComponent],
  template: `
    <app-uch-tools #tools [o]="o()" />
    <div class="uch-modes" role="group" aria-label="What to do"><button type="button" [attr.aria-pressed]="mode() === 'in'" (click)="show('in')">Vehicle coming in</button><button type="button" [attr.aria-pressed]="mode() === 'out'" (click)="show('out')">Vehicle leaving</button></div>
    @if (given() || mode() === 'in' || leaving()) { <div class="uch-gate">
    @if (given(); as t) {
      <pj-confirmation [heading]="t.message || 'Ticket given'" refLabel="Ticket" [reference]="t.ticketNo">
        <p>{{ t.vehicleNo }}, {{ t.className.toLowerCase() }}, at {{ t.placeName }}.@if (t.paidUntil && t.state === 'IN') { Paid until {{ when(t.paidUntil) }}.}</p>
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="next()">Next vehicle</button>@if (t.state === 'IN') { <button type="button" class="pj-btn pj-btn-secondary" (click)="tools.paper('ticket', t.ticketNo)">Print the ticket</button> } @else if (t.receipt) { <button type="button" class="pj-btn pj-btn-secondary" (click)="tools.paper('receipt', t.receipt.receiptNo)">Print the receipt</button> }</div>
      </pj-confirmation>
    } @else if (mode() === 'in') {
      <form class="uch-card uch-attend" (submit)="$event.preventDefault(); give()" novalidate>
        <pj-error-summary [errors]="errors()" />
        <pj-field label="Place"><select id="place" class="pj-input" name="place" [ngModel]="placeCode()" (ngModelChange)="setPlace($event)">@for (p of places(); track p.code) { <option [value]="p.code">{{ p.name }}</option> }</select></pj-field>
        @if (place(); as p) {
          <fieldset class="uch-classes" id="cls"><legend>Vehicle</legend>@for (b of p.bays; track b.code) { <button type="button" [attr.aria-pressed]="cls() === b.code" [disabled]="b.free <= 0" (click)="cls.set(b.code)"><b>{{ b.name }}</b><span>{{ b.free > 0 ? b.free + ' free' : 'Full' }}</span></button> }</fieldset>
          <pj-field label="Vehicle number" [error]="err('no')"><input id="no" class="pj-input uch-plate" name="no" autocapitalize="characters" autocomplete="off" maxlength="14" placeholder="TS03AB1234" [ngModel]="no()" (ngModelChange)="no.set($event)" /></pj-field>
          <fieldset class="uch-classes hours"><legend>How long</legend>@for (h of [1, 2, 3, 4, 6, 12]; track h) { <button type="button" [attr.aria-pressed]="hours() === h" (click)="hours.set(h)"><b>{{ h }} h</b></button> }</fieldset>
          @if (free()) { <p class="pj-citizen-note">This vehicle has a pass. Nothing to pay.</p> } @else {
            <fieldset class="uch-classes hours"><legend>Paid by</legend>@for (m of modes(); track m.value) { <button type="button" [attr.aria-pressed]="pay() === m.value" (click)="pay.set(m.value)"><b>{{ m.text }}</b></button> }</fieldset>
            @if (pay() !== 'CASH') { <pj-field label="Payment reference" [error]="err('ref')"><input id="ref" class="pj-input" name="ref" autocomplete="off" maxlength="60" [(ngModel)]="ref" /></pj-field> }
          }
          <pj-field label="Mobile number" [optional]="true" hint="For a message before the time ends" [error]="err('mobile')"><input id="mobile" class="pj-input" name="mobile" type="tel" inputmode="numeric" maxlength="10" [(ngModel)]="mobile" /></pj-field>
          <div class="uch-attend-foot" aria-live="polite">
            <div>@if (price(); as c) { <b>{{ rupees(c.amount) }}</b><span>{{ c.working }}@if (c.until) {, until {{ when(c.until) }}}</span> } @else { <span>{{ priceProblem() || 'Choose the vehicle to see the price.' }}</span> }</div>
            <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">Give the ticket</button>
          </div>
        } @else if (loaded()) { <pj-empty-state icon="ri-parking-line" heading="No place to park vehicles at" text="The city runs no parking place in your ward. Ask the revenue officer." /> }
        @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
      </form>
    } @else if (leaving(); as t) {
      <form class="uch-card uch-attend" (submit)="$event.preventDefault(); letOut()" novalidate>
        <div class="uch-block-head"><h2>{{ t.vehicleNo }}</h2><span class="pj-mono">{{ t.ticketNo }}</span></div>
        <p>{{ t.placeName }}. Came in {{ when(t.enteredAt) }}@if (t.paidUntil) {, paid until {{ when(t.paidUntil) }}}@if (t.passNo) {, on pass {{ t.passNo }}}.</p>
        @if (owes()) {
          <p class="uch-charge"><b>{{ rupees(t.toLeave) }}</b> to pay<small>{{ t.leaveWorking }}</small></p>
          <fieldset class="uch-classes hours"><legend>Paid by</legend>@for (m of modes(); track m.value) { <button type="button" [attr.aria-pressed]="pay() === m.value" (click)="pay.set(m.value)"><b>{{ m.text }}</b></button> }</fieldset>
          @if (pay() !== 'CASH') { <pj-field label="Payment reference" [error]="err('ref')"><input id="ref" class="pj-input" name="ref" autocomplete="off" maxlength="60" [(ngModel)]="ref" /></pj-field> }
        } @else { <p class="pj-citizen-note">Nothing more to pay.</p> }
        @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
        <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ owes() ? 'Take the money and let it out' : 'Let it out' }}</button><button type="button" class="pj-btn pj-btn-secondary" (click)="leaving.set(null)">Go back</button></div>
      </form>
    }
    <!-- on a laptop, who is inside stays in view beside the form -->
    <section class="uch-card uch-gate-side" aria-labelledby="ua-now">
      <div class="uch-block-head"><h2 id="ua-now">Inside now</h2><span class="ptx-muted">{{ nowTotal() }} {{ nowTotal() === 1 ? 'vehicle' : 'vehicles' }}</span></div>
      <ul class="uch-lines">@for (t of now(); track t.ticketNo) {
        <li><div><b class="pj-mono">{{ t.vehicleNo }}</b><small [class.uch-bad]="t.overstayed">{{ t.className }}, {{ t.passNo ? 'on a pass' : (t.overstayed ? 'over its time since ' : 'paid until ') + when(t.paidUntil) }}</small></div><button type="button" class="pj-btn pj-btn-secondary" (click)="leave(t.ticketNo)">Let out<span class="pj-sr-only"> {{ t.vehicleNo }}</span></button></li>
      } @empty { <li class="ptx-muted">No vehicles are inside.</li> }</ul>
      @if (nowTotal() > now().length) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="show('out')">See all {{ nowTotal() }}</button> }
    </section>
    </div> } @else {
      @let r = inside;
      <section class="uch-block" aria-label="Vehicles inside">
        <div class="ptx-register-bar"><pj-filter-bar searchLabel="Search vehicles inside" placeholder="Vehicle or ticket number" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" /></div>
        @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
        @if (r.failed()) { <pj-error-state heading="We could not load the vehicles" (retry)="r.load()" /> } @else {
          <ul class="uch-pick wide" [attr.aria-busy]="r.loading()">@for (t of r.rows(); track t.ticketNo) {
            <li><button type="button" (click)="open(t.ticketNo)"><b>{{ t.vehicleNo }}</b><span>{{ t.className }}, {{ t.placeName }}</span><span [class.uch-bad]="t.overstayed">{{ t.passNo ? 'On a pass' : (t.overstayed ? 'Over its time, was paid until ' : 'Paid until ') + when(t.paidUntil) }}</span></button></li>
          } @empty { @if (!r.loading()) { <li><pj-empty-state icon="ri-parking-line" [heading]="r.narrowed() ? 'No vehicle matches' : 'No vehicles inside'" text="Vehicles with a ticket that have not left appear here." /></li> } }</ul>
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="vehicle" many="vehicles" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        }
      </section>
    }
  `,
})
export class UchAttendComponent implements OnInit, OnDestroy {
  readonly o = input.required<UchOptions>();
  readonly navigate = output<string>();
  private api = inject(UchService);
  private query = inject(ActivatedRoute).snapshot.queryParamMap;
  readonly mode = signal<'in' | 'out'>('in');
  readonly places = signal<UchParkPlace[]>([]);
  readonly loaded = signal(false);
  readonly placeCode = signal('');
  readonly cls = signal('');
  readonly no = signal('');
  readonly hours = signal(2);
  readonly pay = signal('CASH');
  readonly price = signal<{ amount: UchMoney; working: string; until: string | null } | null>(null);
  readonly priceProblem = signal('');
  readonly errors = signal<PjFormError[]>([]);
  readonly problem = signal('');
  readonly busy = signal(false);
  readonly given = signal<UchTicket | null>(null);
  readonly leaving = signal<UchTicket | null>(null);
  readonly inside = new PjRegister<UchTicket>((q) => this.api.get<UchPage<UchTicket>>('/parking/tickets', { ...q, state: 'IN' }), {});
  /** The next few vehicles whose time ends at this place. */
  readonly now = signal<UchTicket[]>([]);
  readonly nowTotal = signal(0);
  mobile = '';
  ref = '';
  private key = newKey();
  private timer?: ReturnType<typeof setTimeout>;
  readonly rupees = rupees;
  readonly when = cityWhen;
  readonly tag = stateTag;
  readonly place = computed(() => this.places().find((p) => p.code === this.placeCode()) || null);
  readonly modes = computed(() => modeOptions(this.o().collect.parking));
  readonly free = computed(() => !!this.price() && !num(this.price()!.amount));
  readonly owes = computed(() => (num(this.leaving()?.toLeave) || 0) > 0);

  constructor() {
    effect(() => {
      const place = this.placeCode();
      if (!place) return;
      this.given();  // a ticket given or a vehicle let out changes who is inside
      this.api.get<UchPage<UchTicket>>('/parking/tickets', { state: 'IN', place, limit: 7 }).subscribe({ next: (p) => { this.now.set(p.items); this.nowTotal.set(p.total); }, error: () => this.now.set([]) });
    });
    // the price follows the vehicle, the number (it may have a pass) and the hours
    effect((onCleanup) => {
      const placeCode = this.placeCode(), vehicleClass = this.cls(), vehicleNo = plate(this.no()), hours = this.hours();
      if (!placeCode || !vehicleClass || this.mode() !== 'in' || this.given()) return;
      this.timer = setTimeout(() => this.api.post('/parking/price', { placeCode, vehicleClass, vehicleNo: PLATE.test(vehicleNo) ? vehicleNo : 'TS00AA0000', hours, mode: 'CASH', idempotencyKey: 'price-only' }).subscribe({
        next: (c) => { this.price.set(c); this.priceProblem.set(''); }, error: (e) => { this.price.set(null); this.priceProblem.set(refusalText(e)); },
      }), 250);
      onCleanup(() => clearTimeout(this.timer));
    });
  }

  ngOnInit(): void {
    this.loadPlaces();
    const out = this.query.get('out');
    if (out) { this.show('out'); this.open(out); }
  }

  ngOnDestroy(): void {
    clearTimeout(this.timer);
  }

  private loadPlaces(): void {
    this.api.get<UchPage<UchParkPlace>>('/parking/places', { runBy: 'CITY', limit: 100 }).subscribe({
      next: (p) => {
        const rows = p.items.filter((x) => x.isActive);
        this.places.set(rows);
        this.loaded.set(true);
        const wanted = [this.placeCode(), this.query.get('place'), this.stored()].find((c) => rows.some((x) => x.code === c));
        this.setPlace(wanted || rows[0]?.code || '');
      },
      error: (e) => this.problem.set(refusalText(e)),
    });
  }

  private stored(): string {
    try { return localStorage.getItem(PLACE_KEY) || ''; } catch { return ''; }
  }

  setPlace(code: string): void {
    this.placeCode.set(code);
    const bays = this.place()?.bays || [];
    if (!bays.some((b) => b.code === this.cls() && b.free > 0)) this.cls.set(bays.find((b) => b.free > 0)?.code || '');
    try { if (code) localStorage.setItem(PLACE_KEY, code); } catch { /* storage blocked: chosen again next time */ }
  }

  show(mode: 'in' | 'out'): void {
    this.mode.set(mode);
    this.next();
    if (mode === 'out') this.inside.reload();
  }

  next(): void {
    this.given.set(null);
    this.leaving.set(null);
    this.no.set('');
    this.mobile = this.ref = '';
    this.pay.set('CASH');
    this.key = newKey();
    this.errors.set([]);
    this.problem.set('');
    if (this.mode() === 'in') this.loadPlaces();
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  give(): void {
    const errors: PjFormError[] = [], vehicleNo = plate(this.no());
    if (!this.cls()) errors.push({ fieldId: 'cls', text: 'Choose the kind of vehicle' });
    if (!PLATE.test(vehicleNo)) errors.push({ fieldId: 'no', text: 'Enter the whole vehicle number, such as TS03AB1234' });
    if (!this.free() && this.pay() !== 'CASH' && this.ref.trim().length < 4) errors.push({ fieldId: 'ref', text: 'Enter the reference from the phone' });
    if (this.mobile && !/^[6-9]\d{9}$/.test(this.mobile)) errors.push({ fieldId: 'mobile', text: 'Enter a 10-digit mobile number' });
    this.errors.set(errors);
    if (errors.length) return;
    this.send('/parking/tickets', { placeCode: this.placeCode(), vehicleNo, vehicleClass: this.cls(), hours: this.hours(), mobile: this.mobile || null, mode: this.free() ? 'CASH' : this.pay(), reference: this.ref.trim() || null, idempotencyKey: this.key });
  }

  leave(no: string): void {
    this.show('out');
    this.open(no);
  }

  open(no: string): void {
    this.problem.set('');
    this.api.get<UchTicket>(`/parking/tickets/${encodeURIComponent(no)}`).subscribe({ next: (t) => this.leaving.set(t), error: (e) => this.problem.set(refusalText(e)) });
  }

  letOut(): void {
    if (this.owes() && this.pay() !== 'CASH' && this.ref.trim().length < 4) return this.errors.set([{ fieldId: 'ref', text: 'Enter the reference from the phone' }]);
    this.errors.set([]);
    this.send(`/parking/tickets/${this.leaving()!.ticketNo}/leave`, { mode: this.pay(), reference: this.ref.trim() || null, idempotencyKey: this.key });
  }

  private send(path: string, body: any): void {
    this.busy.set(true);
    this.problem.set('');
    this.api.post<UchTicket>(path, body).subscribe({ next: (t) => { this.busy.set(false); this.given.set(t); }, error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); } });
  }
}
