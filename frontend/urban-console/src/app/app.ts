import { Component, HostListener, computed, effect, inject, signal, untracked } from '@angular/core';
import { RouterOutlet, Router, NavigationEnd } from '@angular/router';
import { filter } from 'rxjs';
import { KeycloakAuthService, MODULE_WORKSPACES } from './core/services/keycloak.service';
import { APP_VERSION } from './core/constants/version';
import { IconComponent } from './shared/components/icon/icon.component';
import { GlobalDialogsComponent } from './shared/components/dialogs/global-dialogs.component';
import { GlobalLoaderComponent } from './shared/components/global-loader/global-loader.component';
import { SuperAdminSidebarComponent } from './shared/components/super-admin-sidebar/super-admin-sidebar.component';
import { GovStripComponent } from './shared/frame/gov-strip.component';
import { TopBarComponent } from './shared/frame/top-bar.component';
import { FrameContextService } from './shared/frame/frame-context.service';
import { ToastHostComponent } from './shared/ui/toast';

/** Shared by every sidebar: '1' when the person has pinned the menu open; otherwise it rests as icons and opens on hover. */
const PIN_KEY = 'urban_nav_pinned';

@Component({
  imports: [
    RouterOutlet,
    IconComponent,
    GlobalDialogsComponent,
    GlobalLoaderComponent,
    SuperAdminSidebarComponent,
    GovStripComponent,
    TopBarComponent,
    ToastHostComponent,
  ],
  selector: 'app-root',
  styleUrl: './app.scss',
  templateUrl: './app.html',
})
export class App {
  public authService = inject(KeycloakAuthService);
  public router = inject(Router);
  /** Created here so <html lang> and the text size are set from the first page, the sign-in page included. */
  private frame = inject(FrameContextService);

  readonly appVersion = APP_VERSION;

  public isMobileSidebarOpen = signal<boolean>(false);
  /** Property Tax pages have their own sidebar, so the platform sidebar is left out there. */
  public isPtxRoute = signal<boolean>(false);
  /** Water & Utility Billing pages have their own sidebar too. */
  public isWtrRoute = signal<boolean>(false);
  /** Finance & Accounting pages, with their own sidebar. */
  public isFinRoute = signal<boolean>(false);
  /** Trade Licences pages, with their own sidebar. */
  public isTrlRoute = signal<boolean>(false);
  public isUchRoute = signal<boolean>(false);
  public isTplRoute = signal<boolean>(false);
  public isInvRoute = signal<boolean>(false);
  /** Citizen Desk & Grievance pages have their own sidebar too. */
  public isGrvRoute = signal<boolean>(false);
  /** Fire NOC pages, with their own sidebar. */
  public isFncRoute = signal<boolean>(false);
  /** Building Permissions pages, with their own sidebar. */
  public isBpmRoute = signal<boolean>(false);
  /** The City Map (/gis): a full-screen map with its own rail and panels. */
  public isGisRoute = signal<boolean>(false);
  /** True on any workspace that brings its own sidebar and page area (Property Tax, Water, Finance, Trade Licences, Grievance, Fire NOC, Building Permissions, City Map). */
  public hasOwnShell = computed(
    () => this.isPtxRoute() || this.isWtrRoute() || this.isFinRoute() || this.isTrlRoute() || this.isUchRoute() || this.isTplRoute() || this.isInvRoute() || this.isGrvRoute() || this.isFncRoute() || this.isBpmRoute() || this.isGisRoute(),
  );
  public isAdminRoute = signal<boolean>(false);
  /** True (the default) while the menu rests as icons that open on hover; false when pinned open. */
  public rail = signal<boolean>(App.storedPin() !== '1');

  /** Services this person can open today (the switcher lists the rest). */
  public openableModules = computed(() =>
    this.authService.userModules().filter((m) => !!(m.hasAccess ?? m.has_access) && !!MODULE_WORKSPACES[m.code]),
  );

  constructor() {
    if (this.authService.isSuperAdmin() && (window.location.pathname === '/' || window.location.pathname === '/dashboard')) {
      this.router.navigate(['/admin']);
    }

    this.router.events.pipe(filter((e): e is NavigationEnd => e instanceof NavigationEnd)).subscribe((e) => {
      const url = e.urlAfterRedirects;
      this.isPtxRoute.set(url.startsWith('/modules/ptx'));
      this.isWtrRoute.set(url.startsWith('/modules/wtr'));
      this.isFinRoute.set(url.startsWith('/modules/fin'));
      this.isTrlRoute.set(url.startsWith('/modules/trl'));
      this.isUchRoute.set(url.startsWith('/modules/uch'));
      this.isTplRoute.set(url.startsWith('/modules/tpl'));
      this.isInvRoute.set(url.startsWith('/modules/inv'));
      this.isGrvRoute.set(url.startsWith('/modules/grv'));
      this.isFncRoute.set(url.startsWith('/modules/fnc'));
      this.isBpmRoute.set(url.startsWith('/modules/bpm'));
      this.isGisRoute.set(url.startsWith('/gis'));
      this.isAdminRoute.set(url.startsWith('/admin'));
      this.isMobileSidebarOpen.set(false);
    });

    // Module 2 (WTR) has its own screens: open them when WTR is picked in the switcher, leave them when another module is picked
    let previous = this.authService.activeModule().code;
    effect(() => {
      const code = this.authService.activeModule().code;
      if (code === previous) return;
      previous = code;
      untracked(() => {
        const onWater = this.router.url.startsWith('/modules/wtr');
        const onPtx = this.router.url.startsWith('/modules/ptx');
        const onFin = this.router.url.startsWith('/modules/fin');
        const onTrl = this.router.url.startsWith('/modules/trl');
        const onUch = this.router.url.startsWith('/modules/uch');
        const onTpl = this.router.url.startsWith('/modules/tpl');
        const onInv = this.router.url.startsWith('/modules/inv');
        const onGrv = this.router.url.startsWith('/modules/grv');
        const onFnc = this.router.url.startsWith('/modules/fnc');
        const onBpm = this.router.url.startsWith('/modules/bpm');
        if (code === 'FIN') {
          if (!onFin) this.router.navigate(['/modules/fin']);
          return;
        }
        if (code === 'TRL') {
          if (!onTrl) this.router.navigate(['/modules/trl']);
          return;
        }
        if (code === 'UCH') {
          if (!onUch) this.router.navigate(['/modules/uch']);
          return;
        }
        if (code === 'TPL') {
          if (!onTpl) this.router.navigate(['/modules/tpl']);
          return;
        }
        if (code === 'INV') {
          if (!onInv) this.router.navigate(['/modules/inv']);
          return;
        }
        if (code === 'BPM' && !onBpm) this.router.navigate(['/modules/bpm']);
        else if (code !== 'BPM' && onBpm) this.router.navigate([MODULE_WORKSPACES[code] || '/dashboard']);
        else if (code === 'FNC' && !onFnc) this.router.navigate(['/modules/fnc']);
        else if (code !== 'FNC' && onFnc) this.router.navigate([MODULE_WORKSPACES[code] || '/dashboard']);
        else if (code === 'GRV' && !onGrv) this.router.navigate(['/modules/grv']);
        else if (code !== 'GRV' && onGrv) this.router.navigate([MODULE_WORKSPACES[code] || '/dashboard']);
        else if (code === 'WTR' && !onWater) this.router.navigate(['/modules/wtr']);
        else if (code === 'PTX' && !onPtx && !this.authService.isSuperAdmin()) this.router.navigate(['/modules/ptx']);
        else if (code !== 'WTR' && onWater) this.router.navigate(['/dashboard']);
        else if (code !== 'PTX' && onPtx) this.router.navigate(['/dashboard']);
        else if (onFin || onTrl || onUch || onTpl || onInv) this.router.navigate(['/dashboard']);
      });
    });
  }

  get isAuthPage(): boolean {
    // pages without the staff frame: sign-in, and the pages anyone may open
    return this.router.url.includes('/login') || this.router.url.startsWith('/public/');
  }

  toggleRail(): void {
    this.rail.update((v) => !v);
    try {
      localStorage.setItem(PIN_KEY, this.rail() ? '0' : '1');
    } catch {
      /* storage blocked: the choice lasts for this visit */
    }
  }

  private static storedPin(): string | null {
    try {
      return localStorage.getItem(PIN_KEY);
    } catch {
      return null;
    }
  }

  /** The top bar's menu button opens the drawer of whichever workspace is on screen. */
  toggleSidebar(): void {
    if (this.hasOwnShell()) {
      // the workspace's own sidebar listens: Property Tax on urban:ptx-nav, Water on urban:wtr-nav, and so on
      const event = this.isGisRoute() ? 'urban:gis-nav' : this.isWtrRoute() ? 'urban:wtr-nav' : this.isFinRoute() ? 'urban:fin-nav' : this.isTrlRoute() ? 'urban:trl-nav' : this.isUchRoute() ? 'urban:uch-nav' : this.isTplRoute() ? 'urban:tpl-nav' : this.isInvRoute() ? 'urban:inv-nav'
        : this.isGrvRoute() ? 'urban:grv-nav' : this.isFncRoute() ? 'urban:fnc-nav' : this.isBpmRoute() ? 'urban:bpm-nav' : 'urban:ptx-nav';
      window.dispatchEvent(new CustomEvent(event));
      return;
    }
    this.isMobileSidebarOpen.update((v) => !v);
  }

  @HostListener('document:keydown.escape')
  closeSidebar(): void {
    this.isMobileSidebarOpen.set(false);
  }

  openMap(): void {
    this.closeSidebar();
    this.router.navigate(['/gis']);
  }
}
