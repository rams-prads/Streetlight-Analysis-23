import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { TplField, TplOptions, TplPage, TplVisitRow } from '../../../core/models/tpl.model';
import { TplService } from '../../../core/services/tpl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent, refusalText } from '../../../shared/register';
import { PJ_UI, PjRegister } from '../../../shared/ui';
import { UchCityMapComponent, UchMark } from '../../user-charges/parts/uch-city-map.component';
import { UchPhotoComponent } from '../../user-charges/parts/uch-parts';
import { fieldsOf } from '../tpl-fields';
import { awayText, can } from '../tpl-utils';

const TABS = [{ value: 'today', text: 'Due now' }, { value: 'open', text: 'All planned' }, { value: 'done', text: 'Done' }];

/** Site visits: what is due, nearest first once the phone gives its place, on a map beside the list; each is reported with a photo taken there. */
@Component({
  selector: 'app-tpl-visits',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, UchCityMapComponent, UchPhotoComponent],
  template: `
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (problem()) { <div class="ptx-alert ptx-notice error" role="alert"><span>{{ problem() }}</span></div> }
    @let r = list;
    <div class="tpl-visits-bar">
      <div class="tpl-tabs" role="group" aria-label="Which visits">@for (t of tabs; track t.value) { <button type="button" [attr.aria-pressed]="view() === t.value" (click)="show(t.value)">{{ t.text }}@if (counts()[t.value]; as n) { <span>{{ n }}</span> }</button> }</div>
      <button type="button" class="pj-btn pj-btn-secondary" [disabled]="finding()" (click)="near()"><app-icon name="ri-navigation-line" [size]="18"></app-icon> {{ here() ? 'Nearest first' : 'Sort by nearest' }}</button>
    </div>
    <pj-filter-bar searchLabel="Search visits" placeholder="Place, visit or application number" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" />
    @if (r.failed()) { <pj-error-state heading="We could not load the visits" (retry)="r.load()" /> } @else {
      <div class="tpl-visits">
        <div class="uch-side">
          @for (v of r.rows(); track v.visitNo) {
            <article class="uch-card tpl-visit" [attr.aria-labelledby]="'v-' + v.visitNo">
              <div class="uch-block-head"><h2 [id]="'v-' + v.visitNo">{{ v.title }}</h2><pj-tag [tone]="v.state === 'DONE' ? 'done' : v.late ? 'problem' : v.state === 'PLANNED' ? 'pending' : 'neutral'">{{ v.state === 'DONE' ? 'Done ' + date(v.doneAt!) : v.state === 'CALLED_OFF' ? 'Called off' : v.late ? 'Was due ' + date(v.plannedOn) : 'Due ' + date(v.plannedOn) }}</pj-tag></div>
              <p>{{ v.purposeText }}@if (v.wardNumber) {, ward {{ v.wardNumber }}}@if (v.distanceM != null) {, <b>{{ away(v.distanceM) }}</b>}</p>
              @if (v.note) { <p class="ptx-muted">{{ v.note }}</p> }
              @if (v.photos.length) { <div class="tpl-photos">@for (p of v.photos; track p) { <app-uch-photo [ref]="p" [alt]="'Photo from ' + v.title" /> }</div> }
              <div class="pj-btn-row">
                @if (v.state === 'PLANNED') { <button type="button" class="pj-btn pj-btn-main" (click)="report(v)">Report the visit<span class="pj-sr-only"> to {{ v.title }}</span></button> }
                @if (v.latitude) { <a class="pj-btn pj-btn-secondary" target="_blank" rel="noopener" [href]="'https://www.google.com/maps/dir/?api=1&destination=' + v.latitude + ',' + v.longitude">Directions<span class="pj-sr-only"> to {{ v.title }}, opens in a new tab</span></a> }
                <button type="button" class="pj-btn pj-btn-tertiary" (click)="navigate.emit('applications/' + v.refNo)">Open {{ v.refNo }}</button>
                @if (v.state === 'PLANNED' && plan()) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(callOff(v))">Call it off</button> }
              </div>
            </article>
          } @empty { @if (r.loading()) { <pj-skeleton shape="block" height="160px" /><pj-skeleton shape="block" height="160px" /> } @else { <pj-empty-state icon="ri-map-pin-user-line" [heading]="view() === 'today' ? 'No visit is due' : 'No visits here'" text="A visit appears here when the planning office asks for one." /> } }
          @if (r.total()) { <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="visit" many="visits" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" /> }
        </div>
        @if (marks().length) { <div class="tpl-visits-map"><app-uch-city-map [marks]="marks()" label="Map of the visits in this list" height="min(70vh, 640px)" (go)="navigate.emit($event)" /></div> }
      </div>
    }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class TplVisitsComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly navigate = output<string>();
  readonly api = inject(TplService);
  readonly tabs = TABS;
  readonly view = signal('today');
  readonly here = signal<{ lat: number; lng: number } | null>(null);
  readonly finding = signal(false);
  readonly counts = signal<Record<string, number>>({});
  readonly done = signal('');
  readonly problem = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly date = dateText;
  readonly away = awayText;
  readonly plan = computed(() => can(this.o(), 'visits.plan'));
  readonly list = new PjRegister<TplVisitRow>((q) => this.api.get<TplPage<TplVisitRow>>('/visits', { ...q, view: this.view(), ...(this.here() || {}) }), {});
  readonly marks = computed<UchMark[]>(() =>
    this.list.rows().filter((v) => v.latitude != null).map((v) => ({ id: v.visitNo, kind: 'booking', icon: 'ri-map-pin-user-line', lat: v.latitude!, lng: v.longitude!, title: v.title, text: `${v.purposeText}, ${dateText(v.plannedOn)}`, go: `applications/${v.refNo}`, full: v.late })),
  );

  ngOnInit(): void {
    this.load();
  }

  private load(): void {
    this.list.reload();
    this.api.get<TplPage<TplVisitRow>>('/visits', { view: this.view(), limit: 1 }).subscribe({ next: (p) => this.counts.set(p.counts || {}), error: () => undefined });
  }

  show(view: string): void {
    this.view.set(view);
    this.list.reload();
  }

  near(): void {
    this.problem.set('');
    if (!navigator.geolocation) return this.problem.set('This device does not give its place. The visits are in order of their day.');
    this.finding.set(true);
    navigator.geolocation.getCurrentPosition(
      (p) => { this.finding.set(false); this.here.set({ lat: p.coords.latitude, lng: p.coords.longitude }); this.list.reload(); },
      () => { this.finding.set(false); this.problem.set('The place of this device was not given. Allow location for this site and try again.'); },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 },
    );
  }

  report(v: TplVisitRow): void {
    this.problem.set('');
    this.api.get<{ fields: TplField[] }>(`/visits/${encodeURIComponent(v.visitNo)}/form`).subscribe({
      next: (f) => this.asking.set({ heading: `Report the visit to ${v.title}`, intro: `${v.purposeText}. Take the photo at the site: its place is kept with it.`, path: `/visits/${encodeURIComponent(v.visitNo)}/report`, saveText: 'Send the report', fields: fieldsOf(f.fields), body: (x) => ({ values: x }) }),
      error: (e) => this.problem.set(refusalText(e)),
    });
  }

  callOff(v: TplVisitRow): Ask {
    return { heading: `Call off the visit to ${v.title}`, path: `/visits/${encodeURIComponent(v.visitNo)}/call-off`, saveText: 'Call it off', danger: true, fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 5 }] };
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }
}
