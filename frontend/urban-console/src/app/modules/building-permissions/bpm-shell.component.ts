import { Component, HostListener, OnDestroy, OnInit, ViewEncapsulation, computed, effect, inject, signal } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { Subscription } from 'rxjs';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { APP_VERSION } from '../../core/constants/version';
import { BpmService } from '../../core/services/bpm.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../shared/frame/page-header.component';
import { BpmSetup, errorText } from './bpm-utils';
import { BpmDashboardComponent } from './sections/bpm-dashboard.component';
import { BpmApplicationsComponent } from './sections/bpm-applications.component';
import { BpmApplyComponent } from './sections/bpm-apply.component';
import { BpmPermitComponent } from './sections/bpm-permit.component';
import { BpmMineComponent } from './sections/bpm-mine.component';
import { BpmRulesComponent } from './sections/bpm-rules.component';
import { BpmListsComponent } from './sections/bpm-lists.component';
import { BpmVisitsComponent } from './sections/bpm-visits.component';
import { BpmRainComponent } from './sections/bpm-rain.component';
import { BpmReportComponent } from './sections/bpm-report.component';
import { BpmCheckComponent } from './sections/bpm-check.component';
import { BpmPlanReportComponent } from './sections/bpm-plan-report.component';
import { BpmSurveysComponent } from './sections/bpm-surveys.component';
import { FEE_PAGES, FeeDeskComponent } from '../../shared/fee-desk';

const PIN_KEY = 'urban_nav_pinned';

interface NavItem { section: string; view?: string; en: string; icon: string; hint: string; staff?: boolean; citizen?: boolean; cashier?: boolean; field?: boolean }
interface NavGroup { key: string; en: string; items: NavItem[] }

const NAV: NavGroup[] = [
  { key: 'overview', en: 'Building permissions', items: [
    { section: 'mine', en: 'My buildings', icon: 'ri-home-5-line', hint: 'Your applications, permits and occupancy certificates', citizen: true },
    { section: 'overview', en: 'Dashboard', icon: 'ri-dashboard-3-line', hint: 'Applications in progress, the 21-day limit, NOCs and construction', staff: true },
    { section: 'check', en: 'Check a plot', icon: 'ri-map-pin-range-line', hint: 'What may be built on a plot, how large, what it costs to apply and whom else to ask', staff: true, citizen: true },
    { section: 'visits', en: 'Site visits', icon: 'ri-map-pin-user-line', hint: 'Everything to look at on the ground, on a list and on a map', staff: true, field: true },
    { section: 'report', en: 'Report', icon: 'ri-bar-chart-2-line', hint: 'How many permits, how fast, how long each department takes, and what was collected', staff: true },
  ] },
  { key: 'work', en: 'Applications', items: [
    { section: 'applications', en: 'All applications', icon: 'ri-file-list-3-line', hint: 'Every building permission application, from fee to occupancy certificate', staff: true, field: true },
    { section: 'applications', view: 'scrutiny', en: 'To scrutinise', icon: 'ri-file-search-line', hint: 'Fee paid, waiting for the site inspection to be booked', staff: true },
    { section: 'applications', view: 'inspection', en: 'Being inspected', icon: 'ri-clipboard-line', hint: 'Site visits booked or to record, and NOCs awaited', staff: true, field: true },
    { section: 'nocs', en: 'NOCs from departments', icon: 'ri-file-copy-2-line', hint: 'What other departments were asked, when their answer is due, and who is late', staff: true },
    { section: 'applications', view: 'due', en: 'Decide this week', icon: 'ri-alarm-warning-line', hint: 'Single-window applications in their last 7 days before TS-bPASS approves them by law', staff: true },
    { section: 'applications', view: 'deemed', en: 'Approved by law', icon: 'ri-scales-3-line', hint: 'Permits granted automatically after 21 days; the Commissioner may revoke within 21 days', staff: true },
    { section: 'applications', view: 'postcheck', en: 'Instant permits to verify', icon: 'ri-search-eye-line', hint: 'Self-certified instant permits still to be checked on site', staff: true },
    { section: 'applications', view: 'construction', en: 'Under construction', icon: 'ri-hammer-line', hint: 'Permits issued: commencement, stage inspections, deviations and occupancy', staff: true, field: true },
    { section: 'applications', view: 'mortgage', en: 'Mortgage deeds', icon: 'ri-bank-line', hint: 'Deeds to check before work can start', staff: true },
    { section: 'changes', en: 'Changes to permits', icon: 'ri-file-edit-line', hint: 'Revised plans, more time, and permits passed to a new owner', staff: true },
    { section: 'finished', en: 'Finished buildings', icon: 'ri-home-smile-line', hint: 'Completion notices to inspect, and certificates given for whole buildings and for parts', staff: true, field: true },
    { section: 'objections', en: 'Objections', icon: 'ri-discuss-line', hint: 'What people say against permits given on the owner’s word', staff: true },
    { section: 'applications', view: 'appeals', en: 'Appeals', icon: 'ri-scales-3-line', hint: 'Appeals against rejected applications and revoked permits', staff: true },
    { section: 'apply', en: 'New application', icon: 'ri-add-circle-line', hint: 'Describe the plot and the building; the route, plan check, NOCs and fees show as you type', staff: true, citizen: true },
  ] },
  { key: 'site', en: 'Water, trees and people', items: [
    { section: 'rain', en: 'Rainwater', icon: 'ri-drop-line', hint: 'Recharge pits and tanks: designs, inspections, certificates and the check before the rains', staff: true, citizen: true, field: true },
    { section: 'trees', en: 'Trees', icon: 'ri-plant-line', hint: 'Trees that have to go for a building, and the new ones planted for them', staff: true },
    { section: 'surveys', en: 'Surveys from above', icon: 'ri-landscape-line', hint: 'Buildings seen by a drone or a satellite, laid over the permits', staff: true },
    { section: 'people', en: 'Professionals', icon: 'ri-pencil-ruler-2-line', hint: 'Architects, engineers and inspection agencies whose certificates the city accepts', staff: true },
  ] },
  { key: 'money', en: 'Fees', items: [
    { section: 'collect', en: 'Collect', icon: 'ri-hand-coin-line', hint: 'Take what is owed at the counter and give a receipt', cashier: true },
    { section: 'receipts', en: 'Receipts', icon: 'ri-receipt-line', hint: 'Receipts given at the counter and online', staff: true, cashier: true },
    { section: 'days', en: 'Day closing', icon: 'ri-safe-2-line', hint: 'The cashier closes the day and the office receives the cash', staff: true, cashier: true },
    { section: 'refunds', en: 'Refunds', icon: 'ri-refund-2-line', hint: 'Fees to give back when an application is not approved', staff: true },
    { section: 'cess', en: 'Labour cess', icon: 'ri-group-line', hint: 'The construction workers’ cess collected with permit fees, sent to the welfare board', staff: true },
  ] },
  { key: 'rules', en: 'Open to everyone', items: [
    { section: 'public', view: 'register', en: 'Permits in the city', icon: 'ri-map-2-line', hint: 'Every permit and occupancy certificate on a map, open without signing in', staff: true, citizen: true, field: true },
    { section: 'public', en: 'Object to a permit', icon: 'ri-megaphone-line', hint: 'The page anyone can open without signing in', staff: true, citizen: true },
    { section: 'rules', en: 'Building rules', icon: 'ri-scales-3-line', hint: 'The routes, building rules, NOCs and fees in force, and where each comes from', staff: true, citizen: true, cashier: true, field: true },
  ] },
];

/**
 * Building Permissions (BPM) shell, laid out like Fire NOC: a sidebar filtered by whether the person works in town planning,
 * and one page at a time. Below 1024px the sidebar is a slide-over drawer; on desktop it can rest as icons. It shares the
 * Fire NOC stylesheet (the regulation modules look alike) and swaps the accent colour in bpm.scss.
 */
@Component({
  selector: 'app-bpm-shell',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [IconComponent, PageHeaderComponent, BpmDashboardComponent, BpmApplicationsComponent, BpmApplyComponent, BpmPermitComponent, BpmMineComponent, BpmRulesComponent, BpmListsComponent, BpmVisitsComponent, BpmRainComponent, BpmReportComponent, BpmCheckComponent, BpmPlanReportComponent, BpmSurveysComponent, FeeDeskComponent],
  styleUrls: ['../property-tax/ptx.scss', '../water/water.scss', '../fire-noc/fnc.scss', '../town-planning/tpl.scss', './bpm.scss'],
  template: `
    <div class="ptx wtr fnc bpm" [attr.aria-busy]="busy()">
      <div class="ptx-progress no-print" [class.on]="busy()" role="progressbar" aria-label="Loading" [attr.aria-hidden]="!busy()"></div>
      @if (loadError()) {
        <div class="ptx-boot"><div class="ptx-alert error">{{ loadError() }} <button class="pj-btn pj-btn-secondary" (click)="load()">Try again</button></div></div>
      } @else if (!setup()) {
        <div class="ptx-boot"><p class="ptx-muted">Loading…</p></div>
      } @else {
        <div class="pj-ws" [class.pj-density-compact]="setup()!.staff" [class.rail]="rail()" [class.drawer-open]="drawerOpen()">
          @if (drawerOpen()) { <div class="pj-side-backdrop no-print" (click)="drawerOpen.set(false)"></div> }
          <aside class="pj-side no-print" aria-label="Building permissions navigation">
            <div class="pj-side-head">
              <span class="pj-side-head-title"><app-icon name="ri-home-gear-line" [size]="20"></app-icon> Building permissions</span>
              <button class="pj-frame-btn pj-side-close" (click)="drawerOpen.set(false)" aria-label="Close menu"><app-icon name="close" [size]="18"></app-icon></button>
            </div>
            <nav class="pj-side-list">
              @for (g of groups(); track g.key) {
                <div class="pj-side-group">
                  <div class="pj-side-title">{{ g.en }}</div>
                  @for (it of g.items; track it.en) {
                    <button type="button" class="pj-side-item" [class.active]="isActive(it)" [attr.aria-current]="isActive(it) ? 'page' : null" (click)="open(it)">
                      <app-icon [name]="it.icon" [size]="20"></app-icon><span class="pj-side-text">{{ it.en }}</span>
                    </button>
                  }
                </div>
              }
            </nav>
            <div class="pj-side-foot">
              <button class="pj-side-item pj-side-pin" (click)="toggleRail()" [attr.aria-pressed]="!rail()" [attr.aria-label]="rail() ? 'Keep the menu open' : 'Collapse the menu to icons'">
                <app-icon [name]="rail() ? 'ri-pushpin-line' : 'ri-unpin-line'" [size]="20"></app-icon><span class="pj-side-text">{{ rail() ? 'Keep the menu open' : 'Rest the menu as icons' }}</span>
              </button>
              <div class="pj-side-version"><strong>v{{ appVersion.version }}</strong><span>Build {{ appVersion.versionCode }}</span></div>
            </div>
          </aside>
          <div class="ptx-main">
            @if (current(); as c) {
              @if (section() !== 'overview' && section() !== 'permit' && section() !== 'mine' && section() !== 'plan-check' && section() !== 'rain-certificate') {
                <pj-page-header [title]="c.en" [hint]="c.hint" tenancy="Level 2 — City / ULB municipal body"></pj-page-header>
              }
            }
            <main class="ptx-page" id="pj-content" tabindex="-1">
              @for (k of [section() + '/' + view()]; track k) {
                @switch (section()) {
                  @case ('overview') { <app-bpm-dashboard (navigate)="go($event)" /> }
                  @case ('mine') { <app-bpm-mine (navigate)="go($event)" /> }
                  @case ('applications') { <app-bpm-applications [view]="view()" (permit)="go('permit/' + $event)" /> }
                  @case ('application') { <app-bpm-applications [openNo]="view()" (permit)="go('permit/' + $event)" /> }
                  @case ('nocs') { <app-bpm-lists page="nocs" (navigate)="go($event)" /> }
                  @case ('finished') { <app-bpm-lists page="finished" (navigate)="go($event)" /> }
                  @case ('objections') { <app-bpm-lists page="objections" (navigate)="go($event)" /> }
                  @case ('visits') { <app-bpm-visits (navigate)="go($event)" /> }
                  @case ('report') { <app-bpm-report (navigate)="go($event)" /> }
                  @case ('changes') { <app-bpm-lists page="changes" (navigate)="go($event)" /> }
                  @case ('trees') { <app-bpm-lists page="trees" (navigate)="go($event)" /> }
                  @case ('people') { <app-bpm-lists page="people" (navigate)="go($event)" /> }
                  @case ('rain') { <app-bpm-rain (navigate)="go($event)" /> }
                  @case ('rain-certificate') { <app-bpm-rain [paperNo]="view()" (navigate)="go($event)" /> }
                  @case ('cess') { <app-bpm-lists page="cess" (navigate)="go($event)" /> }
                  @case ('apply') { <app-bpm-apply (navigate)="go($event)" /> }
                  @case ('check') { <app-bpm-check (navigate)="go($event)" /> }
                  @case ('surveys') { <app-bpm-surveys (navigate)="go($event)" /> }
                  @case ('plan-check') { <app-bpm-plan-report [appNo]="view()" (back)="go(setup()!.staff ? 'application/' + view() : 'mine')" /> }
                  @case ('rules') { <app-bpm-rules /> }
                  @case ('permit') { <app-bpm-permit [appNo]="view()" (back)="go(setup()!.staff ? 'applications' : 'mine')" /> }
                  @default { @if (feePages.includes($any(section()))) { <pj-fee-desk [api]="bpm" [page]="section()" module="Building Permissions" /> } }
                }
              }
            </main>
            <footer class="ptx-footer no-print">© 2026 PUROJAS. All rights reserved.</footer>
          </div>
        </div>
      }
    </div>
  `,
})
export class BpmShellComponent implements OnInit, OnDestroy {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private auth = inject(KeycloakAuthService);
  readonly bpm = inject(BpmService);
  readonly feePages = FEE_PAGES;
  readonly appVersion = APP_VERSION;
  readonly busy = computed(() => this.bpm.pending() > 0);
  readonly setup = signal<BpmSetup | null>(null);
  readonly section = signal('');
  readonly view = signal('');
  readonly loadError = signal('');
  readonly rail = signal<boolean>(this.stored(PIN_KEY) !== '1');
  readonly drawerOpen = signal(false);
  private sub?: Subscription;
  private drawerHandler = () => this.drawerOpen.update((v) => !v);

  readonly groups = computed<NavGroup[]>(() => {
    const s = this.setup(), field = !!s?.field, staff = !!s?.staff && !field, cashier = !!s?.cashier;
    return NAV.map((g) => ({ ...g, items: g.items.filter((i) => (staff && i.staff) || (cashier && i.cashier) || (field && i.field) || (!staff && !cashier && !field && i.citizen)) })).filter((g) => g.items.length);
  });
  private items = computed(() => this.groups().flatMap((g) => g.items));
  readonly current = computed(() => this.items().find((i) => (['application', 'plan-check'].includes(this.section()) ? (i.section === 'applications' || i.section === 'mine') && !i.view : this.section() === 'rain-certificate' ? i.section === 'rain' : i.section === this.section() && (i.view || '') === this.view())) || null);

  /** The menu is longer than the screen: the page one is on stays in sight in it. */
  private readonly inSight = effect(() => {
    if (this.current()) setTimeout(() => document.querySelector('app-bpm-shell .pj-side-item.active')?.scrollIntoView?.({ block: 'nearest' }));
  });

  @HostListener('document:keydown.escape')
  closeDrawer(): void {
    this.drawerOpen.set(false);
  }

  ngOnInit(): void {
    this.auth.rememberModule('BPM');
    if (this.auth.activeModule().code !== 'BPM') {
      const m = this.auth.userModules().find((x) => x.code === 'BPM');
      this.auth.activeModule.set(m ?? { code: 'BPM', name: 'Building Permissions', domain: 'Planning & Regulation', phase: 2, icon: 'bpm',
        description: 'TS-bPASS building permits', has_access: true, route: '/modules/bpm' });
    }
    this.sub = this.route.paramMap.subscribe((p) => {
      this.section.set(p.get('section') || '');
      this.view.set(p.get('view') || '');
      this.drawerOpen.set(false);
      document.querySelector('.ptx-main')?.scrollTo({ top: 0 });
      if (this.setup()) this.settle();
    });
    window.addEventListener('urban:bpm-nav', this.drawerHandler);
    this.load();
  }

  ngOnDestroy(): void {
    this.sub?.unsubscribe();
    window.removeEventListener('urban:bpm-nav', this.drawerHandler);
  }

  load(): void {
    this.loadError.set('');
    this.bpm.get<BpmSetup>('/setup').subscribe({
      next: (s) => {
        this.setup.set(s);
        this.settle();
      },
      error: (e) => this.loadError.set(errorText(e)),
    });
  }

  private settle(): void {
    if (this.view() && (this.section() === 'permit' || this.section() === 'plan-check' || this.section() === 'rain-certificate' || (this.section() === 'application' && this.setup()?.staff))) return;
    if (this.items().some((i) => i.section === this.section() && (i.view || '') === this.view())) return;
    const first = this.items()[0];
    if (first) this.router.navigate(['/modules/bpm', first.section, ...(first.view ? [first.view] : [])], { replaceUrl: true });
  }

  isActive(i: NavItem): boolean {
    const c = this.current();
    return !!c && c.section === i.section && (c.view || '') === (i.view || '') && c.en === i.en;
  }

  open(i: NavItem): void {
    if (i.section === 'public') {
      this.router.navigate(['/public/building-permits'], { queryParams: { tenant: this.auth.getSubTenantId() || this.auth.getTenantId(), ...(i.view ? { page: i.view } : {}) } });
      return;
    }
    this.router.navigate(['/modules/bpm', i.section, ...(i.view ? [i.view] : [])]);
  }

  go(key: string): void {
    // owners follow their applications on their own page, not the town planning register
    if (key === 'applications' && !this.setup()?.staff) key = 'mine';
    const [path, asked] = key.split('?'), [section, view] = path.split('/');
    this.router.navigate(['/modules/bpm', section, ...(view ? [view] : [])], { queryParams: asked ? Object.fromEntries(new URLSearchParams(asked)) : {} });
  }

  toggleRail(): void {
    this.rail.update((v) => !v);
    try {
      localStorage.setItem(PIN_KEY, this.rail() ? '0' : '1');
    } catch {
      /* storage blocked */
    }
  }

  private stored(k: string): string | null {
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  }
}
