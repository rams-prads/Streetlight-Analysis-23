import { Component, EventEmitter, Input, Output, inject } from '@angular/core';
import { Router } from '@angular/router';
import { GisPlaces } from '../../core/models/gis.model';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { GisI18nService } from './gis-i18n';
import { citizenLinks, rupees } from './gis-links';

/**
 * A citizen's own places, the first thing they see on the City Map: each property under their Property Tax account with its
 * tax, the water connection(s) on it with the bill, and open complaints, each with the button to act on it. A property with
 * no connection offers to apply for one.
 */
@Component({
  selector: 'app-gis-places-panel',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="gis-panel-head">
      <h2>{{ i18n.t('myPlaces') }}</h2>
      <p class="gis-muted">{{ i18n.t('myPlacesSub') }}</p>
    </div>
    <div class="gis-panel-body">
      @if (!places) {
        <div class="gis-place"><div class="gis-skeleton"></div><div class="gis-skeleton short"></div></div>
      } @else {
        @for (p of places.properties; track p.upin) {
          <article class="gis-place">
            <button type="button" class="gis-place-head" (click)="focus.emit(p.upin)" [disabled]="p.lat == null" [title]="i18n.t('showOnMap')">
              <span class="gis-place-pin"><app-icon name="ri-map-pin-2-fill" [size]="18"></app-icon></span>
              <span class="gis-place-text">
                <b>{{ p.doorNo || p.upin }}</b>
                <small>{{ p.address }}</small>
                <small>{{ p.upin }} · {{ i18n.t('ward') }} {{ p.wardNumber }}{{ p.wardName ? ' · ' + p.wardName : '' }}</small>
              </span>
              @if (p.lat != null) { <app-icon class="gis-place-go" name="ri-focus-3-line" [size]="18"></app-icon> }
            </button>
            @if (p.lat == null) { <p class="gis-note-inline"><app-icon name="ri-information-line" [size]="14"></app-icon> {{ i18n.t('noLocation') }}</p> }

            <div class="gis-place-row">
              <span class="gis-place-label"><app-icon name="ptx" [size]="15"></app-icon> {{ i18n.t('taxDue') }}</span>
              <b>{{ money(p.taxDue) }}</b>
              <span class="gis-chip" [class]="'gis-chip ' + p.taxStatus">{{ status(p.taxStatus) }}</span>
              <button type="button" class="gis-mini-btn" (click)="links.payTax(router, p.upin)">{{ p.taxDue > 0 ? i18n.t('payTax') : i18n.t('viewTax') }}</button>
            </div>

            @for (c of p.connections; track c.consumerNo) {
              <div class="gis-place-row">
                <span class="gis-place-label"><app-icon name="wtr" [size]="15"></app-icon> {{ i18n.t('waterDue') }} · {{ c.consumerNo }}</span>
                <b>{{ money(c.dues?.netPayable) }}</b>
                <span class="gis-chip" [class]="'gis-chip ' + c.paymentStatus">{{ status(c.paymentStatus) }}</span>
                <button type="button" class="gis-mini-btn" (click)="links.payWater(router, c.consumerNo)">{{ c.dues?.netPayable > 0 ? i18n.t('payWater') : i18n.t('viewWater') }}</button>
              </div>
            } @empty {
              @if (places.linkEnabled) {
                <div class="gis-place-row">
                  <span class="gis-place-label"><app-icon name="wtr" [size]="15"></app-icon> {{ i18n.t('noConnection') }}</span>
                  <button type="button" class="gis-mini-btn" (click)="links.applyWater(router)">{{ i18n.t('applyWater') }}</button>
                </div>
              }
            }

            @if (openComplaints(p).length) {
              <div class="gis-place-row">
                <span class="gis-place-label"><app-icon name="ri-feedback-line" [size]="15"></app-icon> {{ i18n.t('complaints') }}</span>
                <b>{{ openComplaints(p).length }}</b>
                @if (overdue(p)) { <span class="gis-chip OVERDUE">{{ i18n.t('overdue') }}</span> }
                <button type="button" class="gis-mini-btn" (click)="links.waterComplaints(router, openComplaints(p)[0].consumerNo)">{{ i18n.t('follow') }}</button>
              </div>
            }
          </article>
        } @empty {
          <div class="gis-place gis-place-empty">
            <app-icon name="ri-home-4-line" [size]="28"></app-icon>
            <p>{{ i18n.t('noPlaces') }}</p>
            <button type="button" class="gis-btn" (click)="router.navigate(['/modules/ptx', 'home'])">{{ i18n.t('addProperty') }}</button>
          </div>
        }
      }
    </div>
  `,
})
export class GisPlacesPanelComponent {
  i18n = inject(GisI18nService);
  router = inject(Router);
  links = citizenLinks;
  @Input() places: GisPlaces | null = null;
  @Output() focus = new EventEmitter<string>();

  money(v: number | null | undefined): string {
    return rupees(v, this.i18n.t('nothingDue'));
  }

  status(s: string): string {
    return s === 'PAID' ? this.i18n.t('paid') : s === 'ARREARS' ? this.i18n.t('arrears') : this.i18n.t('due');
  }

  openComplaints(p: any): any[] {
    return (p.complaints || []).filter((c: any) => c.status !== 'CLOSED');
  }

  overdue(p: any): boolean {
    return this.openComplaints(p).some((c) => c.state === 'OVERDUE');
  }
}
