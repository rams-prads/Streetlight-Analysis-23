import { NgTemplateOutlet } from '@angular/common';
import { Component, EventEmitter, Input, Output, inject } from '@angular/core';
import { Router } from '@angular/router';
import { GisIdentify, GisSuspect, GisTrade, GisWardSummary } from '../../core/models/gis.model';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { GisI18nService } from './gis-i18n';
import { GisDrawn } from './gis-drawn';
import { citizenLinks, openLicence } from './gis-links';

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
 * - A property (or a connection, or a licensed trade): its "passport". The address large, owner and number as chips, then one
 *   tile per service (property tax, each water bill, complaints, each trade licence) with its state as a coloured band and the
 *   amount large, and one main action.
 * - Open ground inside a ward: the ward at a glance (properties and how many have paid, water dues, open complaints, and the
 *   share of its trades that hold a licence).
 * Parts the user's role does not cover are absent: the server leaves them out.
 */
@Component({
  selector: 'app-gis-passport',
  standalone: true,
  imports: [IconComponent, NgTemplateOutlet],
  template: `
    <!-- what a drawn thing says of itself: its facts and one way on -->
    <ng-template #facts let-x>
      <dl class="gis-pp-facts">@for (f of x.facts; track f.label) { <div><dt>{{ f.label }}</dt><dd>{{ f.value }}</dd></div> }</dl>
      @if (x.approximate) { <p class="gis-note-inline"><app-icon name="ri-map-pin-line" [size]="14"></app-icon>{{ i18n.t('approxPlace') }}</p> }
    </ng-template>

    <div class="gis-pp">
      <button type="button" class="gis-icon-btn gis-pp-close" (click)="closed.emit()" [attr.aria-label]="i18n.t('close')" [title]="i18n.t('close')">
        <app-icon name="close" [size]="20"></app-icon></button>

      @if (loading && !data?.property && !data?.connections?.length && !ward) {
        <!-- shaped like a short card, so the card grows a little when the answer comes instead of jumping -->
        <div class="gis-pp-head gis-pp-looking" role="status">
          <p class="gis-eyebrow">{{ i18n.t('lookingUp') }}</p>
          <div class="gis-skeleton"></div><div class="gis-skeleton short"></div>
        </div>
      } @else if (hasPlace()) {
        <header class="gis-pp-head">
          <p class="gis-eyebrow" [class.home]="data!.own">
            @if (data!.own) { <app-icon name="ri-home-4-fill" [size]="14"></app-icon> }
            {{ eyebrow() }}
          </p>
          <h2>{{ heading() }}</h2>
          <p class="gis-pp-address">{{ subheading() }}</p>
          <div class="gis-pp-chips">
            @if (p()?.ownerNames) { <span class="gis-chip-soft"><app-icon name="ri-user-3-line" [size]="13"></app-icon>{{ p().ownerNames }}</span> }
            @if (p()?.upin) { <span class="gis-chip-soft mono">{{ p().upin }}</span> }
            @if (tradeOnly() && trades()[0].owner) { <span class="gis-chip-soft"><app-icon name="ri-user-3-line" [size]="13"></app-icon>{{ trades()[0].owner }}</span> }
            @if (data!.site?.landUse; as use) {
              <span class="gis-chip-soft"><app-icon name="ri-landscape-line" [size]="13"></app-icon>{{ use.name }}{{ use.approximate ? ' · ' + i18n.t('approxShortWord') : '' }}</span>
            }
            @if (data!.site?.road; as road) {
              @if (road.widthFt) { <span class="gis-chip-soft"><app-icon name="ri-road-map-line" [size]="13"></app-icon>{{ road.name }} · {{ road.widthFt }} ft</span> }
            }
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
        @if (data!.tradesMore) {
          <p class="gis-note-inline"><app-icon name="ri-store-2-line" [size]="14"></app-icon>{{ i18n.t('moreTrades', { n: data!.tradesMore }) }}</p>
        }
        @for (x of drawn; track x.id) {
          <section class="gis-pp-also"><p class="gis-eyebrow">{{ x.kind }}</p><h3>{{ x.title }}</h3><ng-container *ngTemplateOutlet="facts; context: { $implicit: x }" />
            @if (x.open; as o) { <button type="button" class="gis-text-btn" (click)="follow(o)">{{ o.label }}</button> }</section>
        }
        @if (p()?.approximate) {
          <p class="gis-note-inline"><app-icon name="ri-shape-line" [size]="14"></app-icon>{{ i18n.t('approximateShort') }}</p>
        } @else if ((tradeOnly() && trades()[0].approximate) || (suspectOnly() && suspects()[0].approximate) || (vendingOnly() && data!.vending!.approximate)) {
          <p class="gis-note-inline"><app-icon name="ri-map-pin-line" [size]="14"></app-icon>{{ i18n.t('approxPlace') }}</p>
        }

        <footer class="gis-pp-foot">
          @if (primary(); as a) {
            <button type="button" class="gis-btn solid wide" (click)="a.run()">{{ a.label }}</button>
          }
          <div class="gis-pp-links">
            @for (l of secondary(); track l.label) { <button type="button" class="gis-text-btn" (click)="l.run()">{{ l.label }}</button> }
          </div>
        </footer>
      } @else if (data && drawn.length) {
        @for (x of drawn; track x.id; let first = $first) {
          @if (first) {
            <header class="gis-pp-head">
              <p class="gis-eyebrow">{{ x.kind }}</p>
              <h2>{{ x.title }}</h2>
              @if (data.ward; as w) { <p class="gis-pp-address">{{ i18n.t('ward') }} {{ w.wardNumber }} · {{ w.wardName }}</p> }
            </header>
            <ng-container *ngTemplateOutlet="facts; context: { $implicit: x }" />
          } @else {
            <section class="gis-pp-also"><p class="gis-eyebrow">{{ x.kind }}</p><h3>{{ x.title }}</h3><ng-container *ngTemplateOutlet="facts; context: { $implicit: x }" /></section>
          }
        }
        <footer class="gis-pp-foot">
          @if (drawn[0].open; as o) { <button type="button" class="gis-btn solid wide" (click)="follow(o)">{{ o.label }}</button> }
          @if (data.ward; as w) { <div class="gis-pp-links"><button type="button" class="gis-text-btn" (click)="showWard.emit(w.wardId)">{{ i18n.t('wardSummary', { n: w.wardNumber }) }}</button></div> }
        </footer>
      } @else if (ward) {
        <header class="gis-pp-head">
          <p class="gis-eyebrow">{{ i18n.t('wardGlance') }}</p>
          <h2>{{ i18n.t('ward') }} {{ ward.wardNumber }} · {{ ward.wardName }}</h2>
          <p class="gis-pp-address">{{ ward.zoneName }}{{ ward.councillor ? ' · ' + i18n.t('councillor') + ' ' + ward.councillor : '' }}</p>
        </header>
        @if (ward.tax || ward.water || ward.trade) {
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
            @if (ward.trade; as tr) {
              <div [class]="'gis-tile wide ' + (tr.band === 'GOOD' ? 'ok' : tr.band === 'FAIR' ? 'warn' : tr.band === 'LOW' ? 'bad' : 'quiet')">
                <span class="gis-tile-label"><app-icon name="ri-store-2-line" [size]="15"></app-icon>{{ i18n.t('licensedShare') }}</span>
                <b class="gis-tile-value">{{ tr.share == null ? i18n.t('noTrades') : tr.share + '%' }}</b>
                <span class="gis-tile-sub">
                  @if (tr.share != null) { {{ i18n.t('shareOf', { p: tr.share, n: tr.known }) }} · {{ i18n.t('target', { g: tr.goodShare }) }} }
                </span>
                @if (tr.known) {
                  <span class="gis-tile-sub">{{ i18n.t('notRenewedCount', { n: tr.notRenewed }) }} · {{ i18n.t('likelyUnlicensed', { n: tr.likely }) }}</span>
                  <div class="gis-stack" role="img" [attr.aria-label]="tr.inForce + ' in force, ' + tr.notRenewed + ' not renewed, ' + tr.likely + ' may be unlicensed'">
                    <span class="ok" [style.flex-grow]="tr.inForce"></span><span class="warn" [style.flex-grow]="tr.notRenewed + tr.suspended"></span><span class="bad" [style.flex-grow]="tr.likely"></span>
                  </div>
                }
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
          <p class="gis-eyebrow">{{ data.ward ? i18n.t('ward') + ' ' + data.ward.wardNumber + ' · ' + data.ward.wardName : i18n.t('title') }}</p>
          <h2>{{ i18n.t('nothingHere') }}</h2>
          <p class="gis-pp-coords">{{ data.lat.toFixed(5) }}° N, {{ data.lng.toFixed(5) }}° E</p>
        </header>
      }
    </div>
  `,
})
export class GisPassportComponent {
  i18n = inject(GisI18nService);
  private router = inject(Router);
  private links = citizenLinks;
  @Input() data: GisIdentify | null = null;
  @Input() drawn: GisDrawn[] = [];
  @Input() ward: GisWardSummary | null = null;
  @Input() loading = false;
  @Output() closed = new EventEmitter<void>();
  @Output() zoomWard = new EventEmitter<GisWardSummary>();
  @Output() showWard = new EventEmitter<string>();

  follow(o: NonNullable<GisDrawn['open']>): void {
    this.router.navigate(o.path, { queryParams: o.query });
  }

  hasPlace(): boolean {
    return !!(this.data?.property || this.data?.connections?.length || this.data?.trades?.length || this.data?.suspects?.length || this.data?.vending);
  }

  /** Only a vending zone here. */
  vendingOnly(): boolean {
    return !!this.data?.vending && !this.p() && !this.data?.connections?.length && !this.trades().length && !this.suspects().length;
  }

  private openZone(code: string): void {
    this.router.navigate(['/modules/trl', 'vending'], { queryParams: { zone: code } });
  }

  suspects(): GisSuspect[] {
    return this.data?.suspects || [];
  }

  /** Only a place that may be trading without a licence here. */
  suspectOnly(): boolean {
    return !this.p() && !this.data?.connections?.length && !this.trades().length && this.suspects().length > 0;
  }

  private suspectName(s: GisSuspect): string {
    return s.signText || [s.door, s.road].filter(Boolean).join(', ') || s.refNo;
  }

  private openCase(refNo: string): void {
    this.router.navigate(['/modules/trl', 'unlicensed'], { queryParams: { case: refNo } });
  }

  trades(): GisTrade[] {
    return this.data?.trades || [];
  }

  /** Only licensed trades here: no property the user may see and no water connection. */
  tradeOnly(): boolean {
    return !this.p() && !this.data?.connections?.length && this.trades().length > 0;
  }

  eyebrow(): string {
    const d = this.data!;
    if (this.tradeOnly()) return this.i18n.t(d.own ? 'yourTrade' : 'tradeLicence');
    if (this.suspectOnly()) return this.i18n.t('maybeUnlicensed');
    if (this.vendingOnly()) return this.i18n.t('vendingZone');
    return d.own ? this.i18n.t('yours') : d.property ? this.i18n.t('passport') : this.i18n.t('connectionOnly');
  }

  p(): any {
    return this.data?.property;
  }

  heading(): string {
    const p = this.p();
    if (p) return p.doorNo ? String(p.doorNo).split(',')[0] : p.upin;
    const c = this.data?.connections[0];
    if (c) return c.consumerName;
    if (this.trades().length) return this.trades()[0].name;
    if (this.suspects().length) return this.suspectName(this.suspects()[0]);
    return this.data?.vending?.name || '';
  }

  subheading(): string {
    const p = this.p();
    if (p) {
      const rest = p.doorNo && String(p.doorNo).includes(',') ? String(p.doorNo).split(',').slice(1).join(',').trim() + ', ' : '';
      return rest + p.address;
    }
    const c = this.data?.connections[0];
    if (c) return `${c.consumerNo} · ${c.address || ''}`;
    const t = this.trades()[0];
    if (t) return [t.trade, t.road].filter(Boolean).join(' · ');
    const s = this.suspects()[0];
    if (s) return [s.trade, s.road].filter(Boolean).join(' · ');
    const z = this.data?.vending;
    return z ? `${z.kindText} · ${z.hours}` : '';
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
    for (const t of this.trades()) {
      out.push({ key: `trade:${t.licenceNo}`, icon: 'ri-store-2-line', label: t.licenceNo,
        tone: t.state === 'IN_FORCE' ? 'ok' : t.state === 'RENEW_DUE' ? 'warn' : 'bad', value: this.i18n.tradeState(t.state),
        sub: [this.tradeOnly() && this.trades().length === 1 ? '' : t.name, t.validTo ? this.i18n.t('validTo', { d: this.i18n.date(t.validTo) }) : '']
          .filter(Boolean).join(' · '),
        // one trade alone here: its record is the card's main action instead
        ...(this.tradeOnly() && this.trades().length === 1 ? {} : {
          act: () => (d.own ? this.links.myLicences(this.router) : openLicence(this.router, t.licenceNo)),
          actLabel: d.own ? this.i18n.t('myLicences') : this.i18n.t('openLicence') }) });
    }
    const z = d.vending;
    if (z) {
      const spot = z.spot;
      out.push({ key: `vend:${z.code}`, icon: 'ri-store-3-line', label: `${z.code} · ${z.kindText}`, tone: z.kind === 'NONE' ? 'bad' : spot && !spot.holder ? 'warn' : 'ok',
        value: spot ? `${this.i18n.t('spotWord')} ${spot.spot}` : z.name,
        sub: spot ? (spot.holder ? `${spot.holder} · ${spot.goods}` : this.i18n.t('vacant'))
          : z.kind === 'NONE' ? z.hours : this.i18n.t('spotsHeld', { h: z.held, n: z.spots }) });
    }
    for (const s of this.suspects()) {
      out.push({ key: `suspect:${s.refNo}`, icon: 'ri-flag-line', label: s.refNo, tone: s.level === 'LIKELY' ? 'bad' : 'warn',
        value: this.i18n.t('mayBeUnlicensedShort'),
        sub: [s.level === 'LIKELY' ? this.i18n.t('recordsAgree', { n: s.score }) : this.i18n.t('oneRecord'), this.suspectOnly() ? '' : this.suspectName(s)]
          .filter(Boolean).join(' · '),
        ...(this.suspectOnly() && this.suspects().length === 1 ? {} : { act: () => this.openCase(s.refNo), actLabel: this.i18n.t('openCase') }) });
    }
    if (!p && !d.connections.length) return out;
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
      if (this.trades().length) return { label: this.i18n.t('myLicences'), run: () => this.links.myLicences(this.router) };
      return null;
    }
    if (p) return { label: this.i18n.t('openPtx'), run: () => this.router.navigate(['/modules/ptx', 'properties'], { queryParams: { upin: p.upin } }) };
    const c = d.connections[0];
    if (c) return { label: this.i18n.t('openWater'), run: () => this.router.navigate(['/modules/wtr', 'connections'], { queryParams: { consumerNo: c.consumerNo } }) };
    const t = this.trades()[0];
    if (t) return { label: this.i18n.t('openLicence'), run: () => openLicence(this.router, t.licenceNo) };
    const s = this.suspects()[0];
    if (s) return { label: this.i18n.t('openCase'), run: () => this.openCase(s.refNo) };
    const z = d.vending;
    return z ? { label: this.i18n.t('openZone'), run: () => this.openZone(z.code) } : null;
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
