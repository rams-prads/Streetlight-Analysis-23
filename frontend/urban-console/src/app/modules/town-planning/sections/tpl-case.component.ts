import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { TplAction, TplCase, TplOptions } from '../../../core/models/tpl.model';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { TplService } from '../../../core/services/tpl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { ShapeGeometry } from '../../../shared/ui/shape-map.component';
import { UchHistoryComponent, UchPapersComponent, UchPhotoComponent } from '../../user-charges/parts/uch-parts';
import { TplCaseLandComponent } from '../parts/tpl-case-land.component';
import { TplAnswerComponent } from '../parts/tpl-answer.component';
import { TplMapComponent } from '../parts/tpl-map.component';
import { TplNoticesComponent } from '../parts/tpl-notices.component';
import { TplToolsComponent } from '../parts/tpl-tools.component';
import { stepAsk } from '../tpl-fields';
import { adjustAsk, answerAsk } from '../tpl-registers';
import { can, caseTag, num, rupees } from '../tpl-utils';

const CHECK_ICON: Record<string, string> = { ok: 'ri-checkbox-circle-line', fail: 'ri-close-circle-line', warn: 'ri-error-warning-line', info: 'ri-information-line' };

/**
 * One application, of any kind: what was asked and how it checks out, the land on the map in the middle, and on the right what this person
 * can do next with everything that happened. The applicant sees the same page in their own language, with their own steps.
 */
@Component({
  selector: 'app-tpl-case',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, TplAnswerComponent, TplCaseLandComponent, TplMapComponent, TplNoticesComponent, TplToolsComponent, UchHistoryComponent, UchPapersComponent, UchPhotoComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit(back().go)"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> {{ back().text }}</button>
    <app-tpl-tools #tools [o]="o()" [te]="te()" (changed)="load()" (navigate)="navigate.emit($event)" />
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">{{ L('Dismiss', 'మూసివేయండి') }}</button></div> }
    @if (failed()) { <pj-error-state [te]="te()" [heading]="L('We could not open this application', 'ఈ దరఖాస్తు తెరవలేకపోయాం')" (retry)="load()" /> }
    @else if (c(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ te() ? x.titleTe : x.title }}</h1>
          <p>{{ te() ? x.kindTextTe : x.kindText }}@if (x.wardNumber) {, {{ L('ward', 'వార్డు') }} {{ x.wardNumber }}} <span class="pj-mono">{{ x.caseNo }}</span></p></div>
        <div class="tpl-case-now"><pj-tag [tone]="tag().tone">{{ tag().text }}</pj-tag>@if (dueLine()) { <span [class.uch-bad]="x.daysLate > 0 && x.waitsFor !== 'PERSON'">{{ dueLine() }}</span> }</div>
        @if (x.steps.length > 1) {
          <ol class="tpl-steps" [attr.aria-label]="stepLine()">@for (s of x.steps; track s.code) { <li [class.done]="s.done" [class.now]="s.now" [attr.aria-current]="s.now ? 'step' : null"><span>{{ te() ? s.labelTe : s.label }}</span></li> }</ol>
        }
      </header>
      @if (x.ask) { <div class="ptx-alert warn" role="status"><div><b>{{ L('The office asks:', 'కార్యాలయం అడుగుతోంది:') }}</b> {{ x.ask }}</div></div> }
      <div class="tpl-case">
        <div class="uch-side tpl-case-about">
          @if (own().length) {
            <section class="uch-card" aria-labelledby="tc-checks"><h2 id="tc-checks">{{ L('Checks', 'పరిశీలనలు') }}</h2>
              <ul class="tpl-lines">@for (k of own(); track $index) { <li [class]="k.state"><app-icon [name]="icon[k.state]" [size]="18"></app-icon><span><b>{{ (te() && k.whatTe) || k.what }}</b> {{ (te() && k.textTe) || k.text }}@if (k.source) { <small>{{ k.source }}</small> }</span></li> }</ul></section>
          }
          <section class="uch-card" aria-labelledby="tc-asked"><h2 id="tc-asked">{{ enforce() ? L('About the case', 'కేసు వివరాలు') : L('What was asked', 'అడిగినది') }}</h2>
            <pj-summary-list [rows]="who()" />
            @for (s of x.sections; track s.title) { @if (rowsOf(s).length) { <h3>{{ (te() && s.titleTe) || s.title }}</h3><pj-summary-list [rows]="rowsOf(s)" /> } }
            @if (x.papers.length) { <h3>{{ L('Papers', 'పత్రాలు') }}</h3><app-uch-papers [papers]="x.papers" /> }</section>
          @if (x.money.lines.length || x.money.receipts.length) {
            <section class="uch-card" aria-labelledby="tc-fee"><h2 id="tc-fee">{{ L('Money', 'చెల్లింపులు') }}</h2>
              <ul class="uch-lines">@for (m of x.money.lines; track m.component) { <li><div>{{ te() ? m.textTe : m.text }}</div><span>{{ num(m.amount) < 0 ? '– ' + rupees(-num(m.amount)) : rupees(m.amount) }}</span></li> }
                <li class="total"><div><b>{{ num(x.money.due) ? L('To pay', 'చెల్లించాలి') : L('Paid', 'చెల్లించారు') }}</b></div><span><b>{{ rupees(num(x.money.due) ? x.money.due : x.money.paid) }}</b></span></li></ul>
              @for (r of x.money.receipts; track r.receiptNo) { <button type="button" class="pj-link tpl-receipt" (click)="tools.paper('receipt', r.receiptNo)"><app-icon name="ri-bill-line" [size]="16"></app-icon> {{ r.receiptNo }}, {{ date(r.date, lang()) }}, {{ rupees(r.amount) }}@if (r.status !== 'VALID') { ({{ L('undone', 'రద్దయింది') }}) }</button> }
              @if (num(x.money.due) > 0 && may('payment.collect')) { <button type="button" class="pj-btn pj-btn-main" (click)="tools.pay(x.caseNo)">Take the payment</button> }
              @if (num(x.money.due) > 0 && may('adjust.ask')) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(adjust('WRITE_OFF', x.caseNo, x.money.due))">Ask for a write-off</button> }</section>
          }
        </div>
        <div class="tpl-case-map">
          @if (place() || marks().length) { <app-tpl-map [plot]="place()" [marked]="marks()" [lit]="lit()" [shapes]="x.map.shapes" [browse]="!citizen() || !x.map.shapes" [te]="te()" [label]="L('Map of ', 'మ్యాప్: ') + x.title" height="min(58vh, 520px)" (chosen)="lit.set($event)" /> }
          @if (x.notice || x.works || x.plots?.length) { <app-tpl-case-land [x]="x" [te]="te()" [lit]="lit()" [mayAnswer]="may('plans.manage')" (show)="lit.set($event)" (answer)="asking.set(reply($event))" /> }
          <app-tpl-notices [x]="x" [te]="te()" (paper)="tools.paper('notice', $event)" />
          @if (x.answer; as a) {
            <section class="uch-card">@if (enforce()) { <details class="tpl-more"><summary>What the plan allows here</summary><app-tpl-answer [answer]="a" [te]="te()" /></details> } @else { @if (planChecked()) { <p class="ptx-muted tpl-when">{{ L('Checked against the plan on', 'ప్రణాళికతో పరిశీలించిన తేదీ:') }} {{ planChecked() }}</p> }<app-tpl-answer [answer]="a" [te]="te()" /> }</section>
          }
          @for (v of x.visits; track v.visitNo) {
            <section class="uch-card tpl-visit"><div class="uch-block-head"><h3>{{ te() ? v.purposeTextTe : v.purposeText }}, {{ date(v.doneAt || v.plannedOn, lang()) }}</h3><pj-tag [tone]="v.state === 'DONE' ? 'done' : v.state === 'PLANNED' ? 'pending' : 'neutral'">{{ v.state === 'DONE' ? L('Done', 'పూర్తయింది') : v.state === 'PLANNED' ? L('Planned', 'నిర్ణయించారు') : L('Called off', 'రద్దు') }}</pj-tag></div>
              @if (v.note) { <p>{{ v.note }}</p> } @if (v.doneBy) { <p class="ptx-muted">{{ v.doneBy }}@if (v.awayM != null) {, {{ v.awayM }} m from the place on the map}</p> }
              @if (v.photos.length) { <div class="tpl-photos">@for (p of v.photos; track p) { <app-uch-photo [ref]="p" [alt]="'Photo from the visit on ' + date(v.doneAt || v.plannedOn)" /> }</div> }</section>
          }
        </div>
        <div class="uch-side tpl-case-do">
          <section class="uch-card" [class.tpl-do]="x.actions.length" aria-labelledby="tc-do"><h2 id="tc-do">{{ x.actions.length ? (citizen() ? L('Your next step', 'మీ తదుపరి చర్య') : 'Your decision') : L('Where it stands', 'ప్రస్తుత స్థితి') }}</h2>
            @if (citizen() && num(x.money.due) > 0) { <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('pay/' + x.caseNo)">{{ L('Pay', 'చెల్లించండి') }} {{ rupees(x.money.due) }}</button> }
            @for (a of x.actions; track a.code) {
              <div class="tpl-act"><button type="button" class="pj-btn" [class.pj-btn-main]="a.tone === 'main'" [class.pj-btn-secondary]="a.tone === 'plain'" [class.pj-btn-danger]="a.tone === 'danger'" [disabled]="!!a.locked" [attr.aria-describedby]="a.locked ? 'lock-' + a.code : null" (click)="step(a)">{{ (te() && a.labelTe) || a.label }}</button>
                @if (a.locked) { <small [id]="'lock-' + a.code"><app-icon name="ri-lock-line" [size]="14"></app-icon> {{ a.locked }}</small> }</div>
            } @empty { @if (visitDue(); as v) { <p>Look at the site on {{ date(v.plannedOn) }} and report it from there.</p><button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('visits')">Go to site visits</button> } @else { <p>{{ waiting() }}</p> } }
            @if (x.hasPaper) { <button type="button" class="pj-btn pj-btn-secondary" (click)="tools.paper('document', x.caseNo)"><app-icon name="ri-printer-line" [size]="18"></app-icon> {{ L('See the paper to print', 'ప్రింట్ చేయాల్సిన పత్రం') }}</button> }
            @if (x.decisionNote) { <p class="uch-why">{{ x.decisionNote }}</p> }
          </section>
          <section class="uch-card" aria-labelledby="tc-hist"><h2 id="tc-hist">{{ L('What happened', 'జరిగినవి') }}</h2><app-uch-history [rows]="story()" [lang]="lang()" /></section>
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="120px" /><pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class TplCaseComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly no = input.required<string>();
  readonly navigate = output<string>();
  /** What kind of work it is, so the menu can show where one is. */
  readonly opened = output<string>();
  readonly api = inject(TplService);
  private i18n = inject(PtxI18nService);
  readonly tools = viewChild.required(TplToolsComponent);
  readonly c = signal<TplCase | null>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly icon = CHECK_ICON;
  readonly rupees = rupees;
  readonly num = (v: any) => num(v) || 0;
  readonly date = dateText;
  readonly adjust = adjustAsk;
  readonly reply = answerAsk;
  /** The plot pointed out on the map. */
  readonly lit = signal('');
  readonly citizen = computed(() => can(this.o(), 'portal.use') && !can(this.o(), 'cases.view'));
  readonly enforce = computed(() => this.c()?.group === 'ENFORCE');
  /** The list it came from. */
  readonly back = computed(() => (this.citizen() ? { go: 'mine', text: this.L('My applications', 'నా దరఖాస్తులు') } : this.enforce() ? { go: 'violations', text: 'All cases' } : { go: 'applications', text: 'All applications' }));
  readonly te = computed(() => this.citizen() && this.i18n.lang() === 'te');
  readonly lang = computed<'en' | 'te'>(() => (this.te() ? 'te' : 'en'));
  readonly story = computed(() => (this.c()?.history || []).map((e) => (this.te() ? { ...e, text: e.textTe } : e)));
  readonly tag = computed(() => caseTag(this.c()!, this.te()));
  readonly own = computed(() => this.c()!.checks);
  /** Plots of a layout, land to give up and the like, which each kind sends under its own name. */
  readonly marks = computed(() => this.c()?.marked || []);
  /** The land, or only the point when it was never drawn: a hoarding, a tower, a property without a surveyed shape. */
  readonly place = computed<ShapeGeometry | null>(() => { const m = this.c()!.map; return m.plot || (m.point ? { type: 'Point', coordinates: m.point } : null); });
  /** The visit this case waits for, for whoever goes on visits. */
  readonly visitDue = computed(() => (can(this.o(), 'visits.do') && this.c()!.waitsFor === 'FIELD' && this.c()!.visits.find((v) => v.state === 'PLANNED')) || null);
  readonly planChecked = computed(() => (this.c()?.checkedAt ? dateText(this.c()!.checkedAt!, this.lang()) : ''));

  readonly who = computed<PjSummaryRow[]>(() => {
    const x = this.c()!, out: PjSummaryRow[] = [], add = (label: string, value: any, mono = false) => value && out.push({ label, value: String(value), mono });
    add(this.enforce() ? this.L('Owner', 'యజమాని') : this.L('Applicant', 'దరఖాస్తుదారు'), [x.person, x.firm].filter(Boolean).join(', '));
    add(this.L('Mobile', 'మొబైల్'), x.mobile);
    add(this.L('Address', 'చిరునామా'), x.address);
    add(this.L('Property', 'ఆస్తి సంఖ్య'), x.upin, true);
    add(this.L('Survey number', 'సర్వే సంఖ్య'), x.surveyNo);
    add(this.enforce() ? this.L('Found on', 'కనుగొన్న తేదీ') : this.L('Sent on', 'పంపిన తేదీ'), dateText(x.openedOn, this.lang()));
    return out;
  });
  readonly stepLine = computed(() => {
    const s = this.c()!.steps, i = s.findIndex((x) => x.now);
    return i < 0 ? this.L('Steps', 'దశలు') : this.L(`Step ${i + 1} of ${s.length}: ${s[i].label}`, `${s.length}లో ${i + 1}వ దశ: ${s[i].labelTe}`);
  });
  readonly dueLine = computed(() => {
    const x = this.c()!;
    if (x.closedOn || !x.dueOn) return x.closedOn ? this.L(`Finished ${dateText(x.closedOn)}`, `ముగిసింది ${dateText(x.closedOn, 'te')}`) : '';
    const days = x.daysLate;
    if (days > 0) return this.L(`${days} ${days === 1 ? 'day' : 'days'} late`, `${days} రోజుల ఆలస్యం`);
    return this.L(`${x.waitsFor === 'PERSON' ? 'To do by' : 'Due'} ${dateText(x.dueOn)}`, `గడువు ${dateText(x.dueOn, 'te')}`);
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<TplCase>(`/cases/${encodeURIComponent(this.no())}`).subscribe({ next: (x) => { this.c.set(x); this.opened.emit(x.group); }, error: () => this.failed.set(!this.c()) });
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  may(...keys: string[]): boolean {
    return can(this.o(), ...keys);
  }

  /** A detail already said at the top of the card is not said again. */
  rowsOf(s: TplCase['sections'][number]): PjSummaryRow[] {
    const said = new Set(this.who().map((w) => w.value));
    return s.rows.filter((r) => r.value != null && r.value !== '' && !(said.has(String(r.value)) && String(r.value).length > 3)).map((r) => ({ label: (this.te() && r.labelTe) || r.label, value: String(r.value) }));
  }

  waiting(): string {
    const x = this.c()!;
    if (x.waitsFor === 'NONE') return this.L('Nothing more to do.', 'ఇంకేమీ చేయాల్సిన పని లేదు.');
    if (this.citizen()) return x.waitsFor === 'PERSON' ? this.L('It waits for you.', 'మీ కోసం వేచి ఉంది.') : this.L('The office is working on it. You will get a message when it moves.', 'కార్యాలయం పరిశీలిస్తోంది. మార్పు ఉంటే మీకు సందేశం వస్తుంది.');
    return `Waiting for ${x.waitsText}.`;
  }

  step(a: TplAction): void {
    this.asking.set(stepAsk(this.no(), a, this.te()));
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }
}
