import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FncService } from '../../../core/services/fnc.service';
import { dateText, moneyExact, moneyShort, plural } from '../../../shared/format/pj-format';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { PJ_UI } from '../../../shared/ui';
import { downloadCsv, printArea } from '../../property-tax/ptx-utils';
import { isoDay, monthFrom, monthOptions } from '../../user-charges/uch-utils';
import { errorText, kindText } from '../fnc-utils';

interface Counted { en: string; count: number }
interface Report {
  from: string; to: string; kinds: { kind: string; received: number; issued: number; rejected: number; inTimePct: number | null; avgDays: number | null; fees: number }[]; ended: number; renewed: number; reminders: number; visits: { purpose: string; count: number }[];
  measures: { found: number; closed: number; often: Counted[] }; audits: { asked: number; accepted: number }; action: { opened: number; notices: number; ordered: number; sealed: number; closed: number };
  fires: { count: number; hurt: number; died: number; loss: number; withoutNoc: number; minutesToReach: number | null; causes: Counted[] }; fees: number;
}
const VISIT: Record<string, string> = { APPLICATION: 'For applications', PERIODIC: 'Regular visits', RECHECK: 'Looking again', AFTER_FIRE: 'After a fire' };

/** The last day of a month, but never later than today. */
export function lastDay(first: string, now = new Date()): string {
  const [y, m] = first.split('-').map(Number), end = new Date(y, m, 0);
  return isoDay(end > now ? now : end);
}

/** The report on fire safety: how many NOCs and how fast, what inspections found, the action taken, and the fires. */
@Component({
  selector: 'app-fnc-report',
  standalone: true,
  imports: [...PJ_UI, FormsModule],
  template: `
    <form class="fnc-period no-print" (submit)="$event.preventDefault(); load()">
      <pj-field label="From"><select class="pj-input" name="from" [(ngModel)]="from">@for (m of months; track m.value) { <option [value]="m.value">{{ m.text }}</option> }</select></pj-field>
      <pj-field label="To"><select class="pj-input" name="to" [(ngModel)]="to">@for (m of months; track m.value) { <option [value]="m.value">{{ m.text }}</option> }</select></pj-field>
      <button type="submit" class="pj-btn pj-btn-main" [disabled]="loading() || from > to" [attr.aria-busy]="loading()">Show</button>
      @if (d()) { <span class="fnc-period-out"><button type="button" class="pj-btn pj-btn-secondary" (click)="download()">Download</button><button type="button" class="pj-btn pj-btn-secondary" (click)="print()" title="Print the report, or save it as a PDF">Print</button></span> }
    </form>
    @if (problem()) { <pj-error-state heading="We could not work out the report" [todo]="problem()" (retry)="load()" /> }
    @else if (d(); as r) {
      <div class="fnc-report ptx-print-area" [attr.aria-busy]="loading()">
        <header class="fnc-report-head"><b>{{ frame.cityName() }}</b><h1>Fire safety report</h1><p>{{ day(r.from) }} to {{ day(r.to) }}. Printed on {{ printed }}.</p></header>
        <div class="pj-figures">
          <pj-figure label="Fire NOCs given" [value]="'' + sum('issued')" [context]="sum('received') + ' applied, ' + sum('rejected') + ' refused'" />
          <pj-figure label="Measures found missing" [value]="'' + r.measures.found" [context]="r.measures.closed + ' put right in these months'" />
          <pj-figure label="Fires" [value]="'' + r.fires.count" [context]="r.fires.minutesToReach === null ? 'No arrival was recorded' : 'Reached in ' + whole(r.fires.minutesToReach) + ' minutes on average'" />
          <pj-figure label="Fees received" [value]="short(r.fees)" [exact]="exact(r.fees)" context="From Fire NOC applications" />
        </div>
        <section class="ptx-home-panel fnc-panel" aria-labelledby="fr-k"><div class="ptx-section-head"><h2 id="fr-k">Each kind of NOC</h2></div>
          <div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">Kind</th><th scope="col" class="pj-num">Applied</th><th scope="col" class="pj-num">Given</th><th scope="col" class="pj-num">Refused</th><th scope="col" class="pj-num">Days taken</th><th scope="col" class="pj-num">In time</th><th scope="col" class="pj-num">Fees</th></tr></thead>
            <tbody>@for (k of r.kinds; track k.kind) { <tr><td>{{ kind(k.kind) }}</td><td class="pj-num">{{ k.received }}</td><td class="pj-num">{{ k.issued }}</td><td class="pj-num">{{ k.rejected }}</td><td class="pj-num">{{ k.avgDays === null ? '–' : whole(k.avgDays) }}</td><td class="pj-num">{{ k.inTimePct === null ? '–' : whole(k.inTimePct) + '%' }}</td><td class="pj-num">{{ exact(k.fees) }}</td></tr> } @empty { <tr><td colspan="7">Nobody applied in these months.</td></tr> }</tbody></table></div></section>
        <div class="fnc-grid">
          <section class="ptx-home-panel fnc-panel" aria-labelledby="fr-m"><div class="ptx-section-head"><h2 id="fr-m">What is missing most often</h2></div>
            @if (r.measures.often.length) { <ul class="fnc-shares">@for (o of shares(r.measures.often); track o.en) { <li><span>{{ o.en }}</span><b>{{ o.count }}</b><i aria-hidden="true"><em [style.width.%]="o.share"></em></i></li> }</ul> } @else { <p class="ptx-muted">Nothing was found missing.</p> }</section>
          <section class="ptx-home-panel fnc-panel" aria-labelledby="fr-f"><div class="ptx-section-head"><h2 id="fr-f">What caused the fires</h2></div>
            @if (r.fires.causes.length) { <ul class="fnc-shares">@for (o of shares(r.fires.causes); track o.en) { <li><span>{{ o.en }}</span><b>{{ o.count }}</b><i aria-hidden="true"><em [style.width.%]="o.share"></em></i></li> }</ul>
              <p class="fnc-small">{{ r.fires.hurt || r.fires.died ? r.fires.hurt + ' hurt, ' + r.fires.died + ' died. ' : 'Nobody was hurt. ' }}Loss of about {{ short(r.fires.loss) }}. {{ r.fires.withoutNoc ? plural(r.fires.withoutNoc, 'fire') + ' in a building without a valid NOC.' : 'Every building had its NOC.' }}</p> } @else { <p class="ptx-muted">No fire was recorded.</p> }</section>
        </div>
        <div class="fnc-grid three">
          <section class="ptx-home-panel fnc-panel" aria-labelledby="fr-v"><h2 id="fr-v">Inspections made</h2><pj-summary-list [rows]="visits()" /></section>
          <section class="ptx-home-panel fnc-panel" aria-labelledby="fr-a"><h2 id="fr-a">Action taken</h2><pj-summary-list [rows]="[{ label: 'Cases opened', value: '' + r.action.opened }, { label: 'Notices given', value: '' + r.action.notices }, { label: 'Ordered to close', value: '' + r.action.ordered }, { label: 'Sealed', value: '' + r.action.sealed }, { label: 'Cases closed', value: '' + r.action.closed }]" /></section>
          <section class="ptx-home-panel fnc-panel" aria-labelledby="fr-r"><h2 id="fr-r">Renewals and audits</h2><pj-summary-list [rows]="[{ label: 'NOCs that ended', value: '' + r.ended }, { label: 'Renewed', value: '' + r.renewed }, { label: 'Reminders sent', value: '' + r.reminders }, { label: 'Audits asked for', value: '' + r.audits.asked }, { label: 'Audits accepted', value: '' + r.audits.accepted }]" /></section>
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="360px" /> }
  `,
})
export class FncReportComponent implements OnInit {
  private fnc = inject(FncService);
  readonly frame = inject(FrameContextService);
  readonly months = monthOptions(0, -24);
  /** Starts with the financial year. */
  from = monthFrom(-((new Date().getMonth() + 9) % 12));
  to = monthFrom(0);
  readonly d = signal<Report | null>(null);
  readonly loading = signal(false);
  readonly problem = signal('');
  readonly exact = moneyExact;
  readonly short = moneyShort;
  readonly day = dateText;
  readonly kind = kindText;
  readonly plural = plural;
  readonly whole = (n: number) => Math.round(n);
  readonly printed = dateText(new Date());
  readonly sum = (k: 'received' | 'issued' | 'rejected') => (this.d()?.kinds || []).reduce((n, x) => n + x[k], 0);
  readonly visits = computed(() => (this.d()?.visits || []).map((v) => ({ label: VISIT[v.purpose] || v.purpose, value: String(v.count) })));
  readonly shares = (list: Counted[]) => { const top = Math.max(1, ...list.map((o) => o.count)); return list.map((o) => ({ ...o, share: (o.count / top) * 100 })); };

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.problem.set('');
    this.fnc.get<Report>('/report', { from: this.from, to: lastDay(this.to) }).subscribe({ next: (r) => { this.loading.set(false); this.d.set(r); }, error: (e) => { this.loading.set(false); this.problem.set(errorText(e)); } });
  }

  print(): void {
    printArea();
  }

  download(): void {
    downloadCsv(`fire-safety-${this.from.slice(0, 7)}-to-${this.to.slice(0, 7)}.csv`, this.d()!.kinds.map((k) => ({ ...k, kind: kindText(k.kind) })), [{ key: 'kind', label: 'Kind of NOC' }, { key: 'received', label: 'Applied' }, { key: 'issued', label: 'Given' }, { key: 'rejected', label: 'Refused' }, { key: 'avgDays', label: 'Days taken' }, { key: 'inTimePct', label: 'In time (%)' }, { key: 'fees', label: 'Fees' }]);
  }
}
