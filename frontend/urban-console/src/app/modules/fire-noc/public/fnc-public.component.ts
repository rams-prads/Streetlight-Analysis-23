import { HttpClient } from '@angular/common/http';
import { Component, OnInit, ViewEncapsulation, computed, inject, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { environment } from '../../../../environments/environment';
import { APP_VERSION } from '../../../core/constants/version';
import { GisService } from '../../../core/services/gis.service';
import { KeycloakAuthService } from '../../../core/services/keycloak.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { GovStripComponent } from '../../../shared/frame/gov-strip.component';
import { RegisterApi, RegisterSpec, WorkRegisterComponent, fact } from '../../../shared/register';
import { TplPublicMap } from '../../town-planning/public/tpl-public.service';
import { UchCityMapComponent, UchMark } from '../../user-charges/parts/uch-city-map.component';
import { FncNoticeCheckComponent } from './fnc-notice-check.component';

interface UnsafeBuilding { caseNo: string; name: string; address: string; wardNo: number | null; useEn: string; state: string; stateEn: string; groundEn: string; since: string; sealedAt: string | null; lat: number | null; lng: number | null }

const PAGES = [
  { page: 'list', icon: 'ri-alarm-warning-line', en: 'Unsafe buildings', heading: 'Buildings that are not safe from fire', text: 'The city names these buildings because their owners did not put right what the fire cell found. Stay out of a sealed building. Owners are not named.' },
  { page: 'check', icon: 'ri-qr-scan-2-line', en: 'Check a notice', heading: 'Check a fire safety notice', text: 'Every fire safety notice of the city has a code. Scan it, or type it here, and compare what you see with the paper.' },
];

/** The buildings the city has named as unsafe, open to anyone, and a check of the code on a notice. */
@Component({
  selector: 'app-fnc-public',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [FncNoticeCheckComponent, GovStripComponent, IconComponent, RouterLink, UchCityMapComponent, WorkRegisterComponent],
  providers: [{ provide: GisService, useClass: TplPublicMap }],
  styleUrls: ['../../property-tax/ptx.scss', '../fnc.scss', '../fnc-safety.scss', './fnc-public.scss'],
  template: `
    <div class="fnc-public">
      <pj-gov-strip [city]="cityName()" />
      <header class="pj-bar no-print">
        <button type="button" class="pj-frame-btn fnc-public-menu" (click)="drawer.set(true)" aria-label="Open menu"><app-icon name="ri-menu-line" [size]="22"></app-icon></button>
        <span class="pj-brand"><span class="pj-brand-mark" aria-hidden="true">P</span><span class="pj-brand-name">PUROJAS</span></span><b class="fnc-public-name">Fire safety</b>
        <span class="pj-bar-grow"></span>
        <a class="pj-btn pj-btn-secondary" routerLink="/modules/fnc">{{ auth.isAuthenticated() ? 'Go to my pages' : 'Sign in' }}</a>
      </header>
      <div class="ptx fnc">
        <div class="pj-ws" [class.drawer-open]="drawer()">
          @if (drawer()) { <div class="pj-side-backdrop no-print" (click)="drawer.set(false)"></div> }
          <aside class="pj-side no-print" aria-label="Pages open to everyone">
            <div class="pj-side-head"><span class="pj-side-head-title"><app-icon name="fnc" [size]="20"></app-icon> Fire safety</span><button type="button" class="pj-frame-btn pj-side-close" (click)="drawer.set(false)" aria-label="Close menu"><app-icon name="close" [size]="18"></app-icon></button></div>
            <nav class="pj-side-list"><div class="pj-side-group"><div class="pj-side-title">Open to everyone</div>
              @for (p of pages; track p.page) { <a class="pj-side-item" [class.active]="p === at()" [attr.aria-current]="p === at() ? 'page' : null" routerLink="/public/unsafe-buildings" [queryParams]="{ tenant: city, page: p.page }" (click)="drawer.set(false)"><app-icon [name]="p.icon" [size]="20"></app-icon><span class="pj-side-text">{{ p.en }}</span></a> }
            </div></nav>
            <div class="pj-side-foot"><div class="pj-side-version"><strong>v{{ version.version }}</strong><span>Build {{ version.versionCode }}</span></div></div>
          </aside>
          <div class="ptx-main">
            <header class="fnc-public-head"><h1>{{ at().heading }}</h1><p>{{ at().text }}</p></header>
            <main class="ptx-page" id="pj-content" tabindex="-1">
              @if (at().page === 'check') { <app-fnc-notice-check [code]="code()" (asked)="check($event)" /> }
              @else { <pj-work-register [spec]="spec" [api]="api" [mapView]="map" /> }
              <ng-template #map let-rows><app-uch-city-map [marks]="marks(rows)" label="Map of the buildings that are not safe" height="min(66vh, 600px)" (go)="find($event)" /></ng-template>
            </main>
          </div>
        </div>
      </div>
    </div>
  `,
})
export class FncPublicComponent implements OnInit {
  private http = inject(HttpClient);
  readonly auth = inject(KeycloakAuthService);
  private router = inject(Router);
  private route = inject(ActivatedRoute);
  private readonly asked = toSignal(this.route.queryParamMap, { initialValue: this.route.snapshot.queryParamMap });
  readonly pages = PAGES;
  readonly at = computed(() => PAGES.find((p) => p.page === this.asked().get('page')) || PAGES[0]);
  readonly code = computed(() => this.asked().get('code') || '');
  readonly city = (this.route.snapshot.queryParamMap.get('tenant') || environment.defaultTenantId || '').toUpperCase();
  readonly version = APP_VERSION;
  readonly drawer = signal(false);
  readonly cityName = signal('');

  readonly api: RegisterApi = {
    get: <T = any>(path: string, query: Record<string, any> = {}) => this.http.get<T>(environment.apiUrl + '/fnc/public' + path, { headers: { 'X-Silent-Request': 'true' }, params: { ...Object.fromEntries(Object.entries(query).filter(([, v]) => v !== '' && v != null)), tenant: this.city } }),
    post: () => { throw new Error('Nothing is sent from here.'); },
    put: () => { throw new Error('Nothing is changed here.'); },
    upload: () => { throw new Error('Files cannot be sent here.'); },
  };

  readonly spec: RegisterSpec<UnsafeBuilding> = {
    path: '/unsafe', label: 'Buildings that are not safe from fire', one: 'building', many: 'buildings', placeholder: 'Building or address', icon: 'ri-alarm-warning-line', emptyHeading: 'No building is named here', emptyText: 'A building is named when its owner does not put right what the fire cell found.',
    id: (b) => b.caseNo, title: (b) => b.name, tag: (b) => ({ text: b.stateEn, tone: b.state === 'NOTICE' ? 'pending' : 'problem' }),
    groups: [{ value: '', text: 'All' }, { value: 'SEALED', text: 'Sealed', count: (p) => p.counts?.SEALED }, { value: 'ORDERED', text: 'Ordered to close', count: (p) => p.counts?.ORDERED }, { value: 'NOTICE', text: 'Notice given', count: (p) => p.counts?.NOTICE }],
    columns: [{ head: 'Building', text: (b) => b.name, note: (b) => b.useEn, noteHead: 'Used as' }, { head: 'Where', text: (b) => b.address, note: (b) => (b.wardNo ? `Ward ${b.wardNo}` : ''), noteHead: 'Ward' }, { head: 'Why', text: (b) => b.groundEn, from: 'md' }, { head: 'Since', text: (b) => dateText(b.since), from: 'md' }],
    facts: (b) => [...fact('Address', b.address), ...fact('Ward', b.wardNo), ...fact('Used as', b.useEn), ...fact('Why', b.groundEn), ...fact('Named here since', dateText(b.since)), ...fact('Sealed on', b.sealedAt ? dateText(b.sealedAt) : '')],
  };

  marks(rows: UnsafeBuilding[]): UchMark[] {
    return rows.filter((b) => b.lat != null && b.lng != null).map((b) => ({ id: b.caseNo, kind: 'booking', icon: 'ri-alarm-warning-line', lat: b.lat!, lng: b.lng!, title: b.name, text: `${b.stateEn}. ${b.groundEn}`, full: true, go: b.name }));
  }

  /** From the map to the building's own line on the list. */
  find(name: string): void {
    this.router.navigate([], { queryParams: { tenant: this.city, page: 'list', search: name } });
  }

  check(code: string): void {
    this.router.navigate([], { queryParams: { tenant: this.city, page: 'check', code } });
  }

  ngOnInit(): void {
    this.api.get<{ cityName: string }>('/unsafe', { limit: 1 }).subscribe({ next: (p) => this.cityName.set(p.cityName || ''), error: () => undefined });
  }
}
