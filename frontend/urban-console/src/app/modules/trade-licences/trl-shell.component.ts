import { Component, ElementRef, HostListener, OnDestroy, OnInit, ViewEncapsulation, computed, effect, inject, signal } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { Subscription } from 'rxjs';
import { APP_VERSION } from '../../core/constants/version';
import { TrlAccess } from '../../core/models/trl.model';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { PtxI18nService } from '../../core/services/ptx-i18n.service';
import { TrlService } from '../../core/services/trl.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../shared/frame/page-header.component';
import { ErrorStateComponent } from '../../shared/ui';
import { TRL_NAV, TRL_TRADER_NAV, TrlNavGroup, TrlNavItem } from './trl-nav';
import { errorText } from './trl-utils';
import { TrlTradesComponent } from './sections/trl-trades.component';
import { TrlRecordComponent } from './sections/trl-record.component';
import { TrlFeesComponent } from './sections/trl-fees.component';
import { TrlClassesComponent } from './sections/trl-classes.component';
import { TrlDeskComponent } from './sections/trl-desk.component';
import { TrlHomeComponent } from './sections/trl-home.component';
import { TrlRenewalsComponent } from './sections/trl-renewals.component';
import { TrlHearingsComponent } from './sections/trl-hearings.component';
import { TrlCounterComponent } from './sections/trl-counter.component';
import { TrlInspectionsComponent } from './sections/trl-inspections.component';
import { TrlUnlicensedComponent } from './sections/trl-unlicensed.component';
import { TrlVendingComponent } from './sections/vending/trl-vending.component';
import { TrlCityHomeComponent } from './sections/trl-city-home.component';
import { TrlReportsComponent } from './sections/trl-reports.component';
import { TrlEnterprisesComponent } from './sections/trl-enterprises.component';
import { TrlOptionsComponent } from './sections/trl-options.component';
import { TrlSharedComponent } from './sections/trl-shared.component';
import { TrlApplyComponent } from './portal/trl-apply.component';
import { TrlCheckComponent } from './portal/trl-check.component';
import { TrlMyComponent } from './portal/trl-my.component';

/** Shared by every sidebar: '1' when the person has pinned the menu open; otherwise it stays as icons and opens on hover. */
const PIN_KEY = 'urban_nav_pinned';

/**
 * Module 5 shell, laid out like Property Tax, Water and Finance: a sidebar grouped by kind of work and filtered by the
 * person's licensing permissions (a trader sees only their own pages in it), one page at a time, and Property Tax's stylesheet so the modules look and behave alike.
 * A trade's record opens at /modules/trl/trades/<licence number>.
 */
@Component({
  selector: 'app-trl-shell',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [IconComponent, PageHeaderComponent, ErrorStateComponent, TrlTradesComponent, TrlRecordComponent, TrlFeesComponent, TrlClassesComponent, TrlDeskComponent,
    TrlHomeComponent, TrlRenewalsComponent, TrlHearingsComponent, TrlCounterComponent, TrlInspectionsComponent, TrlUnlicensedComponent,
    TrlVendingComponent, TrlCityHomeComponent, TrlReportsComponent, TrlMyComponent, TrlApplyComponent, TrlCheckComponent, TrlEnterprisesComponent, TrlOptionsComponent, TrlSharedComponent],
  templateUrl: './trl-shell.component.html',
  styleUrls: ['../property-tax/ptx.scss', './trade-licences.scss', './trl-portal.scss'],
})
export class TrlShellComponent implements OnInit, OnDestroy {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private auth = inject(KeycloakAuthService);
  private trl = inject(TrlService);
  private host = inject(ElementRef<HTMLElement>);
  i18n = inject(PtxI18nService);

  readonly appVersion = APP_VERSION;
  readonly busy = computed(() => this.trl.pending() > 0);
  /** The progress bar appears only for requests that take a moment, so quick ones do not flicker. */
  readonly showProgress = signal(false);
  private progressTimer?: ReturnType<typeof setTimeout>;
  readonly access = signal<TrlAccess | null>(null);
  readonly section = signal('');
  readonly view = signal('');
  readonly loadError = signal('');
  readonly rail = signal(this.stored(PIN_KEY) !== '1');
  readonly drawerOpen = signal(false);

  /** A page is rebuilt when this changes. */
  readonly routeKey = computed(() => `${this.section()}/${this.view()}`);
  private readonly perms = computed(() => new Set(this.access()?.permissions ?? []));
  readonly groups = computed<TrlNavGroup[]>(() =>
    (this.isTrader() ? TRL_TRADER_NAV : TRL_NAV)
      .map((g) => ({ ...g, items: g.items.filter((i) => [i.permission].flat().some((p) => this.perms().has(p))) }))
      .filter((g) => g.items.length > 0),
  );
  /** The pages of this module; menu items that leave it (the City Map) are not pages here. */
  private readonly items = computed<TrlNavItem[]>(() => (this.access() ? this.groups().flatMap((g) => g.items).filter((i) => !i.route) : []));
  readonly current = computed(() => this.items().find((i) => i.section === this.section()) || null);
  /** A trader signs in to their own licences, with no staff menus. */
  readonly isTrader = computed(() => this.perms().has('portal.use') && !this.perms().has('register.view'));
  /** The Commissioner's home is the city by licensed share, not the renewal season. */
  readonly cityHome = computed(() => this.perms().has('home.city'));

  constructor() {
    effect(() => {
      const busy = this.busy();
      if (this.progressTimer) clearTimeout(this.progressTimer);
      if (busy) this.progressTimer = setTimeout(() => this.showProgress.set(true), 180);
      else this.showProgress.set(false);
    });
  }

  @HostListener('document:keydown.escape')
  closeDrawer(): void {
    this.drawerOpen.set(false);
  }

  private sub?: Subscription;
  private tenantHandler = () => this.load();
  private drawerHandler = () => this.drawerOpen.update((v) => !v);

  ngOnInit(): void {
    // a page reload lands here directly: make Trade Licences the active module in the shared header, and remember it
    this.auth.rememberModule('TRL');
    if (this.auth.activeModule().code !== 'TRL') {
      this.auth.activeModule.set(
        this.auth.userModules().find((m) => m.code === 'TRL') ?? {
          code: 'TRL', name: 'Trade Licence Management', domain: 'Revenue & Billing', phase: 2, icon: 'trl',
          description: 'Trade licences, renewals, inspections and street vending', has_access: true, route: '/modules/trl',
        },
      );
    }
    this.sub = this.route.paramMap.subscribe((p) => {
      this.section.set(p.get('section') || '');
      this.view.set(p.get('view') || '');
      this.drawerOpen.set(false);
      (this.host.nativeElement as HTMLElement).querySelector('.ptx-main')?.scrollTo({ top: 0 });
      if (this.access()) this.settleRoute();
    });
    window.addEventListener('urban:tenant-changed', this.tenantHandler);
    window.addEventListener('urban:trl-nav', this.drawerHandler);
    this.load();
  }

  ngOnDestroy(): void {
    this.sub?.unsubscribe();
    window.removeEventListener('urban:tenant-changed', this.tenantHandler);
    window.removeEventListener('urban:trl-nav', this.drawerHandler);
    if (this.progressTimer) clearTimeout(this.progressTimer);
  }

  load(): void {
    this.loadError.set('');
    this.access.set(null);
    this.trl.access().subscribe({
      next: (a) => {
        this.access.set(a);
        this.settleRoute();
      },
      error: (e) => this.loadError.set(errorText(e)),
    });
  }

  /** A page this person may not see lands on the first one they may. */
  private settleRoute(): void {
    if (this.items().some((i) => i.section === this.section())) return;
    const first = this.items()[0];
    if (first) this.router.navigate(['/modules/trl', first.section], { replaceUrl: true });
  }

  label(x: { en: string; te: string }): string {
    return this.i18n.lang() === 'te' ? x.te : x.en;
  }

  isActive(i: TrlNavItem): boolean {
    return this.current()?.section === i.section;
  }

  open(i: TrlNavItem): void {
    if (i.route) this.router.navigate([i.route], { queryParams: i.query ?? {} });
    else this.router.navigate(['/modules/trl', i.section]);
  }

  /** Links between screens: "section" or "section/view", with an optional query. */
  go(key: string): void {
    const [path, query] = key.split('?');
    const [section, view] = path.split('/');
    this.router.navigate(['/modules/trl', section, ...(view ? [view] : [])], {
      queryParams: query ? Object.fromEntries(new URLSearchParams(query)) : {},
    });
  }

  toggleRail(): void {
    this.rail.update((v) => !v);
    try {
      localStorage.setItem(PIN_KEY, this.rail() ? '0' : '1');
    } catch {
      /* storage blocked: the choice lasts for this visit */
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
