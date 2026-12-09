import { AfterViewInit, Component, ElementRef, OnDestroy, ViewChild, computed, inject, output, signal } from '@angular/core';
import * as L from 'leaflet';
import { FncService } from '../../../core/services/fnc.service';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FncApplication, GRADES, GRADE_VAR, dateTimeText, dayText, errorText, gradeText, rupees, rupeesShort, statusText, tokenColour } from '../fnc-utils';

interface Dash {
  figures: { total: number; pending: number; inspections: number; live: number; expiring: number; rejected: number; feesCollected: number; avgDaysToIssue: number | null; highRiskLive: number };
  pipeline: { status: string; count: number }[];
  grades: { grade: string; count: number }[];
  occupancies: { code: string; en: string; count: number }[];
  months: { month: string; received: number; issued: number }[];
  expiring: FncApplication[];
  upcoming: FncApplication[];
  map: { appNo: string; name: string; lat: number; lng: number; grade: string; status: string }[];
  hydrants: { id: string; name: string; lat: number; lng: number }[];
}

/**
 * The fire cell's dashboard (FNC-N17): how many NOCs are live and how many wait, the pipeline from fee to certificate, risk
 * grades, kinds of building, six months of applications, NOCs about to expire (FNC-N11), inspections coming up, and the
 * risk map with the city's hydrants (FNC-N15).
 */
@Component({
  selector: 'app-fnc-dashboard',
  standalone: true,
  imports: [...PJ_UI, IconComponent],
  template: `
    @if (failed()) {
      <pj-error-state heading="We could not load the dashboard" (retry)="load()" />
    } @else {
      <section class="fnc-hero" aria-label="Fire NOCs at a glance">
        <div class="fnc-hero-text">
          <span class="fnc-hero-kicker"><app-icon name="ri-fire-line" [size]="18"></app-icon> Fire safety, Greater Warangal</span>
          <h1>{{ heroLine() }}</h1>
          <p>{{ heroSub() }}</p>
          <div class="pj-btn-row">
            <button type="button" class="pj-btn fnc-btn-light" (click)="navigate.emit('applications')">Open the register</button>
            <button type="button" class="pj-btn fnc-btn-ghost" (click)="navigate.emit('apply')">New application</button>
          </div>
        </div>
        <div class="fnc-hero-ring" aria-hidden="true">
          <svg viewBox="0 0 120 120">
            <circle cx="60" cy="60" r="50" class="track" />
            <circle cx="60" cy="60" r="50" class="value" [attr.stroke-dasharray]="ring() + ' 314'" />
          </svg>
          <div class="fnc-hero-ring-text"><strong>{{ d()?.figures?.live ?? '–' }}</strong><span>live NOCs</span></div>
        </div>
      </section>

      <div class="fnc-figures">
        @for (f of figures(); track f.label) {
          <button type="button" class="fnc-figure" [class.alert]="f.alert" [class.money]="f.icon === 'ri-money-rupee-circle-line'" (click)="navigate.emit(f.go)">
            <span class="fnc-figure-icon"><app-icon [name]="f.icon" [size]="20"></app-icon></span>
            <strong>{{ f.value }}</strong>
            <span class="fnc-figure-label">{{ f.label }}</span>
          </button>
        }
      </div>

      <section class="ptx-home-panel fnc-panel" aria-labelledby="fnc-pipe">
        <div class="ptx-section-head"><h2 id="fnc-pipe">From application to certificate</h2></div>
        <ol class="fnc-pipeline">
          @for (p of d()?.pipeline || []; track p.status; let i = $index) {
            <li [class]="'fnc-step s-' + p.status">
              <span class="fnc-step-dot"><app-icon [name]="stepIcon(p.status)" [size]="18"></app-icon></span>
              <strong>{{ p.count }}</strong>
              <span>{{ statusText(p.status) }}</span>
            </li>
          }
        </ol>
      </section>

      <div class="fnc-grid">
        <section class="ptx-home-panel fnc-panel" aria-labelledby="fnc-grades">
          <div class="ptx-section-head"><h2 id="fnc-grades">Risk grades</h2></div>
          <div class="fnc-stack" role="img" [attr.aria-label]="gradeSummary()">
            @for (g of d()?.grades || []; track g.grade) {
              @if (g.count) { <span [style.flex]="g.count" [style.background]="'var(' + gradeVar(g.grade) + ')'"></span> }
            }
          </div>
          <ul class="fnc-legend">
            @for (g of d()?.grades || []; track g.grade) {
              <li><i [style.background]="'var(' + gradeVar(g.grade) + ')'"></i>{{ gradeText(g.grade) }} <strong>{{ g.count }}</strong></li>
            }
          </ul>
          <h3 class="fnc-sub">Kinds of building</h3>
          <ul class="fnc-bars">
            @for (o of (d()?.occupancies || []).slice(0, 5); track o.code) {
              <li [title]="o.count + ' applications'"><span>{{ o.en }}</span><span class="fnc-bar"><i [style.width.%]="o.count / occMax() * 100"></i></span></li>
            }
          </ul>
        </section>

        <section class="ptx-home-panel fnc-panel" aria-labelledby="fnc-trend">
          <div class="ptx-section-head"><h2 id="fnc-trend">Six months</h2>
            <span class="fnc-key"><i class="rec"></i>Received <i class="iss"></i>Issued</span></div>
          <div class="fnc-columns" role="img" aria-label="Applications received and NOCs issued, month by month">
            @for (m of d()?.months || []; track m.month) {
              <div class="fnc-col">
                <div class="fnc-col-bars">
                  <span class="rec" [attr.data-n]="m.received" [style.height.%]="m.received / monthMax() * 85" [title]="m.received + ' received'"></span>
                  <span class="iss" [attr.data-n]="m.issued" [style.height.%]="m.issued / monthMax() * 85" [title]="m.issued + ' issued'"></span>
                </div>
                <span class="fnc-col-label">{{ monthText(m.month) }}</span>
              </div>
            }
          </div>
          @if (d()?.figures?.avgDaysToIssue; as days) { <p class="fnc-trend-note"><app-icon name="ri-timer-flash-line" [size]="18"></app-icon> About {{ roundDays(days) }} days from application to NOC</p> }
        </section>
      </div>

      <section class="ptx-home-panel fnc-panel" aria-labelledby="fnc-map">
        <div class="ptx-section-head"><h2 id="fnc-map">Risk map</h2>
          <span class="fnc-key">
            @for (g of grades; track g) { <i [style.background]="'var(' + gradeVar(g) + ')'"></i>{{ gradeText(g) }} }
            <i class="hyd"></i>Hydrant, 500 m reach</span><span class="fnc-map-hint">Scroll to zoom · hover a dot for the building
          </span>
        </div>
        <div #mapEl class="fnc-map" role="region" aria-label="Map of buildings by fire risk, with hydrants"></div>
      </section>

      <div class="fnc-grid">
        <section class="ptx-home-panel fnc-panel" aria-labelledby="fnc-exp">
          <div class="ptx-section-head"><h2 id="fnc-exp">Expiring soon</h2>
            <button type="button" class="pj-btn pj-btn-tertiary" (click)="navigate.emit('applications/expiring')">See all</button></div>
          <ul class="fnc-list">
            @for (a of d()?.expiring || []; track a.id) {
              <li>
                <span class="fnc-list-main"><strong>{{ a.buildingName }}</strong><span class="ptx-cell-note">{{ a.occupancyEn }}</span></span>
                <span class="fnc-chip" [class.warn]="(a.expiresInDays ?? 99) <= 30">in {{ a.expiresInDays }} days</span>
              </li>
            } @empty { <li class="ptx-muted">No NOC expires in the next 60 days.</li> }
          </ul>
        </section>
        <section class="ptx-home-panel fnc-panel" aria-labelledby="fnc-up">
          <div class="ptx-section-head"><h2 id="fnc-up">Inspections coming up</h2></div>
          <ul class="fnc-list">
            @for (a of d()?.upcoming || []; track a.id) {
              <li>
                <span class="fnc-list-main"><strong>{{ a.buildingName }}</strong><span class="ptx-cell-note">{{ a.occupancyEn }}</span></span>
                <span class="fnc-chip info">{{ dayText(a.inspectionAt) }}</span>
              </li>
            } @empty { <li class="ptx-muted">No inspections booked.</li> }
          </ul>
        </section>
      </div>
    }
  `,
})
export class FncDashboardComponent implements AfterViewInit, OnDestroy {
  readonly navigate = output<string>();
  @ViewChild('mapEl') mapEl?: ElementRef<HTMLDivElement>;
  private fnc = inject(FncService);
  readonly d = signal<Dash | null>(null);
  readonly failed = signal(false);
  readonly grades = GRADES;
  readonly gradeText = gradeText;
  readonly statusText = statusText;
  readonly rupees = rupees;
  readonly dayText = dayText;
  readonly dateTimeText = dateTimeText;
  private map?: L.Map;

  readonly heroLine = computed(() => {
    const f = this.d()?.figures;
    if (!f) return 'Loading the fire safety picture…';
    return f.pending ? `${f.pending} applications are on their way to a Fire NOC` : 'Every application has been decided';
  });
  readonly heroSub = computed(() => {
    const f = this.d()?.figures;
    if (!f) return '';
    return 'Every Fire NOC in the city, from the fee to the certificate, in one place.';
  });
  readonly ring = computed(() => {
    const f = this.d()?.figures;
    return f && f.total ? Math.round((f.live / f.total) * 314) : 0;
  });
  readonly figures = computed(() => {
    const f = this.d()?.figures;
    return [
      { label: 'Waiting for a decision', value: f?.pending ?? '–', icon: 'ri-time-line', go: 'applications', alert: false },
      { label: 'At inspection', value: f?.inspections ?? '–', icon: 'ri-shield-check-line', go: 'applications/inspection', alert: false },
      { label: 'Expiring soon', value: f?.expiring ?? '–', icon: 'ri-alarm-warning-line', go: 'applications/expiring', alert: !!f?.expiring },
      { label: 'Fees collected', value: rupeesShort(f?.feesCollected), icon: 'ri-money-rupee-circle-line', go: 'applications', alert: false },
    ];
  });
  readonly occMax = computed(() => Math.max(1, ...(this.d()?.occupancies ?? []).map((o) => o.count)));
  readonly monthMax = computed(() => Math.max(1, ...(this.d()?.months ?? []).map((m) => Math.max(m.received, m.issued))));
  readonly gradeSummary = computed(() => (this.d()?.grades ?? []).map((g) => `${g.count} ${gradeText(g.grade).toLowerCase()}`).join(', '));

  ngAfterViewInit(): void {
    this.load();
  }

  ngOnDestroy(): void {
    this.map?.remove();
  }

  load(): void {
    this.failed.set(false);
    this.fnc.get<Dash>('/dashboard').subscribe({
      next: (d) => {
        this.d.set(d);
        setTimeout(() => this.drawMap(), 0);
      },
      error: (e) => {
        console.warn(errorText(e));
        this.failed.set(true);
      },
    });
  }

  gradeVar(g: string): string {
    return GRADE_VAR[g];
  }

  stepIcon(status: string): string {
    return ({ FEE_DUE: 'ri-wallet-3-line', SCRUTINY: 'ri-file-search-line', INSPECTION: 'ri-clipboard-line', ISSUED: 'ri-award-line', REJECTED: 'ri-close-circle-line' } as Record<string, string>)[status] || 'ri-circle-line';
  }

  roundDays(n: number): number {
    return Math.max(1, Math.round(n));
  }

  monthText(m: string): string {
    const [y, mo] = m.split('-').map(Number);
    return new Date(y, mo - 1, 1).toLocaleDateString('en-IN', { month: 'short' });
  }

  private drawMap(): void {
    const d = this.d();
    if (!d || !this.mapEl) return;
    this.map?.remove();
    // canvas renderer: one layer for every marker, so panning and zooming stay smooth
    this.map = L.map(this.mapEl.nativeElement, { center: [17.99, 79.57], zoom: 12, scrollWheelZoom: true, preferCanvas: true, zoomSnap: 0.5, wheelPxPerZoomLevel: 90 });
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '&copy; OpenStreetMap contributors', updateWhenIdle: true, keepBuffer: 2 }).addTo(this.map);
    const water = tokenColour('--pj-water');
    const white = tokenColour('--pj-surface') || 'white';
    const tip = (html: string): [string, L.TooltipOptions] => [html, { direction: 'top', offset: [0, -8], className: 'fnc-tip', opacity: 1 }];
    for (const h of d.hydrants) {
      L.circle([h.lat, h.lng], { radius: 500, color: water, weight: 1, fillColor: water, fillOpacity: 0.08, interactive: false }).addTo(this.map);
      L.circleMarker([h.lat, h.lng], { radius: 5, color: white, weight: 1.5, fillColor: water, fillOpacity: 1 })
        .bindTooltip(...tip(`<strong>Hydrant ${this.escape(h.id)}</strong><span>${this.escape(h.name)}</span>`)).addTo(this.map);
    }
    const pts: L.LatLngTuple[] = [];
    for (const p of d.map) {
      const colour = tokenColour(GRADE_VAR[p.grade]);
      const r = p.grade === 'SEVERE' ? 11 : p.grade === 'HIGH' ? 9 : 7;
      const m = L.circleMarker([p.lat, p.lng], { radius: r, color: white, weight: 2, fillColor: colour, fillOpacity: 0.95 })
        .bindTooltip(...tip(`<strong>${this.escape(p.name)}</strong><span><i style="background:${colour}"></i>${gradeText(p.grade)} risk · ${statusText(p.status)}</span>`))
        .on('mouseover', () => m.setStyle({ radius: r + 4, weight: 3 }).bringToFront())
        .on('mouseout', () => m.setStyle({ radius: r, weight: 2 }))
        .on('click', () => this.navigate.emit('applications'))
        .addTo(this.map);
      pts.push([p.lat, p.lng]);
    }
    if (pts.length) this.map.fitBounds(L.latLngBounds(pts).pad(0.15));
  }

  private escape(s: string): string {
    const div = document.createElement('div');
    div.textContent = s;
    return div.innerHTML;
  }
}
