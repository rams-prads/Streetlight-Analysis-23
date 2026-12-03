import { Component, EventEmitter, Input, Output, inject } from '@angular/core';
import { Router } from '@angular/router';
import { GisIdentify, GisWardSummary } from '../../core/models/gis.model';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { GisI18nService } from './gis-i18n';
import { citizenLinks } from './gis-links';

interface Tile {
  key: string;
  icon: string;
  label: string;
  value: string;
  sub: string;
  tone: 'ok' | 'warn' | 'bad' | 'quiet';
  act?: () => void;
  actLabel?: string;
}

/**
 * What is at the place clicked, as one card.
 * - A property (or a connection): its "passport". The address large, owner and number as chips, then one tile per service
 *   (property tax, each water bill, complaints) with its state as a coloured band and the amount large, and one main action.
 * - Open ground inside a ward: the ward at a glance (properties and how many have paid, water dues, open complaints).
 * Parts the user's role does not cover are absent: the server leaves them out.
 */
@Component({
  selector: 'app-gis-passport',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="gis-pp">
      <button type="button" class="gis-icon-btn gis-pp-close" (click)="closed.emit()" [attr.aria-label]="i18n.t('close')" [title]="i18n.t('close')">
        <app-icon name="close" [size]="20"></app-icon></button>

      @if (loading && !data?.property && !data?.connections?.length && !ward) {
        <div class="gis-pp-head"><div class="gis-skeleton"></div><div class="gis-skeleton short"></div></div>
        <div class="gis-pp-tiles"><div class="gis-skeleton tile"></div><div class="gis-skeleton tile"></div></div>
      } @else if (hasPlace()) {
        <header class="gis-pp-head">
          <p class="gis-eyebrow" [class.home]="data!.own">
            @if (data!.own) { <app-icon name="ri-home-4-fill" [size]="14"></app-icon> }
            {{ data!.own ? i18n.t('yours') : data!.property ? i18n.t('passport') : i18n.t('connectionOnly') }}
          </p>
          <h2>{{ heading() }}</h2>
          <p class="gis-pp-address">{{ subheading() }}</p>
          <div class="gis-pp-chips">
            @if (p()?.ownerNames) { <span class="gis-chip-soft"><app-icon name="ri-user-3-line" [size]="13"></app-icon>{{ p().ownerNames }}</span> }
            @if (p()?.upin) { <span class="gis-chip-soft mono">{{ p().upin }}</span> }
            @if (data!.ward) { <span class="gis-chip-soft">{{ i18n.t('ward') }} {{ data!.ward!.wardNumber }} · {{ data!.ward!.wardName }}</span> }
          </div>
        </header>

        <div class="gis-pp-tiles">
          @for (t of tiles(); track t.key) {
            <div class="gis-tile" [class]="'gis-tile ' + t.tone">
              <span class="gis-tile-label"><app-icon [name]="t.icon" [size]="15"></app-icon>{{ t.label }}</span>
              <b class="gis-tile-value">{{ t.value }}</b>
              <span class="gis-tile-sub">{{ t.sub }}</span>
              @if (t.act) { <button type="button" class="gis-tile-act" (click)="t.act()">{{ t.actLabel }} <app-icon name="ri-arrow-right-line" [size]="14"></app-icon></button> }
            </div>
          }
        </div>
        @if (!data!.property && data!.connections.length && !data!.own) {
          <p class="gis-note-inline"><app-icon name="ri-information-line" [size]="14"></app-icon>{{ i18n.t('noAccessProperty') }}</p>
        }
        @if (p()?.approximate) {
          <p class="gis-note-inline"><app-icon name="ri-shape-line" [size]="14"></app-icon>{{ i18n.t('approximateShort') }}</p>
        }

        <footer class="gis-pp-foot">
          @if (primary(); as a) {
            <button type="button" class="gis-btn solid wide" (click)="a.run()">{{ a.label }}</button>
          }
          <div class="gis-pp-links">
            @for (l of secondary(); track l.label) { <button type="button" class="gis-text-btn" (click)="l.run()">{{ l.label }}</button> }
          </div>
        </footer>
      } @else if (ward) {
        <header class="gis-pp-head">
          <p class="gis-eyebrow">{{ i18n.t('wardGlance') }}</p>
          <h2>{{ i18n.t('ward') }} {{ ward.wardNumber }} · {{ ward.wardName }}</h2>
          <p class="gis-pp-address">{{ ward.zoneName }}{{ ward.councillor ? ' · ' + i18n.t('councillor') + ' ' + ward.councillor : '' }}</p>
        </header>
        @if (ward.tax || ward.water) {
          <div class="gis-pp-tiles">
            @if (ward.tax; as t) {
              <div class="gis-tile quiet wide">
                <span class="gis-tile-label"><app-icon name="ri-government-line" [size]="15"></app-icon>{{ i18n.t('properties') }}</span>
                <b class="gis-tile-value">{{ t.properties }}</b>
                <span class="gis-tile-sub">{{ i18n.t('paidOf', { p: t.paid, n: t.properties }) }} · {{ i18n.money(t.totalDue) }} {{ i18n.t('toCollect') }}</span>
                <div class="gis-stack" role="img" [attr.aria-label]="t.paid + ' paid, ' + t.due + ' due, ' + t.arrears + ' in arrears'">
                  <span class="ok" [style.flex-grow]="t.paid"></span><span class="warn" [style.flex-grow]="t.due"></span><span class="bad" [style.flex-grow]="t.arrears"></span>
                </div>
              </div>
            }
            @if (ward.water; as w) {
              <div class="gis-tile quiet">
                <span class="gis-tile-label"><app-icon name="ri-drop-line" [size]="15"></app-icon>{{ i18n.t('connections') }}</span>
                <b class="gis-tile-value">{{ w.connections }}</b>
                <span class="gis-tile-sub">{{ i18n.t('withDues', { n: w.withDues }) }} · {{ i18n.money(w.totalDue) }}</span>
              </div>
              <div class="gis-tile" [class]="'gis-tile ' + (w.overdueComplaints ? 'bad' : w.openComplaints ? 'warn' : 'ok')">
                <span class="gis-tile-label"><app-icon name="ri-alarm-warning-line" [size]="15"></app-icon>{{ i18n.t('complaints') }}</span>
                <b class="gis-tile-value">{{ w.openComplaints }}</b>
                <span class="gis-tile-sub">{{ w.overdueComplaints ? i18n.t('overdueCount', { n: w.overdueComplaints }) : i18n.t('openCount', { n: w.openComplaints }) }}</span>
              </div>
            }
          </div>
        } @else {
          <p class="gis-muted gis-pp-pad">{{ i18n.t('noProperty') }}</p>
        }
        @if (ward.approximate) {
          <p class="gis-note-inline"><app-icon name="ri-shape-line" [size]="14"></app-icon>{{ i18n.t('approximateShort') }}</p>
        }
        <footer class="gis-pp-foot">
          @if (ward.bbox) { <button type="button" class="gis-btn solid wide" (click)="zoomWard.emit(ward)">{{ i18n.t('zoomWard') }}</button> }
        </footer>
      } @else if (data) {
        <header class="gis-pp-head">
          <p class="gis-eyebrow">{{ i18n.t('title') }}</p>
          <h2>{{ data.lat.toFixed(5) }}, {{ data.lng.toFixed(5) }}</h2>
        </header>
        <p class="gis-muted gis-pp-pad">{{ i18n.t('noProperty') }}</p>
      }
    </div>
  `,
})
export class GisPassportComponent {
  i18n = inject(GisI18nService);
  private router = inject(Router);
  private links = citizenLinks;
  @Input() data: GisIdentify | null = null;
  @Input() ward: GisWardSummary | null = null;
  @Input() loading = false;
  @Output() closed = new EventEmitter<void>();
  @Output() zoomWard = new EventEmitter<GisWardSummary>();
  @Output() showWard = new EventEmitter<string>();

  hasPlace(): boolean {
    return !!(this.data?.property || this.data?.connections?.length);
  }

  p(): any {
    return this.data?.property;
  }

  heading(): string {
    const p = this.p();
    if (p) return p.doorNo ? String(p.doorNo).split(',')[0] : p.upin;
    const c = this.data?.connections[0];
    return c ? c.consumerName : '';
  }

  subheading(): string {
    const p = this.p();
    if (p) {
      const rest = p.doorNo && String(p.doorNo).includes(',') ? String(p.doorNo).split(',').slice(1).join(',').trim() + ', ' : '';
      return rest + p.address;
    }
    const c = this.data?.connections[0];
    return c ? `${c.consumerNo} · ${c.address || ''}` : '';
  }

  private openComplaints(): any[] {
    return (this.data?.complaints || []).filter((c) => c.status !== 'CLOSED');
  }

  private toneOf(status: string | undefined, amount: number): Tile['tone'] {
    if (status === 'ARREARS') return 'bad';
    if (amount > 0 || status === 'DUE') return 'warn';
    return 'ok';
  }

  tiles(): Tile[] {
    const d = this.data!;
    const out: Tile[] = [];
    const p = this.p();
    if (p) {
      const amount = Number(p.dues?.netPayable ?? p.taxDue ?? 0);
      const status = p.paymentStatus || p.taxStatus;
      out.push({ key: 'tax', icon: 'ri-government-line', label: this.i18n.t('propertyTax'), tone: this.toneOf(status, amount),
        value: amount > 0 ? this.i18n.money(amount) : this.i18n.t('paid'), sub: amount > 0 ? this.i18n.status(status) : this.i18n.t('nothingDue') });
    }
    for (const c of d.connections) {
      const amount = Number(c.dues?.netPayable ?? 0);
      out.push({ key: c.consumerNo, icon: 'ri-drop-line', label: `${this.i18n.t('waterBill')} · ${c.consumerNo}`, tone: this.toneOf(c.paymentStatus, amount),
        value: amount > 0 ? this.i18n.money(amount) : this.i18n.t('paid'), sub: amount > 0 ? this.i18n.status(c.paymentStatus) : this.i18n.t('nothingDue') });
    }
    const open = this.openComplaints();
    const overdue = open.filter((c) => c.state === 'OVERDUE').length;
    out.push({ key: 'complaints', icon: 'ri-alarm-warning-line', label: this.i18n.t('complaints'), tone: overdue ? 'bad' : open.length ? 'warn' : 'ok',
      value: open.length ? String(open.length) : this.i18n.t('allClear'),
      sub: overdue ? this.i18n.t('overdueCount', { n: overdue }) : open.length ? `${open[0].complaintNo} · ${open[0].type}` : this.i18n.t('noComplaints'),
      ...(d.own && open.length ? { act: () => this.links.waterComplaints(this.router, open[0].consumerNo || d.connections[0]?.consumerNo), actLabel: this.i18n.t('follow') } : {}) });
    return out;
  }

  /** The one main action: what most needs doing here. */
  primary(): { label: string; run: () => void } | null {
    const d = this.data!;
    const p = this.p();
    if (d.own) {
      const water = d.connections.find((c) => Number(c.dues?.netPayable ?? 0) > 0);
      const taxDue = Number(p?.taxDue ?? 0);
      if (water) return { label: `${this.i18n.t('payWater')} · ${this.i18n.money(water.dues.netPayable)}`, run: () => this.links.payWater(this.router, water.consumerNo) };
      if (p && taxDue > 0) return { label: `${this.i18n.t('payTax')} · ${this.i18n.money(taxDue)}`, run: () => this.links.payTax(this.router, p.upin) };
      if (p) return { label: this.i18n.t('view'), run: () => this.links.payTax(this.router, p.upin) };
      return null;
    }
    if (p) return { label: this.i18n.t('openPtx'), run: () => this.router.navigate(['/modules/ptx', 'properties'], { queryParams: { upin: p.upin } }) };
    const c = d.connections[0];
    return c ? { label: this.i18n.t('openWater'), run: () => this.router.navigate(['/modules/wtr', 'connections'], { queryParams: { consumerNo: c.consumerNo } }) } : null;
  }

  secondary(): { label: string; run: () => void }[] {
    const d = this.data!;
    const out: { label: string; run: () => void }[] = [];
    const p = this.p();
    if (d.own) {
      if (p && Number(p.taxDue ?? 0) > 0 && d.connections.some((c) => Number(c.dues?.netPayable ?? 0) > 0)) {
        out.push({ label: this.i18n.t('payTax'), run: () => this.links.payTax(this.router, p.upin) });
      }
    } else if (p && d.connections[0]) {
      const c = d.connections[0];
      out.push({ label: this.i18n.t('openWater'), run: () => this.router.navigate(['/modules/wtr', 'connections'], { queryParams: { consumerNo: c.consumerNo } }) });
    }
    if (d.ward && !d.own) out.push({ label: this.i18n.t('wardSummary', { n: d.ward.wardNumber }), run: () => this.showWard.emit(d.ward!.wardId) });
    return out;
  }
}
