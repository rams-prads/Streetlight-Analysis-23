import { Component, ElementRef, HostListener, OnDestroy, OnInit, ViewEncapsulation, computed, effect, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, Router } from '@angular/router';
import { Subscription } from 'rxjs';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { APP_VERSION } from '../../core/constants/version';
import { WaterService } from '../../core/services/water.service';
import { WaterI18nService } from '../../core/services/water-i18n.service';
import { DialogService } from '../../core/services/dialog.service';
import { WaterAccess } from '../../core/models/water.model';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../shared/frame/page-header.component';
import { errorText } from './water-utils';
import {
  WATER_HOME, WATER_NAV, WATER_ROLE_LABEL, WaterNavGroup, WaterNavItem, waterAllowed, waterMainRole, waterNavKey,
} from './water-nav';
import { WaterOverviewComponent } from './sections/water-overview.component';
import { WaterConnectionsComponent } from './sections/water-connections.component';
import { WaterApplicationsComponent } from './sections/water-applications.component';
import { WaterReadingsComponent } from './sections/water-readings.component';
import { WaterBillingComponent } from './sections/water-billing.component';
import { WaterCollectionComponent } from './sections/water-collection.component';
import { WaterArrearsComponent } from './sections/water-arrears.component';
import { WaterComplaintsComponent } from './sections/water-complaints.component';
import { WaterIncidentsComponent } from './sections/water-incidents.component';
import { WaterCrewsComponent } from './sections/water-crews.component';
import { WaterCallTypesComponent } from './sections/water-call-types.component';
import { WaterMapComponent } from './sections/water-map.component';
import { WaterReportsComponent } from './sections/water-reports.component';
import { WaterApprovalsComponent } from './sections/water-approvals.component';
import { WaterAdminComponent } from './sections/water-admin.component';
import { WaterCitizenComponent } from './sections/water-citizen.component';
import { WaterFieldComponent } from './sections/water-field.component';
import { WaterNetworkMapComponent } from './sections/network/water-network-map.component';
import { WaterAreasComponent } from './sections/network/water-areas.component';
import { WaterAssetsComponent } from './sections/network/water-assets.component';
import { WaterSupplyTimesComponent } from './sections/supply/water-supply-times.component';
import { WaterShutdownsComponent } from './sections/supply/water-shutdowns.component';
import { WaterBalanceComponent } from './sections/losses/water-balance.component';
import { WaterInflowsComponent } from './sections/losses/water-inflows.component';
import { WaterUnbilledComponent } from './sections/losses/water-unbilled.component';
import { WaterFaultsComponent } from './sections/losses/water-faults.component';
import { WaterDrivesComponent } from './sections/losses/water-drives.component';
import { WaterSamplingComponent } from './sections/quality/water-sampling.component';
import { WaterSamplesComponent } from './sections/quality/water-samples.component';
import { WaterTripsComponent } from './sections/trips/water-trips.component';
import { WaterFleetComponent } from './sections/trips/water-fleet.component';
import { WaterTanksComponent } from './sections/trips/water-tanks.component';
import { WaterApartmentsComponent } from './sections/service/water-apartments.component';
import { WaterDoorBillComponent } from './sections/service/water-door-bill.component';
import { WaterServiceListComponent } from './sections/service/water-service-list.component';
import { WaterTradesComponent } from './sections/water-trades.component';
import { WaterPerformanceComponent } from './sections/water-performance.component';

/** Shared by every sidebar: '1' when the person has pinned the menu open; otherwise it stays as icons and opens on hover. */
const PIN_KEY = 'urban_nav_pinned';

/**
 * Module 2 shell, laid out exactly like Property Tax: a sidebar grouped by kind of work and filtered by the user's water
 * permissions (WB-NF-10), and one page at a time. It uses Property Tax's stylesheet, so both modules look and behave alike.
 * Telugu / English switch. Mobile first: below 1024px the sidebar is a slide-over drawer; on desktop it can shrink to icons.
 */
@Component({
  selector: 'app-water-shell',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [
    CommonModule, IconComponent, PageHeaderComponent, WaterTradesComponent, WaterOverviewComponent, WaterConnectionsComponent, WaterApplicationsComponent,
    WaterReadingsComponent, WaterBillingComponent, WaterCollectionComponent, WaterArrearsComponent, WaterComplaintsComponent,
    WaterMapComponent, WaterReportsComponent, WaterApprovalsComponent, WaterAdminComponent, WaterCitizenComponent, WaterFieldComponent,
    WaterIncidentsComponent, WaterCrewsComponent, WaterCallTypesComponent,
    WaterNetworkMapComponent, WaterAreasComponent, WaterAssetsComponent, WaterSupplyTimesComponent, WaterShutdownsComponent, WaterBalanceComponent,
    WaterInflowsComponent, WaterUnbilledComponent, WaterFaultsComponent, WaterDrivesComponent, WaterSamplingComponent, WaterSamplesComponent,
    WaterTripsComponent, WaterFleetComponent, WaterTanksComponent, WaterPerformanceComponent,
    WaterApartmentsComponent, WaterServiceListComponent, WaterDoorBillComponent,
  ],
  templateUrl: './water-shell.component.html',
  styleUrls: ['../property-tax/ptx.scss', './water.scss'],
})
export class WaterShellComponent implements OnInit, OnDestroy {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private auth = inject(KeycloakAuthService);
  private water = inject(WaterService);
  private dialog = inject(DialogService);
  private host = inject(ElementRef<HTMLElement>);
  i18n = inject(WaterI18nService);

  readonly home = WATER_HOME;
  /** Version and build shown at the foot of the sidebar, as in the platform's admin sidebar. */
  readonly appVersion = APP_VERSION;
  /** A request is running somewhere on the page. */
  busy = computed(() => this.water.pending() > 0);
  /** The progress bar appears only for requests that take a moment, so quick ones do not flicker. */
  showProgress = signal(false);
  private progressTimer?: ReturnType<typeof setTimeout>;
  access = signal<WaterAccess | null>(null);
  section = signal<string>('');
  view = signal<string>('');
  loadError = signal<string>('');
  /** True (the default) while the menu is icons that open on hover; false when pinned open. */
  rail = signal<boolean>(this.stored(PIN_KEY) !== '1');
  drawerOpen = signal(false);
  /** Escape closes the menu drawer on phones and tablets. */
  @HostListener('document:keydown.escape')
  closeDrawer(): void {
    this.drawerOpen.set(false);
  }

  /** A page is rebuilt when this changes. The citizen services keep one page across their parts, so the connection found stays. */
  routeKey = computed(() => (this.section() === 'citizen' ? 'citizen' : `${this.section()}/${this.view()}`));
  private perms = computed(() => new Set(this.access()?.permissions ?? []));
  /** The groups and items this user may open. */
  groups = computed<WaterNavGroup[]>(() =>
    WATER_NAV.map((g) => ({ ...g, items: g.items.filter((i) => waterAllowed(i, this.perms())) })).filter((g) => g.items.length > 0),
  );
  /** Overview, when this user may see it, then everything in the sidebar. */
  private items = computed<WaterNavItem[]>(() => [
    ...(waterAllowed(WATER_HOME, this.perms()) ? [WATER_HOME] : []),
    ...this.groups().flatMap((g) => g.items),
  ]);
  /** The item for the page on screen. */
  current = computed<WaterNavItem | null>(() => {
    const list = this.items();
    return list.find((i) => i.section === this.section() && (i.view || '') === this.view()) || null;
  });
  showHome = computed(() => waterAllowed(WATER_HOME, this.perms()));
  /** Staff work in the compact density on a desktop; citizens keep the comfortable one (spec 3.3). */
  isStaff = computed(() => this.perms().has('connection.view'));
  roleLabel = computed(() => {
    const r = WATER_ROLE_LABEL[waterMainRole(this.access()?.roles ?? [])];
    return r ? (this.i18n.lang() === 'te' ? r.te : r.en) : '';
  });
  firstName = computed(() => {
    // the same name the top bar shows (some sign-ins carry it as fullName)
    const p: any = this.auth.userProfile();
    const raw = p?.name || p?.fullName || '';
    const name = String(raw).replace(/\(.*\)/, '').trim();
    const words = name.split(/[\s,]+/).filter(Boolean);
    return words.find((w) => w.length > 2 && !w.endsWith('.')) || words[0] || '';
  });

  constructor() {
    effect(() => {
      const busy = this.busy();
      if (this.progressTimer) clearTimeout(this.progressTimer);
      if (busy) {
        this.progressTimer = setTimeout(() => this.showProgress.set(true), 180);
      } else {
        this.showProgress.set(false);
        // every pressed button is done once nothing is running
        (this.host.nativeElement as HTMLElement).querySelectorAll('[data-pressed]').forEach((b) => b.removeAttribute('data-pressed'));
      }
    });
  }

  /**
   * Marks the button that was pressed, so it alone shows a spinner while the requests it started run. A press that starts
   * no request (opening a form, for example) is unmarked straight away.
   */
  @HostListener('click', ['$event'])
  onPress(e: MouseEvent): void {
    const button = (e.target as HTMLElement | null)?.closest?.('button.ptx-btn') as HTMLButtonElement | null;
    if (!button || button.disabled) return;
    button.setAttribute('data-pressed', '');
    setTimeout(() => {
      if (!this.busy()) button.removeAttribute('data-pressed');
    }, 60);
  }

  private sub?: Subscription;
  private tenantHandler = () => this.load();
  private drawerHandler = () => this.drawerOpen.update((v) => !v);

  ngOnInit(): void {
    // a page reload lands here directly: make WTR the active module in the shared header, and remember it as the one in use
    this.auth.rememberModule('WTR');
    const wtr = this.auth.userModules().find((m) => m.code === 'WTR');
    if (this.auth.activeModule().code !== 'WTR') {
      this.auth.activeModule.set(
        wtr ?? {
          code: 'WTR', name: 'Water, Sewerage & Utility Billing', domain: 'Revenue & Billing', phase: 1, icon: 'wtr',
          description: 'Consumer connections, meter readings, water tariffs, billing and collection', has_access: true,
          route: '/modules/wtr',
        },
      );
    }
    this.sub = this.route.paramMap.subscribe((p) => {
      this.section.set(p.get('section') || '');
      this.view.set(p.get('view') || '');
      this.drawerOpen.set(false);
      document.querySelector('.ptx-main')?.scrollTo({ top: 0 });
      if (this.access()) this.settleRoute();
    });
    window.addEventListener('urban:tenant-changed', this.tenantHandler);
    window.addEventListener('urban:wtr-nav', this.drawerHandler);
    this.load();
  }

  ngOnDestroy(): void {
    this.sub?.unsubscribe();
    window.removeEventListener('urban:tenant-changed', this.tenantHandler);
    window.removeEventListener('urban:wtr-nav', this.drawerHandler);
    if (this.progressTimer) clearTimeout(this.progressTimer);
  }

  load(): void {
    this.loadError.set('');
    this.water.me().subscribe({
      next: (a) => {
        this.access.set(a);
        this.settleRoute();
      },
      error: (e) => {
        this.access.set(null);
        this.loadError.set(errorText(e));
        this.dialog.showToast(errorText(e), 'error');
      },
    });
  }

  /** Old links and bare sections land on a page this user may see. */
  private settleRoute(): void {
    const list = this.items();
    if (list.some((i) => i.section === this.section() && (i.view || '') === this.view())) return;
    const first = list.find((i) => i.section === this.section()) || list[0];
    if (!first) return;
    this.router.navigate(['/modules/wtr', first.section, ...(first.view ? [first.view] : [])], { replaceUrl: true });
  }

  // ---- sidebar ----
  label(x: WaterNavItem): string {
    return x.labelKey ? this.i18n.t(x.labelKey) : x.en;
  }

  groupLabel(g: WaterNavGroup): string {
    return this.i18n.lang() === 'te' ? g.te : g.en;
  }

  key(i: WaterNavItem): string {
    return waterNavKey(i);
  }

  isActive(i: WaterNavItem): boolean {
    const c = this.current();
    return !!c && waterNavKey(c) === waterNavKey(i);
  }

  groupOf(i: WaterNavItem): WaterNavGroup | null {
    return i.section === WATER_HOME.section ? null : this.groups().find((g) => g.items.some((x) => waterNavKey(x) === waterNavKey(i))) || null;
  }

  toggleRail(): void {
    this.rail.update((v) => !v);
    this.store(PIN_KEY, this.rail() ? '0' : '1');
  }

  open(i: WaterNavItem): void {
    if (i.route) {
      this.router.navigateByUrl(i.route);
      return;
    }
    this.router.navigate(['/modules/wtr', i.section, ...(i.view ? [i.view] : [])]);
  }

  /** Links from the home page and other screens: "section" or "section/view". */
  go(key: string): void {
    const [section, view] = key.split('/');
    this.router.navigate(['/modules/wtr', section, ...(view ? [view] : [])]);
  }

  greeting(): string {
    const h = new Date().getHours();
    const te = this.i18n.lang() === 'te';
    const hello = te ? 'నమస్కారం' : h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
    return this.firstName() ? `${hello}, ${this.firstName()}` : hello;
  }

  homeHint(): string {
    const a = this.access();
    return a ? `${this.roleLabel()}${a.scope ? ' · ' + a.scope : ''}` : '';
  }

  private stored(k: string): string | null {
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  }

  private store(k: string, v: string): void {
    try {
      localStorage.setItem(k, v);
    } catch {
      /* storage blocked: the choice lasts for this visit */
    }
  }
}
