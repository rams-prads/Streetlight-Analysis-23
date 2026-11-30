import { Component, EventEmitter, Input, Output, inject } from '@angular/core';
import { Router } from '@angular/router';
import { GisIdentify } from '../../core/models/gis.model';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { GisI18nService } from './gis-i18n';
import { citizenLinks, rupees } from './gis-links';

/**
 * "At this place": one card that joins the modules for the spot clicked. The ward, then the property and its tax, then the
 * water connection(s) on it and their bills, then open complaints, each with a way into its own module. A part the user's role
 * does not cover is simply absent (the server leaves it out).
 */
@Component({
  selector: 'app-gis-info-card',
  standalone: true,
  imports: [IconComponent],
  template: `
    <header class="gis-card-head">
      <div>
        <p class="gis-eyebrow">{{ data?.own ? i18n.t('yours') : i18n.t('here') }}</p>
        <h2>
          @if (data?.property) { {{ data!.property.upin }} }
          @else if (data?.connections?.length) { {{ data!.connections[0].consumerNo }} }
          @else if (data?.ward) { {{ i18n.t('ward') }} {{ data!.ward!.wardNumber }} }
          @else { {{ coords() }} }
        </h2>
        @if (data?.ward) {
          <p class="gis-muted">{{ i18n.t('ward') }} {{ data!.ward!.wardNumber }} · {{ data!.ward!.wardName }} · {{ data!.ward!.zoneName }}</p>
        }
      </div>
      <button type="button" class="gis-icon-btn" (click)="closed.emit()" [attr.aria-label]="i18n.t('close')" [title]="i18n.t('close')">
        <app-icon name="close" [size]="20"></app-icon>
      </button>
    </header>

    @if (loading) {
      <div class="gis-card-body"><div class="gis-skeleton"></div><div class="gis-skeleton short"></div></div>
    } @else if (data) {
      <div class="gis-card-body">
        @if (data.property; as p) {
          <section class="gis-card-sec">
            <h3><app-icon name="ptx" [size]="16"></app-icon> {{ i18n.t('property') }}</h3>
            <p class="gis-strong">{{ p.doorNo ? p.doorNo + ', ' : '' }}{{ p.address }}</p>
            @if (p.ownerNames) { <p class="gis-muted">{{ i18n.t('owner') }}: {{ p.ownerNames }}</p> }
            <div class="gis-due-row">
              <span>{{ i18n.t('taxDue') }}</span>
              <b>{{ due(p.dues?.netPayable ?? p.taxDue) }}</b>
              <span class="gis-chip" [class]="'gis-chip ' + (p.paymentStatus || p.taxStatus)">{{ status(p.paymentStatus || p.taxStatus) }}</span>
            </div>
            @if (p.approximate) {
              <p class="gis-note-inline"><app-icon name="ri-information-line" [size]="14"></app-icon> {{ i18n.t('approximateShort') }}</p>
            }
            @if (data.own) {
              <button type="button" class="gis-btn solid" (click)="links.payTax(router, p.upin)">{{ (p.taxDue ?? 0) > 0 ? i18n.t('payTax') : i18n.t('viewTax') }}
                <app-icon name="ri-arrow-right-line" [size]="16"></app-icon></button>
            } @else {
              <button type="button" class="gis-btn" (click)="openProperty(p.upin)">{{ i18n.t('openPtx') }}
                <app-icon name="ri-arrow-right-line" [size]="16"></app-icon></button>
            }
          </section>
        } @else if (data.connections.length) {
          <p class="gis-muted gis-card-sec">{{ i18n.t('noAccessProperty') }}</p>
        }

        @for (c of data.connections; track c.consumerNo) {
          <section class="gis-card-sec">
            <h3><app-icon name="wtr" [size]="16"></app-icon> {{ i18n.t('water') }}</h3>
            <p class="gis-strong">{{ c.consumerNo }} · {{ c.consumerName }}</p>
            <p class="gis-muted">{{ c.category }} · {{ c.status }}{{ c.isMetered ? ' · metered' : '' }}</p>
            <div class="gis-due-row">
              <span>{{ i18n.t('waterDue') }}</span>
              <b>{{ due(c.dues?.netPayable) }}</b>
              <span class="gis-chip" [class]="'gis-chip ' + c.paymentStatus">{{ status(c.paymentStatus) }}</span>
            </div>
            @if (data.own) {
              <button type="button" class="gis-btn solid" (click)="links.payWater(router, c.consumerNo)">{{ (c.dues?.netPayable ?? 0) > 0 ? i18n.t('payWater') : i18n.t('viewWater') }}
                <app-icon name="ri-arrow-right-line" [size]="16"></app-icon></button>
            } @else {
              <button type="button" class="gis-btn" (click)="openConnection(c.consumerNo)">{{ i18n.t('openWater') }}
                <app-icon name="ri-arrow-right-line" [size]="16"></app-icon></button>
            }
          </section>
        }

        @if (data.property || data.connections.length) {
          <section class="gis-card-sec">
            <h3><app-icon name="ri-feedback-line" [size]="16"></app-icon> {{ i18n.t('complaints') }}</h3>
            @for (c of openComplaints(); track c.complaintNo) {
              <p class="gis-complaint"><span class="gis-chip" [class]="'gis-chip ' + c.state">{{ c.state === 'OVERDUE' ? i18n.t('overdue') : i18n.t('open') }}</span>
                {{ c.complaintNo }} · {{ c.type }}</p>
            } @empty {
              <p class="gis-muted">{{ i18n.t('noComplaints') }}</p>
            }
          </section>
        } @else {
          <p class="gis-muted gis-card-sec">{{ i18n.t('noProperty') }}</p>
        }
      </div>
    }
  `,
})
export class GisInfoCardComponent {
  i18n = inject(GisI18nService);
  router = inject(Router);
  links = citizenLinks;
  @Input() data: GisIdentify | null = null;
  @Input() loading = false;
  @Output() closed = new EventEmitter<void>();

  coords(): string {
    return this.data ? `${this.data.lat.toFixed(5)}, ${this.data.lng.toFixed(5)}` : '';
  }

  openComplaints(): any[] {
    return (this.data?.complaints || []).filter((c) => c.status !== 'CLOSED');
  }

  due(amount: number | null | undefined): string {
    return rupees(amount, this.i18n.t('nothingDue'));
  }

  status(s: string): string {
    return s === 'PAID' ? this.i18n.t('paid') : s === 'ARREARS' ? this.i18n.t('arrears') : this.i18n.t('due');
  }

  openProperty(upin: string): void {
    this.router.navigate(['/modules/ptx', 'properties'], { queryParams: { upin } });
  }

  openConnection(consumerNo: string): void {
    this.router.navigate(['/modules/wtr', 'connections'], { queryParams: { consumerNo } });
  }
}
