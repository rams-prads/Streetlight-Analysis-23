import { Component, computed, input } from '@angular/core';
import { TplAnswer, TplSaid } from '../../../core/models/tpl.model';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { VERDICT, metres, sqMetres } from '../tpl-utils';

interface Line { label: string; value: string; note?: string }

/** What may be built on a piece of land: the answer in one sentence, the figures that follow from it, what to watch for, and why. */
@Component({
  selector: 'app-tpl-answer',
  standalone: true,
  imports: [IconComponent],
  template: `
    @let a = answer();
    <div [class]="'tpl-verdict ' + look().tone">
      <app-icon [name]="look().icon" [size]="28"></app-icon>
      <div><h2>{{ te() ? a.headlineTe : a.headline }}</h2><p>{{ place() }}</p></div>
    </div>
    @if (facts().length) { <dl class="tpl-facts">@for (f of facts(); track f.label) { <div><dt>{{ f.label }}</dt><dd>{{ f.value }}@if (f.note) { <small>{{ f.note }}</small> }</dd></div> }</dl> }
    @if (heed().length) {
      <section class="tpl-heed"><h3>{{ L('Keep in mind', 'గమనించండి') }}</h3>
        <ul>@for (c of heed(); track $index) { <li [class.bad]="c.state === 'fail'"><app-icon [name]="c.state === 'fail' ? 'ri-close-circle-line' : 'ri-error-warning-line'" [size]="18"></app-icon><span>{{ say(c) }}</span></li> }</ul></section>
    }
    @if (a.nocs.length) {
      <section class="tpl-heed"><h3>{{ L('Permissions needed from others', 'ఇతర శాఖల అనుమతులు') }}</h3>
        <ul>@for (n of a.nocs; track n.code) { <li><app-icon name="ri-file-shield-2-line" [size]="18"></app-icon><span>{{ n.name }}<small>{{ n.authority }}</small></span></li> }</ul></section>
    }
    @if (allowed().length) {
      <section class="tpl-heed"><h3>{{ L('What can stand here', 'ఇక్కడ ఏమి ఉండవచ్చు') }}</h3>
        <ul class="tpl-uses">@for (u of allowed(); track u.code) { <li [class.ask]="u.answer === 'ASK'"><app-icon [name]="u.answer === 'YES' ? 'ri-check-line' : 'ri-question-line'" [size]="16"></app-icon>{{ (te() && u.nameTe) || u.name }}</li> }</ul>
        @if (asks()) { <p class="ptx-muted">{{ L('A question mark means the planning officer must agree first.', 'ప్రశ్నార్థకం ఉన్నవాటికి ప్రణాళిక అధికారి అంగీకారం కావాలి.') }}</p> }</section>
    }
    <details class="tpl-why" [open]="openWhy()"><summary>{{ L('Why? Each rule and where it comes from', 'ఎందుకు? ప్రతి నియమం, దాని ఆధారం') }}</summary>
      <ul>@for (r of why(); track $index) { <li><span>{{ say(r) }}</span>@if (r.source) { <small>{{ r.source }}</small> }</li> }</ul>
      @if (a.rulesAreSample) { <p class="ptx-muted">{{ L('Some of these figures are samples until the city gives its own.', 'నగరం సొంత విలువలు ఇచ్చే వరకు కొన్ని సంఖ్యలు నమూనా మాత్రమే.') }}</p> }
    </details>
    @if (a.approximate) { <p class="tpl-rough"><app-icon name="ri-ruler-line" [size]="16"></app-icon> {{ L('The map is approximate here. A survey on the ground settles any doubt.', 'ఇక్కడ మ్యాప్ సుమారుగా ఉంది. సందేహం ఉంటే సర్వే తేలుస్తుంది.') }}</p> }
  `,
})
export class TplAnswerComponent {
  readonly answer = input.required<TplAnswer>();
  readonly te = input(false);
  readonly openWhy = input(false);
  readonly look = computed(() => VERDICT[this.answer().verdict]);

  readonly place = computed(() => {
    const p = this.answer().place, L = (en: string, te: string) => this.L(en, te);
    return [p.address || (p.upin ? `${L('Property', 'ఆస్తి')} ${p.upin}` : p.surveyNo ? `${L('Survey number', 'సర్వే సంఖ్య')} ${p.surveyNo}` : L('The place you chose', 'మీరు ఎంచుకున్న స్థలం')), p.wardNumber ? `${L('ward', 'వార్డు')} ${p.wardNumber}` : '', p.areaSqm ? `${p.approximate ? L('about ', 'సుమారు ') : ''}${sqMetres(p.areaSqm, this.te())}` : ''].filter(Boolean).join(', ');
  });

  readonly facts = computed<Line[]>(() => {
    const a = this.answer(), l = a.limits, out: Line[] = [], L = (en: string, te: string) => this.L(en, te);
    if (a.zone) out.push({ label: L('Zone', 'జోన్'), value: (this.te() && a.zone.nameTe) || a.zone.name, note: a.zones.length > 1 ? L('More than one zone here', 'ఇక్కడ ఒకటి కంటే ఎక్కువ జోన్లు') : undefined });
    if (a.road) out.push({ label: L('Road in front', 'ముందు రోడ్డు'), value: a.road.widthM ? `${a.road.approximate ? L('about ', 'సుమారు ') : ''}${metres(a.road.widthM, this.te())}` : L('Width not known', 'వెడల్పు తెలియదు'), note: a.road.name || undefined });
    if (l.maxHeightM) out.push({ label: L('Height up to', 'గరిష్ఠ ఎత్తు'), value: metres(l.maxHeightM, this.te()) });
    if (l.coverPercent) out.push({ label: L('Plot covered up to', 'నిర్మాణ విస్తీర్ణం'), value: `${l.coverPercent}%` });
    if (l.floorArea) out.push({ label: L('Floor area up to', 'అంతస్తుల విస్తీర్ణం'), value: `${l.floorArea} ${L('times the plot', 'రెట్లు')}` });
    const g = a.verdict === 'NO' ? null : l.gaps?.[0];
    if (g) out.push({ label: L('Gaps to leave', 'వదలాల్సిన ఖాళీ'), value: L(`${metres(g.front, this.te())} front, ${metres(g.back, this.te())} back, ${metres(g.side, this.te())} sides`, `ముందు ${metres(g.front, this.te())}, వెనుక ${metres(g.back, this.te())}, పక్కల ${metres(g.side, this.te())}`), note: l.gaps.length > 1 ? L(`For a building up to ${metres(g.upToM, this.te())}; more if it is higher`, `${metres(g.upToM, this.te())} ఎత్తు వరకు; ఎత్తు పెరిగితే ఎక్కువ`) : undefined });
    return out;
  });
  /** Reasons to refuse first, then what goes with a yes. */
  readonly heed = computed<TplSaid[]>(() => [...this.answer().reasons.filter((r) => r.state === 'fail' || r.state === 'warn'), ...this.answer().conditions]);
  readonly why = computed<TplSaid[]>(() => [...this.answer().reasons, ...this.answer().conditions]);
  readonly allowed = computed(() => this.answer().uses.filter((u) => u.answer !== 'NO').sort((a, b) => (a.answer === b.answer ? 0 : a.answer === 'YES' ? -1 : 1)));
  readonly asks = computed(() => this.allowed().some((u) => u.answer === 'ASK'));

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  say(x: TplSaid): string {
    return (this.te() && x.textTe) || x.text;
  }
}
