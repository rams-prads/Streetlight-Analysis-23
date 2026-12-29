import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import * as QRCode from 'qrcode';
import { FncService } from '../../../core/services/fnc.service';
import { KeycloakAuthService } from '../../../core/services/keycloak.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText, plural } from '../../../shared/format/pj-format';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { Ask, AskDialogComponent, fact } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { MiniMapComponent } from '../../../shared/ui/mini-map.component';
import { printArea } from '../../property-tax/ptx-utils';
import { FncInspectComponent, FncInspection } from '../dialogs/fnc-inspect.component';
import { FncAudit, FncBuilding, FncCase, FncFinding, FncNotice, FncVisit, FncVisitRow, auditTag, buildingNext, buildingTag, findingTag, foundBy, visitTag } from '../fnc-safety';
import { auditAsk, auditReportAsk, caseAsk, decideAuditAsk, fireAsk, fixedAsk, goneAsk, planVisitAsk, renewAsk, visitInspection } from '../fnc-steps';
import { FncSetup, GRADE_VAR, dateTimeText, errorText, gradeText, gradeTone } from '../fnc-utils';
import { FncCaseComponent, caseStep } from '../parts/fnc-case.component';
import { FncFilesComponent } from '../parts/fnc-files.component';
import { FncVisitComponent } from '../parts/fnc-visit.component';

const PURPOSE: Record<string, string> = { APPLICATION: 'For the application', PERIODIC: 'Regular visit', RECHECK: 'Looking again', AFTER_FIRE: 'After a fire' };
/** Where the code on a notice leads. */
export const noticeLink = (tenant: string, code: string) => `${location.origin}/public/unsafe-buildings?tenant=${encodeURIComponent(tenant)}&page=check&code=${encodeURIComponent(code)}`;

/** One building and everything about its fire safety: what comes first, what is missing, the action on it, and all that was seen, audited and burnt there. The owner sees the same page. */
@Component({
  selector: 'app-fnc-building',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, FncCaseComponent, FncFilesComponent, FncInspectComponent, FncVisitComponent, IconComponent, MiniMapComponent],
  template: `
    @if (problem() && !b()) { <pj-error-state [heading]="problem()" (retry)="load()" /> }
    @else if (paper(); as p) {
      <div class="pj-btn-row no-print"><button type="button" class="pj-btn pj-btn-tertiary" (click)="paper.set(null)"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> Back to the building</button><button type="button" class="pj-btn pj-btn-main" (click)="print()"><app-icon name="ri-printer-line" [size]="18"></app-icon> Print</button></div>
      <article class="fnc-cert ptx-print-area">
        <header class="fnc-cert-head"><span class="fnc-cert-seal"><app-icon name="ri-fire-line" [size]="30"></app-icon></span><div><p class="fnc-cert-org">{{ frame.cityName() }}, Fire Safety Cell</p><h1>{{ p.notice.en }}</h1><p class="fnc-cert-kind">{{ p.of.groundEn }}</p></div></header>
        <div class="fnc-cert-body"><div>
          <p class="fnc-cert-lead">{{ p.notice.text }}</p>
          <dl class="fnc-cert-facts"><div><dt>Notice number</dt><dd class="pj-mono">{{ p.notice.noticeNo }}</dd></div><div><dt>Building</dt><dd>{{ p.of.name }}<br />{{ p.of.address }}</dd></div><div><dt>To</dt><dd>{{ p.of.ownerName || 'The owner or occupier' }}</dd></div>
            <div><dt>Served on</dt><dd>{{ date(p.notice.servedOn) }}, {{ p.notice.servedEn.toLowerCase() }}</dd></div><div><dt>Act by</dt><dd><strong>{{ date(p.notice.until) }}</strong></dd></div></dl></div>
          <figure class="fnc-cert-qr">@if (qr()) { <img [src]="qr()" alt="QR code to check this notice" width="148" height="148" /> }<figcaption>Scan to check it is genuine<br /><span class="pj-mono">{{ p.notice.checkCode }}</span></figcaption></figure></div>
        <footer class="fnc-cert-foot"><div><span class="fnc-cert-sign">{{ p.notice.givenBy }}</span><span>Issuing officer</span></div><p>If the building is not made safe by this day, the next step of the law follows, up to closing and sealing it. You can answer this notice from your Fire NOC page or at the fire cell.</p></footer>
      </article>
    }
    @else if (b(); as x) {
      @let next = first();
      <div class="fnc-b-top">
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="navigate.emit(staff() ? 'buildings' : 'mine')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> {{ staff() ? 'All buildings' : 'My Fire NOCs' }}</button>
      </div>
      <header class="fnc-b-head"><div><h1>{{ x.name }}@if (x.part) { <span>{{ x.part }}</span> }</h1><p>{{ x.address }}{{ x.wardNo ? ', ward ' + x.wardNo : '' }}</p></div>
        <div class="fnc-b-tags"><pj-tag [tone]="tag(x).tone">{{ tag(x).text }}</pj-tag><pj-tag [tone]="gradeTone(x.grade)">{{ gradeText(x.grade) }} risk</pj-tag></div></header>
      @if (said()) { <div class="ptx-alert success" role="status">{{ said() }}</div> }
      @if (problem()) { <div class="ptx-alert error" role="alert">{{ problem() }}</div> }
      <div class="fnc-next fnc-b-next" [class]="'fnc-next fnc-b-next tone-' + next.tone">
        <div class="fnc-next-head"><span class="fnc-next-icon"><app-icon [name]="next.icon" [size]="26"></app-icon></span><div><h2>{{ next.title }}</h2><p>{{ next.text }}</p></div></div>
        @if (steps().length) { <div class="pj-btn-row">@for (s of steps(); track s.text) { <button type="button" class="pj-btn" [class.pj-btn-main]="$first" [class.pj-btn-secondary]="!$first" (click)="s.run ? s.run() : ask.set(s.ask!())">{{ s.text }}</button> }</div> }
      </div>
      <div class="fnc-b-grid">
        <div>
          @if (openCase(); as c) { <section class="ptx-home-panel fnc-panel"><app-fnc-case [item]="c" [setup]="setup()" [staff]="staff()" (ask)="ask.set($event)" (paper)="show(c, $event)" /></section> }
          <section class="ptx-home-panel fnc-panel" aria-labelledby="b-m"><div class="ptx-section-head"><h2 id="b-m">Missing safety measures</h2>@if (missing().length) { <span class="fnc-count">{{ missing().length }}</span> }</div>
            <ul class="fnc-rows">@for (f of missing(); track f.id) {
              <li><div class="fnc-line"><b>{{ f.en }}</b><pj-tag [tone]="findingTag(f).tone">{{ findingTag(f).text }}</pj-tag></div>
                @if (f.note) { <span>{{ f.note }}</span> }<small>Found by {{ foundBy(f.source) }} on {{ date(f.foundOn) }}</small><app-fnc-files [refs]="[f.photo]" />
                @if (f.fixedNote) { <p class="fnc-said"><b>{{ f.fixedBy }}, {{ date(f.fixedAt) }}:</b> {{ f.fixedNote }}</p><app-fnc-files [refs]="f.fixedPapers" what="Shows it is done" /> }
                @if (f.state === 'OPEN') { <button type="button" class="pj-btn pj-btn-secondary" (click)="ask.set(fixedAsk(f))">{{ staff() ? 'Record that it is put right' : 'It is put right' }}<span class="pj-sr-only">: {{ f.en }}</span></button> }</li>
            } @empty { <li class="none"><app-icon name="ri-shield-check-line" [size]="20"></app-icon> {{ x.visitedOn ? "Every measure on record is in place." : "Nobody has looked yet, so nothing is on record." }}</li> }</ul>
            @if (closed().length) { <details><summary>{{ plural(closed().length, 'measure') }} put right before</summary><ul class="fnc-rows">@for (f of closed(); track f.id) { <li><div class="fnc-line"><span>{{ f.en }}</span><small>{{ date(f.closedAt) }}</small></div></li> }</ul></details> }
          </section>
          <section class="ptx-home-panel fnc-panel" aria-labelledby="b-v"><h2 id="b-v">Visits</h2>
            <ul class="fnc-rows">@for (v of x.visits; track v.visitNo) {
              <li><div class="fnc-line"><b>{{ purpose[v.purpose] }}</b><pj-tag [tone]="visitTag(v).tone">{{ visitTag(v).text }}</pj-tag></div>
                <small>{{ v.at ? when(v.at) : 'Due ' + date(v.dueOn) }}{{ v.why && !v.at ? '. ' + v.why : '' }}{{ v.at ? (v.missing ? '. ' + v.missing + ' not in place' : '. Everything in place') : '' }}</small>
                <div class="pj-btn-row">
                  @if (staff() && (v.state === 'DUE' || v.state === 'RETURNED')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="record(v)">{{ v.purpose === 'APPLICATION' && v.appNo ? 'Open the application' : 'Record the visit' }}</button> }
                  @if (v.found.length) { <button type="button" class="pj-link" (click)="seen.set(v)">See what was found</button> }</div></li>
            } @empty { <li class="none">Nobody has visited yet.</li> }</ul></section>
          <section class="ptx-home-panel fnc-panel" aria-labelledby="b-a"><div class="ptx-section-head"><h2 id="b-a">Fire audits</h2>@if (x.auditDue) { <span class="ptx-muted" [class.fnc-late]="x.auditLate">{{ x.auditLate ? 'Was due' : 'Next by' }} {{ date(x.auditDue) }}</span> }</div>
            <ul class="fnc-rows">@for (a of x.audits; track a.auditNo) {
              <li><div class="fnc-line"><b>{{ a.auditor }}</b><pj-tag [tone]="auditTag(a).tone">{{ auditTag(a).text }}</pj-tag></div>
                <small>{{ a.visitedOn ? 'Audited on ' + date(a.visitedOn) : 'Report by ' + date(a.dueOn) }}</small>@if (a.summary) { <span>{{ a.summary }}</span> }
                @if (a.found.length) { <small>Not in place: {{ missed(a) }}</small> }<app-fnc-files [refs]="a.photos" what="Signed report" />
                @if (staff() && auditSteps(a).length) { <div class="pj-btn-row">@for (s of auditSteps(a); track s.text) { <button type="button" class="pj-btn pj-btn-secondary" (click)="ask.set(s.ask())">{{ s.text }}</button> }</div> }</li>
            } @empty { <li class="none">{{ x.auditDue ? 'No audit is on record.' : 'A building of this kind needs no audit.' }}</li> }</ul></section>
          @if (x.fires.length) { <section class="ptx-home-panel fnc-panel" aria-labelledby="b-f"><h2 id="b-f">Fires</h2><ul class="fnc-rows">@for (f of x.fires; track f.fireNo) {
            <li><div class="fnc-line"><b>{{ when(f.at) }}</b><span>{{ f.causeEn }}</span></div><span>{{ f.text }}</span><small>{{ f.minutesToReach != null ? 'Reached in ' + f.minutesToReach + ' min. ' : '' }}{{ f.nocThenEn }} on that day. {{ f.hurt || f.died ? f.hurt + ' hurt, ' + f.died + ' died' : 'Nobody was hurt' }}</small>@if (f.reviewText) { <p class="fnc-said"><b>Looked at afterwards:</b> {{ f.reviewText }}</p> }</li> }</ul></section> }
          @for (c of closedCases(); track c.caseNo) { <details class="ptx-home-panel fnc-panel"><summary>{{ c.groundEn }}, closed {{ date(c.closedAt) }}</summary><app-fnc-case [item]="c" [setup]="setup()" [staff]="staff()" (paper)="show(c, $event)" /></details> }
        </div>
        <div>
          @if (x.latitude != null) { <pj-mini-map class="fnc-b-map" [lat]="x.latitude" [lng]="x.longitude" [label]="'Map of where ' + x.name + ' stands'" /> }
          <section class="ptx-home-panel fnc-panel" aria-labelledby="b-r"><div class="ptx-section-head"><h2 id="b-r">Why {{ gradeText(x.grade).toLowerCase() }} risk</h2><b>{{ x.score }} points</b></div>
            <ul class="fnc-why">@for (r of x.reasons; track r.text) { <li><span>{{ r.text }}</span><span class="fnc-why-bar" aria-hidden="true"><i [style.width.%]="share(r.points)" [style.background]="gradeVar(x.grade)"></i></span><strong>{{ r.points > 0 ? '+' : '' }}{{ r.points }}</strong></li> }</ul></section>
          <section class="ptx-home-panel fnc-panel" aria-labelledby="b-x"><h2 id="b-x">The building</h2><pj-summary-list [rows]="facts()" />
            @if (x.appNo && staff()) { <button type="button" class="pj-link" (click)="navigate.emit('application/' + x.appNo)">Open its application</button> }</section>
          @if (x.history.length) { <section class="ptx-home-panel fnc-panel" aria-labelledby="b-h"><h2 id="b-h">What happened</h2><ol class="ptx-timeline fnc-timeline">@for (h of x.history.slice(0, all() ? undefined : 8); track $index) { <li><strong>{{ h.text }}</strong><div class="fnc-ev-when">{{ when(h.at) }}, {{ h.by }}</div></li> }</ol>
            @if (x.history.length > 8 && !all()) { <button type="button" class="pj-link" (click)="all.set(true)">Show all {{ x.history.length }}</button> }</section> }
        </div>
      </div>
      <pj-side-panel [open]="!!seen()" [heading]="seen() ? purpose[seen()!.purpose] : ''" (closed)="seen.set(null)">@if (seen(); as v) { <pj-tag pjPanelTag [tone]="visitTag(v).tone">{{ visitTag(v).text }}</pj-tag> } @if (seen(); as v) { <app-fnc-visit [visit]="v" /> }</pj-side-panel>
    } @else { <pj-skeleton shape="block" height="120px" /><pj-skeleton shape="block" height="360px" /> }
    @if (ask(); as k) { <pj-ask [ask]="k" [api]="fnc" (closed)="done($event)" /> }
    @if (going(); as g) { <app-fnc-inspect [about]="g" (closed)="inspected($event)" /> }
  `,
})
export class FncBuildingComponent implements OnInit {
  readonly no = input.required<string>();
  readonly setup = input<FncSetup | null>(null);
  readonly navigate = output<string>();
  readonly fnc = inject(FncService);
  readonly frame = inject(FrameContextService);
  private auth = inject(KeycloakAuthService);
  readonly b = signal<FncBuilding | null>(null);
  readonly problem = signal('');
  readonly said = signal('');
  readonly all = signal(false);
  readonly qr = signal('');
  readonly paper = signal<{ of: FncCase; notice: FncNotice } | null>(null);
  readonly seen = signal<FncVisit | null>(null);
  readonly ask = signal<Ask | null>(null);
  readonly going = signal<FncInspection | null>(null);
  readonly purpose = PURPOSE;
  readonly date = dateText;
  readonly when = dateTimeText;
  readonly plural = plural;
  readonly tag = buildingTag;
  readonly visitTag = visitTag;
  readonly auditTag = auditTag;
  readonly findingTag = findingTag;
  readonly foundBy = foundBy;
  readonly fixedAsk = fixedAsk;
  readonly gradeText = gradeText;
  readonly gradeTone = gradeTone;
  readonly gradeVar = (g: string) => `var(${GRADE_VAR[g]})`;
  readonly staff = computed(() => !!this.setup()?.staff);
  readonly first = computed(() => buildingNext(this.b()!, !this.staff()));
  readonly missing = computed(() => (this.b()?.findings || []).filter((f: FncFinding) => f.state !== 'CLOSED'));
  readonly closed = computed(() => (this.b()?.findings || []).filter((f) => f.state === 'CLOSED'));
  readonly openCase = computed(() => this.b()?.cases.find((c) => c.state !== 'CLOSED') || null);
  readonly closedCases = computed(() => (this.b()?.cases || []).filter((c) => c.state === 'CLOSED'));
  readonly facts = computed(() => {
    const x = this.b()!;
    return [...fact('Fire NOC', x.certificateNo), ...fact('Runs until', x.validUntil ? dateText(x.validUntil) : ''), ...fact('Used as', x.occupancyEn), ...fact('Size', `${x.heightM} m, ${plural(x.floors, 'floor')}, ${Math.round(x.builtUpSqm).toLocaleString('en-IN')} sq m`), ...fact('Most people inside', x.occupants.toLocaleString('en-IN')),
      ...fact('Beds', x.beds), ...fact('Hazardous material', x.hazardous), ...fact('Road in front', x.roadWidthM ? `${x.roadName || 'Road'}, ${x.roadApprox ? 'about ' : ''}${x.roadWidthM} m wide` : ''), ...fact('Owner', x.ownerName), ...fact('Mobile', x.ownerMobile), ...fact('Property tax number', x.upin, true), ...fact('Trade licence', x.licenceNo, true), ...fact('On the register as', x.buildingNo, true)];
  });
  /** What an open case waits for comes first, then the steps about the building itself. */
  readonly steps = computed(() => {
    const x = this.b()!, out: { text: string; ask?: () => Ask; run?: () => void }[] = [], due = caseStep(this.openCase());
    if (due) out.push(due);
    if (x.can.renew) out.push({ text: 'Renew the Fire NOC', ask: () => renewAsk({ appNo: x.appNo!, name: x.name, validUntil: x.validUntil, occupants: x.occupants, hazardous: x.hazardous }) });
    if (!this.staff()) { if (x.noc === 'NONE') out.push({ text: 'Apply for a Fire NOC', run: () => this.navigate.emit('apply') }); return out; }
    if (x.can.case) out.push({ text: 'Start action', ask: () => caseAsk(x) });
    if (x.can.visit) out.push({ text: 'Plan a visit', ask: () => planVisitAsk(x) });
    if (x.can.audit) out.push({ text: 'Ask for an audit', ask: () => auditAsk(x, this.fnc) });
    if (x.state !== 'GONE') out.push({ text: 'Record a fire', ask: () => fireAsk(this.setup(), this.fnc, x) });
    if (x.can.gone) out.push({ text: 'Take off the register', ask: () => goneAsk(x) });
    return out;
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.problem.set('');
    this.fnc.get<FncBuilding>(`/buildings/${encodeURIComponent(this.no())}`).subscribe({ next: (b) => this.b.set(b), error: (e) => this.problem.set(errorText(e)) });
  }

  share(points: number): number {
    return Math.min(100, (Math.abs(points) / Math.max(1, ...this.b()!.reasons.map((r) => Math.abs(r.points)))) * 100);
  }

  missed(a: FncAudit): string {
    return a.found.map((f) => f.en + (f.note ? ` (${f.note})` : '')).join(', ');
  }

  auditSteps(a: FncAudit): { text: string; ask: () => Ask }[] {
    if (a.state === 'ASKED' || a.state === 'RETURNED') return [{ text: 'Record the report', ask: () => auditReportAsk(a, this.setup(), this.b()!.occupancy) }];
    return a.state === 'REPORTED' ? [{ text: 'Accept it', ask: () => decideAuditAsk(a, true) }, { text: 'Send it back', ask: () => decideAuditAsk(a, false) }] : [];
  }

  record(v: FncVisit): void {
    if (v.purpose === 'APPLICATION' && v.appNo) return this.navigate.emit('application/' + v.appNo);
    this.problem.set('');
    this.fnc.get<FncVisitRow>(`/visits/${encodeURIComponent(v.visitNo)}`).subscribe({ next: (x) => this.going.set(visitInspection(x, this.setup())), error: (e) => this.problem.set(errorText(e)) });
  }

  show(of: FncCase, notice: FncNotice): void {
    this.qr.set('');
    this.paper.set({ of, notice });
    QRCode.toDataURL(noticeLink(this.auth.getSubTenantId() || this.auth.getTenantId(), notice.checkCode), { margin: 1, width: 296 }).then((u) => this.qr.set(u));
  }

  print(): void {
    printArea();
  }

  inspected(r: { text: string } | null): void {
    this.going.set(null);
    this.done(r && { text: `${r.text} Another officer checks it.` });
  }

  done(r: { text: string } | null): void {
    this.ask.set(null);
    if (!r) return;
    this.said.set(r.text);
    this.load();
  }
}
