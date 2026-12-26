import { Component, HostListener, OnDestroy, OnInit, ViewEncapsulation, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { Subscription } from 'rxjs';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { APP_VERSION } from '../../core/constants/version';
import { FncService } from '../../core/services/fnc.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../shared/frame/page-header.component';
import { FncSetup, errorText } from './fnc-utils';
import { FncDashboardComponent } from './sections/fnc-dashboard.component';
import { FncApplicationsComponent } from './sections/fnc-applications.component';
import { FncApplyComponent } from './sections/fnc-apply.component';
import { FncCertificateComponent } from './sections/fnc-certificate.component';
import { FncMineComponent } from './sections/fnc-mine.component';
import { FncMapComponent } from './sections/fnc-map.component';
import { FEE_PAGES, FeeDeskComponent } from '../../shared/fee-desk';

const PIN_KEY = 'urban_nav_pinned';

interface NavItem { section: string; view?: string; en: string; icon: string; hint: string; staff?: boolean; citizen?: boolean; cashier?: boolean }
interface NavGroup { key: string; en: string; items: NavItem[] }

const NAV: NavGroup[] = [
  { key: 'overview', en: 'Fire NOC', items: [
    { section: 'mine', en: 'My Fire NOCs', icon: 'ri-home-5-line', hint: 'Your applications, payments and certificates', citizen: true },
    { section: 'overview', en: 'Dashboard', icon: 'ri-dashboard-3-line', hint: 'Live NOCs, the pipeline and risk grades', staff: true },
    { section: 'map', en: 'Risk map', icon: 'ri-map-2-line', hint: 'Every building by fire risk, with hydrants, filters and a list to fly to each one', staff: true },
  ] },
  { key: 'work', en: 'Applications', items: [
    { section: 'applications', en: 'All applications', icon: 'ri-file-list-3-line', hint: 'Every Fire NOC application, from fee to certificate', staff: true },
    { section: 'applications', view: 'permits', en: 'From building permits', icon: 'ri-home-gear-line', hint: 'Fire NOCs that Building Permissions asked for; the decision goes back by itself', staff: true },
    { section: 'applications', view: 'inspection', en: 'Inspections', icon: 'ri-shield-check-line', hint: 'Joint inspections booked or to record', staff: true },
    { section: 'applications', view: 'expiring', en: 'Expiring soon', icon: 'ri-alarm-warning-line', hint: 'NOCs that expire within 60 days', staff: true },
    { section: 'apply', en: 'New application', icon: 'ri-add-circle-line', hint: 'Provisional, final, renewal or event NOC, with the grade and fee as you type', staff: true, citizen: true },
  ] },
  { key: 'money', en: 'Fees', items: [
    { section: 'collect', en: 'Collect', icon: 'ri-hand-coin-line', hint: 'Take what is owed at the counter and give a receipt', cashier: true },
    { section: 'receipts', en: 'Receipts', icon: 'ri-receipt-line', hint: 'Receipts given at the counter and online', staff: true, cashier: true },
    { section: 'days', en: 'Day closing', icon: 'ri-safe-2-line', hint: 'The cashier closes the day and the office receives the cash', staff: true, cashier: true },
    { section: 'refunds', en: 'Refunds', icon: 'ri-refund-2-line', hint: 'Fees to give back when an application is not approved', staff: true },
  ] },
];

/**
 * Fire NOC (FNC) shell, laid out like the other modules: a sidebar filtered by whether the person works in the fire cell,
 * and one page at a time. Below 1024px the sidebar is a slide-over drawer; on desktop it can rest as icons.
 */
@Component({
  selector: 'app-fnc-shell',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [IconComponent, PageHeaderComponent, FncDashboardComponent, FncApplicationsComponent, FncApplyComponent, FncCertificateComponent, FncMineComponent, FncMapComponent, FeeDeskComponent],
  styleUrls: ['../property-tax/ptx.scss', '../water/water.scss', './fnc.scss', './fnc-risk.scss'],
  template: `
    <div class="ptx wtr fnc" [attr.aria-busy]="busy()">
      <div class="ptx-progress no-print" [class.on]="busy()" role="progressbar" aria-label="Loading" [attr.aria-hidden]="!busy()"></div>
      @if (loadError()) {
        <div class="ptx-boot"><div class="ptx-alert error">{{ loadError() }} <button class="pj-btn pj-btn-secondary" (click)="load()">Try again</button></div></div>
      } @else if (!setup()) {
        <div class="ptx-boot"><p class="ptx-muted">Loading…</p></div>
      } @else {
        <div class="pj-ws" [class.pj-density-compact]="setup()!.staff" [class.rail]="rail()" [class.drawer-open]="drawerOpen()">
          @if (drawerOpen()) { <div class="pj-side-backdrop no-print" (click)="drawerOpen.set(false)"></div> }
          <aside class="pj-side no-print" aria-label="Fire NOC navigation">
            <div class="pj-side-head">
              <span class="pj-side-head-title"><app-icon name="ri-fire-line" [size]="20"></app-icon> Fire NOC</span>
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
              @if (section() !== 'overview' && section() !== 'certificate' && section() !== 'mine') {
                <pj-page-header [title]="c.en" [hint]="c.hint" tenancy="Level 2 — City / ULB municipal body"></pj-page-header>
              }
            }
            <main class="ptx-page" id="pj-content" tabindex="-1">
              @for (k of [section() + '/' + view()]; track k) {
                @switch (section()) {
                  @case ('overview') { <app-fnc-dashboard (navigate)="go($event)" /> }
                  @case ('mine') { <app-fnc-mine (navigate)="go($event)" /> }
                  @case ('map') { <app-fnc-map /> }
                  @case ('applications') { <app-fnc-applications [view]="view()" (certificate)="go('certificate/' + $event)" /> }
                  @case ('application') { <app-fnc-applications [openNo]="view()" (certificate)="go('certificate/' + $event)" /> }
                  @case ('apply') { <app-fnc-apply (navigate)="go($event)" /> }
                  @case ('certificate') { <app-fnc-certificate [appNo]="view()" (back)="go(setup()!.staff ? 'applications' : 'mine')" /> }
                  @default { @if (feePages.includes($any(section()))) { <pj-fee-desk [api]="fnc" [page]="section()" module="Fire NOC" /> } }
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
export class FncShellComponent implements OnInit, OnDestroy {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private auth = inject(KeycloakAuthService);
  readonly fnc = inject(FncService);
  readonly feePages = FEE_PAGES;
  readonly appVersion = APP_VERSION;
  readonly busy = computed(() => this.fnc.pending() > 0);
  readonly setup = signal<FncSetup | null>(null);
  readonly section = signal('');
  readonly view = signal('');
  readonly loadError = signal('');
  readonly rail = signal<boolean>(this.stored(PIN_KEY) !== '1');
  readonly drawerOpen = signal(false);
  private sub?: Subscription;
  private drawerHandler = () => this.drawerOpen.update((v) => !v);

  readonly groups = computed<NavGroup[]>(() => {
    const s = this.setup(), staff = !!s?.staff, cashier = !!s?.cashier;
    return NAV.map((g) => ({ ...g, items: g.items.filter((i) => (staff && i.staff) || (cashier && i.cashier) || (!staff && !cashier && i.citizen)) })).filter((g) => g.items.length);
  });
  private items = computed(() => this.groups().flatMap((g) => g.items));
  readonly current = computed(() => this.items().find((i) => (this.section() === 'application' ? i.section === 'applications' && !i.view : i.section === this.section() && (i.view || '') === this.view())) || null);

  @HostListener('document:keydown.escape')
  closeDrawer(): void {
    this.drawerOpen.set(false);
  }

  ngOnInit(): void {
    this.auth.rememberModule('FNC');
    if (this.auth.activeModule().code !== 'FNC') {
      const m = this.auth.userModules().find((x) => x.code === 'FNC');
      this.auth.activeModule.set(m ?? { code: 'FNC', name: 'Fire NOC', domain: 'Planning & Regulation', phase: 2, icon: 'fnc',
        description: 'Fire safety clearances', has_access: true, route: '/modules/fnc' });
    }
    this.sub = this.route.paramMap.subscribe((p) => {
      this.section.set(p.get('section') || '');
      this.view.set(p.get('view') || '');
      this.drawerOpen.set(false);
      document.querySelector('.ptx-main')?.scrollTo({ top: 0 });
      if (this.setup()) this.settle();
    });
    window.addEventListener('urban:fnc-nav', this.drawerHandler);
    this.load();
  }

  ngOnDestroy(): void {
    this.sub?.unsubscribe();
    window.removeEventListener('urban:fnc-nav', this.drawerHandler);
  }

  load(): void {
    this.loadError.set('');
    this.fnc.get<FncSetup>('/setup').subscribe({
      next: (s) => {
        this.setup.set(s);
        this.settle();
      },
      error: (e) => this.loadError.set(errorText(e)),
    });
  }

  private settle(): void {
    if (this.view() && (this.section() === 'certificate' || (this.section() === 'application' && this.setup()?.staff))) return;
    if (this.items().some((i) => i.section === this.section() && (i.view || '') === this.view())) return;
    const first = this.items()[0];
    if (first) this.router.navigate(['/modules/fnc', first.section, ...(first.view ? [first.view] : [])], { replaceUrl: true });
  }

  isActive(i: NavItem): boolean {
    const c = this.current();
    return !!c && c.section === i.section && (c.view || '') === (i.view || '') && c.en === i.en;
  }

  open(i: NavItem): void {
    this.router.navigate(['/modules/fnc', i.section, ...(i.view ? [i.view] : [])]);
  }

  go(key: string): void {
    // citizens follow their applications on their own page, not the fire cell's register
    if (key === 'applications' && !this.setup()?.staff) key = 'mine';
    const [section, view] = key.split('/');
    this.router.navigate(['/modules/fnc', section, ...(view ? [view] : [])]);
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
