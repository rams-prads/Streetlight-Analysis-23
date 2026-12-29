import { AfterViewInit, Component, ElementRef, OnDestroy, ViewChild, computed, inject, output, signal } from '@angular/core';
import * as L from 'leaflet';
import { FncService } from '../../../core/services/fnc.service';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FncFinding, dueText } from '../fnc-safety';
import { FncApplication, GRADES, GRADE_VAR, dateTimeText, dayText, errorText, gradeText, rupees, rupeesShort, statusText, tokenColour } from '../fnc-utils';

export interface Standing {
  buildings: number; grades: { grade: string; count: number }[]; withoutNoc: number; visitsDue: number; visitsLate: number; toAccept: number; missing: number; missingLate: number; saidFixed: number; auditsDue: number; auditsOut: number; cases: number; sealed: number; fires: number; firesToReview: number;
  worst: (FncFinding & { name: string })[];
}

/** What waits for the fire cell, the late things first. Only what is there. */
export function todo(s: Standing): { n: number; text: string; note: string; late: boolean; go: string }[] {
  return [
    { n: s.visitsDue, text: s.visitsDue === 1 ? 'visit to make' : 'visits to make', note: s.visitsLate ? `${s.visitsLate} late` : '', late: s.visitsLate > 0, go: 'visits' },
    { n: s.saidFixed, text: s.saidFixed === 1 ? 'measure said to be put right' : 'measures said to be put right', note: 'Look again to close them', late: false, go: 'measures?view=FIXED' },
    { n: s.toAccept, text: s.toAccept === 1 ? 'report to accept' : 'reports to accept', note: 'Another officer looks at each one', late: false, go: 'visits' },
    { n: s.cases, text: s.cases === 1 ? 'unsafe building to act on' : 'unsafe buildings to act on', note: s.sealed ? `${s.sealed} sealed` : '', late: false, go: 'unsafe' },
    { n: s.auditsDue, text: s.auditsDue === 1 ? 'building due for an audit' : 'buildings due for an audit', note: s.auditsOut ? `${s.auditsOut} with an auditor` : '', late: false, go: 'buildings?view=AUDIT' },
    { n: s.firesToReview, text: s.firesToReview === 1 ? 'fire to learn from' : 'fires to learn from', note: 'A visit within 7 days', late: false, go: 'fires?view=REVIEW' },
    { n: s.withoutNoc, text: s.withoutNoc === 1 ? 'building without a NOC in force' : 'buildings without a NOC in force', note: `of ${s.buildings} on the register`, late: false, go: 'buildings?view=NO_NOC' },
  ].filter((t) => t.n > 0).sort((a, b) => Number(b.late) - Number(a.late));
}

interface Dash {
  figures: { total: number; pending: number; inspections: number; live: number; expiring: number; rejected: number; feesCollected: number; late: number; fromPermits: number; deficient: number; deficientOverdue: number; avgDaysToIssue: number | null; highRiskLive: number };
  pipeline: { status: string; count: number }[];
  grades: { grade: string; count: number }[];
  occupancies: { code: string; en: string; count: number }[];
  months: { month: string; received: number; issued: number }[];
  expiring: FncApplication[];
  upcoming: FncApplication[];
  standing?: Standing;
  map: { appNo: string; name: string; lat: number; lng: number; grade: string; status: string }[];
  hydrants: { id: string; name: string; lat: number; lng: number; status?: 'WORKING' | 'NOT_WORKING' | 'UNKNOWN'; note?: string | null; checkedOn?: string | null; pressureZone?: string | null; sizeMm?: number | null }[];
}

/**
 * The fire cell's dashboard (FNC-N17): how many NOCs are live and how many wait, the pipeline from fee to certificate, risk
 * grades, kinds of building, six months of applications, NOCs about to expire (FNC-N11) and inspections coming up. The
 * risk map has its own page (fnc-map.component.ts).
 */
@Component({
  selector: 'app-fnc-dashboard',
  standalone: true,
  imports: [...PJ_UI, IconComponent],
  template: `
    @if (failed()) {
      <pj-error-state heading="We could not load the dashboard" (retry)="load()" />
    } @else {
      <div class="fnc-top">
      <section class="fnc-hero" aria-label="Fire NOCs at a glance">
        <div class="fnc-hero-text">
          <span class="fnc-hero-kicker"><app-icon name="ri-fire-line" [size]="18"></app-icon> Fire safety, {{ frame.cityName() }}</span>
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

      <div class="fnc-mini">
        <div #miniEl class="fnc-map dark fnc-mini-map" aria-hidden="true"></div>
        <button type="button" class="fnc-mini-hit" (click)="navigate.emit('map')" [attr.aria-label]="'Open the risk map: ' + (d()?.standing?.buildings ?? 0) + ' buildings, ' + severeCount() + ' at severe risk'">
          <span class="fnc-mini-top">
            <span class="fnc-mini-pill"><span class="fnc-mini-live" aria-hidden="true"></span><app-icon name="ri-map-2-line" [size]="16"></app-icon> Risk map</span>
            @if (severeCount()) { <span class="fnc-mini-alert"><app-icon name="ri-fire-fill" [size]="14"></app-icon> {{ severeCount() }} severe</span> }
          </span>
          <span class="fnc-mini-panel">
            <span class="fnc-mini-mix" aria-hidden="true">
              @for (g of d()?.grades || []; track g.grade) {
                @if (g.count) { <i [style.flex]="g.count" [style.background]="'var(' + gradeVar(g.grade) + ')'"></i> }
              }
            </span>
            <span class="fnc-mini-row">
              <span class="fnc-mini-stats"><strong>{{ d()?.standing?.buildings ?? 0 }}</strong> buildings <span class="fnc-mini-sep" aria-hidden="true"></span> <strong>{{ d()?.hydrants?.length ?? 0 }}</strong> hydrants</span>
              <span class="fnc-mini-go" aria-hidden="true"><app-icon name="ri-arrow-right-up-line" [size]="18"></app-icon></span>
            </span>
          </span>
        </button>
      </div>
      </div>

      <div class="fnc-figures">
        @for (f of figures(); track f.label) {
          <button type="button" class="fnc-figure" [class.alert]="f.alert" [class.money]="f.icon === 'ri-money-rupee-circle-line'" (click)="navigate.emit(f.go)">
            <span class="fnc-figure-icon"><app-icon [name]="f.icon" [size]="20"></app-icon></span>
            <strong>{{ f.value }}</strong>
            <span class="fnc-figure-label">{{ f.label }}</span>
          </button>
        }
      </div>

      @if (d()?.standing; as s) {
        <div class="fnc-grid">
          <section class="ptx-home-panel fnc-panel" aria-labelledby="fnc-first">
            <div class="ptx-section-head"><h2 id="fnc-first">Do first</h2></div>
            <ul class="fnc-todo">
              @for (t of todo(s); track t.text) { <li><button type="button" [class.late]="t.late" (click)="navigate.emit(t.go)"><b>{{ t.n }}</b><span>{{ t.text }}@if (t.note) { <small>{{ t.note }}</small> }</span><app-icon name="ri-arrow-right-s-line" [size]="20"></app-icon></button></li> }
              @empty { <li class="none"><app-icon name="ri-checkbox-circle-line" [size]="20"></app-icon> Nothing is waiting.</li> }
            </ul>
          </section>
          <section class="ptx-home-panel fnc-panel" aria-labelledby="fnc-worst">
            <div class="ptx-section-head"><h2 id="fnc-worst">Longest without a fix</h2><button type="button" class="pj-link" (click)="navigate.emit('measures')">See all missing measures</button></div>
            <ul class="fnc-rows">
              @for (w of s.worst; track w.id) { <li><div class="fnc-line"><button type="button" class="pj-link" (click)="navigate.emit('building/' + w.buildingNo)">{{ w.name }}</button><pj-tag tone="problem">{{ due(w.dueOn, w.daysLeft) }}</pj-tag></div><small>{{ w.en }}</small></li> }
              @empty { <li class="none"><app-icon name="ri-checkbox-circle-line" [size]="20"></app-icon> No measure is late.</li> }
            </ul>
          </section>
        </div>
      }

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


      <div class="fnc-grid">
        <section class="ptx-home-panel fnc-panel fnc-feed" aria-labelledby="fnc-exp">
          <header class="fnc-feed-head">
            <span class="fnc-feed-icon warn" aria-hidden="true"><app-icon name="ri-alarm-warning-line" [size]="22"></app-icon></span>
            <div class="fnc-feed-title">
              <h2 id="fnc-exp">Expiring soon <span class="fnc-feed-count">{{ d()?.expiring?.length ?? 0 }}</span></h2>
              <p>NOCs that end in the next 60 days</p>
            </div>
            <button type="button" class="fnc-feed-all" (click)="navigate.emit('applications/expiring')">See all <app-icon name="ri-arrow-right-line" [size]="16"></app-icon></button>
          </header>
          <ul class="fnc-feed-list">
            @for (a of d()?.expiring || []; track a.id) {
              <li>
                <button type="button" class="fnc-exp" [class.urgent]="urgent(a.expiresInDays)" (click)="navigate.emit('applications/expiring')">
                  <span class="fnc-exp-count">
                    <strong>{{ a.expiresInDays }}</strong><small>{{ a.expiresInDays === 1 ? 'day' : 'days' }}</small>
                  </span>
                  <span class="fnc-feed-main">
                    <strong>{{ a.buildingName }}</strong>
                    <span class="fnc-feed-sub">{{ a.occupancyEn }}</span>
                    <span class="fnc-exp-bar" aria-hidden="true"><i [style.width.%]="leftPct(a.expiresInDays)"></i></span>
                    <span class="fnc-feed-meta">
                      <span class="fnc-tag" [class.urgent]="urgent(a.expiresInDays)">
                        <app-icon [name]="urgent(a.expiresInDays) ? 'ri-error-warning-fill' : 'ri-time-line'" [size]="14"></app-icon>{{ urgent(a.expiresInDays) ? 'Urgent' : 'Soon' }}
                      </span>
                      <span>Ends {{ dayText(a.validUntil) }}</span>
                    </span>
                  </span>
                  <app-icon class="fnc-feed-chev" name="ri-arrow-right-s-line" [size]="20"></app-icon>
                </button>
              </li>
            } @empty {
              <li class="fnc-feed-empty"><span aria-hidden="true"><app-icon name="ri-shield-check-line" [size]="28"></app-icon></span><strong>All clear</strong><small>No NOC expires in the next 60 days.</small></li>
            }
          </ul>
        </section>

        <section class="ptx-home-panel fnc-panel fnc-feed" aria-labelledby="fnc-up">
          <header class="fnc-feed-head">
            <span class="fnc-feed-icon info" aria-hidden="true"><app-icon name="ri-calendar-check-line" [size]="22"></app-icon></span>
            <div class="fnc-feed-title">
              <h2 id="fnc-up">Inspections coming up <span class="fnc-feed-count">{{ d()?.upcoming?.length ?? 0 }}</span></h2>
              <p>Joint site visits booked with the fire officer</p>
            </div>
            <button type="button" class="fnc-feed-all" (click)="navigate.emit('applications/inspection')">See all <app-icon name="ri-arrow-right-line" [size]="16"></app-icon></button>
          </header>
          <ul class="fnc-feed-list fnc-timeline-list">
            @for (a of d()?.upcoming || []; track a.id) {
              <li>
                <button type="button" class="fnc-insp" (click)="navigate.emit('applications/inspection')">
                  <span class="fnc-cal" aria-hidden="true">
                    <span class="fnc-cal-m">{{ calMonth(a.inspectionAt) }}</span>
                    <strong>{{ calDay(a.inspectionAt) }}</strong>
                    <span class="fnc-cal-w">{{ calWeekday(a.inspectionAt) }}</span>
                  </span>
                  <span class="fnc-feed-main">
                    <strong>{{ a.buildingName }}</strong>
                    <span class="fnc-feed-sub">{{ a.occupancyEn }}</span>
                    <span class="fnc-feed-meta">
                      <span class="fnc-tag info"><app-icon name="ri-calendar-event-line" [size]="14"></app-icon>{{ whenText(a.inspectionAt) }}</span>
                      <span><app-icon name="ri-time-line" [size]="14"></app-icon> {{ timeText(a.inspectionAt) }}</span>
                      @if (a.inspectorName) { <span><app-icon name="ri-user-3-line" [size]="14"></app-icon> {{ a.inspectorName }}</span> }
                    </span>
                  </span>
                  <app-icon class="fnc-feed-chev" name="ri-arrow-right-s-line" [size]="20"></app-icon>
                </button>
              </li>
            } @empty {
              <li class="fnc-feed-empty"><span aria-hidden="true"><app-icon name="ri-calendar-line" [size]="28"></app-icon></span><strong>Nothing booked</strong><small>No inspections are booked yet.</small></li>
            }
          </ul>
        </section>
      </div>
    }
  `,
})
export class FncDashboardComponent implements AfterViewInit, OnDestroy {
  @ViewChild('miniEl') miniEl?: ElementRef<HTMLDivElement>;
  private mini?: L.Map;
  readonly navigate = output<string>();
  private fnc = inject(FncService);
  readonly frame = inject(FrameContextService);
  readonly d = signal<Dash | null>(null);
  readonly failed = signal(false);
  readonly grades = GRADES;
  readonly gradeText = gradeText;
  readonly statusText = statusText;
  readonly todo = todo;
  readonly due = dueText;
  readonly rupees = rupees;
  readonly dayText = dayText;
  readonly dateTimeText = dateTimeText;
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
      { label: f?.late ? `Waiting for a decision, ${f.late} late` : 'Waiting for a decision', value: f?.pending ?? '–', icon: 'ri-time-line', go: 'applications', alert: !!f?.late },
      { label: 'Asked for by Building Permissions', value: f?.fromPermits ?? '–', icon: 'ri-home-gear-line', go: 'applications/permits', alert: false },
      { label: 'At inspection', value: f?.inspections ?? '–', icon: 'ri-shield-check-line', go: 'applications/inspection', alert: false },
      { label: 'Expiring soon', value: f?.expiring ?? '–', icon: 'ri-alarm-warning-line', go: 'applications/expiring', alert: !!f?.expiring },
      { label: 'Fees collected', value: rupeesShort(f?.feesCollected), icon: 'ri-money-rupee-circle-line', go: 'applications', alert: false },
    ];
  });
  readonly severeCount = computed(() => this.d()?.standing?.grades.find((g) => g.grade === 'SEVERE')?.count ?? 0);
  readonly occMax = computed(() => Math.max(1, ...(this.d()?.occupancies ?? []).map((o) => o.count)));
  readonly monthMax = computed(() => Math.max(1, ...(this.d()?.months ?? []).map((m) => Math.max(m.received, m.issued))));
  readonly gradeSummary = computed(() => (this.d()?.grades ?? []).map((g) => `${g.count} ${gradeText(g.grade).toLowerCase()}`).join(', '));

  ngAfterViewInit(): void {
    this.load();
  }

  ngOnDestroy(): void {
    this.mini?.remove();
  }

  load(): void {
    this.failed.set(false);
    this.fnc.get<Dash>('/dashboard').subscribe({
      next: (d) => {
        this.d.set(d);
        setTimeout(() => this.drawMini(), 0);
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

  urgent(days: number | null): boolean {
    return (days ?? 99) <= 30;
  }

  /** Share of the 60-day warning window still left, for the bar under each expiring NOC. */
  leftPct(days: number | null): number {
    return Math.max(4, Math.min(100, ((days ?? 60) / 60) * 100));
  }

  calMonth(iso: string | null): string {
    return iso ? new Date(iso).toLocaleDateString('en-IN', { month: 'short' }).toUpperCase() : '';
  }

  calDay(iso: string | null): string {
    return iso ? String(new Date(iso).getDate()) : '–';
  }

  calWeekday(iso: string | null): string {
    return iso ? new Date(iso).toLocaleDateString('en-IN', { weekday: 'short' }) : '';
  }

  timeText(iso: string | null): string {
    return iso ? new Date(iso).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' }) : '–';
  }

  /** "Today", "Tomorrow" or "In 3 days" for an inspection date. */
  whenText(iso: string | null): string {
    if (!iso) return '–';
    const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
    const n = Math.round((day(new Date(iso)) - day(new Date())) / 86400000);
    return n <= 0 ? 'Today' : n === 1 ? 'Tomorrow' : `In ${n} days`;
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

  /** A still preview of the risk map; the whole card opens the Risk map page. */
  private drawMini(): void {
    const d = this.d();
    if (!d || !this.miniEl) return;
    this.mini?.remove();
    this.mini = L.map(this.miniEl.nativeElement, {
      center: [17.99, 79.57], zoom: 11, preferCanvas: true, zoomControl: false, attributionControl: false,
      dragging: false, scrollWheelZoom: false, doubleClickZoom: false, boxZoom: false, keyboard: false, touchZoom: false,
    });
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19 }).addTo(this.mini);
    const white = tokenColour('--pj-surface') || 'white';
    const water = tokenColour('--pj-water');
    for (const h of d.hydrants) {
      L.circleMarker([h.lat, h.lng], { radius: 2.5, stroke: false, fillColor: h.status === 'NOT_WORKING' ? tokenColour('--pj-problem-ink') : water, fillOpacity: 0.9, interactive: false }).addTo(this.mini);
    }
    const pts: L.LatLngTuple[] = [];
    for (const p of d.map) {
      const r = p.grade === 'SEVERE' ? 6 : p.grade === 'HIGH' ? 5 : 4;
      L.circleMarker([p.lat, p.lng], { radius: r, color: white, weight: 1.2, fillColor: tokenColour(GRADE_VAR[p.grade]), fillOpacity: 0.95, interactive: false }).addTo(this.mini);
      // severe buildings get a slow pulsing halo (an HTML marker, so CSS can animate it)
      if (p.grade === 'SEVERE') {
        L.marker([p.lat, p.lng], { interactive: false, keyboard: false, icon: L.divIcon({ className: 'fnc-mini-pulse', iconSize: [14, 14] }) }).addTo(this.mini);
      }
      pts.push([p.lat, p.lng]);
    }
    if (pts.length) this.mini.fitBounds(L.latLngBounds(pts).pad(0.2));
  }
}
