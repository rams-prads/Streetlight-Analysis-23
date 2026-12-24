import { Component, computed, input, output } from '@angular/core';
import { TplCase, TplObjectionRow, TplPiece, TplWork } from '../../../core/models/tpl.model';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { PJ_UI, PjTone } from '../../../shared/ui';
import { sqMetres } from '../tpl-utils';

const WORK: Record<TplWork['state'], { tone: PjTone; en: string; te: string }> = {
  WAITING: { tone: 'neutral', en: 'Not done yet', te: 'ఇంకా కాలేదు' }, TO_CHECK: { tone: 'pending', en: 'To be checked', te: 'తనిఖీ చేయాలి' }, PASSED: { tone: 'done', en: 'Passed', te: 'ఆమోదించారు' }, FAILED: { tone: 'problem', en: 'Not as approved', te: 'ఆమోదం ప్రకారం లేదు' },
};
const SAID: Record<TplObjectionRow['state'], { tone: PjTone; en: string; te: string }> = { OPEN: { tone: 'pending', en: 'To answer', te: 'జవాబు రావాలి' }, ACCEPTED: { tone: 'done', en: 'Accepted', te: 'అంగీకరించారు' }, REJECTED: { tone: 'neutral', en: 'Not accepted', te: 'అంగీకరించలేదు' } };

/** The land side of an application: its public notice and what people said, the works that free the plots, and the plots themselves. */
@Component({
  selector: 'app-tpl-case-land',
  standalone: true,
  imports: [...PJ_UI, IconComponent],
  template: `
    @if (x().notice; as n) {
      <section class="uch-card" aria-labelledby="tl-notice">
        <div class="uch-block-head"><h2 id="tl-notice">{{ L('Public notice', 'బహిరంగ ప్రకటన') }}</h2><pj-tag [tone]="n.open ? 'pending' : 'neutral'">{{ n.open ? L('Open for objections until', 'అభ్యంతరాల గడువు') : L('Objections closed on', 'గడువు ముగిసింది') }} {{ date(n.until, lang()) }}</pj-tag></div>
        <p>{{ n.text }}</p>
        <ul class="uch-lines">@for (o of x().objections || []; track o.objectionNo) {
          <li><div><b>{{ o.person }}</b><small>{{ o.objectionNo }}, {{ date(o.createdAt, lang()) }}</small><p class="tpl-said">{{ o.text }}</p>@if (o.answer) { <p class="tpl-said answer">{{ L('Answer:', 'జవాబు:') }} {{ o.answer }}</p> }</div>
            <span class="tpl-said-do"><pj-tag [tone]="said[o.state].tone">{{ te() ? said[o.state].te : said[o.state].en }}</pj-tag>@if (o.state === 'OPEN' && mayAnswer()) { <button type="button" class="pj-btn pj-btn-secondary" (click)="answer.emit(o)">Answer</button> }</span></li>
        } @empty { <li class="ptx-muted">{{ L('Nobody has objected.', 'ఎవరూ అభ్యంతరం తెలపలేదు.') }}</li> }</ul>
      </section>
    }
    @if (x().works; as works) {
      <section class="uch-card" aria-labelledby="tl-works">
        <div class="uch-block-head"><h2 id="tl-works">{{ L('Works on the land', 'స్థలంలో పనులు') }}</h2><span class="ptx-muted">{{ passed(works) }}</span></div>
        <div class="tpl-bar" aria-hidden="true">@for (w of works; track w.code) { <i [class]="w.state" [style.flex-grow]="w.freesPercent"></i> }</div>
        <ul class="uch-lines">@for (w of works; track w.code) {
          <li><div><b>{{ (te() && w.nameTe) || w.name }}</b><small>{{ L('Frees ' + w.freesPercent + '% of the plots held', 'హామీ ప్లాట్లలో ' + w.freesPercent + '% విడుదల') }}@if (w.on) {. {{ date(w.on, lang()) }}}@if (w.left) {. {{ w.left }}}</small></div><pj-tag [tone]="work[w.state].tone">{{ te() ? work[w.state].te : work[w.state].en }}</pj-tag></li>
        }</ul>
      </section>
    }
    @if (plots().length) {
      <section class="uch-card" aria-labelledby="tl-plots">
        <div class="uch-block-head"><h2 id="tl-plots">{{ L('Plots', 'ప్లాట్లు') }}</h2><span class="ptx-muted">{{ line() }}</span></div>
        <ul class="tpl-plots">@for (p of plots(); track p.plotNo) {
          <li><button type="button" [class.held]="p.held" [attr.aria-pressed]="lit() === p.plotNo" [title]="about(p)" (click)="show.emit(lit() === p.plotNo ? '' : p.plotNo)"><b>{{ p.plotNo }}@if (p.held) { <app-icon name="ri-lock-line" [size]="14"></app-icon> }</b><span>{{ size(p.areaSqm) }}</span></button></li>
        }</ul>
        @if (picked(); as p) { <p class="tpl-when" role="status">{{ about(p) }}</p> }
        @if (others().length) { <ul class="uch-lines">@for (p of others(); track p.plotNo) { <li><div>{{ te() ? p.kindTextTe : p.kindText }}@if (p.deedNo) { <small>{{ L('Given to the city by deed', 'దస్తావేజు ద్వారా నగరానికి') }} {{ p.deedNo }}</small> }</div><span>{{ size(p.areaSqm) }}</span></li> }</ul> }
      </section>
    }
  `,
})
export class TplCaseLandComponent {
  readonly x = input.required<TplCase>();
  readonly te = input(false);
  /** The plot pointed out on the map. */
  readonly lit = input('');
  readonly mayAnswer = input(false);
  readonly show = output<string>();
  readonly answer = output<TplObjectionRow>();
  readonly lang = computed<'en' | 'te'>(() => (this.te() ? 'te' : 'en'));
  readonly work = WORK;
  readonly said = SAID;
  readonly date = dateText;
  readonly size = sqMetres;
  readonly plots = computed(() => (this.x().plots || []).filter((p) => p.kind === 'PLOT'));
  readonly others = computed(() => (this.x().plots || []).filter((p) => p.kind !== 'PLOT' && p.kind !== 'ROAD'));
  readonly picked = computed(() => this.plots().find((p) => p.plotNo === this.lit()) || null);
  readonly line = computed(() => {
    const all = this.plots(), held = all.filter((p) => p.held).length;
    return this.L(`${all.length}${held ? `, ${held} held as security` : ''}`, `${all.length}${held ? `, హామీగా ${held}` : ''}`);
  });

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  passed(works: TplWork[]): string {
    const n = works.filter((w) => w.state === 'PASSED').length;
    return this.L(`${n} of ${works.length} passed`, `${works.length}లో ${n} ఆమోదించారు`);
  }

  about(p: TplPiece): string {
    const state = p.held ? this.L('held by the city until the works are done; it cannot be sold yet', 'పనులు పూర్తయ్యే వరకు నగరం వద్ద హామీ; ఇప్పుడే అమ్మకూడదు') : p.releasedOn ? this.L(`released on ${dateText(p.releasedOn)}`, `${dateText(p.releasedOn, 'te')}న విడుదల`) : '';
    return [`${this.L('Plot', 'ప్లాటు')} ${p.plotNo}`, sqMetres(p.areaSqm), state, p.upin ? `${this.L('property', 'ఆస్తి')} ${p.upin}` : ''].filter(Boolean).join(', ');
  }
}
