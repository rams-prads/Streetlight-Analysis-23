import { AfterViewInit, Component, computed, inject, output, signal } from '@angular/core';
import { BpmService } from '../../../core/services/bpm.service';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { BpmApplication, ROUTE_VAR, dayText, errorText, routeText, rupees, rupeesShort, statusText } from '../bpm-utils';

interface Dash {
  figures: { total: number; inProgress: number; inspections: number; construction: number; ocIssued: number; due: number; deemed: number; postChecks: number; feesCollected: number;
    penaltiesDue: number; nocsAsked: number; nocsLate: number; withApplicant: number; certificates: number; certificatesLate: number; appeals: number; objections: number; mortgages: number; avgDaysSingleWindow: number | null; singleWindowDays: number;
    stagesWaiting: number; stagesLate: number; changes: number; changesLate: number; treesAsked: number; rainWaiting: number; rainCertified: number; rechargeM3: number };
  pipeline: { status: string; count: number }[];
  routes: { route: string; count: number }[];
  nocs: { code: string; en: string; count: number }[];
  months: { month: string; received: number; approved: number }[];
  due: BpmApplication[];
  deemedList: BpmApplication[];
  upcoming: BpmApplication[];
  deviations: BpmApplication[];
  certificates: { appNo: string; projectName: string; partName: string | null; state: string; dueAt: string; daysLeft: number | null }[];
}

const STEP_ICON: { [s: string]: string } = {
  FEE_DUE: 'ri-wallet-3-line', SCRUTINY: 'ri-file-search-line', INSPECTION: 'ri-map-pin-user-line', APPROVED: 'ri-file-shield-2-line',
  CONSTRUCTION: 'ri-hammer-line', OC_ISSUED: 'ri-home-smile-line',
};

/**
 * The town planning section's dashboard (BPM-B22): applications in progress against the TS-bPASS 21-day limit, the pipeline from
 * fee to occupancy certificate, the three approval routes, NOCs awaited from other departments, six months of applications, site
 * inspections coming up and deviations found during construction.
 */
@Component({
  selector: 'app-bpm-dashboard',
  standalone: true,
  imports: [...PJ_UI, IconComponent],
  template: `
    @if (failed()) {
      <pj-error-state heading="We could not load the dashboard" (retry)="load()" />
    } @else {
      <section class="fnc-hero" aria-label="Building permissions at a glance">
        <div class="fnc-hero-text">
          <span class="fnc-hero-kicker"><app-icon name="ri-home-gear-line" [size]="18"></app-icon> Building permissions, TS-bPASS</span>
          <h1>{{ heroLine() }}</h1>
          <p>Every plan is checked against the building rules before it is accepted. Single-window decisions are due within {{ d()?.figures?.singleWindowDays ?? 21 }} days of payment.</p>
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
          <div class="fnc-hero-ring-text"><strong>{{ permits() }}</strong><span>permits issued</span></div>
        </div>
      </section>

      <div class="fnc-figures">
        @for (f of figures(); track f.label) {
          <button type="button" class="fnc-figure" [class.alert]="f.alert" [class.money]="f.money" (click)="navigate.emit(f.go)">
            <span class="fnc-figure-icon"><app-icon [name]="f.icon" [size]="20"></app-icon></span>
            <strong>{{ f.value }}</strong>
            <span class="fnc-figure-label">{{ f.label }}</span>
          </button>
        }
      </div>

      <section class="ptx-home-panel fnc-panel" aria-labelledby="bpm-pipe">
        <div class="ptx-section-head"><h2 id="bpm-pipe">From application to occupancy</h2></div>
        <ol class="fnc-pipeline">
          @for (p of d()?.pipeline || []; track p.status) {
            <li [class]="'fnc-step s-' + p.status">
              <span class="fnc-step-dot"><app-icon [name]="stepIcon(p.status)" [size]="18"></app-icon></span>
              <strong>{{ p.count }}</strong>
              <span>{{ statusText(p.status) }}</span>
            </li>
          }
        </ol>
      </section>

      <div class="fnc-grid">
        <section class="ptx-home-panel fnc-panel" aria-labelledby="bpm-routes">
          <div class="ptx-section-head"><h2 id="bpm-routes">Approval routes</h2></div>
          <div class="fnc-stack" role="img" [attr.aria-label]="routeSummary()">
            @for (r of d()?.routes || []; track r.route) {
              @if (r.count) { <span [style.flex]="r.count" [style.background]="'var(' + routeVar(r.route) + ')'"></span> }
            }
          </div>
          <ul class="bpm-route-list">
            @for (r of d()?.routes || []; track r.route) {
              <li><i [style.background]="'var(' + routeVar(r.route) + ')'"></i><span><strong>{{ routeText(r.route) }}</strong><small>{{ routeNote(r.route) }}</small></span><b>{{ r.count }}</b></li>
            }
          </ul>
          <h3 class="fnc-sub">NOCs awaited from other departments</h3>
          @if ((d()?.nocs || []).length) {
            <ul class="fnc-bars">
              @for (n of d()?.nocs || []; track n.code) {
                <li><span>{{ n.en }}</span><span class="fnc-bar"><i [style.width.%]="n.count / nocMax() * 100"></i></span><strong>{{ n.count }}</strong></li>
              }
            </ul>
          } @else { <p class="ptx-muted">No NOC is awaited.</p> }
        </section>

        <section class="ptx-home-panel fnc-panel" aria-labelledby="bpm-trend">
          <div class="ptx-section-head"><h2 id="bpm-trend">Six months</h2>
            <span class="fnc-key"><i class="rec"></i>Received <i class="iss"></i>Approved</span></div>
          <div class="fnc-columns" role="img" aria-label="Applications received and permits approved, month by month">
            @for (m of d()?.months || []; track m.month) {
              <div class="fnc-col">
                <div class="fnc-col-bars">
                  <span class="rec" [attr.data-n]="m.received" [style.height.%]="m.received / monthMax() * 85" [title]="m.received + ' received'"></span>
                  <span class="iss" [attr.data-n]="m.approved" [style.height.%]="m.approved / monthMax() * 85" [title]="m.approved + ' approved'"></span>
                </div>
                <span class="fnc-col-label">{{ monthText(m.month) }}</span>
              </div>
            }
          </div>
          @if (d()?.figures?.avgDaysSingleWindow; as days) {
            <p class="fnc-trend-note"><app-icon name="ri-timer-flash-line" [size]="18"></app-icon> Single window: about {{ roundDays(days) }} days from payment to permit</p>
          }
        </section>
      </div>

      <div class="fnc-grid">
        <section class="ptx-home-panel fnc-panel fnc-feed" aria-labelledby="bpm-late">
          <header class="fnc-feed-head">
            <span class="fnc-feed-icon warn" aria-hidden="true"><app-icon name="ri-alarm-warning-line" [size]="22"></app-icon></span>
            <div class="fnc-feed-title">
              <h2 id="bpm-late">Decide this week <span class="fnc-feed-count">{{ d()?.figures?.due ?? 0 }}</span></h2>
              <p>Not decided in 21 days, TS-bPASS approves them by law</p>
            </div>
            <button type="button" class="fnc-feed-all" (click)="navigate.emit('applications/due')">See all <app-icon name="ri-arrow-right-line" [size]="16"></app-icon></button>
          </header>
          <ul class="fnc-feed-list">
            @for (a of d()?.due || []; track a.id) {
              <li>
                <button type="button" class="fnc-exp urgent" (click)="navigate.emit('applications/due')">
                  <span class="fnc-exp-count"><strong>{{ a.daysLeft }}</strong><small>{{ a.daysLeft === 1 ? 'day' : 'days' }}</small></span>
                  <span class="fnc-feed-main">
                    <strong>{{ a.projectName }}</strong>
                    <span class="fnc-feed-sub">{{ a.useEn }} · {{ a.floors }} {{ a.floors === 1 ? 'floor' : 'floors' }}</span>
                    <span class="fnc-feed-meta">
                      <span class="fnc-tag urgent"><app-icon name="ri-error-warning-fill" [size]="14"></app-icon>Decide by {{ dayText(a.decisionDue) }}</span>
                      <span>{{ statusText(a.status) }}@if (a.nocsPending) { · {{ a.nocsPending }} NOC awaited }</span>
                    </span>
                  </span>
                  <app-icon class="fnc-feed-chev" name="ri-arrow-right-s-line" [size]="20"></app-icon>
                </button>
              </li>
            } @empty {
              <li class="fnc-feed-empty"><span aria-hidden="true"><app-icon name="ri-shield-check-line" [size]="28"></app-icon></span><strong>Nothing due this week</strong><small>No single-window application is close to the 21-day limit.</small></li>
            }
          </ul>
        </section>

        <section class="ptx-home-panel fnc-panel fnc-feed" aria-labelledby="bpm-up">
          <header class="fnc-feed-head">
            <span class="fnc-feed-icon info" aria-hidden="true"><app-icon name="ri-map-pin-user-line" [size]="22"></app-icon></span>
            <div class="fnc-feed-title">
              <h2 id="bpm-up">Site inspections coming up <span class="fnc-feed-count">{{ d()?.upcoming?.length ?? 0 }}</span></h2>
              <p>Plots to visit before a permit is issued</p>
            </div>
            <button type="button" class="fnc-feed-all" (click)="navigate.emit('applications/inspection')">See all <app-icon name="ri-arrow-right-line" [size]="16"></app-icon></button>
          </header>
          <ul class="fnc-feed-list fnc-timeline-list">
            @for (a of d()?.upcoming || []; track a.id) {
              <li>
                <button type="button" class="fnc-insp" (click)="navigate.emit('applications/inspection')">
                  <span class="fnc-cal" aria-hidden="true"><span class="fnc-cal-m">{{ calMonth(a.inspectionAt) }}</span><strong>{{ calDay(a.inspectionAt) }}</strong><span class="fnc-cal-w">{{ calWeekday(a.inspectionAt) }}</span></span>
                  <span class="fnc-feed-main">
                    <strong>{{ a.projectName }}</strong>
                    <span class="fnc-feed-sub">{{ a.address }}</span>
                    <span class="fnc-feed-meta">
                      <span class="fnc-tag info"><app-icon name="ri-calendar-event-line" [size]="14"></app-icon>{{ whenText(a.inspectionAt) }}</span>
                      @if (a.inspectorName) { <span><app-icon name="ri-user-3-line" [size]="14"></app-icon> {{ a.inspectorName }}</span> }
                    </span>
                  </span>
                  <app-icon class="fnc-feed-chev" name="ri-arrow-right-s-line" [size]="20"></app-icon>
                </button>
              </li>
            } @empty {
              <li class="fnc-feed-empty"><span aria-hidden="true"><app-icon name="ri-calendar-line" [size]="28"></app-icon></span><strong>Nothing booked</strong><small>No site inspection is booked.</small></li>
            }
          </ul>
        </section>
      </div>

      <div class="fnc-grid">
        <section class="ptx-home-panel fnc-panel fnc-feed" aria-labelledby="bpm-certs">
          <header class="fnc-feed-head">
            <span class="fnc-feed-icon info" aria-hidden="true"><app-icon name="ri-home-smile-line" [size]="22"></app-icon></span>
            <div class="fnc-feed-title"><h2 id="bpm-certs">Certificates due <span class="fnc-feed-count">{{ d()?.figures?.certificates ?? 0 }}</span></h2><p>Finished buildings and parts, due 15 days after the notice</p></div>
            <button type="button" class="fnc-feed-all" (click)="navigate.emit('finished')">See all <app-icon name="ri-arrow-right-line" [size]="16"></app-icon></button>
          </header>
          <ul class="fnc-feed-list">
            @for (c of d()?.certificates || []; track c.appNo + c.partName) {
              <li><button type="button" class="fnc-exp" [class.urgent]="(c.daysLeft ?? 9) <= 3" (click)="navigate.emit('application/' + c.appNo)">
                <span class="fnc-exp-count"><strong>{{ days(c.daysLeft) }}</strong><small>{{ (c.daysLeft ?? 0) < 0 ? 'late' : days(c.daysLeft) === 1 ? 'day' : 'days' }}</small></span>
                <span class="fnc-feed-main"><strong>{{ c.projectName }}</strong><span class="fnc-feed-sub">{{ c.partName || 'The whole building' }}</span>
                  <span class="fnc-feed-meta"><span class="fnc-tag" [class.urgent]="(c.daysLeft ?? 9) <= 3">Due {{ dayText(c.dueAt) }}</span><span>{{ c.state === 'NOTICE' ? 'To inspect' : c.state === 'FIX' ? 'Owner to put things right' : 'Inspected' }}</span></span></span>
                <app-icon class="fnc-feed-chev" name="ri-arrow-right-s-line" [size]="20"></app-icon></button></li>
            } @empty { <li class="fnc-feed-empty"><span aria-hidden="true"><app-icon name="ri-home-smile-line" [size]="28"></app-icon></span><strong>None waiting</strong><small>No owner has said a building is finished.</small></li> }
          </ul>
        </section>
        <section class="ptx-home-panel fnc-panel" aria-labelledby="bpm-also">
          <div class="ptx-section-head"><h2 id="bpm-also">Also waiting</h2></div>
          <ul class="bpm-also">
            @for (w of waiting(); track w.text) { <li><button type="button" [class.alert]="w.alert" (click)="navigate.emit(w.go)"><app-icon [name]="w.icon" [size]="20"></app-icon><span>{{ w.text }}<small>{{ w.note }}</small></span><b>{{ w.n }}</b></button></li> }
          </ul>
        </section>
      </div>

      <div class="fnc-grid">
      <section class="ptx-home-panel fnc-panel fnc-feed" aria-labelledby="bpm-deemed">
        <header class="fnc-feed-head">
          <span class="fnc-feed-icon warn" aria-hidden="true"><app-icon name="ri-scales-3-line" [size]="22"></app-icon></span>
          <div class="fnc-feed-title">
            <h2 id="bpm-deemed">Approved by law <span class="fnc-feed-count">{{ d()?.figures?.deemed ?? 0 }}</span></h2>
            <p>Not decided in 21 days; revoke within 21 days if got by misrepresentation</p>
          </div>
          <button type="button" class="fnc-feed-all" (click)="navigate.emit('applications/deemed')">See all <app-icon name="ri-arrow-right-line" [size]="16"></app-icon></button>
        </header>
        <ul class="fnc-feed-list">
          @for (a of d()?.deemedList || []; track a.id) {
            <li>
              <button type="button" class="fnc-exp" (click)="navigate.emit('applications/deemed')">
                <span class="fnc-exp-count"><app-icon name="ri-scales-3-line" [size]="22"></app-icon></span>
                <span class="fnc-feed-main">
                  <strong>{{ a.projectName }}</strong>
                  <span class="fnc-feed-sub">{{ a.permitNo }}</span>
                  <span class="fnc-feed-meta">
                    <span class="fnc-tag">Revoke by {{ dayText(a.deemedRevokeBy) }}</span>
                    @if (a.nocsPending) { <span>{{ a.nocsPending }} NOC still to come</span> }
                  </span>
                </span>
                <app-icon class="fnc-feed-chev" name="ri-arrow-right-s-line" [size]="20"></app-icon>
              </button>
            </li>
          } @empty {
            <li class="fnc-feed-empty"><span aria-hidden="true"><app-icon name="ri-shield-check-line" [size]="28"></app-icon></span><strong>None</strong><small>Every single-window application was decided in time.</small></li>
          }
        </ul>
      </section>

      <section class="ptx-home-panel fnc-panel fnc-feed" aria-labelledby="bpm-dev">
        <header class="fnc-feed-head">
          <span class="fnc-feed-icon warn" aria-hidden="true"><app-icon name="ri-ruler-2-line" [size]="22"></app-icon></span>
          <div class="fnc-feed-title">
            <h2 id="bpm-dev">Deviations found during construction <span class="fnc-feed-count">{{ d()?.deviations?.length ?? 0 }}</span></h2>
            <p>Buildings measured bigger than their plan at a stage inspection · {{ rupees(d()?.figures?.penaltiesDue ?? 0) }} in penalties unpaid</p>
          </div>
          <button type="button" class="fnc-feed-all" (click)="navigate.emit('applications/construction')">See all <app-icon name="ri-arrow-right-line" [size]="16"></app-icon></button>
        </header>
        <ul class="fnc-feed-list">
          @for (a of d()?.deviations || []; track a.id) {
            <li>
              <button type="button" class="fnc-exp urgent" (click)="navigate.emit('applications/construction')">
                <span class="fnc-exp-count"><strong>+{{ worstDeviation(a) }}</strong><small>%</small></span>
                <span class="fnc-feed-main">
                  <strong>{{ a.projectName }}</strong>
                  <span class="fnc-feed-sub">{{ worstStage(a) }}</span>
                  <span class="fnc-feed-meta">
                    <span class="fnc-tag" [class.urgent]="a.penaltyDue > 0"><app-icon [name]="a.penaltyDue > 0 ? 'ri-scales-3-line' : 'ri-check-line'" [size]="14"></app-icon>{{ a.penaltyDue > 0 ? 'To pay' : 'Paid' }}</span>
                    <span>{{ rupees(a.penalty) }}</span>
                  </span>
                </span>
                <app-icon class="fnc-feed-chev" name="ri-arrow-right-s-line" [size]="20"></app-icon>
              </button>
            </li>
          } @empty {
            <li class="fnc-feed-empty"><span aria-hidden="true"><app-icon name="ri-shield-check-line" [size]="28"></app-icon></span><strong>No deviations</strong><small>Every building checked so far matches its plan.</small></li>
          }
        </ul>
      </section>
      </div>
    }
  `,
})
export class BpmDashboardComponent implements AfterViewInit {
  readonly navigate = output<string>();
  private bpm = inject(BpmService);
  readonly d = signal<Dash | null>(null);
  readonly failed = signal(false);
  readonly statusText = statusText;
  readonly routeText = routeText;
  readonly rupees = rupees;

  readonly heroLine = computed(() => {
    const f = this.d()?.figures;
    if (!f) return 'Loading the building permissions picture…';
    return f.inProgress ? `${f.inProgress} building plans are on their way to a permit` : 'Every application has been decided';
  });
  readonly permits = computed(() => {
    const p = this.d()?.pipeline ?? [];
    return p.filter((x) => ['APPROVED', 'CONSTRUCTION', 'OC_ISSUED'].includes(x.status)).reduce((n, x) => n + x.count, 0);
  });
  readonly ring = computed(() => {
    const t = this.d()?.figures?.total;
    return t ? Math.round((this.permits() / t) * 314) : 0;
  });
  readonly figures = computed(() => {
    const f = this.d()?.figures;
    return [
      { label: 'Plans in progress', value: f?.inProgress ?? '–', icon: 'ri-time-line', go: 'applications', alert: false, money: false },
      { label: 'Decide this week', value: f?.due ?? '–', icon: 'ri-alarm-warning-line', go: 'applications/due', alert: !!f?.due, money: false },
      { label: 'Instant permits to verify', value: f?.postChecks ?? '–', icon: 'ri-search-eye-line', go: 'applications/postcheck', alert: false, money: false },
      { label: 'Fees collected', value: rupeesShort(f?.feesCollected), icon: 'ri-money-rupee-circle-line', go: 'applications', alert: false, money: true },
    ];
  });
  readonly waiting = computed(() => {
    const f = this.d()?.figures;
    return [
      { text: 'NOCs from other departments', note: f?.nocsLate ? `${f.nocsLate} late` : 'None is late', n: f?.nocsAsked ?? 0, icon: 'ri-file-copy-2-line', go: 'nocs', alert: !!f?.nocsLate },
      { text: 'Stages of the works to inspect', note: f?.stagesLate ? `${f.stagesLate} late` : 'None is late', n: f?.stagesWaiting ?? 0, icon: 'ri-ruler-2-line', go: 'visits', alert: !!f?.stagesLate },
      { text: 'Changes to permits', note: f?.changesLate ? `${f.changesLate} late` : 'Revised plans, more time and new owners', n: f?.changes ?? 0, icon: 'ri-file-edit-line', go: 'changes', alert: !!f?.changesLate },
      { text: 'Rainwater structures to inspect', note: `${f?.rainCertified ?? 0} certified, ${Math.round(f?.rechargeM3 ?? 0).toLocaleString('en-IN')} m³ into the ground a year`, n: f?.rainWaiting ?? 0, icon: 'ri-drop-line', go: 'rain', alert: false },
      { text: 'Trees that have to go', note: 'Leave to give or refuse', n: f?.treesAsked ?? 0, icon: 'ri-plant-line', go: 'trees', alert: false },
      { text: 'Mortgage deeds to check', note: 'Work cannot start before', n: f?.mortgages ?? 0, icon: 'ri-bank-line', go: 'applications/mortgage', alert: false },
      { text: 'Objections to answer', note: 'Against permits given on the owner’s word', n: f?.objections ?? 0, icon: 'ri-discuss-line', go: 'objections', alert: !!f?.objections },
      { text: 'Appeals to decide', note: 'By the Commissioner, within 30 days', n: f?.appeals ?? 0, icon: 'ri-scales-3-line', go: 'applications/appeals', alert: false },
      { text: 'With the applicant', note: 'Asked for something missing, so the 21 days stand still', n: f?.withApplicant ?? 0, icon: 'ri-pause-circle-line', go: 'applications', alert: false },
    ];
  });
  readonly days = (n: number | null) => Math.abs(n ?? 0);
  readonly nocMax = computed(() => Math.max(1, ...(this.d()?.nocs ?? []).map((n) => n.count)));
  readonly monthMax = computed(() => Math.max(1, ...(this.d()?.months ?? []).map((m) => Math.max(m.received, m.approved))));
  readonly routeSummary = computed(() => (this.d()?.routes ?? []).map((r) => `${r.count} ${routeText(r.route).toLowerCase()}`).join(', '));

  ngAfterViewInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.bpm.get<Dash>('/dashboard').subscribe({
      next: (d) => this.d.set(d),
      error: (e) => {
        console.warn(errorText(e));
        this.failed.set(true);
      },
    });
  }

  routeVar(r: string): string {
    return ROUTE_VAR[r];
  }

  routeNote(r: string): string {
    return { EXEMPT: 'Houses up to 75 sq yd, ground + 1: registered for Re 1', INSTANT: 'Houses up to 500 sq m and 10 m: approved on self-certification',
      SINGLE_WINDOW: 'Bigger houses and every other building: scrutiny, site visit and NOCs' }[r] || '';
  }

  stepIcon(s: string): string {
    return STEP_ICON[s] || 'ri-circle-line';
  }

  roundDays(n: number): number {
    return Math.max(1, Math.round(n));
  }

  monthText(m: string): string {
    const [y, mo] = m.split('-').map(Number);
    return new Date(y, mo - 1, 1).toLocaleDateString('en-IN', { month: 'short' });
  }

  worstDeviation(a: BpmApplication): number {
    return Math.max(0, ...a.stages.map((s) => s.deviationPct));
  }

  worstStage(a: BpmApplication): string {
    const s = a.stages.find((x) => !x.ok);
    return s ? `${s.en}: ${Math.round(s.measuredSqm).toLocaleString('en-IN')} sq m against ${Math.round(s.approvedSqm).toLocaleString('en-IN')} approved` : '';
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

  whenText(iso: string | null): string {
    if (!iso) return '–';
    const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
    const n = Math.round((day(new Date(iso)) - day(new Date())) / 86400000);
    return n <= 0 ? 'Today' : n === 1 ? 'Tomorrow' : `In ${n} days`;
  }

  dayText = dayText;
}
