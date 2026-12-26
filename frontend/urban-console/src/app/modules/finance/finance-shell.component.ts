import { Component, ElementRef, HostListener, OnDestroy, OnInit, ViewEncapsulation, computed, effect, inject, signal } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { Subscription } from 'rxjs';
import { APP_VERSION } from '../../core/constants/version';
import { roleLabel } from '../../core/constants/role-labels';
import { FinAccess } from '../../core/models/fin.model';
import { FinService } from '../../core/services/fin.service';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { PtxI18nService } from '../../core/services/ptx-i18n.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../shared/frame/page-header.component';
import { ErrorStateComponent } from '../../shared/ui';
import { FIN_HOME, FIN_NAV, FinNavGroup, FinNavItem } from './finance-nav';
import { errorText } from './fin-utils';
import { FinHomeComponent } from './sections/fin-home.component';
import { FinDeskComponent } from './sections/fin-desk.component';
import { FinMoneyMapComponent } from './sections/fin-money-map.component';
import { FinVouchersComponent } from './sections/fin-vouchers.component';
import { FinLedgerComponent } from './sections/fin-ledger.component';
import { FinCashbookComponent } from './sections/fin-cashbook.component';
import { FinTrialComponent } from './sections/fin-trial.component';
import { FinChartComponent } from './sections/fin-chart.component';
import { FinFundsComponent } from './sections/fin-funds.component';
import { FinYearsComponent } from './sections/fin-years.component';
import { FinPostingsComponent } from './sections/fin-postings.component';
import { FinBankingComponent } from './sections/fin-banking.component';
import { FinDepositsComponent } from './sections/fin-deposits.component';
import { FinBanksComponent } from './sections/fin-banks.component';
import { FinPostingSetupComponent } from './sections/fin-posting-setup.component';
import { FinBudgetComponent } from './sections/fin-budget.component';
import { FinBillsComponent } from './sections/fin-bills.component';
import { FinPaymentsComponent } from './sections/fin-payments.component';
import { FinAdvancesComponent } from './sections/fin-advances.component';
import { FinVendorsComponent } from './sections/fin-vendors.component';
import { FinBillSetupComponent } from './sections/fin-bill-setup.component';
import { FinReconComponent } from './sections/fin-recon.component';
import { FinClosingComponent } from './sections/fin-closing.component';
import { FinStatementsComponent } from './sections/fin-statements.component';
import { FinGrantsComponent } from './sections/fin-grants.component';
import { FinPayrollComponent } from './sections/fin-payroll.component';
import { FinAssetsComponent } from './sections/fin-assets.component';
import { FinBorrowingsComponent } from './sections/fin-borrowings.component';
import { FinStockComponent } from './sections/fin-stock.component';
import { FinGstComponent } from './sections/fin-gst.component';
import { FinHealthComponent } from './sections/fin-health.component';
import { FinAuditComponent } from './sections/fin-audit.component';
import { FinPublicationComponent } from './sections/fin-publication.component';
import { FinRatingComponent } from './sections/fin-rating.component';
import { FinBondsComponent } from './sections/fin-bonds.component';
import { FinAccountCodesComponent } from './sections/fin-account-codes.component';
import { FinConsolidationComponent } from './sections/fin-consolidation.component';
import { FinOfficesComponent } from './sections/fin-offices.component';
import { FinStaffLiabilitiesComponent } from './sections/fin-staff-liabilities.component';

/** Shared by every sidebar: '1' when the person has pinned the menu open; otherwise it stays as icons and opens on hover. */
const PIN_KEY = 'urban_nav_pinned';

/**
 * Module 4 shell, laid out like Property Tax and Water: a sidebar grouped by kind of work and filtered by the person's finance
 * permissions, one page at a time, and Property Tax's stylesheet so the three modules look and behave alike.
 */
@Component({
  selector: 'app-finance-shell',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [
    IconComponent, PageHeaderComponent, ErrorStateComponent, FinHomeComponent, FinDeskComponent, FinMoneyMapComponent, FinVouchersComponent, FinLedgerComponent,
    FinCashbookComponent, FinTrialComponent, FinChartComponent, FinFundsComponent, FinYearsComponent, FinPostingsComponent,
    FinBankingComponent, FinDepositsComponent, FinBanksComponent, FinPostingSetupComponent, FinBudgetComponent, FinBillsComponent, FinPaymentsComponent,
    FinAdvancesComponent, FinVendorsComponent, FinBillSetupComponent, FinReconComponent, FinClosingComponent, FinStatementsComponent,
    FinGrantsComponent, FinPayrollComponent, FinAssetsComponent, FinBorrowingsComponent, FinStockComponent, FinGstComponent,
    FinHealthComponent, FinAuditComponent, FinPublicationComponent, FinRatingComponent, FinBondsComponent,
    FinOfficesComponent, FinConsolidationComponent, FinAccountCodesComponent, FinStaffLiabilitiesComponent,
  ],
  templateUrl: './finance-shell.component.html',
  styleUrls: ['../property-tax/ptx.scss', './finance.scss', './ahead/fin-ahead.scss', './desk/fin-desk.scss', './map/fin-map.scss', './books/fin-books.scss', './offices/fin-offices.scss'],
})
export class FinanceShellComponent implements OnInit, OnDestroy {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private auth = inject(KeycloakAuthService);
  private fin = inject(FinService);
  private host = inject(ElementRef<HTMLElement>);
  i18n = inject(PtxI18nService);

  readonly home = FIN_HOME;
  readonly appVersion = APP_VERSION;
  readonly busy = computed(() => this.fin.pending() > 0);
  /** The progress bar appears only for requests that take a moment, so quick ones do not flicker. */
  readonly showProgress = signal(false);
  private progressTimer?: ReturnType<typeof setTimeout>;
  readonly access = signal<FinAccess | null>(null);
  readonly section = signal('');
  readonly view = signal('');
  readonly loadError = signal('');
  readonly rail = signal(this.stored(PIN_KEY) !== '1');
  readonly drawerOpen = signal(false);

  /** A page is rebuilt when this changes. */
  readonly routeKey = computed(() => `${this.section()}/${this.view()}`);
  private readonly perms = computed(() => new Set(this.access()?.permissions ?? []));
  readonly groups = computed<FinNavGroup[]>(() =>
    FIN_NAV.map((g) => ({ ...g, items: g.items.filter((i) => this.perms().has(i.permission)) })).filter((g) => g.items.length > 0),
  );
  private readonly items = computed<FinNavItem[]>(() => (this.access() ? [FIN_HOME, ...this.groups().flatMap((g) => g.items)] : []));
  readonly current = computed(() => this.items().find((i) => i.section === this.section()) || null);
  readonly roleText = computed(() => (this.auth.isSuperAdmin() ? 'Platform administrator' : roleLabel(this.auth.userProfile()?.role)));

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
    // a page reload lands here directly: make Finance the active module in the shared header, and remember it as the one in use
    this.auth.rememberModule('FIN');
    if (this.auth.activeModule().code !== 'FIN') {
      this.auth.activeModule.set(
        this.auth.userModules().find((m) => m.code === 'FIN') ?? {
          code: 'FIN', name: 'Finance & Accounting', domain: 'Finance & Administration', phase: 1, icon: 'fin',
          description: 'Vouchers, ledgers, cash and bank book and trial balance', has_access: true, route: '/modules/fin',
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
    window.addEventListener('urban:fin-nav', this.drawerHandler);
    this.load();
  }

  ngOnDestroy(): void {
    this.sub?.unsubscribe();
    window.removeEventListener('urban:tenant-changed', this.tenantHandler);
    window.removeEventListener('urban:fin-nav', this.drawerHandler);
    if (this.progressTimer) clearTimeout(this.progressTimer);
  }

  load(): void {
    this.loadError.set('');
    this.access.set(null);
    this.fin.access().subscribe({
      next: (a) => {
        this.access.set(a);
        this.settleRoute();
      },
      error: (e) => this.loadError.set(errorText(e)),
    });
  }

  /** A page this person may not see lands on the home page. */
  private settleRoute(): void {
    if (this.items().some((i) => i.section === this.section())) return;
    this.router.navigate(['/modules/fin', 'home'], { replaceUrl: true });
  }

  label(x: { en: string; te: string }): string {
    return this.i18n.lang() === 'te' ? x.te : x.en;
  }

  isActive(i: FinNavItem): boolean {
    return this.current()?.section === i.section;
  }

  open(i: FinNavItem): void {
    this.router.navigate(['/modules/fin', i.section]);
  }

  /** Links from the home page and other screens: "section" or "section/view". */
  go(key: string): void {
    const [path, query] = key.split('?');
    const [section, view] = path.split('/');
    this.router.navigate(['/modules/fin', section, ...(view ? [view] : [])], {
      queryParams: query ? Object.fromEntries(new URLSearchParams(query)) : {},
    });
  }

  greeting(): string {
    const h = new Date().getHours();
    const hello = this.i18n.lang() === 'te' ? 'నమస్కారం' : h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
    const p: any = this.auth.userProfile();
    const words = String(p?.name || p?.fullName || '').replace(/\(.*\)/, '').trim().split(/[\s,]+/).filter(Boolean);
    const name = words.find((w) => w.length > 2 && !w.endsWith('.')) || words[0] || '';
    return name ? `${hello}, ${name}` : hello;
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
