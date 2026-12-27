import { HttpClient } from '@angular/common/http';
import { Component, OnInit, ViewEncapsulation, computed, inject, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { Observable } from 'rxjs';
import { environment } from '../../../../environments/environment';
import { APP_VERSION } from '../../../core/constants/version';
import { Page } from '../../../core/models/ptx.model';
import { GisService } from '../../../core/services/gis.service';
import { KeycloakAuthService } from '../../../core/services/keycloak.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { GovStripComponent } from '../../../shared/frame/gov-strip.component';
import { Ask, RegisterApi, RegisterSpec, WorkRegisterComponent, fact } from '../../../shared/register';
import { TplPublicMap } from '../../town-planning/public/tpl-public.service';
import { UchCityMapComponent, UchMark } from '../../user-charges/parts/uch-city-map.component';
import { sqm } from '../bpm-utils';
import { BpmPaperCheckComponent } from './bpm-paper-check.component';

interface PublicPermit {
  permitNo: string; appNo: string; projectName: string; address: string; wardNo: number | null; useEn: string; plotSqm: number; floors: number; heightM: number; builtUpSqm: number; lat: number | null; lng: number | null;
  approvedAt: string; until: string; daysLeft: number;
}
interface PublicBuilding { kind: 'PERMIT' | 'OC' | 'REGISTERED'; permitNo: string; ocNo: string | null; projectName: string; address: string; wardNo: number | null; useEn: string; plotSqm: number; floors: number; heightM: number; builtUpSqm: number; approvedAt: string; validUntil: string | null; ocIssuedAt: string | null; lat: number | null; lng: number | null }

const floors = (n: number) => `${n} ${n === 1 ? 'floor' : 'floors'}`;
const KIND: Record<string, [string, 'done' | 'info' | 'neutral', string]> = { PERMIT: ['May be built', 'info', 'ri-building-2-line'], OC: ['Finished', 'done', 'ri-home-smile-line'], REGISTERED: ['Registered', 'neutral', 'ri-home-4-line'] };
const PAGES = [
  { page: 'register', icon: 'ri-map-2-line', en: 'Permits in the city', heading: 'Building permits and finished buildings', text: 'Every permit in force and every building with an occupancy certificate, on a list and on a map. Look a building up before you buy a home in it. Owners are not named.' },
  { page: 'objections', icon: 'ri-discuss-line', en: 'Object to a permit', heading: 'Permits open for objections', text: '' },
  { page: 'check', icon: 'ri-qr-scan-2-line', en: 'Check a paper', heading: 'Check a permit or a certificate', text: 'Every permit, occupancy certificate and rainwater certificate of the city has a code. Scan it, or type it here, and compare what you see with the paper.' },
];

interface PermitPage extends Page<PublicPermit> { cityName: string; days: number }

/** Building permits given on the owner's own word, open to anyone: what is being built nearby, and a form to object if the word is not true. */
@Component({
  selector: 'app-bpm-public',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [BpmPaperCheckComponent, GovStripComponent, IconComponent, RouterLink, UchCityMapComponent, WorkRegisterComponent],
  providers: [{ provide: GisService, useClass: TplPublicMap }],
  styleUrls: ['../../property-tax/ptx.scss', '../../fire-noc/fnc.scss', '../bpm.scss', './bpm-public.scss'],
  template: `
    <div class="bpm-public">
      <pj-gov-strip [city]="page()?.cityName || ''" />
      <header class="pj-bar no-print">
        <button type="button" class="pj-frame-btn bpm-public-menu" (click)="drawer.set(true)" aria-label="Open menu"><app-icon name="ri-menu-line" [size]="22"></app-icon></button>
        <span class="pj-brand"><span class="pj-brand-mark" aria-hidden="true">P</span><span class="pj-brand-name">PUROJAS</span></span><b class="bpm-public-name">Building permits</b>
        <span class="pj-bar-grow"></span>
        <a class="pj-btn pj-btn-secondary" routerLink="/modules/bpm">{{ auth.isAuthenticated() ? 'Go to my pages' : 'Sign in' }}</a>
      </header>
      <div class="ptx fnc bpm">
        <div class="pj-ws" [class.drawer-open]="drawer()">
          @if (drawer()) { <div class="pj-side-backdrop no-print" (click)="drawer.set(false)"></div> }
          <aside class="pj-side no-print" aria-label="Pages open to everyone">
            <div class="pj-side-head"><span class="pj-side-head-title"><app-icon name="bpm" [size]="20"></app-icon> Building permits</span><button type="button" class="pj-frame-btn pj-side-close" (click)="drawer.set(false)" aria-label="Close menu"><app-icon name="close" [size]="18"></app-icon></button></div>
            <nav class="pj-side-list"><div class="pj-side-group"><div class="pj-side-title">Open to everyone</div>
              @for (p of pages; track p.page) { <a class="pj-side-item" [class.active]="p === at()" [attr.aria-current]="p === at() ? 'page' : null" routerLink="/public/building-permits" [queryParams]="{ tenant: city, page: p.page }" (click)="drawer.set(false)"><app-icon [name]="p.icon" [size]="20"></app-icon><span class="pj-side-text">{{ p.en }}</span></a> }
              <a class="pj-side-item" routerLink="/public/planning/check" [queryParams]="{ tenant: city }"><app-icon name="ri-map-pin-range-line" [size]="20"></app-icon><span class="pj-side-text">Check a plot</span></a>
            </div></nav>
            <div class="pj-side-foot"><div class="pj-side-version"><strong>v{{ version.version }}</strong><span>Build {{ version.versionCode }}</span></div></div>
          </aside>
          <div class="ptx-main">
            <header class="bpm-public-head"><h1>{{ at().heading }}</h1><p>@if (at().text) { {{ at().text }} } @else {Small buildings get their permit at once, on the owner’s word. {{ page() ? 'For ' + page()!.days + ' days anyone' : 'Anyone' }} can say if that word is not true: a wrong plot size, a road that is narrower, or land that is not theirs. The city then checks on site.}</p></header>
            <main class="ptx-page" id="pj-content" tabindex="-1">
              @switch (at().page) {
                @case ('register') { <pj-work-register [spec]="register" [api]="api" [mapView]="map" /> }
                @case ('check') { <app-bpm-paper-check [code]="code()" (asked)="check($event)" /> }
                @default { <pj-work-register [spec]="spec" [api]="api" /> }
              }
              <ng-template #map let-rows><app-uch-city-map [marks]="marks(rows)" label="Map of the city's building permits" height="min(66vh, 600px)" (go)="find($event)" /></ng-template>
            </main>
          </div>
        </div>
      </div>
    </div>
  `,
})
export class BpmPublicComponent implements OnInit {
  private http = inject(HttpClient);
  readonly auth = inject(KeycloakAuthService);
  private router = inject(Router);
  private route = inject(ActivatedRoute);
  private readonly asked = toSignal(this.route.queryParamMap, { initialValue: this.route.snapshot.queryParamMap });
  readonly pages = PAGES;
  readonly at = computed(() => PAGES.find((p) => p.page === this.asked().get('page')) || PAGES[1]);
  readonly code = computed(() => this.asked().get('code') || '');
  readonly city = (this.route.snapshot.queryParamMap.get('tenant') || environment.defaultTenantId || '').toUpperCase();
  readonly version = APP_VERSION;
  readonly drawer = signal(false);
  private readonly got = signal<PermitPage | null>(null);
  readonly page = computed(() => this.got());

  readonly api: RegisterApi = {
    get: <T = any>(path: string, query: Record<string, any> = {}) => this.http.get<T>(environment.apiUrl + '/bpm/public' + path, { headers: { 'X-Silent-Request': 'true' }, params: this.query(query) }),
    post: <T = any>(path: string, body: any) => this.http.post<T>(environment.apiUrl + '/bpm/public' + path, body, { headers: { 'X-Silent-Request': 'true' }, params: { tenant: this.city } }) as Observable<T>,
    put: () => { throw new Error('Nothing is changed here.'); },
    upload: () => { throw new Error('Files cannot be sent here.'); },
  };

  readonly spec: RegisterSpec<PublicPermit> = {
    path: '/permits', label: 'Permits open for objections', one: 'permit', many: 'permits', placeholder: 'Permit number, project or address', icon: 'ri-home-smile-line', emptyHeading: 'No permits are open for objections', emptyText: 'New permits given on the owner’s word appear here.',
    id: (p) => p.permitNo, title: (p) => p.projectName, tag: (p) => ({ text: p.daysLeft <= 0 ? 'Last day' : p.daysLeft === 1 ? '1 day left' : `${p.daysLeft} days left`, tone: p.daysLeft <= 3 ? 'pending' : 'info' }), stateHead: 'To object',
    columns: [{ head: 'Building', text: (p) => p.projectName, note: (p) => p.permitNo, noteHead: 'Permit' }, { head: 'Where', text: (p) => p.address, note: (p) => (p.wardNo ? `Ward ${p.wardNo}` : ''), noteHead: 'Ward' }, { head: 'What', text: (p) => p.useEn, note: (p) => `${floors(p.floors)}, ${p.heightM} m`, from: 'md' }, { head: 'Given on', text: (p) => dateText(p.approvedAt), from: 'md' }],
    facts: (p) => [...fact('Permit', p.permitNo), ...fact('Address', p.address), ...fact('Use', p.useEn), ...fact('Plot declared', sqm(p.plotSqm)), ...fact('Building', `${floors(p.floors)}, ${p.heightM} m high, ${sqm(p.builtUpSqm)}`), ...fact('Given on', dateText(p.approvedAt)), ...fact('Object until', dateText(p.until))],
    actions: (p) => [{ text: 'Object to this permit', ask: () => this.object(p) }],
  };

  readonly register: RegisterSpec<PublicBuilding> = {
    path: '/register', label: 'Building permits and finished buildings', one: 'building', many: 'buildings', placeholder: 'Permit number, project, address or survey', icon: 'ri-building-2-line', emptyHeading: 'No building here', emptyText: 'If a building is not on this list, ask its owner for the permit and check the code on it.',
    id: (b) => b.permitNo, title: (b) => b.projectName, tag: (b) => ({ text: KIND[b.kind][0], tone: KIND[b.kind][1] }), groupKey: 'kind',
    groups: [{ value: '', text: 'All' }, { value: 'PERMIT', text: 'May be built', count: (p) => p.counts?.PERMIT }, { value: 'OC', text: 'Finished', count: (p) => p.counts?.OC }, { value: 'REGISTERED', text: 'Small houses, registered', count: (p) => p.counts?.REGISTERED }],
    columns: [{ head: 'Building', text: (b) => b.projectName, note: (b) => b.permitNo, noteHead: 'Permit' }, { head: 'Where', text: (b) => b.address, note: (b) => (b.wardNo ? `Ward ${b.wardNo}` : ''), noteHead: 'Ward' }, { head: 'What', text: (b) => b.useEn, note: (b) => `${floors(b.floors)}, ${b.heightM} m`, from: 'md' }, { head: 'Permit given', text: (b) => dateText(b.approvedAt), from: 'md' }],
    facts: (b) => [...fact('Permit', b.permitNo), ...fact('Address', b.address), ...fact('Use', b.useEn), ...fact('Plot', sqm(b.plotSqm)), ...fact('Building', `${floors(b.floors)}, ${b.heightM} m high, ${sqm(b.builtUpSqm)}`), ...fact('Permit given', dateText(b.approvedAt)), ...fact('Permit good until', b.kind === 'PERMIT' && b.validUntil ? dateText(b.validUntil) : ''), ...fact('Occupancy certificate', b.ocNo ? `${b.ocNo}, ${dateText(b.ocIssuedAt!)}` : b.kind === 'PERMIT' ? 'Not yet: nobody may move in' : '')],
  };

  marks(rows: PublicBuilding[]): UchMark[] {
    return rows.filter((b) => b.lat != null && b.lng != null).map((b) => ({ id: b.permitNo, kind: b.kind === 'OC' ? 'booking' : b.kind === 'PERMIT' ? 'event' : 'parking', icon: KIND[b.kind][2], lat: b.lat!, lng: b.lng!, title: b.projectName, text: `${KIND[b.kind][0]}. ${b.useEn}, ${floors(b.floors)}`, go: b.permitNo }));
  }

  /** From the map to the building's own line on the list. */
  find(permitNo: string): void {
    this.router.navigate([], { queryParams: { tenant: this.city, page: 'register', search: permitNo } });
  }

  check(code: string): void {
    this.router.navigate([], { queryParams: { tenant: this.city, page: 'check', code } });
  }

  ngOnInit(): void {
    this.api.get<PermitPage>('/permits', { limit: 1 }).subscribe({ next: (p) => this.got.set(p), error: () => undefined });
  }

  private query(q: Record<string, any>): Record<string, any> {
    return { ...Object.fromEntries(Object.entries(q).filter(([, v]) => v !== '' && v != null)), tenant: this.city };
  }

  private object(p: PublicPermit): Ask {
    return {
      heading: `Object to ${p.permitNo}`, path: `/permits/${encodeURIComponent(p.appNo)}/objections`, saveText: 'Send the objection', intro: `${p.projectName}, ${p.address}. The city checks it on site. Only the town planning section sees your name and number.`,
      fields: [{ key: 'text', label: 'What is not true', kind: 'long', min: 10, hint: 'For example: the road in front is 4 m wide, not 9 m' }, { key: 'name', label: 'Your name', kind: 'text', min: 2 }, { key: 'mobile', label: 'Your mobile number', kind: 'mobile' }],
      done: (x: any) => x.message,
    };
  }
}
