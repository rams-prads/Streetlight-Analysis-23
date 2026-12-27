import { Component, OnInit, computed, inject, output, signal } from '@angular/core';
import { tap } from 'rxjs';
import { BpmService } from '../../../core/services/bpm.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { currentSpot, metresApart } from '../../../shared/device/device';
import { PJ_UI, PjPage, PjRegister } from '../../../shared/ui';
import { UchCityMapComponent, UchMark } from '../../user-charges/parts/uch-city-map.component';
import { BpmVisitRow } from '../bpm-site';
import { visitGoes } from '../bpm-site-steps';
import { dateTimeText, dayText } from '../bpm-utils';

interface Pin { kind: string; appNo: string | null; rainNo: string | null; name: string; lat: number; lng: number; late: boolean }
interface VisitPage extends PjPage<BpmVisitRow> { counts: Record<string, number>; kinds: { code: string; en: string }[]; map: Pin[] }
export const VISIT_ICON: Record<string, string> = { SITE: 'ri-map-pin-user-line', STAGE: 'ri-ruler-2-line', FINISHED: 'ri-home-smile-line', RAIN: 'ri-drop-line' };

/** Everything that has to be looked at on the ground, the latest first, beside a map of where it is. "Nearest first" sorts the ones on the page by the way to go. */
@Component({
  selector: 'app-bpm-visits',
  standalone: true,
  imports: [...PJ_UI, IconComponent, UchCityMapComponent],
  template: `
    @let r = list;
    <div class="bpm-visits-bar">
      <div class="bpm-tabs" role="group" aria-label="Which visits">
        @for (t of tabs(); track t.code) { <button type="button" [attr.aria-pressed]="r.filters()['kind'] === t.code" [class.late]="t.code === 'LATE' && t.n" (click)="r.setFilter('kind', t.code)">{{ t.en }} <b>{{ t.n }}</b></button> }
      </div>
      <button type="button" class="pj-btn pj-btn-secondary" [disabled]="finding()" [attr.aria-pressed]="!!here()" (click)="near()"><app-icon name="ri-focus-3-line" [size]="18"></app-icon> {{ finding() ? 'Finding you…' : here() ? 'In order of the due day' : 'Nearest first' }}</button>
    </div>
    @if (problem()) { <div class="ptx-alert error" role="alert">{{ problem() }}</div> }
    <pj-filter-bar searchLabel="Search visits" placeholder="Building, address or application number" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
    @if (r.failed()) { <pj-error-state heading="We could not load the visits" (retry)="r.load()" /> } @else {
      <div class="bpm-visits">
        <div class="bpm-visit-list" [attr.aria-busy]="r.loading()">
          @for (v of rows(); track v.kind + v.appNo + v.rainNo) {
            <article class="bpm-visit" [class.late]="v.late">
              <span class="bpm-visit-icon" aria-hidden="true"><app-icon [name]="icon[v.kind]" [size]="22"></app-icon></span>
              <div>
                <div class="bpm-line"><h2>{{ v.name }}</h2><pj-tag [tone]="v.late ? 'problem' : v.daysLeft <= 1 ? 'pending' : 'neutral'">{{ due(v) }}</pj-tag></div>
                <p>{{ v.kindEn }}: {{ v.what.charAt(0).toLowerCase() + v.what.slice(1) }}</p>
                <small>{{ v.address }}{{ v.wardNo ? ', ward ' + v.wardNo : '' }}</small>
                <small>{{ v.setFor ? 'Booked for ' + when(v.setFor) + (v.with ? ', ' : '') : '' }}{{ v.with ? 'with ' + v.with : '' }}@if (v.away != null) { <b> {{ away(v.away) }}</b> }</small>
                <div class="pj-btn-row">
                  <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit(goes(v))">Open to record it<span class="pj-sr-only">: {{ v.name }}</span></button>
                  @if (v.lat != null) { <a class="pj-btn pj-btn-tertiary" target="_blank" rel="noopener" [href]="'https://www.google.com/maps/dir/?api=1&destination=' + v.lat + ',' + v.lng">Directions<span class="pj-sr-only"> to {{ v.name }}, opens in a new tab</span></a> }
                </div>
              </div>
            </article>
          } @empty { @if (r.loading()) { <pj-skeleton shape="block" height="150px" /><pj-skeleton shape="block" height="150px" /> } @else { <pj-empty-state icon="ri-map-pin-user-line" heading="No visit is waiting here" text="A visit appears when a plan is paid for, a stage is reached, a building is finished or a rainwater structure is ready." /> } }
          @if (r.total()) { <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="visit" many="visits" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" /> }
        </div>
        <div class="bpm-visits-map">
          <app-uch-city-map [marks]="marks()" label="Map of the visits that are waiting" height="min(68vh, 600px)" (go)="navigate.emit($event)" />
          <ul class="bpm-key"><li><i></i>Waiting</li><li><i class="late"></i>Late</li></ul>
        </div>
      </div>
    }
  `,
})
export class BpmVisitsComponent implements OnInit {
  readonly navigate = output<string>();
  private bpm = inject(BpmService);
  readonly icon = VISIT_ICON;
  readonly page = signal<VisitPage | null>(null);
  readonly here = signal<{ lat: number; lng: number } | null>(null);
  readonly finding = signal(false);
  readonly problem = signal('');
  readonly when = dateTimeText;
  readonly goes = visitGoes;
  readonly list = new PjRegister<BpmVisitRow>((q) => this.fetch(q), { kind: '' });
  readonly tabs = computed(() => {
    const p = this.page(), n = p?.counts || {};
    return [{ code: '', en: 'All', n: n['ALL'] ?? 0 }, { code: 'LATE', en: 'Late', n: n['LATE'] ?? 0 }, ...(p?.kinds || []).map((k) => ({ code: k.code, en: k.en, n: n[k.code] ?? 0 }))];
  });
  readonly rows = computed(() => {
    const at = this.here(), rows = this.list.rows().map((v) => ({ ...v, away: at && v.lat != null && v.lng != null ? metresApart(at, { lat: v.lat, lng: v.lng }) : null }));
    return at ? rows.sort((a, b) => (a.away ?? 1e9) - (b.away ?? 1e9)) : rows;
  });
  readonly marks = computed<UchMark[]>(() => (this.page()?.map || []).map((m) => ({
    id: `${m.kind}${m.appNo || m.rainNo}`, kind: 'booking', icon: VISIT_ICON[m.kind], lat: m.lat, lng: m.lng, title: m.name, text: `${this.page()!.kinds.find((k) => k.code === m.kind)?.en || ''}${m.late ? ', late' : ''}`, go: visitGoes(m), full: m.late,
  })));

  ngOnInit(): void {
    this.list.load();
  }

  private fetch(q: Record<string, any>) {
    return this.bpm.get<VisitPage>('/visits', q).pipe(tap((p) => this.page.set(p)));
  }

  due(v: BpmVisitRow): string {
    return v.late ? `${Math.max(1, -v.daysLeft)} ${v.daysLeft >= -1 ? 'day' : 'days'} late` : v.daysLeft <= 0 ? 'Due today' : `Due ${dayText(v.dueAt)}`;
  }

  away(m: number): string {
    return m >= 1000 ? `${(m / 1000).toFixed(1)} km away` : `${Math.round(m)} m away`;
  }

  near(): void {
    this.problem.set('');
    if (this.here()) return this.here.set(null);
    this.finding.set(true);
    currentSpot().then((s) => this.here.set(s)).catch(() => this.problem.set('This device did not give its place. Allow location for this site and try again.')).finally(() => this.finding.set(false));
  }
}
