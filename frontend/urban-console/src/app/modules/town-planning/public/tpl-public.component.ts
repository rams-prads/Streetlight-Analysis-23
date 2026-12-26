import { Component, OnInit, ViewEncapsulation, computed, inject, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { APP_VERSION } from '../../../core/constants/version';
import { TplOptions } from '../../../core/models/tpl.model';
import { GisService } from '../../../core/services/gis.service';
import { KeycloakAuthService } from '../../../core/services/keycloak.service';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { TplService } from '../../../core/services/tpl.service';
import { UchService } from '../../../core/services/uch.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { GovStripComponent } from '../../../shared/frame/gov-strip.component';
import { refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { TplDraftPlansComponent } from '../portal/tpl-draft-plans.component';
import { TplCheckComponent } from '../sections/tpl-check.component';
import { TplPublicAskComponent } from './tpl-public-ask.component';
import { TplPublicLayoutsComponent } from './tpl-public-layouts.component';
import { TplPublicPlansComponent } from './tpl-public-plans.component';
import { TplPublicMap, TplPublicService } from './tpl-public.service';

interface Start { cityName: string; plan: { name: string; nameTe: string | null; since: string | null; preparedBy: string | null } | null; openForObjections: number; layouts: number }

export const TPL_PUBLIC_NAV = [
  { section: 'check', icon: 'ri-map-pin-range-line', en: 'Check a plot', te: 'స్థలం పరిశీలించండి', hint: 'What may be built on a piece of land, and why', hintTe: 'ఒక స్థలంలో ఏమి నిర్మించవచ్చు, ఎందుకు' },
  { section: 'layouts', icon: 'ri-layout-grid-line', en: 'Approved layouts', te: 'ఆమోదించిన లేఅవుట్లు', hint: 'Look here before you buy a plot', hintTe: 'ప్లాటు కొనే ముందు ఇక్కడ చూడండి' },
  { section: 'draft-plans', icon: 'ri-discuss-line', en: 'Open for objections', te: 'అభ్యంతరాల కోసం', hint: 'New plans for the city, and how to object to them', hintTe: 'నగర కొత్త ప్రణాళికలు, అభ్యంతరం ఎలా చెప్పాలి' },
  { section: 'plans', icon: 'ri-map-2-line', en: 'Plans and papers', te: 'ప్రణాళికలు, పత్రాలు', hint: 'The master plan and every change to it', hintTe: 'మాస్టర్ ప్లాన్, దాని మార్పులన్నీ' },
  { section: 'status', icon: 'ri-file-search-line', en: 'My application', te: 'నా దరఖాస్తు', hint: 'See how far an application has come', hintTe: 'దరఖాస్తు ఎంత వరకు వచ్చిందో చూడండి' },
  { section: 'paper', icon: 'ri-qr-scan-2-line', en: 'Check a paper', te: 'పత్రం పరిశీలించండి', hint: 'Whether a certificate, order or receipt is genuine', hintTe: 'ధృవపత్రం, ఉత్తర్వు లేదా రసీదు అసలైనదో కాదో' },
];

/** Town Planning's pages for anyone (SRS TPL-FR-021): no sign-in, the same side menu and maps, and nothing personal shown. */
@Component({
  selector: 'app-tpl-public',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [...PJ_UI, GovStripComponent, IconComponent, RouterLink, TplCheckComponent, TplDraftPlansComponent, TplPublicAskComponent, TplPublicLayoutsComponent, TplPublicPlansComponent],
  providers: [{ provide: TplService, useClass: TplPublicService }, { provide: UchService, useExisting: TplService }, { provide: GisService, useClass: TplPublicMap }],
  styleUrls: ['../../property-tax/ptx.scss', '../../trade-licences/trl-portal.scss', '../../user-charges/uch.scss', '../tpl.scss'],
  template: `
    <div class="tpl-public">
      <pj-gov-strip [city]="start()?.cityName || ''" />
      <header class="pj-bar no-print">
        <button type="button" class="pj-frame-btn tpl-public-menu" (click)="drawer.set(true)" [attr.aria-label]="L('Open menu', 'మెనూ తెరవండి')"><app-icon name="ri-menu-line" [size]="22"></app-icon></button>
        <span class="pj-brand"><span class="pj-brand-mark" aria-hidden="true">P</span><span class="pj-brand-name">PUROJAS</span></span><b class="tpl-public-name">{{ L('Town planning', 'పట్టణ ప్రణాళిక') }}</b>
        <span class="pj-bar-grow"></span>
        <a class="pj-btn pj-btn-secondary" routerLink="/modules/tpl">{{ auth.isAuthenticated() ? L('Go to my pages', 'నా పేజీలు') : L('Sign in', 'సైన్ ఇన్') }}</a>
      </header>
      <div class="ptx trl uch tpl" [attr.lang]="te() ? 'te' : 'en'">
        <div class="pj-ws" [class.drawer-open]="drawer()">
          @if (drawer()) { <div class="pj-side-backdrop no-print" (click)="drawer.set(false)"></div> }
          <aside class="pj-side no-print" [attr.aria-label]="L('Town planning pages', 'పట్టణ ప్రణాళిక పేజీలు')">
            <div class="pj-side-head"><span class="pj-side-head-title"><app-icon name="tpl" [size]="20"></app-icon> {{ L('Town planning', 'పట్టణ ప్రణాళిక') }}</span><button type="button" class="pj-frame-btn pj-side-close" (click)="drawer.set(false)" [attr.aria-label]="L('Close menu', 'మెనూ మూయండి')"><app-icon name="close" [size]="18"></app-icon></button></div>
            <nav class="pj-side-list"><div class="pj-side-group"><div class="pj-side-title">{{ L('Open to everyone', 'అందరికీ') }}</div>
              @for (p of pages; track p.section) {
                <a class="pj-side-item" [class.active]="p === page()" [attr.aria-current]="p === page() ? 'page' : null" [routerLink]="['/public/planning', p.section]" [queryParams]="{ tenant: api.city }" (click)="drawer.set(false)"><app-icon [name]="p.icon" [size]="20"></app-icon><span class="pj-side-text">{{ L(p.en, p.te) }}</span>
                  @if (p.section === 'draft-plans' && start()?.openForObjections; as n) { <span class="pj-side-badge">{{ n }}</span> }</a>
              }
            </div></nav>
            <div class="pj-side-foot"><div class="pj-side-version"><strong>v{{ version.version }}</strong><span>Build {{ version.versionCode }}</span></div></div>
          </aside>
          <div class="ptx-main">
            <header class="tpl-public-head"><h1>{{ L(page().en, page().te) }}</h1><p>{{ L(page().hint, page().hintTe) }}. {{ planLine() }}</p></header>
            <main class="ptx-page" id="pj-content" tabindex="-1">
              @if (problem()) { <pj-error-state [te]="te()" [heading]="L('We could not open this city’s plans', 'ఈ నగర ప్రణాళికలు తెరవలేకపోయాం')" [todo]="problem()" (retry)="load()" /> }
              @else if (start()) {
                @for (k of [at()]; track k) {
                  @switch (page().section) {
                    @case ('check') { <app-tpl-check [o]="open" (navigate)="signIn()" /> }
                    @case ('layouts') { <app-tpl-public-layouts /> }
                    @case ('draft-plans') { <app-tpl-draft-plans [o]="open" /> }
                    @case ('plans') { <app-tpl-public-plans /> }
                    @case ('status') { <app-tpl-public-ask /> }
                    @case ('paper') { <app-tpl-public-ask [paper]="true" /> }
                  }
                }
              } @else { <pj-skeleton shape="block" height="420px" /> }
            </main>
          </div>
        </div>
      </div>
    </div>
  `,
})
export class TplPublicComponent implements OnInit {
  readonly api = inject(TplService) as TplPublicService;
  readonly auth = inject(KeycloakAuthService);
  private i18n = inject(PtxI18nService);
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private readonly params = toSignal(this.route.paramMap, { initialValue: this.route.snapshot.paramMap });
  readonly te = computed(() => this.i18n.lang() === 'te');
  readonly version = APP_VERSION;
  readonly pages = TPL_PUBLIC_NAV;
  readonly at = computed(() => `${this.params().get('section') || ''}/${this.params().get('view') || ''}`);
  readonly page = computed(() => TPL_PUBLIC_NAV.find((p) => p.section === this.params().get('section')) || TPL_PUBLIC_NAV[0]);
  readonly drawer = signal(false);
  readonly start = signal<Start | null>(null);
  readonly problem = signal('');
  /** What the shared pages ask about the person: nobody, who may do nothing but look. */
  readonly open: TplOptions = { can: [], username: '', collect: [], wards: [], kinds: [], adverts: { kinds: [], zones: [], apartM: 0 } };
  readonly planLine = computed(() => {
    const p = this.page().section === 'check' && this.start()?.plan;
    return p ? this.L(`By the ${p.name}${p.since ? `, in force since ${dateText(p.since)}` : ''}.`, `${p.nameTe || p.name} ప్రకారం${p.since ? `, ${dateText(p.since, 'te')} నుండి అమలులో` : ''}.`) : '';
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.problem.set('');
    this.api.get<Start>('/start').subscribe({ next: (s) => this.start.set(s), error: (e) => this.problem.set(refusalText(e)) });
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  signIn(): void {
    void this.router.navigateByUrl('/modules/tpl');
  }
}
