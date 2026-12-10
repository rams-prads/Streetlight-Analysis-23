import { Component, Input, OnInit, computed, inject, output, signal } from '@angular/core';
import { GrvAccess, RtiDashboard } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI } from '../../../shared/ui';
import { plural } from '../grv-utils';
import { decisionText, rupees } from '../rti-utils';

/**
 * The RTI dashboard (GRV-G26): applications received, waiting and late, how many were answered within the time limit, unit by
 * unit, what was decided and on which grounds, the appeals, the fees, and the Section 4 register's reviews. Every chart has
 * its numbers as a table, for screen readers and for copying into the annual return.
 */
@Component({
  selector: 'app-rti-dashboard',
  standalone: true,
  imports: [...PJ_UI],
  template: `
    <div class="grv-dash-bar">
      <div class="wtr-dash-switch" role="group" aria-label="Period">
        @for (n of periods; track n) {
          <button type="button" [attr.aria-pressed]="days() === n" (click)="setDays(n)">{{ n === 365 ? 'Year' : 'Last ' + n + ' days' }}</button>
        }
      </div>
      <span class="ptx-muted">{{ d()?.scope === 'city' ? 'Whole corporation' : 'Your units' }}</span>
    </div>

    @if (failed()) {
      <pj-error-state heading="We could not load the RTI dashboard" (retry)="load()" />
    } @else if (d(); as d) {
      <div class="pj-figures grv-figures">
        <pj-figure label="Waiting for a reply" [value]="'' + d.figures.pending" [context]="d.figures.late + ' past the time limit · ' + d.figures.feeDue + ' waiting for a fee'" />
        <pj-figure label="Answered within the time limit" [value]="pct(d.figures.inTimePct)" [context]="plural(d.figures.replied, 'reply', 'replies') + ' in the period'" />
        <pj-figure label="Received" [value]="'' + d.figures.received" [context]="d.figures.lifeLiberty + ' life or liberty · ' + d.figures.bpl + ' below poverty line · ' + d.figures.transferred + ' transferred'" />
        <pj-figure label="Appeals" [value]="'' + (d.figures.firstAppeals + d.figures.secondAppeals)" [context]="d.figures.secondAppeals + ' to the Commission · ' + d.figures.appealsOpen + ' still open'" />
      </div>

      <section class="ptx-section" aria-labelledby="rti-d-trend">
        <div class="ptx-section-head"><h2 id="rti-d-trend">Received and answered, day by day</h2>
          <span class="grv-key"><i class="rec"></i> Received <i class="res"></i> Answered</span></div>
        <div class="ptx-home-panel grv-trend-wrap">
          <div class="grv-trend" aria-hidden="true">
            @for (t of d.trend; track t.date; let i = $index) {
              <div class="grv-trend-day" [title]="shortDate(t.date) + ': ' + t.received + ' received, ' + t.replied + ' answered'">
                <div class="grv-trend-bars"><span class="rec" [style.--h]="t.received / trendMax()"></span><span class="res" [style.--h]="t.replied / trendMax()"></span></div>
                <span class="grv-trend-label">{{ i % labelEvery() === 0 ? shortDate(t.date) : '' }}</span>
              </div>
            }
          </div>
          <details class="wtr-dash-table">
            <summary>See the numbers as a table</summary>
            <div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">Day</th><th scope="col" class="pj-num">Received</th><th scope="col" class="pj-num">Answered</th></tr></thead>
              <tbody>@for (t of d.trend; track t.date) { <tr><td>{{ shortDate(t.date) }}</td><td class="pj-num">{{ t.received }}</td><td class="pj-num">{{ t.replied }}</td></tr> }</tbody></table></div>
          </details>
        </div>
      </section>

      <section class="ptx-section" aria-labelledby="rti-d-units">
        <div class="ptx-section-head"><h2 id="rti-d-units">Units</h2><span class="ptx-muted">Most late first</span></div>
        <div class="pj-table-wrap">
          <table class="pj-table">
            <thead><tr>
              <th scope="col">Unit</th><th scope="col" class="pj-num">Waiting</th><th scope="col" class="pj-num">Late</th>
              <th scope="col" class="pj-num pj-col-md">Received</th><th scope="col" class="pj-num pj-col-md">Answered</th>
              <th scope="col">In time</th><th scope="col" class="pj-num pj-col-lg">Appeals</th>
            </tr></thead>
            <tbody>
              @for (u of d.units; track u.code) {
                <tr>
                  <td>{{ i18n.name(u) }}</td>
                  <td class="pj-num">{{ u.pending }}</td>
                  <td class="pj-num" [class.grv-late]="u.late">{{ u.late }}</td>
                  <td class="pj-num pj-col-md">{{ u.received }}</td>
                  <td class="pj-num pj-col-md">{{ u.replied }}</td>
                  <td>@if (u.inTimePct === null) { – } @else { <pj-progress [value]="u.inTimePct" [lowBelow]="90" /> }</td>
                  <td class="pj-num pj-col-lg">{{ u.appeals }}</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </section>

      <div class="wtr-grid two">
        <section class="ptx-section" aria-labelledby="rti-d-dec">
          <div class="ptx-section-head"><h2 id="rti-d-dec">What was decided</h2><span class="ptx-muted">{{ plural(d.figures.replied, 'reply', 'replies') }}</span></div>
          <div class="ptx-home-panel grv-hbars">
            @for (x of d.decisions; track x.decision) {
              <div class="grv-hbar"><span class="grv-hbar-label">{{ decisionText(x.decision) }}</span>
                <span class="grv-hbar-track" [class.low]="x.decision === 'REFUSED'"><span [style.--w]="x.count / decisionTotal()"></span></span><b>{{ x.count }}</b></div>
            }
          </div>
        </section>
        <section class="ptx-section" aria-labelledby="rti-d-grounds">
          <div class="ptx-section-head"><h2 id="rti-d-grounds">Grounds for withholding</h2><span class="ptx-muted">Most used</span></div>
          <div class="ptx-home-panel grv-hbars">
            @for (g of d.grounds; track g.code) {
              <div class="grv-hbar"><span class="grv-hbar-label">Section {{ g.code }}</span>
                <span class="grv-hbar-track low"><span [style.--w]="g.count / groundMax()"></span></span><b>{{ g.count }}</b></div>
            } @empty { <pj-empty-state icon="ri-checkbox-circle-line" heading="Nothing withheld in this period" /> }
          </div>
        </section>
        <section class="ptx-section" aria-labelledby="rti-d-appeals">
          <div class="ptx-section-head"><h2 id="rti-d-appeals">Appeal decisions</h2></div>
          <div class="ptx-home-panel grv-hbars">
            @for (x of d.appealOutcomes; track x.decision) {
              <div class="grv-hbar"><span class="grv-hbar-label">{{ decisionText(x.decision, true) }}</span>
                <span class="grv-hbar-track" [class.low]="x.decision !== 'DISMISSED'"><span [style.--w]="x.count / appealTotal()"></span></span><b>{{ x.count }}</b></div>
            }
            <p class="ptx-muted">An appeal allowed means the first reply was not right.</p>
          </div>
        </section>
        <section class="ptx-section" aria-labelledby="rti-d-money">
          <div class="ptx-section-head"><h2 id="rti-d-money">Fees and the Section 4 register</h2></div>
          <div class="ptx-home-panel">
            <dl class="wtr-kv">
              <div><dt>Fees collected</dt><dd>{{ rupees(d.figures.feesCollected) }}</dd></div>
              <div><dt>Waiting for a fee</dt><dd>{{ d.figures.feeDue }}</dd></div>
              <div><dt>Register items</dt><dd>{{ d.disclosures.total }}</dd></div>
              <div><dt>Due for their yearly review</dt><dd [class.grv-late]="d.disclosures.reviewDue">{{ d.disclosures.reviewDue }}</dd></div>
            </dl>
            @if (d.disclosures.reviewDue && can('rti.disclosure_manage')) {
              <button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('rti-register')">Review the register</button>
            }
          </div>
        </section>
      </div>
    } @else {
      <div class="pj-figures" aria-hidden="true">@for (n of [1, 2, 3, 4]; track n) { <div class="ptx-home-panel"><pj-skeleton width="60%" /><pj-skeleton width="40%" height="2rem" /></div> }</div>
    }
  `,
})
export class RtiDashboardComponent implements OnInit {
  @Input() access!: GrvAccess;
  readonly navigate = output<string>();
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly plural = plural;
  readonly rupees = rupees;
  readonly decisionText = (x: string, appeal = false) => decisionText(x, this.i18n.lang(), appeal);
  readonly periods = [30, 90, 365];
  readonly days = signal(90);
  readonly d = signal<RtiDashboard | null>(null);
  readonly failed = signal(false);

  readonly trendMax = computed(() => Math.max(1, ...(this.d()?.trend ?? []).map((t) => Math.max(t.received, t.replied))));
  readonly labelEvery = computed(() => Math.max(1, Math.ceil((this.d()?.trend.length ?? 30) / 8)));
  readonly decisionTotal = computed(() => Math.max(1, (this.d()?.decisions ?? []).reduce((s, x) => s + x.count, 0)));
  readonly appealTotal = computed(() => Math.max(1, (this.d()?.appealOutcomes ?? []).reduce((s, x) => s + x.count, 0)));
  readonly groundMax = computed(() => Math.max(1, ...(this.d()?.grounds ?? []).map((g) => g.count)));

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.d.set(null);
    this.grv.get<RtiDashboard>('/rti/dashboard', { days: this.days() }).subscribe({ next: (d) => this.d.set(d), error: () => this.failed.set(true) });
  }

  setDays(n: number): void {
    this.days.set(n);
    this.load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  pct(v: number | null): string {
    return v === null ? '–' : `${v}%`;
  }

  shortDate(iso: string): string {
    const [y, m, d] = iso.split('-').map(Number);
    return `${d} ${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][m - 1]}${y !== new Date().getFullYear() ? ' ' + y : ''}`;
  }
}
