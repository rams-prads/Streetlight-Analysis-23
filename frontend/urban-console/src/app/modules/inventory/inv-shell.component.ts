import { Component, ElementRef, HostListener, OnDestroy, OnInit, ViewEncapsulation, afterRenderEffect, computed, effect, inject, signal } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { Subscription } from 'rxjs';
import { APP_VERSION } from '../../core/constants/version';
import { InvOptions } from '../../core/models/inv.model';
import { InvService } from '../../core/services/inv.service';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { PtxI18nService } from '../../core/services/ptx-i18n.service';
import { UchService } from '../../core/services/uch.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../shared/frame/page-header.component';
import { refusalText } from '../../shared/register';
import { ErrorStateComponent } from '../../shared/ui';
import { UchSettingsComponent } from '../user-charges/sections/uch-settings.component';
import { INV_ALIASES, INV_NAV, InvNavGroup, InvNavItem } from './inv-nav';
import { takeLabel } from './inv-link';
import { INV_LISTS } from './inv-registers';
import { can } from './inv-utils';
import { InvTabsComponent } from './parts/inv-tabs.component';
import { InvCountComponent } from './sections/inv-count.component';
import { InvDisposalComponent } from './sections/inv-disposal.component';
import { InvDisposeComponent } from './sections/inv-dispose.component';
import { InvToolComponent } from './sections/inv-tool.component';
import { InvVehicleComponent } from './sections/inv-vehicle.component';
import { InvWorkerComponent } from './sections/inv-worker.component';
import { InvAskComponent } from './sections/inv-ask.component';
import { InvBuyComponent } from './sections/inv-buy.component';
import { InvCounterComponent } from './sections/inv-counter.component';
import { InvHomeComponent } from './sections/inv-home.component';
import { InvItemComponent } from './sections/inv-item.component';
import { InvListComponent } from './sections/inv-list.component';
import { InvOrderComponent } from './sections/inv-order.component';
import { InvPlanComponent } from './sections/inv-plan.component';
import { InvPurchaseComponent } from './sections/inv-purchase.component';
import { InvReceiptComponent } from './sections/inv-receipt.component';
import { InvReportComponent } from './sections/inv-report.component';
import { InvRequestComponent } from './sections/inv-request.component';
import { InvStoreComponent } from './sections/inv-store.component';

/** Shared by every sidebar: '1' when the person has pinned the menu open; otherwise it stays as icons and opens on hover. */
const PIN_KEY = 'urban_nav_pinned';

/** Pages reached from other pages, not from the menu. */
const INNER: InvNavItem[] = [
  { section: 'ask', icon: '', en: 'Ask for material', te: 'సామగ్రి కోరండి', hint: 'What you need, what it is for and when', permission: 'request.ask' },
  { section: 'buy', icon: '', en: 'Start a purchase', te: 'కొనుగోలు ప్రారంభించండి', hint: 'What to buy, why and by when', permission: 'buy.manage' },
  { section: 'dispose', icon: '', en: 'Propose a disposal', te: 'తొలగింపు ప్రతిపాదన', hint: 'What goes, why and how', permission: 'disposal.propose' },
  // the other tabs of Safety gear and Fuel
  { section: 'gear-needed', icon: '', en: 'Safety gear', te: 'భద్రతా సామగ్రి', hint: 'What falls due soon, and whether the stores have enough of it', permission: 'workers.view' },
  { section: 'gear', icon: '', en: 'Safety gear', te: 'భద్రతా సామగ్రి', hint: 'Everything given to workers, and why some of it was given early', permission: 'workers.view' },
  { section: 'fuel', icon: '', en: 'Fuel', te: 'ఇంధనం', hint: 'Every fill, and those that took more fuel than they should have', permission: ['fuel.view', 'fuel.fill'] },
];
/** The menu item each of these pages belongs to. */
const LIT: Record<string, string> = { ask: 'requests', buy: 'purchases', dispose: 'disposals', 'gear-needed': 'workers', gear: 'workers', fuel: 'vehicles' };

/**
 * Module 17 shell, laid out like the other modules: a sidebar grouped by kind of work and filtered by what the person may do, one page at a
 * time. A record opens at /modules/inv/<page>/<number>; a scanned label opens where it leads.
 */
@Component({
  selector: 'app-inv-shell',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  // the photo, papers, history and settings of User Charges are used here as they are, reading from this module
  providers: [{ provide: UchService, useExisting: InvService }],
  imports: [IconComponent, PageHeaderComponent, ErrorStateComponent, InvAskComponent, InvBuyComponent, InvCounterComponent, InvHomeComponent, InvItemComponent, InvListComponent, InvOrderComponent, InvPlanComponent, InvPurchaseComponent, InvReceiptComponent, InvReportComponent, InvRequestComponent, InvStoreComponent, InvTabsComponent, InvCountComponent, InvDisposalComponent, InvDisposeComponent, InvToolComponent, InvVehicleComponent, InvWorkerComponent, UchSettingsComponent],
  templateUrl: './inv-shell.component.html',
  styleUrls: ['../property-tax/ptx.scss', '../trade-licences/trl-portal.scss', '../user-charges/uch.scss', '../town-planning/tpl.scss', './inv.scss'],
})
export class InvShellComponent implements OnInit, OnDestroy {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private auth = inject(KeycloakAuthService);
  private api = inject(InvService);
  private host = inject(ElementRef<HTMLElement>);
  readonly i18n = inject(PtxI18nService);

  readonly appVersion = APP_VERSION;
  readonly busy = computed(() => this.api.pending() > 0);
  /** The progress bar appears only for requests that take a moment, so quick ones do not flicker. */
  readonly showProgress = signal(false);
  private progressTimer?: ReturnType<typeof setTimeout>;
  readonly options = signal<InvOptions | null>(null);
  readonly section = signal('');
  readonly view = signal('');
  readonly query = signal('');
  readonly loadError = signal('');
  readonly rail = signal(this.stored(PIN_KEY) !== '1');
  readonly drawerOpen = signal(false);

  /** A page is rebuilt when this changes. */
  readonly routeKey = computed(() => `${this.section()}/${this.view()}?${this.query()}`);
  readonly groups = computed<InvNavGroup[]>(() =>
    INV_NAV.map((g) => ({ ...g, items: g.items.filter((i) => can(this.options(), ...[i.permission].flat())) }))
      .filter((g) => g.items.length > 0),
  );
  private readonly pages = computed<InvNavItem[]>(() => (this.options() ? [...this.groups().flatMap((g) => g.items), ...INNER.filter((i) => can(this.options(), ...[i.permission].flat()))] : []));
  readonly current = computed(() => this.pages().find((i) => i.section === this.section()) || null);
  readonly lit = computed(() => LIT[this.section()] ?? this.current()?.section ?? '');
  readonly isList = computed(() => !this.view() && INV_LISTS.has(this.section()));
  /** Pages with a heading of their own. */
  readonly ownHeading = computed(() => ['home', 'ask', 'buy', 'dispose'].includes(this.section()) || (!!this.view() && this.section() !== 'plan'));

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
    // a page reload lands here directly: make the stores the active module in the shared header, and remember it
    this.auth.rememberModule('INV');
    if (this.auth.activeModule().code !== 'INV') {
      this.auth.activeModule.set(
        this.auth.userModules().find((m) => m.code === 'INV') ?? {
          code: 'INV', name: 'Inventory & Stores', domain: 'Finance & Admin', phase: 3, icon: 'inv',
          description: 'Material for every department: asked for, bought, kept and given out', has_access: true, route: '/modules/inv',
        },
      );
    }
    this.sub = this.route.paramMap.subscribe((p) => {
      const section = p.get('section') || '';
      this.query.set(this.route.snapshot.queryParamMap.keys.map((k) => `${k}=${this.route.snapshot.queryParamMap.get(k)}`).join('&'));
      this.view.set(p.get('view') || '');
      this.section.set(INV_ALIASES[section] || section);
      this.drawerOpen.set(false);
      (this.host.nativeElement as HTMLElement).querySelector('.ptx-main')?.scrollTo({ top: 0 });
      if (this.options()) this.settleRoute();
    });
    this.sub.add(this.route.queryParamMap.subscribe((q) => this.query.set(q.keys.map((k) => `${k}=${q.get(k)}`).join('&'))));
    window.addEventListener('urban:tenant-changed', this.tenantHandler);
    window.addEventListener('urban:inv-nav', this.drawerHandler);
    this.load();
  }

  ngOnDestroy(): void {
    this.sub?.unsubscribe();
    window.removeEventListener('urban:tenant-changed', this.tenantHandler);
    window.removeEventListener('urban:inv-nav', this.drawerHandler);
    if (this.progressTimer) clearTimeout(this.progressTimer);
  }

  load(): void {
    this.loadError.set('');
    this.options.set(null);
    this.api.get<InvOptions>('/options').subscribe({ next: (o) => { this.options.set(o); this.arrive(); }, error: (e) => this.loadError.set(refusalText(e)) });
  }

  /** A scanned label waiting since before the sign-in goes first. */
  private arrive(): void {
    const label = takeLabel();
    if (label) this.go(label);
    else this.settleRoute();
  }

  /** A page this person may not see lands on the first one they may. */
  private settleRoute(): void {
    if (this.current()) return;
    const first = this.pages()[0];
    if (first) this.router.navigate(['/modules/inv', first.section], { replaceUrl: true });
  }

  label(x: { en: string; te: string }): string {
    return this.i18n.lang() === 'te' ? x.te : x.en;
  }

  hint(x: InvNavItem): string {
    return (this.i18n.lang() === 'te' && x.hintTe) || x.hint;
  }

  open(i: InvNavItem): void {
    this.router.navigate(['/modules/inv', i.section]);
  }

  /** Links between screens: "section" or "section/view", with an optional query. */
  go(key: string): void {
    const [path, query] = key.split('?');
    this.router.navigate(['/modules/inv', ...path.split('/')], { queryParams: query ? Object.fromEntries(new URLSearchParams(query)) : {} });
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
