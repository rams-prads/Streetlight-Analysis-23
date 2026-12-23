import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { tap } from 'rxjs';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { SepticTank, WaterTrip } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { PJ_UI } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { dateText, plural, whenText } from '../../call-utils';
import { WaterTankFormComponent } from '../../dialogs/trips/water-tank-form.component';
import { WaterTripFormComponent } from '../../dialogs/trips/water-trip-form.component';
import { wardOf } from '../../network-utils';

/** Septic tanks on the emptying cycle; each owner is told when theirs is due (SRS WTR-FR-027). */
@Component({
  selector: 'app-water-tanks',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, WaterTankFormComponent, WaterTripFormComponent],
  template: `
    @let r = list;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    <section class="ptx-register" aria-label="Septic tanks">
      <div class="wtr-kinds" role="group" aria-label="Which tanks">
        <button type="button" [attr.aria-pressed]="!!r.filters().due" (click)="r.setFilter('due', 'true')">Due soon <b>{{ dueCount() }}</b></button>
        <button type="button" [attr.aria-pressed]="!r.filters().due" (click)="r.setFilter('due', '')">All tanks</button>
      </div>
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search septic tanks" placeholder="Name, address, mobile or UPIN" [(query)]="r.search" (search)="r.reload()" [filters]="[]" [showFilters]="false" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        @if (canManage) { <button type="button" class="pj-btn pj-btn-main" (click)="editing.set({ t: null })"><app-icon name="ri-add-line" [size]="18"></app-icon> Add a tank</button> }
      </div>
      @if (r.failed()) { <pj-error-state heading="We could not load the septic tanks" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Septic tanks, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Owner</th><th scope="col">Address</th><th scope="col" class="pj-col-md">Last emptied</th><th scope="col">Next</th><th scope="col"><span class="pj-sr-only">Book</span></th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="5" [columns]="5" [hideFrom]="{ md: [2], lg: [] }"></tbody> } @else {
              <tbody>
                @for (t of r.rows(); track t.id) {
                  <tr>
                    <td>@if (canManage) { <button type="button" class="pj-row-link" (click)="editing.set({ t })">{{ t.name }}</button> } @else { <b>{{ t.name }}</b> }<span class="ptx-cell-note">{{ t.mobile }}</span></td>
                    <td>{{ t.address }}<span class="ptx-cell-note">{{ wardOf(t) }}</span></td><td class="pj-col-md">{{ t.lastEmptiedOn ? dateText(t.lastEmptiedOn) : 'Not known' }}<span class="ptx-cell-note">every {{ plural(t.everyMonths, 'month') }}</span></td>
                    <td>@if (!t.isActive) { <pj-tag tone="neutral">Not in use</pj-tag> } @else { <pj-tag [tone]="t.overdue ? 'problem' : t.due ? 'pending' : 'done'">{{ t.overdue ? 'Overdue' : t.due ? 'Due soon' : 'Fine' }}</pj-tag><span class="ptx-cell-note">{{ dateText(t.nextDueOn) }}</span> }</td>
                    <td>@if (t.bookingNo) { <span class="pj-cell-sub">{{ t.bookingNo }}</span> } @else if (t.isActive) { <button type="button" class="pj-btn pj-btn-secondary" (click)="booking.set(t)" [attr.aria-label]="'Book the emptying for ' + t.name">Book it</button> }</td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-recycle-line" [heading]="r.filters().due ? 'No tank is due soon' : 'No septic tanks yet'" text="Add the tanks of homes that have no sewer. Owners are told when theirs is due." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="tank" many="tanks" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    @if (editing(); as e) { <app-water-tank-form [access]="access" [tank]="e.t" (closed)="saved($event)" /> }
    @if (booking(); as t) { <app-water-trip-form [access]="access" [tank]="t" (closed)="booked($event)" /> }
  `,
})
export class WaterTanksComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly plural = plural;
  readonly dateText = dateText;
  readonly wardOf = wardOf;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly dueCount = signal(0);
  readonly editing = signal<{ t: SepticTank | null } | null>(null);
  readonly booking = signal<SepticTank | null>(null);
  readonly list = new PtxRegister<SepticTank, { due: string }>((q) => this.water.get<Page<SepticTank> & { dueCount: number }>('/trips/tanks', q).pipe(tap((p) => this.dueCount.set(p.dueCount || 0))), { due: 'true' }, {});

  ngOnInit(): void {
    this.list.load();
  }

  get canManage(): boolean {
    return this.access.permissions.includes('trip.dispatch');
  }

  saved(r: { message: string } | null): void {
    this.editing.set(null);
    if (!r) return;
    this.notice.set({ tone: 'ok', text: `${r.message}.` });
    this.list.load();
  }

  booked(t: WaterTrip | null): void {
    this.booking.set(null);
    if (!t) return;
    this.notice.set({ tone: 'ok', text: `${t.bookingNo} is booked for ${whenText(t.slotStartsAt)}.${t.status === 'TO_PAY' ? ' It is confirmed once the charge is paid.' : ''}` });
    this.list.load();
  }
}
