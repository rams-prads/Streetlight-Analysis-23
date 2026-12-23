import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess, WaterReceipt } from '../../../../core/models/water.model';
import { WaterTrip } from '../../../../core/models/water-network.model';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { WaterService } from '../../../../core/services/water.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, PaginationComponent, TagComponent } from '../../../../shared/ui';
import { GrvRateComponent } from '../../../grievance/parts/grv-rate.component';
import { PtxOutcome, PtxOutcomeComponent } from '../../../property-tax/shared/ptx-register';
import { whenText } from '../../call-utils';
import { tripTag } from '../../network-utils';
import { WaterNetMapComponent } from '../../parts/water-net-map.component';
import { WaterDocumentComponent } from '../../water-document.component';
import { errorText } from '../../water-utils';
import { TripFor, WaterTripFormComponent } from './water-trip-form.component';

/** A citizen's own tanker, septic tank and sewer cleaning bookings: book, pay, follow the vehicle, or cancel (SRS WTR-FR-026, 027). */
@Component({
  selector: 'app-water-citizen-trips',
  standalone: true,
  imports: [FormsModule, ConfirmationComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, PaginationComponent, TagComponent, PtxOutcomeComponent, GrvRateComponent, WaterDocumentComponent, WaterNetMapComponent, WaterTripFormComponent],
  host: { class: 'pj-citizen-section' },
  template: `
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    @if (receipt(); as r) {
      @if (showReceipt()) {
        <button type="button" class="pj-link pj-citizen-back" (click)="showReceipt.set(false)">{{ L('Back', 'వెనక్కి') }}</button>
        <app-water-document kind="RECEIPT" [receipt]="r"></app-water-document>
      } @else {
        <pj-confirmation [heading]="L('Paid and booked', 'చెల్లించారు, బుక్ అయింది')" [refLabel]="L('Your receipt number', 'మీ రసీదు సంఖ్య')" [reference]="r.receiptNo">
          <p>{{ L('You get an SMS when the vehicle is on its way.', 'వాహనం బయలుదేరినప్పుడు SMS వస్తుంది.') }}</p>
          <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="showReceipt.set(true)">{{ L('See the receipt', 'రసీదు చూడండి') }}</button><button type="button" class="pj-btn pj-btn-secondary" (click)="receipt.set(null)">{{ L('My bookings', 'నా బుకింగ్‌లు') }}</button></div>
          <app-grv-rate kind="PAYMENT" [reference]="r.receiptNo" [question]="L('How was paying today?', 'ఈ రోజు చెల్లింపు ఎలా జరిగింది?')" />
        </pj-confirmation>
      }
    } @else if (order(); as o) {
      <section class="pj-citizen-card">
        <h2 class="pj-heading">{{ L('Confirm your payment', 'మీ చెల్లింపును నిర్ధారించండి') }}</h2>
        <p class="pj-citizen-note">Stand-in payment gateway in this release. Order {{ o.orderId }}, for booking {{ o.bookingNo }}.</p>
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="confirm('SUCCESS')" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Pay', 'చెల్లించండి') }} {{ money(o.amount) }}</button><button type="button" class="pj-btn pj-btn-secondary" (click)="confirm('FAILURE')" [disabled]="busy()">{{ L('Pay later', 'తర్వాత చెల్లిస్తాను') }}</button></div>
      </section>
    } @else {
      <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="booking.set(true)">{{ L('Book a vehicle', 'వాహనం బుక్ చేయండి') }}</button></div>
      @if (failed()) { <pj-error-state [heading]="L('We could not load your bookings', 'మీ బుకింగ్‌లు లోడ్ కాలేదు')" (retry)="load()" /> }
      @else {
        @for (t of trips(); track t.bookingNo) {
          <article class="pj-citizen-card wtr-trip">
            <div class="wtr-section-head"><h2 class="pj-heading">{{ L(t.serviceEn, t.serviceTe) }}{{ t.sizeKl ? ', ' + t.sizeKl + ' kL' : '' }}</h2><pj-tag [tone]="tag(t).tone">{{ tag(t).text }}</pj-tag></div>
            <p><b>{{ whenText(t.slotStartsAt) }}</b><span class="ptx-cell-note">{{ t.bookingNo }}, {{ t.address }}</span></p>
            <p>{{ t.freeBecause ? L('Free: ' + t.freeBecause, 'ఉచితం') : money(t.charge) }}@if (t.receiptNo) { <span class="ptx-cell-note">{{ L('Receipt', 'రసీదు') }} {{ t.receiptNo }}</span> }@if (t.refundWaiting) { <span class="ptx-cell-note">{{ L('Your refund is waiting for approval', 'మీ వాపసు ఆమోదం కోసం వేచి ఉంది') }}</span> }</p>
            @if (t.status === 'ON_WAY') {
              <p role="status">{{ t.vehicle?.regNo }} {{ L('is on its way.', 'బయలుదేరింది.') }}</p>
              @if (pinsOf(t).length) { <app-water-net-map [small]="true" [pins]="pinsOf(t)" [label]="L('Map of where the vehicle is', 'వాహనం ఉన్న చోటు')" /> }
              <button type="button" class="pj-btn pj-btn-secondary wtr-fit" (click)="load()">{{ L('Where is it now?', 'ఇప్పుడు ఎక్కడ ఉంది?') }}</button>
            }
            @if (cancelling() === t.bookingNo) {
              <pj-field [label]="L('Why are you cancelling?', 'ఎందుకు రద్దు చేస్తున్నారు?')" [error]="reasonError()"><input class="pj-input" maxlength="300" [(ngModel)]="reason" autocomplete="off" /></pj-field>
              <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-danger-fill" (click)="cancel(t)" [disabled]="busy()">{{ L('Cancel the booking', 'బుకింగ్ రద్దు చేయండి') }}</button><button type="button" class="pj-btn pj-btn-secondary" (click)="cancelling.set('')">{{ L('Keep it', 'ఉంచండి') }}</button></div>
            } @else if (['TO_PAY', 'BOOKED', 'SENT'].includes(t.status)) {
              <div class="pj-btn-row">@if (t.status === 'TO_PAY') { <button type="button" class="pj-btn pj-btn-main" (click)="pay(t)" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Pay', 'చెల్లించండి') }} {{ money(t.charge) }}</button> }<button type="button" class="pj-btn pj-btn-secondary" (click)="ask(t)">{{ L('Cancel', 'రద్దు') }}</button></div>
            }
          </article>
        } @empty { @if (loaded()) { <pj-empty-state icon="ri-truck-line" [heading]="L('No bookings yet', 'ఇంకా బుకింగ్‌లు లేవు')" [text]="L('Book a water tanker, the emptying of a septic tank, or the cleaning of a blocked sewer.', 'నీటి ట్యాంకర్, సెప్టిక్ ట్యాంక్ లేదా మురుగు కాలువ శుభ్రత బుక్ చేయండి.')" /> } }
        @if (total() > limit()) { <pj-pagination [total]="total()" [skip]="skip()" [limit]="limit()" one="booking" many="bookings" (skipChange)="skip.set($event); load()" (limitChange)="limit.set($event); skip.set(0); load()" /> }
      }
    }
    @if (booking()) { <app-water-trip-form [access]="access()" [staff]="false" [lang]="i18n.lang()" [who]="who()" (closed)="booked($event)" /> }
  `,
})
export class WaterCitizenTripsComponent implements OnInit {
  readonly access = input.required<WaterAccess>();
  readonly who = input<TripFor>({});
  private water = inject(WaterService);
  readonly i18n = inject(WaterI18nService);
  readonly whenText = whenText;
  readonly money = (v: string | number) => moneyExact(Number(v));
  readonly trips = signal<WaterTrip[]>([]);
  readonly total = signal(0);
  readonly skip = signal(0);
  readonly limit = signal(5);
  readonly loaded = signal(false);
  readonly failed = signal(false);
  readonly booking = signal(false);
  readonly busy = signal(false);
  readonly notice = signal<PtxOutcome | null>(null);
  readonly order = signal<{ orderId: string; amount: string; bookingNo: string } | null>(null);
  readonly receipt = signal<WaterReceipt | null>(null);
  readonly showReceipt = signal(false);
  readonly cancelling = signal('');
  readonly reasonError = signal('');
  readonly tag = (t: WaterTrip) => tripTag(t, this.i18n.lang());
  reason = '';

  L = (en: string, te: string) => (this.i18n.lang() === 'te' ? te : en);

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.water.get<Page<WaterTrip>>('/trips', { skip: this.skip(), limit: this.limit() }).subscribe({ next: (p) => { this.trips.set(p.items); this.total.set(p.total); this.loaded.set(true); }, error: () => this.failed.set(true) });
  }

  pinsOf(t: WaterTrip) {
    const v = t.vehicle;
    return [...(t.latitude != null ? [{ latitude: t.latitude, longitude: t.longitude!, text: this.L('You', 'మీరు') }] : []), ...(v?.latitude != null ? [{ latitude: v.latitude, longitude: v.longitude!, text: v.regNo }] : [])];
  }

  booked(t: WaterTrip | null): void {
    this.booking.set(false);
    if (!t) return;
    this.skip.set(0);
    this.load();
    if (t.status === 'TO_PAY') this.pay(t);
    else this.notice.set({ tone: 'ok', text: this.L(`${t.bookingNo} is booked for ${whenText(t.slotStartsAt)}. There is nothing to pay.`, `${t.bookingNo} బుక్ అయింది: ${whenText(t.slotStartsAt)}. చెల్లించాల్సింది లేదు.`) });
  }

  pay(t: WaterTrip): void {
    this.notice.set(null);
    this.act(this.water.post<any>(`/trips/${encodeURIComponent(t.bookingNo)}/pay-online`, {}), (o) => this.order.set({ ...o, bookingNo: t.bookingNo }), 'The payment was not started');
  }

  confirm(outcome: 'SUCCESS' | 'FAILURE'): void {
    this.act(this.water.post<any>('/payments/online/stub-gateway', { orderId: this.order()!.orderId, outcome }), (r) => {
      this.order.set(null);
      if (r.receipt) this.receipt.set(r.receipt);
      else this.notice.set({ tone: 'warn', text: this.L('No money was taken. The time is kept for a while; pay to confirm the booking.', 'డబ్బు తీసుకోలేదు. సమయం కొంతసేపు ఉంచుతాం; నిర్ధారణకు చెల్లించండి.') });
      this.load();
    }, 'The payment could not be confirmed. Check your bookings before paying again');
  }

  ask(t: WaterTrip): void {
    this.reason = '';
    this.reasonError.set('');
    this.cancelling.set(t.bookingNo);
  }

  cancel(t: WaterTrip): void {
    if (this.reason.trim().length < 5) {
      this.reasonError.set(this.L('Say why (5 letters or more)', 'కారణం రాయండి (5 అక్షరాలు)'));
      return;
    }
    this.act(this.water.post<WaterTrip>(`/trips/${encodeURIComponent(t.bookingNo)}/cancel`, { reason: this.reason.trim() }), (x) => {
      this.cancelling.set('');
      this.notice.set({ tone: 'ok', text: this.L(`${x.bookingNo} is cancelled.${x.refundWaiting ? ' Your money comes back once the refund is approved.' : ''}`, `${x.bookingNo} రద్దు అయింది.`) });
      this.load();
    }, 'Nothing was cancelled');
  }

  private act<T>(call: import('rxjs').Observable<T>, then: (r: T) => void, failed: string): void {
    this.busy.set(true);
    call.subscribe({ next: (r) => { this.busy.set(false); then(r); }, error: (e) => { this.busy.set(false); this.notice.set({ tone: 'error', text: `${failed}: ${errorText(e)}` }); } });
  }
}
