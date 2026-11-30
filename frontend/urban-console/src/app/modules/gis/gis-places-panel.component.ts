import { Component, EventEmitter, Input, Output, inject } from '@angular/core';
import { Router } from '@angular/router';
import { GisPlaces } from '../../core/models/gis.model';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { GisI18nService } from './gis-i18n';
import { citizenLinks } from './gis-links';

interface Bill {
  key: string;
  icon: string;
  tone: string;
  title: string;
  sub: string;
  amount: number;
  status: string;
  pay: () => void;
}

/**
 * A citizen's welcome on the City Map: a greeting, what is due now across their places, each bill as a row they can tap to pay,
 * their properties to jump to on the map, and one main button for what most needs paying.
 */
@Component({
  selector: 'app-gis-places-panel',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="gis-panel-head gis-welcome-head">
      <p class="gis-muted">{{ i18n.t('hello') }}</p>
      <h2 class="gis-welcome-name">{{ name || i18n.t('myPlaces') }}</h2>
    </div>
    <div class="gis-panel-body">
      @if (!places) {
        <div class="gis-metrics"><div class="gis-skeleton tile"></div><div class="gis-skeleton tile"></div></div>
      } @else if (!places.properties.length) {
        <div class="gis-empty-state">
          <span class="gis-empty-icon"><app-icon name="ri-home-heart-line" [size]="26"></app-icon></span>
          <p>{{ i18n.t('noPlaces') }}</p>
          <button type="button" class="gis-btn solid" (click)="router.navigate(['/modules/ptx', 'home'])">{{ i18n.t('addProperty') }}</button>
        </div>
      } @else {
        <div class="gis-metrics">
          <div class="gis-metric" [class.warn]="totalDue() > 0"><span>{{ i18n.t('dueNow') }}</span><b>{{ totalDue() > 0 ? i18n.money(totalDue()) : i18n.t('nothingDue') }}</b></div>
          <div class="gis-metric"><span>{{ i18n.t('placesCount') }}</span><b>{{ places.properties.length }}</b></div>
        </div>

        <ul class="gis-bills">
          @for (b of bills(); track b.key) {
            <li>
              <button type="button" class="gis-bill" (click)="b.pay()">
                <span class="gis-bill-icon" [class]="'gis-bill-icon ' + b.tone"><app-icon [name]="b.icon" [size]="18"></app-icon></span>
                <span class="gis-bill-text"><b>{{ b.title }}</b><small>{{ b.sub }}</small></span>
                <span class="gis-bill-amount" [class]="'gis-bill-amount ' + b.status">{{ b.amount > 0 ? i18n.money(b.amount) : i18n.t('paid') }}</span>
                <app-icon class="gis-bill-go" name="ri-arrow-right-s-line" [size]="18"></app-icon>
              </button>
            </li>
          }
          @for (p of withoutWater(); track p.upin) {
            <li>
              <button type="button" class="gis-bill" (click)="links.applyWater(router)">
                <span class="gis-bill-icon quiet"><app-icon name="ri-drop-line" [size]="18"></app-icon></span>
                <span class="gis-bill-text"><b>{{ i18n.t('noConnection') }}</b><small>{{ short(p) }}</small></span>
                <span class="gis-bill-amount link">{{ i18n.t('applyWater') }}</span>
              </button>
            </li>
          }
          @if (openComplaints().length) {
            <li>
              <button type="button" class="gis-bill" (click)="links.waterComplaints(router, openComplaints()[0].consumerNo)">
                <span class="gis-bill-icon" [class]="'gis-bill-icon ' + (overdue() ? 'bad' : 'warn')"><app-icon name="ri-alarm-warning-line" [size]="18"></app-icon></span>
                <span class="gis-bill-text"><b>{{ i18n.t('complaints') }}</b>
                  <small>{{ overdue() ? i18n.t('overdueCount', { n: overdue() }) : i18n.t('openCount', { n: openComplaints().length }) }}</small></span>
                <span class="gis-bill-amount link">{{ i18n.t('follow') }}</span>
              </button>
            </li>
          }
        </ul>

        <h3 class="gis-eyebrow gis-places-title">{{ i18n.t('myPlaces') }}</h3>
        <div class="gis-place-chips">
          @for (p of places.properties; track p.upin) {
            <button type="button" class="gis-place-chip" (click)="focus.emit(p.upin)" [disabled]="p.lat == null" [title]="p.lat == null ? i18n.t('noLocation') : i18n.t('showOnMap')">
              <app-icon name="ri-map-pin-2-line" [size]="16"></app-icon>
              <span><b>{{ short(p) }}</b><small>{{ p.upin }} · {{ i18n.t('ward') }} {{ p.wardNumber }}</small></span>
            </button>
          }
        </div>

        @if (urgent(); as u) {
          <button type="button" class="gis-btn solid wide gis-pay-main" (click)="u.pay()">{{ i18n.t('payAmount', { a: i18n.money(u.amount) }) }}</button>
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
  @Input() name = '';
  @Output() focus = new EventEmitter<string>();

  short(p: any): string {
    return p.doorNo ? String(p.doorNo).split(',')[0] : p.upin;
  }

  bills(): Bill[] {
    const out: Bill[] = [];
    for (const p of this.places?.properties || []) {
      for (const c of p.connections || []) {
        const amount = Number(c.dues?.netPayable ?? 0);
        out.push({ key: c.consumerNo, icon: 'ri-drop-line', tone: amount > 0 ? (c.paymentStatus === 'ARREARS' ? 'bad' : 'warn') : 'ok',
          title: this.i18n.t('waterBill'), sub: `${c.consumerNo} · ${this.short(p)}`, amount, status: amount > 0 ? c.paymentStatus : 'PAID',
          pay: () => this.links.payWater(this.router, c.consumerNo) });
      }
      const tax = Number(p.taxDue ?? 0);
      out.push({ key: p.upin, icon: 'ri-government-line', tone: tax > 0 ? (p.taxStatus === 'ARREARS' ? 'bad' : 'warn') : 'ok',
        title: this.i18n.t('propertyTax'), sub: `${this.short(p)} · ${p.upin}`, amount: tax, status: tax > 0 ? p.taxStatus : 'PAID',
        pay: () => this.links.payTax(this.router, p.upin) });
    }
    // what is owed first, largest first; then what is paid
    return out.sort((a, b) => b.amount - a.amount);
  }

  totalDue(): number {
    return Math.round(this.bills().reduce((n, b) => n + Math.max(0, b.amount), 0) * 100) / 100;
  }

  urgent(): Bill | null {
    return this.bills().find((b) => b.amount > 0) || null;
  }

  withoutWater(): any[] {
    return this.places?.linkEnabled ? (this.places?.properties || []).filter((p) => !(p.connections || []).length) : [];
  }

  openComplaints(): any[] {
    return (this.places?.properties || []).flatMap((p) => (p.complaints || []).filter((c: any) => c.status !== 'CLOSED'));
  }

  overdue(): number {
    return this.openComplaints().filter((c) => c.state === 'OVERDUE').length;
  }
}
