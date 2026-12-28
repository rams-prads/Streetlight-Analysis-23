import { Component, computed, inject, input, output, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { BpmService } from '../../../core/services/bpm.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FeeLinesComponent } from '../../../shared/fee-desk';
import { moneyExact } from '../../../shared/format/pj-format';
import { Ask } from '../../../shared/register';
import { PJ_UI, PjTone } from '../../../shared/ui';
import { askAgainAsk, nocAnswerAsk } from '../bpm-steps';
import { BpmApplication, BpmCompletion, BpmNoc, dayText, errorText, sqm } from '../bpm-utils';
import { BpmDrawingComponent } from './bpm-drawing.component';
import { BpmSitePartComponent } from './bpm-site-part.component';

const NOC: Record<string, [string, string, string]> = {
  RECEIVED: ['ok', 'ri-checkbox-circle-fill', 'In'], DEEMED: ['ok', 'ri-checkbox-circle-fill', 'Taken as given'], REFUSED: ['no', 'ri-close-circle-fill', 'Refused'], ASKED: ['', 'ri-time-line', 'Asked'], NOT_ASKED: ['', 'ri-time-line', 'Asked once the fee is paid'],
};
const FINISHED: Record<string, [string, PjTone]> = { NOTICE: ['To inspect', 'info'], FIX: ['To put right', 'problem'], READY: ['Inspected', 'done'], ISSUED: ['Certificate given', 'done'] };
const MORTGAGE: Record<string, [string, PjTone]> = { DUE: ['To give', 'pending'], GIVEN: ['To check', 'pending'], SENT_BACK: ['Sent back', 'problem'], REGISTERED: ['In force', 'info'], RELEASED: ['Released', 'done'] };

/**
 * What surrounds an application: what was missing and the reply, the NOCs of other departments, the mortgage, finished parts and
 * their certificates, an appeal, and the money paid and given back. The office and the owner see the same, the office can answer.
 */
@Component({
  selector: 'app-bpm-case',
  standalone: true,
  imports: [...PJ_UI, IconComponent, FeeLinesComponent, BpmDrawingComponent, BpmSitePartComponent, RouterLink],
  template: `
    @let x = a();
    @if (problem()) { <div class="ptx-alert error" role="alert">{{ problem() }}</div> }

    <section class="fnc-block" aria-labelledby="bc-draw">
      <div class="fnc-block-head"><h3 id="bc-draw" class="fnc-block-title">{{ x.drawings?.length ? 'The drawing' : 'The plan' }}</h3><a class="pj-link bpm-touch" [routerLink]="['/modules/bpm/plan-check', x.appNo]">Plan check report</a></div>
      @if (x.drawings?.[0]; as d) { <app-bpm-drawing [drawing]="d" />
        @for (o of x.drawings!.slice(1); track o.id) { <p class="bpm-small">Before that: {{ o.fileName || 'a drawing' }} of {{ day(o.addedAt) }}</p> } }
      @else { <p class="bpm-small">No drawing was sent. The plan was checked from the sizes on the form.</p> }
    </section>

    @if (x.shortfall; as f) {
      <section class="fnc-block" aria-labelledby="bc-short">
        <div class="fnc-block-head"><h3 id="bc-short" class="fnc-block-title">What was missing</h3><span class="fnc-count" [class.ok]="f.state !== 'OPEN'">{{ f.repliedAt ? 'Answered ' + day(f.repliedAt) : 'Reply by ' + day(f.replyBy) }}</span></div>
        <ul class="bpm-asked">@for (i of f.items; track $index) { <li><strong>{{ i.text }}</strong>@if (i.answer) { <p>{{ i.answer }}</p> }@for (r of i.files || []; track r; let n = $index) { <button type="button" class="pj-link" (click)="show(r)">Paper {{ n + 1 }}</button> }</li> }</ul>
        <p class="bpm-small">Asked by {{ f.raisedBy }} on {{ day(f.raisedAt) }}@if (x.daysPaused) {. The clock stood still for {{ x.daysPaused }} {{ x.daysPaused === 1 ? 'day' : 'days' }}}.</p>
      </section>
    }

    @if (x.site) { <app-bpm-site-part [a]="x" [staff]="staff()" (ask)="ask.emit($event)" (file)="show($event)" /> }

    @if (x.nocs.length) {
      <section class="fnc-block" aria-labelledby="bc-nocs">
        <div class="fnc-block-head"><h3 id="bc-nocs" class="fnc-block-title">NOCs from other departments</h3><span class="fnc-count" [class.ok]="!x.nocsPending">{{ x.nocs.length - x.nocsPending }} of {{ x.nocs.length }} in</span></div>
        <ul class="bpm-nocs">
          @for (n of x.nocs; track n.code) {
            <li [class]="look(n)[0]" [class.no]="look(n)[0] === 'no' || n.late">
              <app-icon [name]="look(n)[1]" [size]="20"></app-icon>
              <span><strong>{{ n.en }}</strong><small>{{ n.authority || n.why }}</small>
                @if (n.state === 'ASKED') { <small [class.bpm-late]="n.late">{{ n.late ? 'Was due' : 'Due' }} {{ day(n.dueAt) }}@if (n.reminders) {, reminded {{ n.reminders === 1 ? 'once' : n.reminders + ' times' }}}</small> }
                @if (n.remark) { <small>{{ n.remark }}</small> }</span>
              <span class="bpm-noc-state">{{ n.ref || look(n)[2] }}@if (n.at) { <small>{{ day(n.at) }}</small> }
                @if (x.can?.noc && n.id && n.state === 'ASKED' && !n.linkNo) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="ask.emit(answer(n))">Record the answer<span class="pj-sr-only"> of {{ n.en }}</span></button> }
                @if (x.can?.noc && n.id && n.state === 'REFUSED') { <button type="button" class="pj-btn pj-btn-tertiary" (click)="ask.emit(again(n))">Ask again<span class="pj-sr-only"> for {{ n.en }}</span></button> }
              </span>
            </li>
          }
        </ul>
        @if (withFire(); as no) { <p class="bpm-small">The fire cell has this as {{ no }}. Its answer comes here by itself.</p> }
      </section>
    }

    @if (x.mortgage; as m) {
      <section class="fnc-block" aria-labelledby="bc-mort">
        <div class="fnc-block-head"><h3 id="bc-mort" class="fnc-block-title">Mortgage to the city</h3><pj-tag [tone]="mortgage(m.state)[1]">{{ mortgage(m.state)[0] }}</pj-tag></div>
        <dl class="bpm-facts">
          <div><dt>Needed</dt><dd>{{ m.neededSqm }} sq m, {{ m.pct }}% of the built-up area</dd></div>
          @if (m.deedNo) { <div><dt>Mortgaged</dt><dd>{{ m.areaSqm }} sq m, {{ m.where }}</dd></div><div><dt>Deed</dt><dd>{{ m.deedNo }} of {{ day(m.deedDate) }}, {{ m.office }}</dd></div> }
          @if (m.releaseNo) { <div><dt>Released</dt><dd>{{ day(m.releasedAt) }}, {{ m.releaseNo }}</dd></div> }
        </dl>
        @if (m.remark && m.state === 'SENT_BACK') { <p class="bpm-block-note">{{ m.remark }}</p> }
        @if (m.paper) { <button type="button" class="pj-link" (click)="show(m.paper!)">See the deed</button> }
      </section>
    }

    @for (c of x.completions; track c.id) {
      <section class="fnc-block bpm-finished" [attr.aria-labelledby]="'bc-' + c.id">
        <div class="fnc-block-head"><h3 [id]="'bc-' + c.id" class="fnc-block-title">{{ c.kind === 'PART' ? c.partName + ', finished' : 'The finished building' }}</h3><pj-tag [tone]="finished(c)[1]">{{ finished(c)[0] }}</pj-tag></div>
        <dl class="bpm-facts">
          <div><dt>Declared</dt><dd>{{ size(c.declaredSqm) }} in {{ c.units.length }} {{ c.units.length === 1 ? 'unit' : 'units' }}</dd></div>
          @if (c.certificateNo) { <div><dt>Certificate</dt><dd>{{ c.certificateNo }}, {{ day(c.issuedAt) }}</dd></div> } @else { <div><dt>Certificate due by</dt><dd [class.bpm-late]="(c.daysLeft ?? 0) < 0">{{ day(c.dueAt) }}</dd></div> }
          @if (c.fire; as f) { <div><dt>Final Fire NOC</dt><dd>{{ f.state === 'RECEIVED' ? f.ref : f.state === 'REFUSED' ? 'Refused: ' + (f.remark || '') : 'Asked as ' + f.linkNo + ', due ' + day(f.dueAt) }}</dd></div> }
          @if (+c.charge) { <div><dt>Charged</dt><dd>{{ money(c.charge) }}</dd></div> }
        </dl>
        @if (c.deviations.length) {
          <table class="pj-table bpm-measured"><caption class="pj-sr-only">What was measured on site</caption><thead><tr><th scope="col">Measured on {{ day(c.inspectedAt) }}</th><th scope="col" class="pj-num">Permit</th><th scope="col" class="pj-num">Built</th><th scope="col" class="pj-num">Off by</th></tr></thead>
            <tbody>@for (d of c.deviations; track d.code) { <tr [class.no]="d.state !== 'OK'"><td>{{ d.en }}</td><td class="pj-num">{{ d.approved }}</td><td class="pj-num">{{ d.measured }}</td><td class="pj-num">{{ d.pct }}%@if (d.charge) { <span class="pj-cell-sub">{{ money(d.charge) }}</span> }@if (d.state === 'BEYOND') { <span class="pj-cell-sub">with Town Planning</span> }</td></tr> }</tbody></table>
        }
        @if (unmet(c); as list) { @if (list.length) { <p class="bpm-block-note"><app-icon name="ri-error-warning-line" [size]="18"></app-icon> Not in order: {{ list.join('; ') }}</p> } }
        @if (c.conditions) { <p class="bpm-small"><b>While the rest is built:</b> {{ c.conditions }}</p> }
        @if (c.remark) { <p class="bpm-small">{{ c.remark }}</p> }
        @if (filesOf(c); as files) { @if (files.length) { <div class="bpm-files">@for (f of files; track f.ref) { <button type="button" class="pj-link" (click)="show(f.ref)">{{ f.text }}</button> }</div> } }
      </section>
    }

    @if (x.appeal; as p) {
      <section class="fnc-block" aria-labelledby="bc-appeal">
        <div class="fnc-block-head"><h3 id="bc-appeal" class="fnc-block-title">Appeal {{ p.appealNo }}</h3><pj-tag [tone]="p.state === 'FILED' ? 'pending' : p.state === 'ALLOWED' ? 'done' : 'neutral'">{{ p.state === 'FILED' ? 'To decide by ' + day(p.dueAt) : p.state === 'ALLOWED' ? 'Allowed' : 'Dismissed' }}</pj-tag></div>
        <p class="bpm-said">{{ p.grounds }}</p>
        @for (r of p.papers; track r; let n = $index) { <button type="button" class="pj-link" (click)="show(r)">Paper {{ n + 1 }}</button> }
        @if (p.decision) { <p class="bpm-small"><b>{{ p.decidedBy }}, {{ day(p.decidedAt) }}:</b> {{ p.decision }}</p> }
      </section>
    }

    @if (x.money; as m) {
      @if (m.receipts.length || m.refunds.length) {
        <section class="fnc-block" aria-labelledby="bc-money">
          <h3 id="bc-money" class="fnc-block-title">Receipts and refunds</h3>
          <pj-fee-lines [money]="m" [api]="api" module="Building Permissions" />
        </section>
      }
    }
  `,
})
export class BpmCaseComponent {
  readonly a = input.required<BpmApplication>();
  /** Whether the office is looking, which can also look the records up again. */
  readonly staff = input(false);
  /** A form to open for one of the departments. */
  readonly ask = output<Ask>();
  readonly api = inject(BpmService);
  readonly problem = signal('');
  readonly day = dayText;
  readonly size = sqm;
  readonly money = moneyExact;
  readonly withFire = computed(() => this.a().nocs.find((n) => n.linkNo && n.state === 'ASKED')?.linkNo || '');

  look(n: BpmNoc): [string, string, string] {
    return NOC[n.state || (n.ref ? 'RECEIVED' : 'NOT_ASKED')] || NOC['ASKED'];
  }

  finished(c: BpmCompletion): [string, PjTone] {
    return FINISHED[c.state] || [c.state, 'neutral'];
  }

  mortgage(s: string): [string, PjTone] {
    return MORTGAGE[s] || [s, 'neutral'];
  }

  answer(n: BpmNoc): Ask {
    const rain = n.code === 'GROUNDWATER' ? this.a().site?.rain : null;
    return nocAnswerAsk({ id: n.id!, authority: n.authority || '' }, n.en, rain ? (rain.short ? `${rain.short} first` : `The rainwater design puts back about ${rain.rechargeM3} cubic metres a year`) + '.' : '');
  }

  again(n: BpmNoc): Ask {
    return askAgainAsk({ id: n.id!, authority: n.authority || '', remark: n.remark ?? null }, n.en);
  }

  unmet(c: BpmCompletion): string[] {
    return c.inspectedAt ? c.checks.filter((k) => k.ok === false).map((k) => k.en) : [];
  }

  filesOf(c: BpmCompletion): { ref: string; text: string }[] {
    return [...c.papers.filter((p) => p.file).map((p) => ({ ref: p.file!, text: p.en })), ...c.photos.map((ref, i) => ({ ref, text: `Site photo ${i + 1}` }))];
  }

  /** Opens a paper in a tab of its own. The tab is opened first, or the browser would block it. */
  show(ref: string): void {
    const tab = window.open('', '_blank');
    this.problem.set('');
    this.api.file(ref).subscribe({
      next: (b) => {
        const url = URL.createObjectURL(b);
        if (tab) tab.location.href = url;
        else this.problem.set('The browser blocked the new tab. Allow pop-ups for this site and try again.');
        setTimeout(() => URL.revokeObjectURL(url), 60000);
      },
      error: (e) => { tab?.close(); this.problem.set(errorText(e)); },
    });
  }
}
