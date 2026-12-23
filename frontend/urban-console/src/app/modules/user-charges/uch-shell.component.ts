import { Component, ElementRef, HostListener, OnDestroy, OnInit, ViewEncapsulation, computed, effect, inject, signal } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { Subscription } from 'rxjs';
import { APP_VERSION } from '../../core/constants/version';
import { UchOptions } from '../../core/models/uch.model';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { PtxI18nService } from '../../core/services/ptx-i18n.service';
import { UchService } from '../../core/services/uch.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../shared/frame/page-header.component';
import { refusalText } from '../../shared/register';
import { ErrorStateComponent } from '../../shared/ui';
import { UchMineComponent, UchMyAccountComponent } from './portal/uch-mine.component';
import { UchPayComponent } from './portal/uch-pay.component';
import { UchBookComponent, UchParkComponent, UchPickupComponent, UchRoadComponent } from './portal/uch-services.component';
import { UchAccountComponent } from './sections/uch-account.component';
import { UchAttendComponent } from './sections/uch-attend.component';
import { UchHomeComponent } from './sections/uch-home.component';
import { UchListComponent } from './sections/uch-list.component';
import { UchLeasesComponent, UchLotsComponent } from './sections/uch-lots.component';
import { UchBillsComponent, UchCollectComponent, UchDayCloseComponent } from './sections/uch-money.component';
import { UchRatesComponent } from './sections/uch-rates.component';
import { UchReportComponent } from './sections/uch-report.component';
import { UchSettingsComponent } from './sections/uch-settings.component';
import { UchSpacesComponent } from './sections/uch-spaces.component';
import { takeBay } from './bay-link';
import { UCH_ALIASES, UCH_CITIZEN_NAV, UCH_CONTRACTOR_NAV, UCH_NAV, UchNavGroup, UchNavItem } from './uch-nav';
import { UCH_LISTS } from './uch-registers';
import { can } from './uch-utils';

/** Shared by every sidebar: '1' when the person has pinned the menu open; otherwise it stays as icons and opens on hover. */
const PIN_KEY = 'urban_nav_pinned';

/** Pages reached from other pages, not from the menu. */
const INNER: UchNavItem[] = [{ section: 'pay', icon: '', en: 'Pay', te: 'చెల్లింపు', hint: '', permission: ['portal.use', 'parking.contract'] }];

/**
 * Module 6 shell, laid out like the other modules: a sidebar grouped by kind of work and filtered by what the person may do (a citizen and a
 * parking contractor see only their own pages in it), one page at a time. An account opens at /modules/uch/accounts/<account number>.
 */
@Component({
  selector: 'app-uch-shell',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [IconComponent, PageHeaderComponent, ErrorStateComponent, UchHomeComponent, UchListComponent, UchCollectComponent, UchDayCloseComponent, UchBillsComponent, UchAccountComponent, UchRatesComponent, UchSpacesComponent, UchAttendComponent,
    UchLotsComponent, UchLeasesComponent, UchReportComponent, UchSettingsComponent, UchMineComponent, UchMyAccountComponent, UchPayComponent, UchBookComponent, UchRoadComponent, UchParkComponent, UchPickupComponent],
  templateUrl: './uch-shell.component.html',
  styleUrls: ['../property-tax/ptx.scss', '../trade-licences/trl-portal.scss', './uch.scss'],
})
export class UchShellComponent implements OnInit, OnDestroy {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private auth = inject(KeycloakAuthService);
  private api = inject(UchService);
  private host = inject(ElementRef<HTMLElement>);
  readonly i18n = inject(PtxI18nService);

  readonly appVersion = APP_VERSION;
  readonly busy = computed(() => this.api.pending() > 0);
  /** The progress bar appears only for requests that take a moment, so quick ones do not flicker. */
  readonly showProgress = signal(false);
  private progressTimer?: ReturnType<typeof setTimeout>;
  readonly options = signal<UchOptions | null>(null);
  readonly section = signal('');
  readonly view = signal('');
  readonly query = signal('');
  readonly loadError = signal('');
  readonly rail = signal(this.stored(PIN_KEY) !== '1');
  readonly drawerOpen = signal(false);

  /** A page is rebuilt when this changes. */
  readonly routeKey = computed(() => `${this.section()}/${this.view()}?${this.query()}`);
  /** A citizen, or a contractor who runs a parking lot, has only their own pages. */
  readonly own = computed(() => can(this.options(), 'portal.use', 'parking.contract') && !can(this.options(), 'users.view', 'parking.view'));
  readonly citizen = computed(() => this.own() && can(this.options(), 'portal.use'));
  readonly groups = computed<UchNavGroup[]>(() =>
    (this.citizen() ? UCH_CITIZEN_NAV : this.own() ? UCH_CONTRACTOR_NAV : UCH_NAV)
      .map((g) => ({ ...g, items: g.items.filter((i) => can(this.options(), ...[i.permission].flat())) }))
      .filter((g) => g.items.length > 0),
  );
  private readonly pages = computed<UchNavItem[]>(() => (this.options() ? [...this.groups().flatMap((g) => g.items), ...INNER.filter((i) => can(this.options(), ...[i.permission].flat()))] : []));
  readonly current = computed(() => this.pages().find((i) => i.section === this.section()) || null);
  readonly isList = computed(() => !this.view() && UCH_LISTS.has(this.section()));
  /** Pages with a heading of their own. */
  readonly ownHeading = computed(() => ['mine', 'home'].includes(this.section()) || !!this.view());

  private sub?: Subscription;
  private tenantHandler = () => this.load();
  private drawerHandler = () => this.drawerOpen.update((v) => !v);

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

  ngOnInit(): void {
    // a page reload lands here directly: make User Charges the active module in the shared header, and remember it
    this.auth.rememberModule('UCH');
    if (this.auth.activeModule().code !== 'UCH') {
      this.auth.activeModule.set(
        this.auth.userModules().find((m) => m.code === 'UCH') ?? {
          code: 'UCH', name: 'User Charges', domain: 'Revenue & Billing', phase: 2, icon: 'uch',
          description: 'Waste charges, spot fines, bookings, road permits and parking', has_access: true, route: '/modules/uch',
        },
      );
    }
    this.sub = this.route.paramMap.subscribe((p) => {
      const section = p.get('section') || '';
      this.query.set(this.route.snapshot.queryParamMap.keys.map((k) => `${k}=${this.route.snapshot.queryParamMap.get(k)}`).join('&'));
      this.view.set(p.get('view') || '');
      this.section.set(UCH_ALIASES[section] || section);
      this.drawerOpen.set(false);
      (this.host.nativeElement as HTMLElement).querySelector('.ptx-main')?.scrollTo({ top: 0 });
      if (this.options()) this.settleRoute();
    });
    this.sub.add(this.route.queryParamMap.subscribe((q) => this.query.set(q.keys.map((k) => `${k}=${q.get(k)}`).join('&'))));
    window.addEventListener('urban:tenant-changed', this.tenantHandler);
    window.addEventListener('urban:uch-nav', this.drawerHandler);
    this.load();
  }

  ngOnDestroy(): void {
    this.sub?.unsubscribe();
    window.removeEventListener('urban:tenant-changed', this.tenantHandler);
    window.removeEventListener('urban:uch-nav', this.drawerHandler);
    if (this.progressTimer) clearTimeout(this.progressTimer);
  }

  load(): void {
    this.loadError.set('');
    this.options.set(null);
    this.api.options().subscribe({ next: (o) => { this.options.set(o); this.settleRoute(); this.openBay(); }, error: (e) => this.loadError.set(refusalText(e)) });
  }

  /** A page this person may not see lands on the first one they may. */
  private settleRoute(): void {
    if (this.current()) return;
    const first = this.pages()[0];
    if (first) this.router.navigate(['/modules/uch', first.section], { replaceUrl: true });
  }

  /** The code at a parking place was scanned: a driver goes to pay there, the attendant to give a ticket. */
  private openBay(): void {
    const code = takeBay();
    const page = code && ['park', 'attend', 'parking'].find((s) => this.pages().some((i) => i.section === s));
    if (page) this.router.navigate(['/modules/uch', page], { queryParams: page === 'parking' ? { search: code } : { place: code }, replaceUrl: true });
  }

  label(x: { en: string; te: string }): string {
    return this.i18n.lang() === 'te' ? x.te : x.en;
  }

  hint(x: UchNavItem): string {
    return (this.i18n.lang() === 'te' && x.hintTe) || x.hint;
  }

  open(i: UchNavItem): void {
    this.router.navigate(['/modules/uch', i.section]);
  }

  /** Links between screens: "section" or "section/view", with an optional query. */
  go(key: string): void {
    const [path, query] = key.split('?');
    this.router.navigate(['/modules/uch', ...path.split('/')], { queryParams: query ? Object.fromEntries(new URLSearchParams(query)) : {} });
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
