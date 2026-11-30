import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { RouterOutlet, RouterModule, Router, NavigationEnd } from '@angular/router';
import { filter } from 'rxjs';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { KeycloakAuthService } from './core/services/keycloak.service';
import { PropertyService } from './core/services/property.service';
import { AppSwitcherComponent } from './shared/components/app-switcher/app-switcher.component';
import { IconComponent } from './shared/components/icon/icon.component';
import { GlobalDialogsComponent } from './shared/components/dialogs/global-dialogs.component';
import { GlobalLoaderComponent } from './shared/components/global-loader/global-loader.component';
import { SuperAdminSidebarComponent } from './shared/components/super-admin-sidebar/super-admin-sidebar.component';
import { TenantInfo } from './core/models/property.model';
import { roleLabel } from './core/constants/role-labels';
import { PtxI18nService } from './core/services/ptx-i18n.service';
import { WaterI18nService } from './core/services/water-i18n.service';

@Component({
  imports: [
    RouterOutlet,
    RouterModule,
    CommonModule,
    FormsModule,
    AppSwitcherComponent,
    IconComponent,
    GlobalDialogsComponent,
    GlobalLoaderComponent,
    SuperAdminSidebarComponent,
  ],
  selector: 'app-root',
  styleUrl: './app.scss',
  templateUrl: './app.html',
})
export class App {
  public authService = inject(KeycloakAuthService);
  public propertyService = inject(PropertyService);
  public router = inject(Router);

  public isMobileSidebarOpen = signal<boolean>(false);
  /** Property Tax pages have their own sidebar, so the platform sidebar is left out there. */
  public isPtxRoute = signal<boolean>(false);
  /** Water & Utility Billing pages have their own sidebar too. */
  public isWtrRoute = signal<boolean>(false);
  /** The City Map (/gis): a full-screen map with its own rail and panels. */
  public isGisRoute = signal<boolean>(false);
  /** True on any workspace that brings its own sidebar and page area (Property Tax, Water, City Map). */
  public hasOwnShell = computed(() => this.isPtxRoute() || this.isWtrRoute() || this.isGisRoute());
  /** The Super Admin console's content area matches the module shells' background, not the platform default. */
  public isAdminRoute = signal<boolean>(false);
  /** The Super Admin menu rests as icons (unless pinned open) and opens over the page while the pointer is on it. */
  public isSidebarCollapsed = signal<boolean>(App.storedPin() !== '1');
  public sidebarPeek = signal<boolean>(false);
  /** What the menu shows right now: icons only, or its full labels (collapsed but pointed at counts as open). */
  public sidebarShowsIcons = computed(() => this.isSidebarCollapsed() && !this.sidebarPeek());
  private peekTimer: ReturnType<typeof setTimeout> | undefined;
  public isTenantDropdownOpen = signal<boolean>(false);
  public isProfileMenuOpen = signal<boolean>(false);
  public isNotificationMenuOpen = signal<boolean>(false);
  public unreadNotificationCount = signal<number>(3);
  public showNewTenantModal = signal<boolean>(false);
  public isSubmittingTenant = signal<boolean>(false);
  public isSuperAdminView = signal<boolean>(false);
  public isWaterRoute = signal<boolean>(false);

  /** The person's name without the job title some accounts carry in brackets: "K. Srinivas (Water Section Officer)" -> "K. Srinivas". */
  public displayName = computed(() => {
    const p: any = this.authService.userProfile();
    const raw = String(p?.name || p?.fullName || p?.username || '').replace(/\s*\(.*\)\s*$/, '').trim();
    return raw || 'Signed in';
  });
  /** Two letters for the avatar. */
  public initials = computed(() => {
    const words = this.displayName().replace(/[^\p{L}\s]/gu, ' ').split(/\s+/).filter(Boolean);
    return ((words[0]?.[0] || '') + (words.length > 1 ? words[words.length - 1][0] : '')).toUpperCase() || '·';
  });
  /** The role in plain words: "Water section officer", not "water_officer". */
  public userRole = computed(() => roleLabel(this.authService.userProfile()?.role));
  private ptxI18n = inject(PtxI18nService);
  private waterI18n = inject(WaterI18nService);
  /** Today, as people write it: "Thu, 27 Nov 2026". */
  public readonly today = (() => {
    const parts = new Intl.DateTimeFormat('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }).formatToParts(new Date());
    const part = (type: string) => parts.find((p) => p.type === type)?.value || '';
    return `${part('weekday')}, ${part('day')} ${part('month')} ${part('year')}`;
  })();
  /** The language of the service on screen; the strip's switch changes every service to match. */
  public language = computed(() => (this.authService.activeModule().code === 'WTR' ? this.waterI18n.lang() : this.ptxI18n.lang()));
  /** The state whose government runs this service: "Telangana". Kept for the tab, as it is only in the sign-in reply. */
  public stateName = computed(() => {
    const auth = this.authService;
    const city = auth.activeSubTenant();
    const state = auth.accessibleTenants().find((st) => st.stateCode === auth.activeTenant() || st.ulbs.some((u) => u.code === city));
    let name = state?.stateName || (auth.activeTenantName() && auth.activeTenantName() !== auth.activeTenant() ? auth.activeTenantName() : '');
    try {
      if (name) sessionStorage.setItem('urban_state_name', name);
      else name = sessionStorage.getItem('urban_state_name') || '';
    } catch {
      /* storage blocked: the strip shows the city alone */
    }
    return name;
  });
  /** The city the person is working in, by name: "Greater Warangal Municipal Corporation", not "GWMC". */
  public cityName = computed(() => {
    const auth = this.authService;
    const code = auth.activeSubTenant();
    if (auth.activeSubTenantName() && auth.activeSubTenantName() !== 'Statewide Directorate') return auth.activeSubTenantName();
    for (const st of auth.accessibleTenants()) {
      const ulb = st.ulbs.find((u) => u.code === code);
      if (ulb) return ulb.name;
    }
    return auth.availableTenants().find((t) => t.tenantId === code)?.name || auth.activeTenantName() || code || '';
  });

  constructor() {
    if (
      this.authService.isSuperAdmin() &&
      (window.location.pathname === '/' || window.location.pathname === '/dashboard')
    ) {
      this.router.navigate(['/admin']);
    }

    this.router.events
      .pipe(filter((e): e is NavigationEnd => e instanceof NavigationEnd))
      .subscribe((e) => {
        this.isWaterRoute.set(e.urlAfterRedirects.startsWith('/modules/wtr') || e.urlAfterRedirects.startsWith('/modules/ptx'));
        this.isPtxRoute.set(e.urlAfterRedirects.startsWith('/modules/ptx'));
        this.isWtrRoute.set(e.urlAfterRedirects.startsWith('/modules/wtr'));
        this.isGisRoute.set(e.urlAfterRedirects.startsWith('/gis'));
        this.isAdminRoute.set(e.urlAfterRedirects.startsWith('/admin'));
      });

    // Module 2 (WTR) has its own screens: open them when WTR is picked in the launcher, leave them when another module is picked
    let previous = this.authService.activeModule().code;
    effect(() => {
      const code = this.authService.activeModule().code;
      if (code === previous) return;
      previous = code;
      untracked(() => {
        const onWater = this.router.url.startsWith('/modules/wtr');
        const onPtx = this.router.url.startsWith('/modules/ptx');
        if (code === 'WTR' && !onWater) this.router.navigate(['/modules/wtr']);
        else if (code === 'PTX' && !onPtx && !this.authService.isSuperAdmin()) this.router.navigate(['/modules/ptx']);
        else if (code !== 'WTR' && onWater) this.router.navigate(['/dashboard']);
        else if (code !== 'PTX' && onPtx) this.router.navigate(['/dashboard']);
      });
    });
  }

  toggleSidebarCollapse(): void {
    this.isSidebarCollapsed.update((v) => !v);
    this.sidebarPeek.set(false);
    try {
      localStorage.setItem('urban_nav_pinned', this.isSidebarCollapsed() ? '0' : '1');
    } catch {
      /* storage blocked: the choice lasts for this visit */
    }
  }

  /** Opens the collapsed menu while the pointer rests on it (a short delay so passing over it does not flash it open). */
  peekSidebar(open: boolean): void {
    clearTimeout(this.peekTimer);
    if (!this.isSidebarCollapsed()) return;
    this.peekTimer = setTimeout(() => this.sidebarPeek.set(open), open ? 120 : 60);
  }

  private static storedPin(): string | null {
    try {
      return localStorage.getItem('urban_nav_pinned');
    } catch {
      return null;
    }
  }

  toggleNotificationMenu(): void {
    this.isNotificationMenuOpen.update((v) => !v);
  }

  closeNotificationMenu(): void {
    this.isNotificationMenuOpen.set(false);
  }

  clearNotifications(): void {
    this.unreadNotificationCount.set(0);
  }

  toggleProfileMenu(): void {
    this.isProfileMenuOpen.update((v) => !v);
  }

  closeProfileMenu(): void {
    this.isProfileMenuOpen.set(false);
  }

  toggleSuperAdminView(): void {
    const next = !this.isSuperAdminView();
    this.isSuperAdminView.set(next);
    if (next) {
      this.router.navigate(['/admin']);
    } else {
      this.router.navigate(['/dashboard']);
    }
  }

  // New SaaS Tenant Onboarding Form Model
  public newTenant = {
    tenantId: '',
    name: '',
    stateCode: 'TG',
    district: '',
  };

  get isAuthPage(): boolean {
    return this.router.url.includes('/login');
  }

  /** One switch for the whole screen: every service changes to the same language. */
  toggleLanguage(): void {
    const next = this.language() === 'te' ? 'en' : 'te';
    if (this.ptxI18n.lang() !== next) this.ptxI18n.toggle();
    if (this.waterI18n.lang() !== next) this.waterI18n.toggle();
  }

  /** The brand goes home: the person's own service (the dashboard route sends them there). */
  goHome(): void {
    this.router.navigate(['/dashboard']);
  }

  toggleSidebar(): void {
    if (this.hasOwnShell()) {
      // the workspace's own sidebar listens: Property Tax on urban:ptx-nav, Water on urban:wtr-nav, the City Map on urban:gis-nav
      const event = this.isGisRoute() ? 'urban:gis-nav' : this.isWtrRoute() ? 'urban:wtr-nav' : 'urban:ptx-nav';
      window.dispatchEvent(new CustomEvent(event));
      return;
    }
    this.isMobileSidebarOpen.update((v) => !v);
  }

  closeSidebar(): void {
    this.isMobileSidebarOpen.set(false);
  }

  toggleTenantDropdown(): void {
    this.isTenantDropdownOpen.update((v) => !v);
  }

  closeTenantDropdown(): void {
    this.isTenantDropdownOpen.set(false);
  }

  selectTenant(tenant: TenantInfo): void {
    this.authService.switchTenant(tenant);
    this.isTenantDropdownOpen.set(false);
  }

  openNewTenantModal(): void {
    this.isTenantDropdownOpen.set(false);
    this.newTenant = { tenantId: '', name: '', stateCode: 'TG', district: '' };
    this.showNewTenantModal.set(true);
  }

  closeNewTenantModal(): void {
    this.showNewTenantModal.set(false);
  }

  submitNewTenant(): void {
    if (!this.newTenant.tenantId || !this.newTenant.name || !this.newTenant.district) {
      alert('Please fill all required tenant fields.');
      return;
    }

    this.isSubmittingTenant.set(true);
    this.propertyService.createTenant(this.newTenant).subscribe({
      next: (created) => {
        this.isSubmittingTenant.set(false);
        this.showNewTenantModal.set(false);
        this.authService.loadTenants();
        this.authService.switchTenant(created);
      },
      error: (err) => {
        this.isSubmittingTenant.set(false);
        alert(err.error?.detail || 'Failed to provision tenant.');
      },
    });
  }

  logout(): void {
    this.authService.logout();
    this.router.navigate(['/login']);
  }
}
