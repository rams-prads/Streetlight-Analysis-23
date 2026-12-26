import { Component, ElementRef, afterRenderEffect, HostListener, OnDestroy, OnInit, ViewEncapsulation, computed, effect, inject, signal } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { Subscription } from 'rxjs';
import { APP_VERSION } from '../../core/constants/version';
import { TplOptions } from '../../core/models/tpl.model';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { PtxI18nService } from '../../core/services/ptx-i18n.service';
import { TplService } from '../../core/services/tpl.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../shared/frame/page-header.component';
import { refusalText } from '../../shared/register';
import { ErrorStateComponent } from '../../shared/ui';
import { TplApplyComponent } from './portal/tpl-apply.component';
import { TplDraftPlansComponent } from './portal/tpl-draft-plans.component';
import { TplLandComponent } from './portal/tpl-land.component';
import { TplMineComponent } from './portal/tpl-mine.component';
import { TplPayComponent } from './portal/tpl-pay.component';
import { TplCaseComponent } from './sections/tpl-case.component';
import { TplCheckComponent } from './sections/tpl-check.component';
import { TplCollectComponent } from './sections/tpl-collect.component';
import { TplDriveComponent } from './sections/tpl-drive.component';
import { TplHomeComponent } from './sections/tpl-home.component';
import { TplListComponent } from './sections/tpl-list.component';
import { TplPlanComponent } from './sections/tpl-plan.component';
import { TplReportComponent } from './sections/tpl-report.component';
import { TplRoadComponent } from './sections/tpl-road.component';
import { TplRulesComponent } from './sections/tpl-rules.component';
import { TplVisitsComponent } from './sections/tpl-visits.component';
import { TplWardsComponent } from './sections/tpl-wards.component';
import { UchDayCloseComponent } from '../user-charges/sections/uch-money.component';
import { UchSettingsComponent } from '../user-charges/sections/uch-settings.component';
import { UchService } from '../../core/services/uch.service';
import { TPL_ALIASES, TPL_CITIZEN_NAV, TPL_NAV, TplNavGroup, TplNavItem } from './tpl-nav';
import { TPL_LISTS } from './tpl-registers';
import { can } from './tpl-utils';

/** Shared by every sidebar: '1' when the person has pinned the menu open; otherwise it stays as icons and opens on hover. */
const PIN_KEY = 'urban_nav_pinned';

/** Pages reached from other pages, not from the menu. A citizen's application opens from their first page. */
const INNER: TplNavItem[] = [
  { section: 'pay', icon: '', en: 'Pay', te: 'చెల్లింపు', hint: '', permission: 'portal.use' },
  { section: 'new', icon: '', en: 'Take an application', te: 'దరఖాస్తు స్వీకరించండి', hint: 'For someone at the counter: choose what they ask for', permission: 'cases.open' },
  { section: 'report-case', icon: '', en: 'Report a case', te: 'కేసు నమోదు', hint: 'A building, an encroachment or a hoarding without permission', permission: 'enforce.open' },
  { section: 'applications', icon: '', en: 'Your application', te: 'మీ దరఖాస్తు', hint: '', permission: 'portal.use' },
];
/** The list each of these pages adds to. */
const LISTS: Record<string, string> = { new: 'applications', 'report-case': 'violations' };

/**
 * Module 13 shell, laid out like the other modules: a sidebar grouped by kind of work and filtered by what the person may do (a citizen has
 * the same sidebar with their own pages), one page at a time. An application opens at /modules/tpl/applications/<number>.
 */
@Component({
  selector: 'app-tpl-shell',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  // the photo, papers, day close and settings of User Charges are used here as they are, reading from this module
  providers: [{ provide: UchService, useExisting: TplService }],
  imports: [IconComponent, PageHeaderComponent, ErrorStateComponent, TplHomeComponent, TplCheckComponent, TplListComponent, TplCaseComponent, TplVisitsComponent, TplCollectComponent, TplPlanComponent, TplRulesComponent, TplMineComponent, TplApplyComponent,
    TplPayComponent, TplDraftPlansComponent, TplDriveComponent, TplLandComponent, TplReportComponent, TplRoadComponent, TplWardsComponent, UchDayCloseComponent, UchSettingsComponent],
  templateUrl: './tpl-shell.component.html',
  styleUrls: ['../property-tax/ptx.scss', '../trade-licences/trl-portal.scss', '../user-charges/uch.scss', './tpl.scss'],
})
export class TplShellComponent implements OnInit, OnDestroy {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private auth = inject(KeycloakAuthService);
  private api = inject(TplService);
  private host = inject(ElementRef<HTMLElement>);
  readonly i18n = inject(PtxI18nService);

  readonly appVersion = APP_VERSION;
  readonly busy = computed(() => this.api.pending() > 0);
  /** The progress bar appears only for requests that take a moment, so quick ones do not flicker. */
  readonly showProgress = signal(false);
  private progressTimer?: ReturnType<typeof setTimeout>;
  readonly options = signal<TplOptions | null>(null);
  readonly section = signal('');
  readonly view = signal('');
  readonly query = signal('');
  readonly loadError = signal('');
  readonly rail = signal(this.stored(PIN_KEY) !== '1');
  readonly drawerOpen = signal(false);

  /** A page is rebuilt when this changes. */
  readonly routeKey = computed(() => `${this.section()}/${this.view()}?${this.query()}`);
  readonly citizen = computed(() => can(this.options(), 'portal.use') && !can(this.options(), 'cases.view'));
  readonly groups = computed<TplNavGroup[]>(() =>
    (this.citizen() ? TPL_CITIZEN_NAV : TPL_NAV)
      .map((g) => ({ ...g, items: g.items.filter((i) => can(this.options(), ...[i.permission].flat())) }))
      .filter((g) => g.items.length > 0),
  );
  private readonly pages = computed<TplNavItem[]>(() => (this.options() ? [...this.groups().flatMap((g) => g.items), ...INNER.filter((i) => can(this.options(), ...[i.permission].flat()))] : []));
  readonly current = computed(() => this.pages().find((i) => i.section === this.section()) || null);
  /** The menu item in use: a case opened from a list belongs to that list. */
  readonly caseGroup = signal('');
  readonly lit = computed(() => (this.section() === 'applications' && this.view() && this.caseGroup() === 'ENFORCE' && !this.citizen() ? 'violations' : (LISTS[this.section()] ?? this.current()?.section)));
  readonly isList = computed(() => !this.view() && TPL_LISTS.has(this.section()));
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
    // the menu is longer than a laptop's screen: the page one is on stays in sight
    afterRenderEffect(() => {
      if (this.lit()) (this.host.nativeElement as HTMLElement).querySelector('.pj-side-item[aria-current]')?.scrollIntoView({ block: 'nearest' });
    });
  }

  @HostListener('document:keydown.escape')
  closeDrawer(): void {
    this.drawerOpen.set(false);
  }

  ngOnInit(): void {
    // a page reload lands here directly: make Town Planning the active module in the shared header, and remember it
    this.auth.rememberModule('TPL');
    if (this.auth.activeModule().code !== 'TPL') {
      this.auth.activeModule.set(
        this.auth.userModules().find((m) => m.code === 'TPL') ?? {
          code: 'TPL', name: 'Town Planning', domain: 'Planning & Regulation', phase: 2, icon: 'tpl',
          description: 'City plan, building rules, land permissions and certificates', has_access: true, route: '/modules/tpl',
        },
      );
    }
    this.sub = this.route.paramMap.subscribe((p) => {
      const section = p.get('section') || '';
      this.query.set(this.route.snapshot.queryParamMap.keys.map((k) => `${k}=${this.route.snapshot.queryParamMap.get(k)}`).join('&'));
      this.view.set(p.get('view') || '');
      this.section.set(TPL_ALIASES[section] || section);
      this.drawerOpen.set(false);
      (this.host.nativeElement as HTMLElement).querySelector('.ptx-main')?.scrollTo({ top: 0 });
      if (this.options()) this.settleRoute();
    });
    this.sub.add(this.route.queryParamMap.subscribe((q) => this.query.set(q.keys.map((k) => `${k}=${q.get(k)}`).join('&'))));
    window.addEventListener('urban:tenant-changed', this.tenantHandler);
    window.addEventListener('urban:tpl-nav', this.drawerHandler);
    this.load();
  }

  ngOnDestroy(): void {
    this.sub?.unsubscribe();
    window.removeEventListener('urban:tenant-changed', this.tenantHandler);
    window.removeEventListener('urban:tpl-nav', this.drawerHandler);
    if (this.progressTimer) clearTimeout(this.progressTimer);
  }

  load(): void {
    this.loadError.set('');
    this.options.set(null);
    this.api.options().subscribe({ next: (o) => { this.options.set(o); this.settleRoute(); }, error: (e) => this.loadError.set(refusalText(e)) });
  }

  /** A page this person may not see lands on the first one they may. */
  private settleRoute(): void {
    if (this.current()) return;
    const first = this.pages()[0];
    if (first) this.router.navigate(['/modules/tpl', first.section], { replaceUrl: true });
  }


  label(x: { en: string; te: string }): string {
    return this.i18n.lang() === 'te' ? x.te : x.en;
  }

  hint(x: TplNavItem): string {
    return (this.i18n.lang() === 'te' && x.hintTe) || x.hint;
  }

  open(i: TplNavItem): void {
    this.router.navigate(['/modules/tpl', i.section]);
  }

  /** Links between screens: "section" or "section/view", with an optional query. */
  go(key: string): void {
    const [path, query] = key.split('?');
    this.router.navigate(['/modules/tpl', ...path.split('/')], { queryParams: query ? Object.fromEntries(new URLSearchParams(query)) : {} });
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
