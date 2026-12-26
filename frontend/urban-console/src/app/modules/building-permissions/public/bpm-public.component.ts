import { HttpClient } from '@angular/common/http';
import { Component, OnInit, ViewEncapsulation, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { Observable } from 'rxjs';
import { environment } from '../../../../environments/environment';
import { APP_VERSION } from '../../../core/constants/version';
import { Page } from '../../../core/models/ptx.model';
import { KeycloakAuthService } from '../../../core/services/keycloak.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { GovStripComponent } from '../../../shared/frame/gov-strip.component';
import { Ask, RegisterApi, RegisterSpec, WorkRegisterComponent, fact } from '../../../shared/register';
import { sqm } from '../bpm-utils';

interface PublicPermit {
  permitNo: string; appNo: string; projectName: string; address: string; wardNo: number | null; useEn: string; plotSqm: number; floors: number; heightM: number; builtUpSqm: number; lat: number | null; lng: number | null;
  approvedAt: string; until: string; daysLeft: number;
}
interface PermitPage extends Page<PublicPermit> { cityName: string; days: number }

/** Building permits given on the owner's own word, open to anyone: what is being built nearby, and a form to object if the word is not true. */
@Component({
  selector: 'app-bpm-public',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [GovStripComponent, IconComponent, RouterLink, WorkRegisterComponent],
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
              <a class="pj-side-item active" aria-current="page" routerLink="/public/building-permits" [queryParams]="{ tenant: city }" (click)="drawer.set(false)"><app-icon name="ri-discuss-line" [size]="20"></app-icon><span class="pj-side-text">Object to a permit</span></a>
              <a class="pj-side-item" routerLink="/public/planning/check" [queryParams]="{ tenant: city }"><app-icon name="ri-map-pin-range-line" [size]="20"></app-icon><span class="pj-side-text">Check a plot</span></a>
            </div></nav>
            <div class="pj-side-foot"><div class="pj-side-version"><strong>v{{ version.version }}</strong><span>Build {{ version.versionCode }}</span></div></div>
          </aside>
          <div class="ptx-main">
            <header class="bpm-public-head"><h1>Permits open for objections</h1><p>Small buildings get their permit at once, on the owner’s word. {{ page() ? 'For ' + page()!.days + ' days anyone' : 'Anyone' }} can say if that word is not true: a wrong plot size, a road that is narrower, or land that is not theirs. The city then checks on site.</p></header>
            <main class="ptx-page" id="pj-content" tabindex="-1"><pj-work-register [spec]="spec" [api]="api" /></main>
          </div>
        </div>
      </div>
    </div>
  `,
})
export class BpmPublicComponent implements OnInit {
  private http = inject(HttpClient);
  readonly auth = inject(KeycloakAuthService);
  readonly city = (inject(ActivatedRoute).snapshot.queryParamMap.get('tenant') || environment.defaultTenantId || '').toUpperCase();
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
    columns: [{ head: 'Building', text: (p) => p.projectName, note: (p) => p.permitNo, noteHead: 'Permit' }, { head: 'Where', text: (p) => p.address, note: (p) => (p.wardNo ? `Ward ${p.wardNo}` : ''), noteHead: 'Ward' }, { head: 'What', text: (p) => p.useEn, note: (p) => `${p.floors} floors, ${p.heightM} m`, from: 'md' }, { head: 'Given on', text: (p) => dateText(p.approvedAt), from: 'md' }],
    facts: (p) => [...fact('Permit', p.permitNo), ...fact('Address', p.address), ...fact('Use', p.useEn), ...fact('Plot declared', sqm(p.plotSqm)), ...fact('Building', `${p.floors} floors, ${p.heightM} m high, ${sqm(p.builtUpSqm)}`), ...fact('Given on', dateText(p.approvedAt)), ...fact('Object until', dateText(p.until))],
    actions: (p) => [{ text: 'Object to this permit', ask: () => this.object(p) }],
  };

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
