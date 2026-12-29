import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { tap } from 'rxjs';
import { FncService } from '../../../core/services/fnc.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { currentSpot, metresApart } from '../../../shared/device/device';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PJ_UI, PjPage, PjRegister } from '../../../shared/ui';
import { UchCityMapComponent, UchMark } from '../../user-charges/parts/uch-city-map.component';
import { FncInspectComponent, FncInspection } from '../dialogs/fnc-inspect.component';
import { FncVisitRow, farText, visitTag } from '../fnc-safety';
import { cancelVisitAsk, decideVisitAsk, visitInspection } from '../fnc-steps';
import { FncSetup, dateTimeText, errorText, gradeText } from '../fnc-utils';
import { FncVisitComponent } from '../parts/fnc-visit.component';

interface Pin { visitNo: string; appNo: string | null; buildingNo: string | null; name: string; latitude: number; longitude: number; dueOn: string; late: boolean; purpose: string; purposeEn: string }
interface VisitPage extends PjPage<FncVisitRow> { counts: Record<string, number>; purposes: { code: string; en: string }[]; map: Pin[] }
const ICON: Record<string, string> = { APPLICATION: 'ri-file-list-3-line', PERIODIC: 'ri-calendar-check-line', RECHECK: 'ri-tools-line', AFTER_FIRE: 'ri-fire-line' };
const VIEWS = [{ code: 'TODO', en: 'To make' }, { code: 'LATE', en: 'Late' }, { code: 'LOOK', en: 'To check' }, { code: 'DONE', en: 'Done' }];

/** Every inspection there is to make, the latest first, beside a map of where it is; and those another officer has to accept. */
@Component({
  selector: 'app-fnc-visits',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, FncInspectComponent, FncVisitComponent, IconComponent, UchCityMapComponent],
  template: `
    @let r = list;
    <div class="fnc-tabs-bar">
      <div class="fnc-tabs" role="group" aria-label="Which visits">
        @for (t of views; track t.code) { <button type="button" [attr.aria-pressed]="r.filters()['view'] === t.code" [class.late]="t.code === 'LATE' && n(t.code)" (click)="r.setFilter('view', t.code)">{{ t.en }} <b>{{ n(t.code) }}</b></button> }
      </div>
      <button type="button" class="pj-btn pj-btn-secondary" [disabled]="finding()" [attr.aria-pressed]="!!here()" (click)="near()"><app-icon name="ri-focus-3-line" [size]="18"></app-icon> {{ finding() ? 'Finding you…' : here() ? 'In order of the due day' : 'Nearest first' }}</button>
    </div>
    @if (said()) { <div class="ptx-alert success" role="status">{{ said() }}</div> }
    @if (problem()) { <div class="ptx-alert error" role="alert">{{ problem() }}</div> }
    <div class="ptx-register-bar">
      <pj-filter-bar searchLabel="Search visits" placeholder="Building, address or number" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" [updatedAt]="r.loadedAt()" (refresh)="r.load()" />
      <select class="pj-input fnc-pick" aria-label="Why the visit is made" [value]="r.filters()['purpose']" (change)="r.setFilter('purpose', $any($event.target).value)"><option value="">Any reason</option>@for (p of page()?.purposes || []; track p.code) { <option [value]="p.code">{{ p.en }}</option> }</select>
    </div>
    @if (r.failed()) { <pj-error-state heading="We could not load the visits" (retry)="r.load()" /> } @else {
      <div class="fnc-visits">
        <div class="fnc-visit-list" [attr.aria-busy]="r.loading()">
          @for (v of rows(); track v.visitNo) {
            <article class="fnc-visit" [class.late]="v.late">
              <span class="fnc-visit-icon" aria-hidden="true"><app-icon [name]="icon[v.purpose]" [size]="22"></app-icon></span>
              <div>
                <div class="fnc-line"><h2>{{ v.name }}</h2><pj-tag [tone]="tag(v).tone">{{ tag(v).text }}</pj-tag></div>
                <p>{{ v.purposeEn }}{{ v.why ? '. ' + v.why : '' }}</p>
                <small>{{ v.address }}{{ v.wardNo ? ', ward ' + v.wardNo : '' }}. {{ grade(v.grade) }} risk@if (v.away != null) { <b>. {{ far(v.away) }} away</b> }</small>
                @if (v.setFor) { <small>Booked for {{ when(v.setFor) }}</small> }
                @if (v.state === 'RETURNED') { <small class="fnc-late">Sent back: {{ v.decisionNote }}</small> }
                @if (v.at) { <small>{{ v.person }} saw {{ v.missing ? v.missing + ' not in place' : 'everything in place' }} on {{ when(v.at) }}</small> }
                @if (v.needsAnother) { <small>You made this visit, so another officer checks it.</small> }
                <div class="pj-btn-row">
                  @if (v.can.report) { <button type="button" class="pj-btn pj-btn-main" [disabled]="opening() === v.visitNo" (click)="record(v)">{{ v.appNo ? 'Open the application' : 'Record the visit' }}<span class="pj-sr-only">: {{ v.name }}</span></button> }
                  @if (v.at) { <button type="button" [class]="v.can.decide ? 'pj-btn pj-btn-main' : 'pj-btn pj-btn-secondary'" (click)="shown.set(v)">{{ v.can.decide ? 'Check it' : 'See what was found' }}<span class="pj-sr-only">: {{ v.name }}</span></button> }
                  @if (v.latitude != null && !v.at) { <a class="pj-btn pj-btn-tertiary" target="_blank" rel="noopener" [href]="'https://www.google.com/maps/dir/?api=1&destination=' + v.latitude + ',' + v.longitude">Directions<span class="pj-sr-only"> to {{ v.name }}, opens in a new tab</span></a> }
                  @if (v.buildingNo) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="navigate.emit('building/' + v.buildingNo)">The building<span class="pj-sr-only">: {{ v.name }}</span></button> }
                  @if (v.can.cancel) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="ask.set(cancelAsk(v))">Take off<span class="pj-sr-only"> the list: {{ v.name }}</span></button> }
                </div>
              </div>
            </article>
          } @empty { @if (r.loading()) { <pj-skeleton shape="block" height="150px" /><pj-skeleton shape="block" height="150px" /> } @else { <pj-empty-state icon="ri-shield-check-line" heading="No visit is waiting here" text="Visits come up by themselves: when a building’s turn comes, when a measure should be in place, and after a fire." /> } }
          @if (r.total()) { <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="visit" many="visits" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" /> }
        </div>
        <div class="fnc-visits-map">
          <app-uch-city-map [marks]="marks()" label="Map of the visits to make" height="min(64vh, 560px)" (go)="navigate.emit($event)" />
          <ul class="fnc-key"><li><i></i>To make</li><li><i class="late"></i>Late</li></ul>
        </div>
      </div>
    }
    <pj-side-panel [open]="!!shown()" [heading]="shown()?.name" (closed)="shown.set(null)">
      @if (shown(); as v) { <pj-tag pjPanelTag [tone]="tag(v).tone">{{ tag(v).text }}</pj-tag> }
      @if (shown(); as v) { <app-fnc-visit [visit]="v" /> }
      <!-- inside the panel: an open panel makes everything outside it unreachable -->
      @if (ask(); as x) { <pj-ask [ask]="x" [api]="fnc" (closed)="done($event)" /> }
      <div pjPanelFoot class="pj-btn-row">@if (shown()?.can?.decide) { <button type="button" class="pj-btn pj-btn-main" (click)="ask.set(decideAsk(shown()!, true))">Accept it</button><button type="button" class="pj-btn pj-btn-secondary" (click)="ask.set(decideAsk(shown()!, false))">Send it back</button> }</div>
    </pj-side-panel>
    @if (!shown()) { @if (ask(); as x) { <pj-ask [ask]="x" [api]="fnc" (closed)="done($event)" /> } }
    @if (going(); as g) { <app-fnc-inspect [about]="g" (closed)="inspected($event)" /> }
  `,
})
export class FncVisitsComponent implements OnInit {
  readonly setup = input<FncSetup | null>(null);
  readonly navigate = output<string>();
  readonly fnc = inject(FncService);
  readonly views = VIEWS;
  readonly icon = ICON;
  readonly page = signal<VisitPage | null>(null);
  readonly here = signal<{ lat: number; lng: number } | null>(null);
  readonly finding = signal(false);
  readonly problem = signal('');
  readonly said = signal('');
  readonly opening = signal('');
  readonly shown = signal<FncVisitRow | null>(null);
  readonly ask = signal<Ask | null>(null);
  readonly going = signal<FncInspection | null>(null);
  readonly when = dateTimeText;
  readonly tag = visitTag;
  readonly far = farText;
  readonly grade = gradeText;
  readonly decideAsk = decideVisitAsk;
  readonly cancelAsk = cancelVisitAsk;
  readonly list = new PjRegister<FncVisitRow>((q) => this.fnc.get<VisitPage>('/visits', q).pipe(tap((p) => this.page.set(p))), { view: 'TODO', purpose: '' });
  readonly n = (view: string) => this.page()?.counts[view] ?? 0;
  readonly rows = computed(() => {
    const at = this.here(), rows = this.list.rows().map((v) => ({ ...v, away: at && v.latitude != null && v.longitude != null ? metresApart(at, { lat: v.latitude, lng: v.longitude }) : null }));
    return at ? rows.sort((a, b) => (a.away ?? 1e9) - (b.away ?? 1e9)) : rows;
  });
  readonly marks = computed<UchMark[]>(() => (this.page()?.map || []).map((m) => ({
    id: m.visitNo, kind: 'booking', icon: ICON[m.purpose], lat: m.latitude, lng: m.longitude, title: m.name, text: `${m.purposeEn}${m.late ? ', late' : ''}`, go: m.appNo && m.purpose === 'APPLICATION' ? 'application/' + m.appNo : 'building/' + m.buildingNo, full: m.late,
  })));

  ngOnInit(): void {
    this.list.load();
  }

  record(v: FncVisitRow): void {
    // an application's inspection is recorded with the application, where its plan and live tests are
    if (v.appNo && v.purpose === 'APPLICATION') return this.navigate.emit('application/' + v.appNo);
    this.opening.set(v.visitNo);
    this.problem.set('');
    this.fnc.get<FncVisitRow>(`/visits/${encodeURIComponent(v.visitNo)}`).subscribe({ next: (x) => { this.opening.set(''); this.going.set(visitInspection(x, this.setup())); }, error: (e) => { this.opening.set(''); this.problem.set(errorText(e)); } });
  }

  inspected(r: { text: string } | null): void {
    this.going.set(null);
    this.done(r && { text: `${r.text} Another officer checks it.` });
  }

  done(r: { text: string } | null): void {
    this.ask.set(null);
    if (!r) return;
    this.said.set(r.text);
    this.shown.set(null);
    this.list.load();
  }

  near(): void {
    this.problem.set('');
    if (this.here()) return this.here.set(null);
    this.finding.set(true);
    currentSpot().then((s) => this.here.set(s)).catch(() => this.problem.set('This device did not give its place. Allow location for this site and try again.')).finally(() => this.finding.set(false));
  }
}
