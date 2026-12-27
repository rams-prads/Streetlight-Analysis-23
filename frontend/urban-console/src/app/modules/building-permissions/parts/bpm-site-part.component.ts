import { Component, computed, input, output } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { moneyExact } from '../../../shared/format/pj-format';
import { Ask } from '../../../shared/register';
import { PJ_UI, PjTone } from '../../../shared/ui';
import { BpmApplication, dayText, sqm } from '../bpm-utils';
import { BpmStageNotice, BpmTreeCase, BpmVisit, CHANGE_KIND, FACT_LOOK, TREE_WHAT, awayText, changeLines, changeState, m3, partText, rainState, treeState } from '../bpm-site';
import { recordsAsk } from '../bpm-site-steps';
import { BpmRainMeterComponent } from './bpm-rain-meter.component';

const PURPOSE: Record<string, string> = { SITE: 'Before the permit', COMMENCE: 'Start of work', STAGE: 'Stage of the works', FINISHED: 'Finished building', RAIN: 'Rainwater structure', TREES: 'Trees' };

/** What is known of the site: the land records, the owner's undertakings, visits, stages, changes, rainwater, trees, waste, RERA and what was promised green. */
@Component({
  selector: 'app-bpm-site-part',
  standalone: true,
  imports: [...PJ_UI, IconComponent, BpmRainMeterComponent],
  template: `
    @let x = a();
    @let s = x.site!;
    @if (s.facts.length) {
      <section class="fnc-block" aria-labelledby="bs-facts">
        <div class="fnc-block-head"><h3 id="bs-facts" class="fnc-block-title">What the records say</h3><span class="fnc-count" [class.ok]="sure() === s.facts.length">{{ sure() }} of {{ s.facts.length }} confirmed</span></div>
        <ul class="bpm-nocs">@for (f of s.facts; track f.code) { <li [class]="look[f.state][0]"><app-icon [name]="look[f.state][1]" [size]="20"></app-icon><span><strong>{{ f.text }}</strong><small>{{ f.source }}</small></span><span class="bpm-noc-state">{{ look[f.state][2] }}</span></li> }</ul>
        @if (staff() && early()) { <button type="button" class="pj-link" (click)="ask.emit(records(x))">Look the records up again</button> }
      </section>
    }
    @if (s.undertaking; as u) {
      <section class="fnc-block" aria-labelledby="bs-sign">
        <div class="fnc-block-head"><h3 id="bs-sign" class="fnc-block-title">Undertakings of the owner</h3><pj-tag [tone]="u.signedAt ? 'done' : 'pending'">{{ u.signedAt ? 'Signed' : 'Not signed yet' }}</pj-tag></div>
        <ul class="bpm-list">@for (i of u.items; track i.code) { <li>{{ i.en }}</li> }</ul>
        @if (u.signedAt) { <p class="bpm-small">{{ u.signedBy }}, {{ day(u.signedAt) }}, {{ u.how === 'PAPER' ? 'on paper at the office' : 'with a code sent to the phone' }}. Seal <span class="pj-mono">{{ u.seal }}</span></p> }
      </section>
    }
    @if (s.stageNotices.length) {
      <section class="fnc-block" aria-labelledby="bs-stage">
        <h3 id="bs-stage" class="fnc-block-title">Certificates of the works</h3>
        <ul class="bpm-list">@for (n of s.stageNotices; track n.id) {
          <li><div class="bpm-line"><strong>{{ n.en }}</strong><pj-tag [tone]="stage(n)[1]">{{ stage(n)[0] }}</pj-tag></div>
            <small>{{ n.signedBy }}, <span class="pj-mono">{{ n.licenceNo }}</span>, {{ day(n.givenAt) }}@if (n.measuredSqm) {, {{ size(n.measuredSqm) }}}</small>
            @if (n.certificateNo) { <small>Certificate <span class="pj-mono">{{ n.certificateNo }}</span></small> }
            @if (n.state === 'WAITING' && n.why) { <small>Inspected because: {{ n.why.charAt(0).toLowerCase() + n.why.slice(1) }}</small> }
            @if (n.thirdName) { <small>{{ n.state === 'WAITING' ? 'Given to' : 'Inspected by' }} {{ n.thirdName }}</small> }</li>
        }</ul>
      </section>
    }
    @if (s.visits.length) {
      <section class="fnc-block" aria-labelledby="bs-visits">
        <h3 id="bs-visits" class="fnc-block-title">Visits to the site</h3>
        <ul class="bpm-list">@for (v of s.visits.slice().reverse(); track v.id) {
          <li><div class="bpm-line"><strong>{{ purpose(v) }}</strong><span class="bpm-away" [class.far]="v.facts?.far">{{ away(v.awayM) }}</span></div>
            <small>{{ v.person }}, {{ day(v.at) }}</small>@if (seen(v); as t) { <small>{{ t }}</small> }
            @if (v.photos.length) { <div class="bpm-files">@for (p of v.photos; track p; let n = $index) { <button type="button" class="pj-link" (click)="file.emit(p)">Photo {{ n + 1 }}</button> }</div> }</li>
        }</ul>
      </section>
    }
    @for (c of s.changes.slice().reverse(); track c.changeNo) {
      <section class="fnc-block" [attr.aria-labelledby]="'bs-' + c.changeNo">
        <div class="fnc-block-head"><h3 [id]="'bs-' + c.changeNo" class="fnc-block-title">{{ kind[c.kind] }}</h3><pj-tag [tone]="c.late ? 'problem' : change(c.state)[1]">{{ c.late ? 'Late' : change(c.state)[0] }}</pj-tag></div>
        <table class="pj-table bpm-measured"><caption class="pj-sr-only">What changes</caption><thead><tr><th scope="col">{{ c.changeNo }}</th><th scope="col" class="pj-num">Was</th><th scope="col" class="pj-num">Becomes</th></tr></thead>
          <tbody>@for (l of lines(c); track l.label) { <tr><td>{{ l.label }}</td><td class="pj-num">{{ l.was }}</td><td class="pj-num"><b>{{ l.now }}</b></td></tr> }</tbody></table>
        @if (c.wants.reason) { <p class="bpm-said">{{ c.wants.reason }}</p> }
        <dl class="bpm-facts"><div><dt>Fee</dt><dd>{{ money(c.fee) }}{{ c.paidAt ? ', paid ' + day(c.paidAt) + ', receipt ' + c.receiptNo : +c.fee ? ', not paid yet' : '' }}</dd></div>
          @if (c.state === 'OFFICE') { <div><dt>Decided by</dt><dd [class.bpm-late]="c.late">{{ day(c.dueAt) }}</dd></div> }
          @if (c.nocs.length) { <div><dt>Asked again</dt><dd>{{ nocs(c.nocs) }}</dd></div> }
          @if (c.decidedAt) { <div><dt>Decided</dt><dd>{{ c.decidedBy }}, {{ day(c.decidedAt) }}@if (c.remark) {: {{ c.remark }}}</dd></div> }</dl>
        @if (c.papers.length) { <div class="bpm-files">@for (p of c.papers; track p.file; let n = $index) { <button type="button" class="pj-link" (click)="file.emit(p.file)">{{ p.en || 'Paper ' + (n + 1) }}</button> }</div> }
      </section>
    }
    @if (s.rain.needed) {
      @let r = s.rain;
      <section class="fnc-block" aria-labelledby="bs-rain">
        <div class="fnc-block-head"><h3 id="bs-rain" class="fnc-block-title">Rainwater harvesting</h3><pj-tag [tone]="rain(r)[1]">{{ rain(r)[0] }}</pj-tag></div>
        <app-bpm-rain-meter [holds]="r.holdsM3 || 0" [needs]="r.needM3" />
        <dl class="bpm-facts">
          @for (p of r.parts || []; track $index) { <div><dt>{{ $first ? 'Design' : '' }}</dt><dd>{{ part(p) }}</dd></div> }
          @if (r.engineerName) { <div><dt>Certified by</dt><dd>{{ r.engineerName }}, <span class="pj-mono">{{ r.engineerLicence }}</span></dd></div> }
          <div><dt>Goes into the ground</dt><dd>{{ cubic(r.rechargeM3) }} a year</dd></div>
          @if (r.state === 'ASKED') { <div><dt>Inspection due</dt><dd [class.bpm-late]="r.late">{{ day(r.dueAt) }}</dd></div> }
          @if (r.certificateNo) { <div><dt>Certificate</dt><dd><span class="pj-mono">{{ r.certificateNo }}</span>, good until {{ day(r.validTo) }}</dd></div> }
        </dl>
        @if (r.short) { <p class="bpm-block-note"><app-icon name="ri-error-warning-line" [size]="18"></app-icon> {{ r.short }}</p> }
        @if (r.remark && r.state !== 'CERTIFIED') { <p class="bpm-block-note"><app-icon name="ri-tools-line" [size]="18"></app-icon> {{ r.remark }}</p> }
        @if (r.photos?.length) { <div class="bpm-files">@for (p of r.photos; track p; let n = $index) { <button type="button" class="pj-link" (click)="file.emit(p)">Photo {{ n + 1 }}</button> }</div> }
      </section>
    }
    @for (t of s.trees.slice().reverse(); track t.caseNo) {
      <section class="fnc-block" [attr.aria-labelledby]="'bs-' + t.caseNo">
        <div class="fnc-block-head"><h3 [id]="'bs-' + t.caseNo" class="fnc-block-title">Trees on the plot</h3><pj-tag [tone]="tree(t.state)[1]">{{ tree(t.state)[0] }}</pj-tag></div>
        <ul class="bpm-trees">@for (k of t.trees; track $index) { <li [class.go]="k.what !== 'KEEP'"><app-icon [name]="k.what === 'KEEP' ? 'ri-plant-fill' : k.what === 'SHIFT' ? 'ri-arrow-left-right-line' : 'ri-scissors-cut-line'" [size]="18"></app-icon><span>{{ k.species }}<small>{{ k.girthCm }} cm round the trunk</small></span><b>{{ what[k.what] }}</b></li> }</ul>
        @if (t.reason) { <p class="bpm-said">{{ t.reason }}</p> }
        <dl class="bpm-facts">
          @if (t.toPlant) { <div><dt>In their place</dt><dd>{{ t.toPlant }} new {{ t.toPlant === 1 ? 'tree' : 'trees' }}{{ planted(t) }}</dd></div><div><dt>Deposit</dt><dd>{{ money(t.deposit) }}{{ t.paidAt ? ', paid ' + day(t.paidAt) : '' }}</dd></div> }
          @if (t.leaveNo) { <div><dt>Leave</dt><dd><span class="pj-mono">{{ t.leaveNo }}</span>, until {{ day(t.leaveUntil) }}</dd></div> }
          @if (t.decidedAt && t.remark) { <div><dt>Decided</dt><dd>{{ t.decidedBy }}: {{ t.remark }}</dd></div> }
          @if (t.closedAt) { <div><dt>Closed</dt><dd>{{ day(t.closedAt) }}@if (t.alive != null) {, {{ t.alive }} grow}</dd></div> }
        </dl>
        @if (t.photos.length) { <div class="bpm-files">@for (p of t.photos; track p; let n = $index) { <button type="button" class="pj-link" (click)="file.emit(p)">Photo {{ n + 1 }}</button> }</div> }
      </section>
    }
    @if (s.waste; as w) {
      <section class="fnc-block" aria-labelledby="bs-waste">
        <div class="fnc-block-head"><h3 id="bs-waste" class="fnc-block-title">Building waste</h3><pj-tag [tone]="w.sent ? 'done' : 'pending'">{{ w.sent ? 'Plan is in' : 'Plan to send' }}</pj-tag></div>
        <dl class="bpm-facts">
          <div><dt>Expected</dt><dd>{{ (w.tonnes ?? w.expectedT).toLocaleString('en-IN') }} tonnes{{ w.reusePct ? ', ' + w.reusePct + '% used again on the site' : '' }}</dd></div>
          @if (w.sent) { <div><dt>Kept</dt><dd>{{ w.kept }}</dd></div><div><dt>Goes to</dt><dd>{{ w.goesTo }}, with {{ w.carrier }}</dd></div> }
        </dl>
      </section>
    }
    @if (s.rera; as r) {
      <section class="fnc-block" aria-labelledby="bs-rera">
        <div class="fnc-block-head"><h3 id="bs-rera" class="fnc-block-title">Registration with RERA</h3><pj-tag [tone]="r.no ? 'done' : 'pending'">{{ r.no ? 'Registered' : r.sentAt ? 'Number to come' : 'Needed' }}</pj-tag></div>
        <dl class="bpm-facts"><div><dt>Why</dt><dd>For sale: {{ r.why }}</dd></div>
          <div><dt>{{ r.authority }}</dt><dd>{{ r.sentAt ? 'Has the permit since ' + day(r.sentAt) + ', as ' + r.ack : 'Gets the permit as soon as it is given' }}</dd></div>
          @if (r.no) { <div><dt>Number</dt><dd><span class="pj-mono">{{ r.no }}</span>, {{ day(r.on) }}</dd></div> }</dl>
      </section>
    }
    @if (s.green; as g) {
      <section class="fnc-block" aria-labelledby="bs-green">
        <h3 id="bs-green" class="fnc-block-title">Green building</h3>
        <ul class="bpm-list">@for (f of g.features; track f.code) { <li [class.bpm-gone]="f.dropped">{{ f.en }}@if (f.dropped) { <small>Not built</small> }</li> }</ul>
        <p class="bpm-small">{{ g.way === 'REBATE' ? 'Promised for a lower permit fee.' : 'Promised for more floor area.' }} Looked at when the building is finished.@if (+g.owed) { <b class="bpm-late">{{ money(g.owed) }} to pay back.</b> }</p>
      </section>
    }
  `,
  styles: `:host { display: contents; }`,
})
export class BpmSitePartComponent {
  readonly a = input.required<BpmApplication>();
  readonly staff = input(false);
  readonly ask = output<Ask>();
  /** A photo or a paper to open. */
  readonly file = output<string>();
  readonly look = FACT_LOOK;
  readonly kind = CHANGE_KIND;
  readonly what = TREE_WHAT;
  readonly day = dayText;
  readonly size = sqm;
  readonly money = moneyExact;
  readonly cubic = m3;
  readonly away = awayText;
  readonly part = partText;
  readonly rain = rainState;
  readonly change = changeState;
  readonly tree = treeState;
  readonly records = recordsAsk;
  readonly sure = computed(() => this.a().site!.facts.filter((f) => f.state === 'YES').length);
  readonly early = computed(() => ['FEE_DUE', 'SCRUTINY', 'INSPECTION'].includes(this.a().status));
  readonly lines = (c: Parameters<typeof changeLines>[0]) => changeLines(c, dayText);

  stage(n: BpmStageNotice): [string, PjTone] {
    return n.state === 'WAITING' ? (n.late ? ['Inspection late', 'problem'] : [`Inspect by ${dayText(n.dueAt)}`, 'pending']) : n.certificateNo ? ['Certified', 'done'] : ['More than the plan', 'problem'];
  }

  purpose(v: BpmVisit): string {
    return PURPOSE[v.purpose] || v.purpose;
  }

  /** What the visit found, in a line. */
  seen(v: BpmVisit): string {
    const f = v.facts || {}, out: string[] = [];
    if (f.roadWidthM) out.push(`road ${f.roadWidthM} m`);
    if (f.boundaryOk != null) out.push(f.boundaryOk ? 'boundary as on the plan' : 'boundary not as on the plan');
    if (f.trees) out.push(f.trees === 1 ? '1 tree' : `${f.trees} trees`);
    if (f.structures) out.push(f.structures);
    if (f.measuredSqm) out.push(`${sqm(f.measuredSqm)} measured`);
    if (f.builtUpSqm) out.push(`${sqm(f.builtUpSqm)} built, ${f.heightM} m high`);
    if (f.breaks?.length) out.push(`with this road the plan breaks: ${f.breaks.join(', ').toLowerCase()}`);
    const t = out.join(', ');
    return t.charAt(0).toUpperCase() + t.slice(1);
  }

  nocs(l: { en: string; state: string }[]): string {
    return l.map((n) => `${n.en} (${n.state === 'RECEIVED' || n.state === 'DEEMED' ? 'in' : n.state === 'REFUSED' ? 'refused' : 'waiting'})`).join(', ');
  }

  planted(t: BpmTreeCase): string {
    const n = t.planted.reduce((s, p) => s + p.count, 0);
    return n ? `, ${n} planted ${dayText(t.plantedAt)}: ${t.planted.map((p) => `${p.species}, ${p.where}`).join('; ')}` : '';
  }
}
