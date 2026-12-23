import { Component, OnDestroy, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Observable } from 'rxjs';
import { WaterAsset, TripSlots, WaterTrip, WaterVehicle } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { FieldComponent, TagComponent } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../../property-tax/shared/ptx-register';
import { dateText, whenText } from '../../call-utils';
import { clockText, everyRow, tripTag, wardOf } from '../../network-utils';
import { WaterNetMapComponent } from '../../parts/water-net-map.component';
import { currentPosition, errorText, newKey } from '../../water-utils';
import { WaterPhotoComponent } from '../water-photo.component';
import { NO_PROOF, WaterProof, WaterProofComponent } from '../water-proof.component';

type Mode = '' | 'pay' | 'send' | 'move' | 'cancel' | 'done' | 'manifest';

/** One booking from payment to proof: who, where and when, the vehicle and its way there, and the next step (SRS WTR-FR-026, 027). */
@Component({
  selector: 'app-water-trip-drawer',
  standalone: true,
  imports: [FormsModule, FieldComponent, TagComponent, PtxOutcomeComponent, WaterNetMapComponent, WaterPhotoComponent, WaterProofComponent],
  template: `
    <div class="wtr-drawer-backdrop" (click)="close()"></div>
    <aside class="wtr-drawer" role="dialog" aria-modal="true" [attr.aria-label]="'Booking ' + bookingNo()" (keydown.escape)="close()">
      <div class="wtr-drawer-head">
        <div><h2>{{ t()?.serviceEn || 'Booking' }}</h2><span class="pj-cell-sub">{{ bookingNo() }}</span>@if (t(); as x) { <span class="wtr-drawer-tags"><pj-tag [tone]="tag(x).tone">{{ tag(x).text }}</pj-tag></span> }</div>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="close()" [disabled]="busy()">Close</button>
      </div>
      <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
      @if (failed()) { <div class="ptx-alert error">{{ failed() }} <button type="button" class="pj-btn pj-btn-tertiary" (click)="load()">Try again</button></div> }
      @if (t(); as x) {
        @if (steps().length || leaving()) {
          <section class="ptx-home-panel wtr-section" aria-labelledby="trip-act">
            <h3 id="trip-act" class="wtr-block-title">What would you like to do?</h3>
            <div class="wtr-choices" role="group">@for (s of steps(); track s.mode) { <button type="button" class="pj-btn" [class.pj-btn-main]="mode() === s.mode" [class.pj-btn-secondary]="mode() !== s.mode" [attr.aria-pressed]="mode() === s.mode" (click)="choose(s.mode)" [disabled]="busy()">{{ s.text }}</button> }</div>
            @if (mode()) {
              <div class="wtr-inline-form">
                @switch (mode()) {
                  @case ('pay') {
                    <p><b>{{ money(x.charge) }}</b> for {{ x.sizeKl ? x.sizeKl + ' kL' : 'the visit' }}.</p>
                    <pj-field label="How it is paid"><select class="pj-input short" name="pm" [(ngModel)]="f.paymentMode"><option value="CASH">Cash</option><option value="UPI">UPI</option><option value="CHEQUE">Cheque</option><option value="DD">Demand draft</option></select></pj-field>
                    @if (f.paymentMode !== 'CASH') { <pj-field [label]="f.paymentMode === 'UPI' ? 'UPI reference' : 'Number'" [error]="err('instrument')"><input class="pj-input" name="ino" maxlength="40" [(ngModel)]="f.instrumentNo" autocomplete="off" /></pj-field> }
                    @if (f.paymentMode === 'CHEQUE' || f.paymentMode === 'DD') {
                      <pj-field label="Bank" [error]="err('bank')"><input class="pj-input" name="ibank" maxlength="100" [(ngModel)]="f.instrumentBank" /></pj-field>
                      <pj-field label="Date on it" [error]="err('idate')"><input class="pj-input" type="date" name="idate" [(ngModel)]="f.instrumentDate" /></pj-field>
                    }
                  }
                  @case ('send') {
                    <pj-field label="Vehicle" [hint]="fits().length || !vehicles() ? '' : 'No vehicle for this size has a driver and a valid licence'" [error]="err('vehicle')"><select class="pj-input" name="vehicle" [(ngModel)]="f.vehicleId"><option value="">{{ vehicles() ? 'Choose' : 'Loading…' }}</option>@for (v of fits(); track v.id) { <option [value]="v.id">{{ v.regNo }}, {{ v.capacityKl ? v.capacityKl + ' kL, ' : '' }}{{ v.driverName || v.driverUsername }}{{ v.onTrip ? ' (on a trip now)' : '' }}</option> }</select></pj-field>
                  }
                  @case ('move') {
                    @if (slots(); as s) {
                      <pj-field label="New day"><select class="pj-input" name="mday" [(ngModel)]="f.slotDate" (ngModelChange)="f.slotCode = ''">@for (d of s.days; track d.date) { <option [value]="d.date">{{ dateText(d.date) }}</option> }</select></pj-field>
                      <pj-field label="New time" [error]="err('slot')"><select class="pj-input" name="mslot" [(ngModel)]="f.slotCode"><option value="">Choose</option>@for (z of slotsOn(); track z.code) { <option [value]="z.code" [disabled]="!z.left">{{ clockText(z.from) }} to {{ clockText(z.to) }}{{ z.left ? '' : ' (full)' }}</option> }</select></pj-field>
                    } @else { <p class="ptx-muted">Looking for free times…</p> }
                  }
                  @case ('cancel') {
                    <pj-field label="Why it is cancelled" [hint]="x.receiptNo ? 'The payment goes back once the refund is approved' : ''" [error]="err('reason')"><textarea class="pj-input" rows="2" maxlength="300" name="reason" [(ngModel)]="f.reason"></textarea></pj-field>
                  }
                  @case ('done') {
                    <app-water-proof fieldId="trip" [(value)]="proof" [photoLabel]="x.service === 'TANKER' ? 'Photo of the delivery' : 'Photo of the work done'" [photoMissing]="err('photo')" [placeMissing]="err('place')" [lat]="x.latitude" [lng]="x.longitude" />
                    @if (x.service === 'DESLUDGING') { <pj-field label="Taken out (kL)" [error]="err('kl')"><input class="pj-input short" type="number" min="0" step="0.1" name="kl" [(ngModel)]="f.kl" /></pj-field> }
                  }
                  @case ('manifest') {
                    <pj-field label="Treatment plant" [error]="err('plant')"><select class="pj-input" name="plant" [(ngModel)]="f.plantNo"><option value="">Choose</option>@for (p of plants(); track p.assetNo) { <option [value]="p.assetNo">{{ p.name }}</option> }</select></pj-field>
                    <div class="wtr-form-grid">
                      <pj-field label="Received (kL)" [error]="err('received')"><input class="pj-input short" type="number" min="0" step="0.1" name="rkl" [(ngModel)]="f.receivedKl" /></pj-field>
                      <pj-field label="Received by" [error]="err('receivedBy')"><input class="pj-input" name="rby" maxlength="150" [(ngModel)]="f.receivedBy" /></pj-field>
                      <pj-field label="Plant’s slip number" [optional]="true"><input class="pj-input" name="slip" maxlength="60" [(ngModel)]="f.slipNo" /></pj-field>
                    </div>
                    @if (differs(x)) { <pj-field label="Why the amounts differ" [hint]="x.manifest!.collectedKl + ' kL was collected'" [error]="err('note')"><input class="pj-input" name="mnote" maxlength="500" [(ngModel)]="f.note" /></pj-field> }
                    <app-water-proof fieldId="plant" [(value)]="proof" photoLabel="Photo of the slip" [photoNeeded]="false" [placeMissing]="err('place')" [lat]="plant()?.latitude ?? null" [lng]="plant()?.longitude ?? null" placeName="the plant" />
                  }
                }
                <div class="pj-btn-row"><button type="button" class="pj-btn" [class.pj-btn-main]="mode() !== 'cancel'" [class.pj-btn-danger-fill]="mode() === 'cancel'" (click)="go()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ goText() }}</button><button type="button" class="pj-btn pj-btn-tertiary" (click)="choose('')">Go back</button></div>
              </div>
            }
            @if (leaving()) { <button type="button" class="pj-btn pj-btn-main wtr-fit" (click)="start()" [disabled]="busy()">{{ x.driverUsername === username() ? 'I am leaving now' : 'It has left' }}</button> }
            @if (following()) { <p class="ptx-muted" role="status">This phone shares the vehicle’s place while this page is open.</p> }
          </section>
        }
        <dl class="wtr-kv ptx-home-panel wtr-section">
          <div><dt>For</dt><dd>{{ x.name }}<span class="ptx-cell-note"><a class="pj-link" [href]="'tel:' + x.mobile">{{ x.mobile }}</a>@if (x.consumerNo) {, {{ x.consumerNo }} }</span></dd></div>
          <div><dt>Where</dt><dd>{{ x.address }}<span class="ptx-cell-note">{{ wardOf(x) }}</span></dd></div>
          <div><dt>When</dt><dd [class.wtr-late]="x.late">{{ whenText(x.slotStartsAt) }}<span class="ptx-cell-note">to {{ whenText(x.slotEndsAt) }}</span></dd></div>
          <div><dt>Size</dt><dd>{{ x.sizeKl ? x.sizeKl + ' kL' : 'One visit' }}</dd></div>
          <div><dt>Charge</dt><dd>{{ x.freeBecause ? 'Free' : money(x.charge) }}<span class="ptx-cell-note">{{ x.freeBecause || (x.receiptNo ? 'Receipt ' + x.receiptNo : x.status === 'TO_PAY' ? 'Not paid yet' : '') }}{{ x.refundWaiting ? ', refund waiting for approval' : '' }}</span></dd></div>
          <div><dt>Vehicle</dt><dd>{{ x.vehicle?.regNo || 'Not chosen' }}@if (x.driverUsername) { <span class="ptx-cell-note">{{ x.driverUsername }}</span> }</dd></div>
          @if (x.startedAt) { <div><dt>Left</dt><dd>{{ whenText(x.startedAt) }}</dd></div> }
          @if (x.doneAt) { <div><dt>Done</dt><dd>{{ whenText(x.doneAt) }}<span class="ptx-cell-note">by {{ x.doneBy }}@if (x.doneDistanceM != null) {, {{ x.doneDistanceM.toFixed(0) }} m from the address}@if (x.doneKl) {, {{ x.doneKl }} kL}</span></dd></div> }
          @if (x.complaintNo) { <div><dt>Complaint</dt><dd class="pj-mono">{{ x.complaintNo }}</dd></div> }
          @if (x.cancelReason) { <div><dt>Cancelled because</dt><dd>{{ x.cancelReason }}</dd></div> }
        </dl>
        @if (pins().length) { <section class="ptx-home-panel wtr-section"><h3 class="wtr-block-title">{{ way().length ? 'The way it came' : 'Where to go' }}</h3><app-water-net-map [small]="true" [points]="way()" [pins]="pins()" label="Map of the trip" /></section> }
        @if (x.photoRef) { <section class="ptx-home-panel wtr-section"><h3 class="wtr-block-title">Proof</h3><div class="wtr-photos"><app-water-photo [ref]="x.photoRef" alt="Proof of the trip" /></div></section> }
        @if (x.manifest; as m) {
          <section class="ptx-home-panel wtr-section" aria-labelledby="trip-man">
            <h3 id="trip-man" class="wtr-block-title">Disposal manifest {{ m.manifestNo }}</h3>
            <dl class="wtr-kv">
              <div><dt>Carried by</dt><dd>{{ m.operatorName || 'The city' }}<span class="ptx-cell-note">{{ m.vehicleRegNo }}</span></dd></div>
              <div><dt>Collected</dt><dd>{{ m.collectedKl }} kL<span class="ptx-cell-note">{{ whenText(m.collectedAt) }}</span></dd></div>
              <div><dt>Received</dt><dd>@if (m.receivedAt) { {{ m.receivedKl }} kL at {{ m.plantName }}<span class="ptx-cell-note">{{ whenText(m.receivedAt) }}, by {{ m.receivedBy }}{{ m.slipNo ? ', slip ' + m.slipNo : '' }}</span> } @else { Not yet at a plant }</dd></div>
              @if (m.note) { <div><dt>Note</dt><dd>{{ m.note }}</dd></div> }
            </dl>
          </section>
        }
      } @else if (!failed()) { <p class="ptx-muted">Opening the booking…</p> }
    </aside>
  `,
})
export class WaterTripDrawerComponent implements OnInit, OnDestroy {
  readonly bookingNo = input.required<string>();
  readonly permissions = input.required<string[]>();
  readonly username = input('');
  readonly closed = output<void>();
  readonly changed = output<void>();
  private water = inject(WaterService);
  readonly tag = tripTag;
  readonly whenText = whenText;
  readonly dateText = dateText;
  readonly clockText = clockText;
  readonly wardOf = wardOf;
  readonly money = (v: string) => moneyExact(Number(v));
  readonly t = signal<WaterTrip | null>(null);
  readonly failed = signal('');
  readonly notice = signal<PtxOutcome | null>(null);
  readonly busy = signal(false);
  readonly mode = signal<Mode>('');
  readonly vehicles = signal<WaterVehicle[] | null>(null);
  readonly plants = signal<WaterAsset[]>([]);
  readonly slots = signal<TripSlots | null>(null);
  readonly proof = signal<WaterProof>({ ...NO_PROOF });
  readonly following = signal(false);
  private timer?: ReturnType<typeof setInterval>;
  private tried = signal(false);
  f: any = {};

  private can(p: string): boolean {
    return this.permissions().includes(p);
  }

  readonly canDrive = computed(() => this.can('trip.drive') && (this.can('trip.dispatch') || this.t()?.driverUsername === this.username()));
  /** The vehicle is chosen and has not left yet. */
  readonly leaving = computed(() => this.canDrive() && this.t()?.status === 'SENT');
  readonly steps = computed<{ mode: Mode; text: string }[]>(() => {
    const x = this.t();
    if (!x) return [];
    const waiting = ['TO_PAY', 'BOOKED', 'SENT'].includes(x.status);
    const mine = this.can('trip.dispatch') || x.createdBy === this.username();
    return ([[x.status === 'TO_PAY' && this.can('payment.collect'), 'pay', 'Take the payment'], [['BOOKED', 'SENT'].includes(x.status) && this.can('trip.dispatch'), 'send', x.status === 'SENT' ? 'Change the vehicle' : 'Choose a vehicle'],
      [x.status === 'ON_WAY' && this.canDrive(), 'done', x.service === 'TANKER' ? 'It is delivered' : 'The work is done'], [x.status === 'COLLECTED' && this.canDrive(), 'manifest', 'The plant received it'],
      [waiting && mine, 'move', 'Change the time'], [waiting && mine, 'cancel', 'Cancel it']] as [boolean, Mode, string][]).filter(([ok]) => ok).map(([, mode, text]) => ({ mode, text }));
  });
  readonly fits = computed(() => (this.vehicles() || []).filter((v) => v.driverUsername && !v.licenceExpired && (this.t()?.sizeKl == null || (v.capacityKl || 0) >= this.t()!.sizeKl!)));
  readonly way = computed<[number, number][]>(() => (this.t()?.track || []).map((p) => [p.longitude, p.latitude]));
  readonly pins = computed(() => {
    const x = this.t();
    const v = x && ['ON_WAY', 'COLLECTED'].includes(x.status) ? x.vehicle : null;
    return [...(x?.latitude != null ? [{ latitude: x.latitude, longitude: x.longitude!, text: 'Address' }] : []), ...(v?.latitude != null ? [{ latitude: v.latitude, longitude: v.longitude!, text: v.regNo }] : [])];
  });
  readonly goText = computed(() => ({ pay: `Receive ${this.money(this.t()?.charge || '0')}`, send: 'Give it this trip', move: 'Save the new time', cancel: 'Cancel the booking', done: 'Save as done', manifest: 'Close the manifest', '': '' })[this.mode()]);

  ngOnInit(): void {
    this.load();
  }

  ngOnDestroy(): void {
    clearInterval(this.timer);
  }

  private at(): string {
    return `/trips/${encodeURIComponent(this.bookingNo())}`;
  }

  load(): void {
    this.failed.set('');
    this.water.get<WaterTrip>(this.at()).subscribe({ next: (x) => { this.t.set(x); this.choose(''); this.follow(x); }, error: (e) => this.failed.set(errorText(e)) });
  }

  /** While the driver has the trip open on the way, their phone says where the vehicle is every half minute. */
  private follow(x: WaterTrip): void {
    clearInterval(this.timer);
    this.following.set(['ON_WAY', 'COLLECTED'].includes(x.status) && x.driverUsername === this.username());
    if (!this.following()) return;
    const tell = async () => {
      try {
        const p = await currentPosition();
        this.water.post(`${this.at()}/position`, { latitude: p.lat, longitude: p.lng }).subscribe({ error: () => undefined });
      } catch {
        this.following.set(false);  // no signal or no permission; proof still asks for the place at the end
      }
    };
    this.timer = setInterval(tell, 30_000);
  }

  choose(m: Mode): void {
    this.mode.set(m);
    this.tried.set(false);
    this.proof.set({ ...NO_PROOF });
    const x = this.t();
    this.f = { paymentMode: 'CASH', instrumentNo: '', instrumentBank: '', instrumentDate: '', key: newKey(), vehicleId: '', slotDate: x?.slotDate || '', slotCode: '', reason: '', kl: x?.sizeKl ?? null, plantNo: '', receivedKl: x?.manifest?.collectedKl ?? null, receivedBy: '', slipNo: '', note: '' };
    const lost = (e: unknown) => this.notice.set({ tone: 'error', text: `The list could not be loaded: ${errorText(e)}` });
    if (m === 'send' && !this.vehicles()) everyRow<WaterVehicle>(this.water, '/trips/vehicles', { service: x!.service, active: true }).subscribe({ next: (v) => this.vehicles.set(v), error: lost });
    if (m === 'manifest') everyRow<WaterAsset>(this.water, '/network/assets', { kind: 'PLANT', status: 'WORKING' }).subscribe({ next: (p) => { this.plants.set(p); if (p.length === 1) this.f.plantNo = p[0].assetNo; }, error: lost });
    if (m === 'move') this.water.get<TripSlots>('/trips/slots', { service: x!.service, wardId: x!.wardId }).subscribe({ next: (s) => { this.slots.set(s); if (!s.days.some((d) => d.date === this.f.slotDate)) this.f.slotDate = s.days[0]?.date; }, error: lost });
  }

  slotsOn() {
    return this.slots()?.days.find((d) => d.date === this.f.slotDate)?.slots || [];
  }

  plant(): WaterAsset | undefined {
    return this.plants().find((p) => p.assetNo === this.f.plantNo);
  }

  differs(x: WaterTrip): boolean {
    const c = x.manifest?.collectedKl || 0;
    return Number(this.f.receivedKl) > 0 && Math.abs(Number(this.f.receivedKl) - c) > c / 10;
  }

  private problems(): Record<string, string> {
    const f = this.f;
    const p = this.proof();
    const all: Record<string, Record<string, string | false>> = {
      pay: { instrument: f.paymentMode !== 'CASH' && !f.instrumentNo.trim() && 'Enter the number', bank: ['CHEQUE', 'DD'].includes(f.paymentMode) && !f.instrumentBank.trim() && 'Enter the bank', idate: ['CHEQUE', 'DD'].includes(f.paymentMode) && !f.instrumentDate && 'Enter the date' },
      send: { vehicle: !f.vehicleId && 'Choose the vehicle' }, move: { slot: !f.slotCode && 'Choose a time' }, cancel: { reason: f.reason.trim().length < 5 && 'Say why (5 letters or more)' },
      done: { photo: !p.photoRef && 'Take a photo', place: p.latitude == null && 'Add this phone’s location', kl: this.t()?.service === 'DESLUDGING' && !(Number(f.kl) > 0) && 'Enter how much was taken out' },
      manifest: { plant: !f.plantNo && 'Choose the plant', received: !(Number(f.receivedKl) > 0) && 'Enter how much was received', receivedBy: f.receivedBy.trim().length < 2 && 'Name who received it', place: p.latitude == null && 'Add this phone’s location', note: !!this.t() && this.differs(this.t()!) && f.note.trim().length < 5 && 'Say why (5 letters or more)' },
    };
    return Object.fromEntries(Object.entries(all[this.mode()] || {}).filter(([, v]) => v)) as Record<string, string>;
  }

  err(field: string): string {
    return this.tried() ? this.problems()[field] || '' : '';
  }

  go(): void {
    this.tried.set(true);
    if (Object.keys(this.problems()).length) return;
    const f = this.f;
    const p = this.proof();
    const here = { photoRef: p.photoRef || null, latitude: p.latitude, longitude: p.longitude };
    const text = (v: string) => v.trim() || null;
    const calls: Record<string, [string, any, string]> = {
      pay: ['pay', { paymentMode: f.paymentMode, channel: 'COUNTER', idempotencyKey: f.key, instrumentNo: text(f.instrumentNo), instrumentBank: text(f.instrumentBank), instrumentDate: f.instrumentDate || null }, 'The payment is taken and the booking is confirmed'],
      send: ['send', { vehicleId: f.vehicleId }, 'The driver has the trip'], move: ['move', { slotDate: f.slotDate, slotCode: f.slotCode }, 'The time is changed'], cancel: ['cancel', { reason: f.reason.trim() }, 'The booking is cancelled'],
      done: ['done', { ...here, kl: this.t()!.service === 'DESLUDGING' ? String(f.kl) : null }, this.t()!.service === 'DESLUDGING' ? 'Saved. Take the load to the treatment plant' : 'The trip is done'],
      manifest: ['manifest', { ...here, plantNo: f.plantNo, receivedKl: String(f.receivedKl), receivedBy: f.receivedBy.trim(), slipNo: text(f.slipNo), note: text(f.note) }, 'The manifest is closed and the trip is done'],
    };
    const [path, body, done] = calls[this.mode()];
    this.send(this.water.post(`${this.at()}/${path}`, body), done);
  }

  async start(): Promise<void> {
    this.busy.set(true);
    let place: any = null;
    try {
      const p = await currentPosition();
      place = { latitude: p.lat, longitude: p.lng };
    } catch {
      /* it can leave without a position */
    }
    this.send(this.water.post(`${this.at()}/start`, place), 'The person is told the vehicle is on its way');
  }

  private send(call: Observable<any>, done: string): void {
    this.busy.set(true);
    call.subscribe({
      next: (r) => { this.busy.set(false); this.notice.set({ tone: 'ok', text: `${done}${r?.receiptNo && this.mode() === 'pay' ? `. Receipt ${r.receiptNo}` : ''}.` }); this.changed.emit(); this.load(); },
      error: (e) => { this.busy.set(false); this.notice.set({ tone: 'error', text: `Nothing was changed: ${errorText(e)}` }); },
    });
  }

  close(): void {
    if (!this.busy()) this.closed.emit();
  }
}
