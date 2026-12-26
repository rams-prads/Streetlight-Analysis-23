import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { TplCaseRow, TplOptions, TplPage } from '../../../core/models/tpl.model';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { TplService } from '../../../core/services/tpl.service';
import { PjService, ServiceTilesComponent } from '../../../shared/citizen/citizen-ui.components';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { PJ_UI, PjRegister } from '../../../shared/ui';
import { caseTag, dayFrom, num, rupees } from '../tpl-utils';

/** A person's own applications: what waits for them first, then everything they applied for with where it stands. */
@Component({
  selector: 'app-tpl-mine',
  standalone: true,
  imports: [...PJ_UI, IconComponent, ServiceTilesComponent],
  template: `
    <section class="trl-me-hero" aria-labelledby="tm-me">
      <div class="trl-me-hero-text">
        <span class="trl-me-kicker"><app-icon name="tpl" [size]="18"></app-icon> {{ L('Town Planning', 'పట్టణ ప్రణాళిక') }}</span>
        <h1 id="tm-me">{{ L('Your land and the city’s plan', 'మీ భూమి, నగర ప్రణాళిక') }}</h1>
        <p>{{ L('See what may be built on any plot, apply, pay, and follow each step.', 'ఏ స్థలంలో ఏమి నిర్మించవచ్చో చూడండి, దరఖాస్తు చేయండి, చెల్లించండి, ప్రతి దశను గమనించండి.') }}</p>
        <ul class="trl-me-counts"><li>{{ L(all().length + (all().length === 1 ? ' application' : ' applications'), all().length + ' దరఖాస్తులు') }}</li>
          @if (todo().length) { <li><i class="due" aria-hidden="true"></i>{{ L(todo().length + ' waiting for you', 'మీ కోసం ' + todo().length) }}</li> } @else { <li><i class="ok" aria-hidden="true"></i>{{ L('Nothing waits for you', 'మీ కోసం ఏదీ వేచి లేదు') }}</li> }</ul>
      </div>
      <div class="trl-me-hero-acts"><button type="button" class="pj-btn trl-btn-light trl-big" (click)="navigate.emit('check')"><app-icon name="ri-map-pin-range-line" [size]="20"></app-icon> {{ L('Check a plot', 'స్థలం పరిశీలించండి') }}</button><button type="button" class="pj-btn trl-btn-ghost trl-big" (click)="navigate.emit('apply')"><app-icon name="ri-file-add-line" [size]="20"></app-icon> {{ L('Apply', 'దరఖాస్తు చేయండి') }}</button></div>
    </section>
    @if (failed()) { <pj-error-state [te]="te()" [heading]="L('We could not open your applications', 'మీ దరఖాస్తులు తెరవలేకపోయాం')" (retry)="load()" /> } @else {
      @if (todo().length) {
        <section class="uch-card uch-topay" [class.late]="lateOnes()" aria-labelledby="tm-todo">
          <div class="uch-topay-sum"><h2 id="tm-todo">{{ L('Waiting for you', 'మీ కోసం వేచి ఉన్నవి') }}</h2><b>{{ owed() ? rupees(owed()) : todo().length }}</b><p>{{ owed() ? L('to pay in all', 'మొత్తం చెల్లించాలి') : L('to do', 'చేయాల్సినవి') }}</p></div>
          <ul class="uch-lines">@for (w of todo(); track w.caseNo; let first = $first) {
            <li><div><b>{{ te() ? w.titleTe : w.title }}</b><small [class.uch-bad]="late(w)">{{ te() ? w.stateTextTe : w.stateText }}@if (w.dueOn) {, {{ late(w) ? L('was to be done by', 'గడువు దాటింది:') : L('by', 'గడువు') }} {{ date(w.dueOn, lang()) }}}</small></div>@if (owes(w)) { <span>{{ rupees(w.due) }}</span> } @else { <span></span> }
              <button type="button" class="pj-btn" [class.pj-btn-main]="first" [class.pj-btn-secondary]="!first" (click)="navigate.emit((owes(w) ? 'pay/' : 'applications/') + w.caseNo)">{{ owes(w) ? L('Pay', 'చెల్లించండి') : L('Open it', 'తెరవండి') }}<span class="pj-sr-only"> {{ w.title }}</span></button></li>
          }</ul></section>
      }
      <section class="trl-me-sect" aria-labelledby="tm-more"><h2 id="tm-more">{{ L('Services', 'సేవలు') }}</h2><pj-service-tiles [services]="tiles()" (open)="navigate.emit($event.id)" /></section>
      <section class="trl-me-sect" aria-labelledby="tm-all"><h2 id="tm-all">{{ L('Your applications', 'మీ దరఖాస్తులు') }}</h2>
        @let r = list;
        <pj-filter-bar [searchLabel]="L('Search your applications', 'మీ దరఖాస్తులలో వెతకండి')" [placeholder]="L('Number, place or survey number', 'సంఖ్య, స్థలం లేదా సర్వే సంఖ్య')" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" />
        @if (r.rows().length) {
          <div class="trl-me-grid">@for (c of r.rows(); track c.caseNo) {
            @let t = tag(c);
            <article class="trl-me-card" [class.needs]="c.waitsFor === 'PERSON'" [attr.aria-labelledby]="'c-' + c.caseNo">
              <header class="trl-me-head"><div><h3 [id]="'c-' + c.caseNo">{{ te() ? c.titleTe : c.title }}</h3><span class="trl-me-sub">{{ te() ? c.kindTextTe : c.kindText }}</span></div><pj-tag [tone]="t.tone">{{ t.text }}</pj-tag></header>
              <dl class="trl-me-facts"><div><dt>{{ L('Sent on', 'పంపిన తేదీ') }}</dt><dd>{{ date(c.openedOn, lang()) }}</dd></div>@if (c.wardNumber) { <div><dt>{{ L('Ward', 'వార్డు') }}</dt><dd>{{ c.wardNumber }}</dd></div> }@if (c.validUntil) { <div><dt>{{ L('Valid until', 'చెల్లుబాటు') }}</dt><dd>{{ date(c.validUntil, lang()) }}</dd></div> } @else if (c.dueOn && c.waitsFor !== 'NONE') { <div><dt>{{ c.waitsFor === 'PERSON' ? L('To do by', 'గడువు') : L('Expected by', 'అంచనా తేదీ') }}</dt><dd>{{ date(c.dueOn, lang()) }}</dd></div> }</dl>
              <div class="trl-me-acts">@if (owes(c)) { <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('pay/' + c.caseNo)">{{ L('Pay', 'చెల్లించండి') }} {{ rupees(c.due) }}</button> }<button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('applications/' + c.caseNo)">{{ L('Open it', 'తెరవండి') }}<span class="pj-sr-only"> {{ c.title }}</span></button><span class="trl-me-ref pj-mono">{{ c.caseNo }}</span></div>
            </article>
          }</div>
        } @else if (r.loading()) { <pj-skeleton shape="block" height="220px" /> }
        @else { <p class="uch-none">{{ r.narrowed() ? L('Nothing matches.', 'ఏదీ సరిపోలలేదు.') : L('You have not applied for anything yet. Check a plot first, or choose a service.', 'మీరు ఇంకా దరఖాస్తు చేయలేదు. ముందు స్థలం పరిశీలించండి లేదా సేవ ఎంచుకోండి.') }}</p> }
        @if (r.total() > r.limit() || r.skip()) { <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="application" many="applications" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" /> }
      </section>
    }
  `,
})
export class TplMineComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly navigate = output<string>();
  private api = inject(TplService);
  private i18n = inject(PtxI18nService);
  readonly list = new PjRegister<TplCaseRow>((q) => this.api.get<TplPage<TplCaseRow>>('/cases', { ...q, view: 'all' }), {});
  readonly all = signal<TplCaseRow[]>([]);
  readonly drafts = signal(0);
  readonly failed = signal(false);
  readonly rupees = rupees;
  readonly date = dateText;
  readonly te = computed(() => this.i18n.lang() === 'te');
  readonly lang = computed<'en' | 'te'>(() => (this.te() ? 'te' : 'en'));
  readonly owes = (c: TplCaseRow) => (num(c.due) || 0) > 0;
  readonly todo = computed(() => this.all().filter((c) => c.waitsFor === 'PERSON').sort((a, b) => (a.dueOn || '9999').localeCompare(b.dueOn || '9999')));
  readonly owed = computed(() => this.todo().reduce((sum, c) => sum + (num(c.due) || 0), 0));
  readonly lateOnes = computed(() => this.todo().some((c) => this.late(c)));
  readonly tiles = computed<PjService[]>(() => [
    { id: 'check', title: this.L('Check a plot', 'స్థలం పరిశీలించండి'), icon: 'ri-map-pin-range-line', sub: this.L('What may be built, and why', 'ఏమి నిర్మించవచ్చు, ఎందుకు') },
    { id: 'apply', title: this.L('Apply', 'దరఖాస్తు'), icon: 'ri-file-add-line', sub: this.L('Certificates and permissions', 'ధృవపత్రాలు, అనుమతులు') },
    { id: 'my-land', title: this.L('Road land and rights', 'రోడ్డు భూమి, హక్కులు'), icon: 'ri-road-map-line', sub: this.L('Land a road needs, and TDR', 'రోడ్డుకు కావాల్సిన భూమి, TDR') },
    { id: 'draft-plans', title: this.L('Plans to comment on', 'అభ్యంతరాల కోసం ప్రణాళికలు'), icon: 'ri-discuss-line', sub: this.drafts() ? this.L(`${this.drafts()} open now`, `ఇప్పుడు ${this.drafts()}`) : this.L('None is open now', 'ఇప్పుడు ఏదీ లేదు') },
  ]);

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.list.load();
    this.api.get<TplPage<TplCaseRow>>('/cases', { view: 'all', limit: 100 }).subscribe({ next: (p) => this.all.set(p.items), error: () => this.failed.set(true) });
    this.api.get<any[]>('/open-plans').subscribe({ next: (x) => this.drafts.set(x.length), error: () => undefined });
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  late(c: TplCaseRow): boolean {
    return !!c.dueOn && c.dueOn < dayFrom(0);
  }

  tag(c: TplCaseRow) {
    return caseTag(c, this.te());
  }
}
