import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../../core/models/ptx.model';
import { WaterAccess } from '../../../../core/models/water.model';
import { WaterOperator, WaterVehicle } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { PJ_UI } from '../../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../../property-tax/shared/ptx-register';
import { dateText, plural, whenText } from '../../call-utils';
import { WaterOperatorFormComponent } from '../../dialogs/trips/water-operator-form.component';
import { WaterVehicleFormComponent } from '../../dialogs/trips/water-vehicle-form.component';
import { WaterNetMapComponent } from '../../parts/water-net-map.component';

/** The vehicles, where each was last seen, and the licensed operators that run them (SRS WTR-FR-026, 027). */
@Component({
  selector: 'app-water-fleet',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxOutcomeComponent, WaterNetMapComponent, WaterOperatorFormComponent, WaterVehicleFormComponent],
  template: `
    @let r = vehicles;
    @let o = operators;
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    @if (pins().length) { <section class="ptx-home-panel wtr-section"><h2 class="wtr-block-title">Where the vehicles were last seen</h2><app-water-net-map [small]="true" [pins]="pins()" label="Map of the vehicles" /></section> }
    <section class="ptx-register" aria-labelledby="fleet-veh">
      <h2 class="wtr-block-title" id="fleet-veh">Vehicles</h2>
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search vehicles" placeholder="Registration, operator or driver" [(query)]="r.search" (search)="r.reload()" [filters]="[]" [showFilters]="false" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
        @if (canManage) { <button type="button" class="pj-btn pj-btn-main" (click)="vehicle.set({ v: null })"><app-icon name="ri-add-line" [size]="18"></app-icon> Add a vehicle</button> }
      </div>
      @if (r.failed()) { <pj-error-state heading="We could not load the vehicles" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Vehicles, {{ r.total() }} found</caption>
            <thead><tr><th scope="col">Vehicle</th><th scope="col" class="pj-num pj-col-md">Holds</th><th scope="col">Driver</th><th scope="col" class="pj-col-md">Operator</th><th scope="col" class="pj-col-lg">Last seen</th><th scope="col">State</th></tr></thead>
            @if (r.loading()) { <tbody pjSkeletonRows [rows]="4" [columns]="6" [hideFrom]="{ md: [1, 3], lg: [4] }"></tbody> } @else {
              <tbody>
                @for (v of r.rows(); track v.id) {
                  <tr>
                    <td>@if (canManage) { <button type="button" class="pj-row-link pj-mono" (click)="vehicle.set({ v })">{{ v.regNo }}</button> } @else { <b class="pj-mono">{{ v.regNo }}</b> }<span class="ptx-cell-note">{{ v.serviceEn }}</span></td>
                    <td class="pj-num pj-col-md">{{ v.capacityKl ? v.capacityKl + ' kL' : '–' }}</td><td>@if (v.driverName || v.driverUsername) { {{ v.driverName || v.driverUsername }} } @else { <span class="wtr-late">None</span> }</td>
                    <td class="pj-col-md">{{ v.operatorName || 'The city' }}@if (v.licenceExpired) { <span class="ptx-cell-note wtr-late">Licence not valid</span> }</td>
                    <td class="pj-col-lg">{{ v.seenAt ? whenText(v.seenAt) : 'Never' }}</td>
                    <td><pj-tag [tone]="!v.isActive ? 'neutral' : v.onTrip ? 'pending' : 'done'">{{ !v.isActive ? 'Not in service' : v.onTrip ? 'On a trip' : 'Free' }}</pj-tag>@if (v.onTrip) { <span class="pj-cell-sub">{{ v.onTrip }}</span> }</td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-truck-line" [heading]="r.narrowed() ? 'No vehicles match' : 'No vehicles yet'" text="Until a vehicle is added, nobody can book." /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="vehicle" many="vehicles" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <section class="ptx-register" aria-labelledby="fleet-opr">
      <h2 class="wtr-block-title" id="fleet-opr">Licensed operators</h2>
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search operators" placeholder="Name or licence number" [(query)]="o.search" (search)="o.reload()" [filters]="[]" [showFilters]="false" [updatedAt]="o.loadedAt()" (refresh)="o.load()" />
        @if (canManage) { <button type="button" class="pj-btn pj-btn-secondary" (click)="operator.set({ o: null })"><app-icon name="ri-add-line" [size]="18"></app-icon> Add an operator</button> }
      </div>
      @if (o.failed()) { <pj-error-state heading="We could not load the operators" (retry)="o.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="o.loading()">
            <caption class="pj-sr-only">Operators, {{ o.total() }} found</caption>
            <thead><tr><th scope="col">Operator</th><th scope="col">Licence</th><th scope="col" class="pj-num pj-col-md">Vehicles</th><th scope="col">State</th></tr></thead>
            @if (o.loading()) { <tbody pjSkeletonRows [rows]="2" [columns]="4" [hideFrom]="{ md: [2], lg: [] }"></tbody> } @else {
              <tbody>
                @for (x of o.rows(); track x.id) {
                  <tr>
                    <td>@if (canManage) { <button type="button" class="pj-row-link" (click)="operator.set({ o: x })">{{ x.name }}</button> } @else { <b>{{ x.name }}</b> }<span class="ptx-cell-note">{{ x.mobile || '' }}</span></td>
                    <td class="pj-mono">{{ x.licenceNo }}<span class="ptx-cell-note" [class.wtr-late]="x.expired">{{ x.expired ? 'ended' : 'until' }} {{ dateText(x.licenceUntil) }}</span></td><td class="pj-num pj-col-md">{{ x.vehicles }}</td>
                    <td><pj-tag [tone]="!x.isActive ? 'neutral' : x.expired ? 'problem' : 'done'">{{ !x.isActive ? 'Not working for the city' : x.expired ? 'Licence ended' : 'Licensed' }}</pj-tag></td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!o.loading() && !o.rows().length) { <pj-empty-state icon="ri-profile-line" heading="No operators" text="Add the private operators licensed to empty septic tanks." /> }
          <pj-pagination [loading]="o.loading()" [total]="o.total()" [skip]="o.skip()" [limit]="o.limit()" one="operator" many="operators" (skipChange)="o.setSkip($event)" (limitChange)="o.setLimit($event)" />
        </div>
      }
    </section>
    @if (vehicle(); as e) { <app-water-vehicle-form [vehicle]="e.v" (closed)="saved($event)" /> }
    @if (operator(); as e) { <app-water-operator-form [operator]="e.o" (closed)="saved($event)" /> }
  `,
})
export class WaterFleetComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  private water = inject(WaterService);
  readonly dateText = dateText;
  readonly whenText = whenText;
  readonly plural = plural;
  readonly notice = signal<PtxOutcome | null>(null);
  readonly vehicle = signal<{ v: WaterVehicle | null } | null>(null);
  readonly operator = signal<{ o: WaterOperator | null } | null>(null);
  readonly vehicles = new PtxRegister<WaterVehicle>((q) => this.water.get<Page<WaterVehicle>>('/trips/vehicles', q), {}, {});
  readonly operators = new PtxRegister<WaterOperator>((q) => this.water.get<Page<WaterOperator>>('/trips/operators', q), {}, {});
  readonly pins = computed(() => this.vehicles.rows().filter((v) => v.isActive && v.latitude != null).map((v) => ({ latitude: v.latitude!, longitude: v.longitude!, text: v.regNo })));

  ngOnInit(): void {
    this.vehicles.load();
    this.operators.load();
  }

  get canManage(): boolean {
    return this.access.permissions.includes('trip.dispatch');
  }

  saved(r: { message: string } | null): void {
    this.vehicle.set(null);
    this.operator.set(null);
    if (!r) return;
    this.notice.set({ tone: 'ok', text: `${r.message}.` });
    this.ngOnInit();
  }
}
