import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { tap } from 'rxjs';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { TripStatus, WaterTrip } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { moneyExact } from '../../../../shared/format/pj-format';
import { PJ_UI } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { dateText, whenText } from '../../call-utils';
import { WaterTripDrawerComponent } from '../../dialogs/trips/water-trip-drawer.component';
import { WaterTripFormComponent } from '../../dialogs/trips/water-trip-form.component';
import { TRIP_SERVICES, clockText, tripTag, wardOf } from '../../network-utils';

/** The bookings of tankers, desludging and jetting vehicles; with `mine`, the trips of the driver who is signed in (SRS WTR-FR-026, 027). */
@Component({
  selector: 'app-water-trips',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, WaterTripDrawerComponent, WaterTripFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" [attr.aria-label]="mine ? 'My trips' : 'Bookings'">
      <div class="wtr-kinds" role="group" aria-label="Which bookings">
        @for (g of groups; track g.status) { <button type="button" [attr.aria-pressed]="r.filters().status === g.status" (click)="r.setFilter('status', g.status)">{{ g.text }}@if (g.status) { <b>{{ countOf(g.status) }}</b> }</button> }
      </div>
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search bookings" placeholder="Booking, name, mobile, address or receipt" [(query)]="r.search" (search)="r.reload()" [filters]="chips()" (filtersClick)="r.filtersOpen.set(!r.filtersOpen())" (remove)="r.remove($event)" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        @if (!mine) { <button type="button" class="pj-btn pj-btn-main" (click)="booking.set(true)"><app-icon name="ri-add-line" [size]="18"></app-icon> Book for someone</button> }
      </div>
      @if (r.filtersOpen()) {
        <div class="ptx-filter-panel">
          <pj-field label="Service"><select class="pj-input" (change)="r.setFilter('service', $any($event.target).value)"><option value="">Any</option>@for (s of services; track s.code) { <option [value]="s.code" [selected]="r.filters().service === s.code">{{ s.en }}</option> }</select></pj-field>
          <pj-field label="Day"><input class="pj-input" type="date" [value]="r.filters().day" (change)="r.setFilter('day', $any($event.target).value)" /></pj-field>
          <pj-field label="Time"><select class="pj-input" (change)="r.setFilter('late', $any($event.target).value)"><option value="">Any</option><option value="true" [selected]="r.filters().late === 'true'">Past its time</option></select></pj-field>
          <div class="ptx-filter-panel-actions"><button type="button" class="pj-btn pj-btn-secondary" (click)="r.filtersOpen.set(false)">Close filters</button></div>
        </div>
      }
      @if (r.failed()) { <pj-error-state heading="We could not load the bookings" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Bookings, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Booking</th><th scope="col">For</th><th scope="col">When</th><th scope="col" class="pj-num pj-col-lg">Charge</th><th scope="col" class="pj-col-md">Vehicle</th><th scope="col">State</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="6" [columns]="6" [hideFrom]="{ md: [4], lg: [3] }"></tbody> } @else {
              <tbody>
                @for (t of r.rows(); track t.bookingNo) {
                  <tr class="pj-row" [class.selected]="opened() === t.bookingNo">
                    <td><button type="button" class="pj-row-link" (click)="opened.set(t.bookingNo)">{{ t.serviceEn }}</button><span class="pj-cell-sub">{{ t.bookingNo }}</span>@if (t.sizeKl) { <span class="ptx-cell-note">{{ t.sizeKl }} kL</span> }</td>
                    <td>{{ t.name }}<span class="ptx-cell-note">{{ mine ? t.address : wardOf(t) }}</span></td>
                    <td>{{ dateText(t.slotDate) }}<span class="ptx-cell-note">{{ span(t) }}</span></td>
                    <td class="pj-num pj-col-lg">{{ t.freeBecause ? 'Free' : money(t.charge) }}</td>
                    <td class="pj-col-md">{{ t.vehicle?.regNo || '–' }}</td>
                    <td><pj-tag [tone]="tag(t).tone">{{ tag(t).text }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-truck-line" [heading]="mine ? 'No trips here' : r.narrowed() ? 'No bookings match' : 'No bookings yet'" [text]="mine ? 'The water office gives you trips. Each one shows here as soon as you have it.' : 'People book on the portal; staff book for those who call or come in.'" /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="booking" many="bookings" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    @if (booking()) { <app-water-trip-form [access]="access" (closed)="booked($event)" /> }
    @if (opened(); as no) { <app-water-trip-drawer [bookingNo]="no" [permissions]="access.permissions" [username]="access.username" (closed)="opened.set('')" (changed)="r.load()" /> }
  `,
})
export class WaterTripsComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  @Input() mine = false;
  private water = inject(WaterService);
  readonly services = TRIP_SERVICES;
  readonly dateText = dateText;
  readonly wardOf = wardOf;
  readonly tag = tripTag;
  readonly money = (v: string) => moneyExact(Number(v));
  readonly notice = signal<PtxOutcome | null>(null);
  readonly booking = signal(false);
  readonly opened = signal('');
  readonly counts = signal<Partial<Record<TripStatus, number>>>({});
  groups: { status: string; text: string }[] = [];
  readonly list = new PtxRegister<WaterTrip, { status: string; service: string; day: string; late: string }>(
    (q) => this.water.get<Page<WaterTrip> & { counts: Partial<Record<TripStatus, number>> }>('/trips', { ...q, mine: this.mine || undefined }).pipe(tap((p) => this.counts.set(p.counts || {}))),
    { status: '', service: '', day: '', late: '' }, { service: (v) => TRIP_SERVICES.find((s) => s.code === v)?.en || v, day: (v) => dateText(v), late: () => 'Past its time' });

  ngOnInit(): void {
    this.groups = this.mine ? [{ status: 'SENT,ON_WAY,COLLECTED', text: 'To do' }, { status: 'DONE', text: 'Done' }, { status: '', text: 'All' }]
      : [{ status: '', text: 'All' }, { status: 'TO_PAY', text: 'To be paid' }, { status: 'BOOKED', text: 'Needs a vehicle' }, { status: 'SENT,ON_WAY,COLLECTED', text: 'With a vehicle' }, { status: 'DONE', text: 'Done' }];
    this.list.setFilter('status', this.groups[0].status);
  }

  /** The state is chosen with the buttons above, so it is not repeated as a chip. */
  chips() {
    return this.list.chips().filter((c) => c.id !== 'status');
  }

  countOf(statuses: string): number {
    return statuses.split(',').reduce((n, s) => n + (this.counts()[s as TripStatus] || 0), 0);
  }

  span(t: WaterTrip): string {
    const at = (v: string) => { const d = new Date(/Z|[+-]\d\d:\d\d$/.test(v) ? v : `${v}Z`); return clockText(`${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`); };
    return `${at(t.slotStartsAt)} to ${at(t.slotEndsAt)}`;
  }

  booked(t: WaterTrip | null): void {
    this.booking.set(false);
    if (!t) return;
    this.notice.set({ tone: 'ok', text: `${t.bookingNo} is booked for ${whenText(t.slotStartsAt)}.${t.status === 'TO_PAY' ? ` ${this.money(t.charge)} is still to be paid; the time is kept for a while.` : ''}` });
    this.opened.set(t.bookingNo);
    this.list.load();
  }
}
