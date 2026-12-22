import { Component, ElementRef, HostListener, OnDestroy, OnInit, ViewEncapsulation, computed, effect, inject, signal } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { Subscription } from 'rxjs';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { APP_VERSION } from '../../core/constants/version';
import { GrvService } from '../../core/services/grv.service';
import { GrvI18nService } from '../../core/services/grv-i18n.service';
import { GrvAccess } from '../../core/models/grv.model';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../shared/frame/page-header.component';
import { grvErrorText } from './grv-utils';
import { GRV_EXTRA_VIEWS, GRV_HOME, GRV_NAV, GRV_ROLE_LABEL, GrvNavGroup, GrvNavItem, grvAllowed, grvMainRole, grvNavKey } from './grv-nav';
import { GrvHomeComponent } from './sections/grv-home.component';
import { GrvTicketsComponent } from './sections/grv-tickets.component';
import { GrvIntakeComponent } from './sections/grv-intake.component';
import { GrvExtensionsComponent } from './sections/grv-extensions.component';
import { GrvDashboardComponent } from './sections/grv-dashboard.component';
import { GrvQualityComponent } from './sections/grv-quality.component';
import { GrvGuaranteeComponent } from './sections/grv-guarantee.component';
import { GrvAdminComponent } from './sections/grv-admin.component';
import { waitingScan } from './scan-utils';
import { GrvAssetsComponent } from './sections/grv-assets.component';
import { GrvPetitionsComponent } from './sections/grv-petitions.component';
import { GrvReferralsComponent } from './sections/grv-referrals.component';
import { GrvStatusFindComponent } from './sections/grv-status-find.component';
import { GrvCommitteeComponent } from './sections/grv-committee.component';
import { GrvCounterAskComponent } from './sections/grv-counter-ask.component';
import { GrvGovernanceComponent } from './sections/grv-governance.component';
import { GrvHappinessComponent } from './sections/grv-happiness.component';
import { GrvHotspotsComponent } from './sections/grv-hotspots.component';
import { GrvSuggestionsComponent } from './sections/grv-suggestions.component';
import { GrvSurveysComponent } from './sections/grv-surveys.component';
import { GrvKnowledgeComponent } from './sections/grv-knowledge.component';
import { GrvKindsComponent } from './sections/grv-kinds.component';
import { GrvCitizenComponent } from './sections/grv-citizen.component';
import { RtiApplicationsComponent } from './sections/rti-applications.component';
import { RtiInputsListComponent } from './sections/rti-inputs-list.component';
import { RtiPenaltiesListComponent } from './sections/rti-penalties-list.component';
import { RtiReturnsComponent } from './sections/rti-returns.component';
import { RtiAppealsComponent } from './sections/rti-appeals.component';
import { RtiApplyComponent } from './sections/rti-apply.component';
import { RtiDisclosuresComponent } from './sections/rti-disclosures.component';
import { RtiDashboardComponent } from './sections/rti-dashboard.component';
import { RtiUnitsComponent } from './sections/rti-units.component';
import { RtiRulesComponent } from './sections/rti-rules.component';

/** Shared by every sidebar: '1' when the person has pinned the menu open; otherwise it stays as icons and opens on hover. */
const PIN_KEY = 'urban_nav_pinned';

/**
 * Module 3 shell, laid out like Property Tax and Water: a sidebar grouped by kind of work and filtered by the person's
 * grievance permissions, and one page at a time. Below 1024px the sidebar is a slide-over drawer; on desktop it can rest as icons.
 */
@Component({
  selector: 'app-grv-shell',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [
    IconComponent, PageHeaderComponent, GrvHomeComponent, GrvTicketsComponent, GrvIntakeComponent, GrvExtensionsComponent,
    GrvDashboardComponent, GrvQualityComponent, GrvGuaranteeComponent, GrvAdminComponent, GrvAssetsComponent, GrvKindsComponent, GrvStatusFindComponent, GrvKnowledgeComponent, GrvCommitteeComponent, GrvCounterAskComponent, GrvGovernanceComponent, GrvHappinessComponent, GrvHotspotsComponent, GrvSuggestionsComponent, GrvSurveysComponent, GrvPetitionsComponent, GrvReferralsComponent, GrvCitizenComponent, RtiApplicationsComponent, RtiAppealsComponent, RtiInputsListComponent, RtiPenaltiesListComponent, RtiReturnsComponent, RtiApplyComponent,
    RtiDisclosuresComponent, RtiDashboardComponent, RtiUnitsComponent, RtiRulesComponent,
  ],
  templateUrl: './grv-shell.component.html',
  styleUrls: ['../property-tax/ptx.scss', '../water/water.scss', './grv.scss'],
})
export class GrvShellComponent implements OnInit, OnDestroy {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private auth = inject(KeycloakAuthService);
  private grv = inject(GrvService);
  private host = inject(ElementRef<HTMLElement>);
  i18n = inject(GrvI18nService);

  readonly home = GRV_HOME;
  readonly appVersion = APP_VERSION;
  busy = computed(() => this.grv.pending() > 0);
  showProgress = signal(false);
  private progressTimer?: ReturnType<typeof setTimeout>;
  access = signal<GrvAccess | null>(null);
  section = signal<string>('');
  view = signal<string>('');
  loadError = signal<string>('');
  rail = signal<boolean>(this.stored(PIN_KEY) !== '1');
  drawerOpen = signal(false);
  @HostListener('document:keydown.escape')
  closeDrawer(): void {
    this.drawerOpen.set(false);
  }

  /** A page is rebuilt when this changes. */
  routeKey = computed(() => `${this.section()}/${this.view()}`);
  private perms = computed(() => new Set(this.access()?.permissions ?? []));
  groups = computed<GrvNavGroup[]>(() =>
    GRV_NAV.map((g) => ({ ...g, items: g.items.filter((i) => grvAllowed(i, this.perms())) })).filter((g) => g.items.length > 0),
  );
  private items = computed<GrvNavItem[]>(() => [
    ...(grvAllowed(GRV_HOME, this.perms()) ? [GRV_HOME] : []),
    ...this.groups().flatMap((g) => g.items),
    ...GRV_EXTRA_VIEWS.filter((i) => grvAllowed(i, this.perms())),
  ]);
  current = computed<GrvNavItem | null>(() =>
    this.items().find((i) => i.section === this.section() && (i.view || '') === this.view()) || null,
  );
  showHome = computed(() => grvAllowed(GRV_HOME, this.perms()));
  /** Staff work in the compact density on a desktop; citizens keep the comfortable one. */
  isStaff = computed(() => this.perms().has('ticket.view') || this.perms().has('rti.view'));
  roleLabel = computed(() => {
    const r = GRV_ROLE_LABEL[grvMainRole(this.access()?.roles ?? [])];
    return r ? this.i18n.L(r.en, r.te) : '';
  });
  firstName = computed(() => {
    const p: any = this.auth.userProfile();
    const raw = p?.name || p?.fullName || this.access()?.name || '';
    const words = String(raw).replace(/\(.*\)/, '').trim().split(/[\s,]+/).filter(Boolean);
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
        (this.host.nativeElement as HTMLElement).querySelectorAll('[data-pressed]').forEach((b) => b.removeAttribute('data-pressed'));
      }
    });
  }

  private sub?: Subscription;
  private tenantHandler = () => this.load();
  private drawerHandler = () => this.drawerOpen.update((v) => !v);

  ngOnInit(): void {
    // a page reload lands here directly: make GRV the active module in the shared header, and remember it as the one in use
    this.auth.rememberModule('GRV');
    if (this.auth.activeModule().code !== 'GRV') {
      const grv = this.auth.userModules().find((m) => m.code === 'GRV');
      this.auth.activeModule.set(
        grv ?? {
          code: 'GRV', name: 'Citizen Desk & Grievance', domain: 'Citizen Welfare', phase: 1, icon: 'grv',
          description: 'Grievances & RTI management', has_access: true, route: '/modules/grv',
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
    window.addEventListener('urban:grv-nav', this.drawerHandler);
    this.load();
  }

  ngOnDestroy(): void {
    this.sub?.unsubscribe();
    window.removeEventListener('urban:tenant-changed', this.tenantHandler);
    window.removeEventListener('urban:grv-nav', this.drawerHandler);
    if (this.progressTimer) clearTimeout(this.progressTimer);
  }

  load(): void {
    this.loadError.set('');
    this.grv.me().subscribe({
      next: (a) => {
        this.access.set(a);
        // a label was scanned before signing in: straight to the form that uses it
        const form = waitingScan() ? this.items().find((i) => (i.section === 'citizen' && i.view === 'report') || i.section === 'log') : undefined;
        if (form) this.open(form);
        else this.settleRoute();
      },
      error: (e) => {
        this.access.set(null);
        this.loadError.set(grvErrorText(e));
      },
    });
  }

  /** Old links and bare sections land on a page this person may see. */
  private settleRoute(): void {
    const list = this.items();
    if (list.some((i) => i.section === this.section() && (i.view || '') === this.view())) return;
    const first = list.find((i) => i.section === this.section()) || list[0];
    if (!first) return;
    this.router.navigate(['/modules/grv', first.section, ...(first.view ? [first.view] : [])], { replaceUrl: true });
  }

  label(x: GrvNavItem): string {
    return this.i18n.L(x.en, x.te);
  }

  groupLabel(g: GrvNavGroup): string {
    return this.i18n.L(g.en, g.te);
  }

  key(i: GrvNavItem): string {
    return grvNavKey(i);
  }

  isActive(i: GrvNavItem): boolean {
    const c = this.current();
    return !!c && grvNavKey(c) === grvNavKey(i);
  }

  toggleRail(): void {
    this.rail.update((v) => !v);
    this.store(PIN_KEY, this.rail() ? '0' : '1');
  }

  open(i: GrvNavItem): void {
    this.router.navigate(['/modules/grv', i.section, ...(i.view ? [i.view] : [])]);
  }

  /** Links from the home page and other screens: "section" or "section/view". */
  go(key: string): void {
    const [section, view] = key.split('/');
    this.router.navigate(['/modules/grv', section, ...(view ? [view] : [])]);
  }

  greeting(): string {
    const h = new Date().getHours();
    const hello = this.i18n.lang() === 'te' ? 'నమస్కారం' : h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
    return this.firstName() ? `${hello}, ${this.firstName()}` : hello;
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
