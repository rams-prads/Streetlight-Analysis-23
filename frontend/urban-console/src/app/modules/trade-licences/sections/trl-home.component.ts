import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { TrlAccess, TrlCurve, TrlDeskSummary, TrlInspectionsSummary, TrlSeason, TrlUnlicensedSummary } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText, moneyShort } from '../../../shared/format/pj-format';
import { ErrorStateComponent, SkeletonComponent } from '../../../shared/ui';
import { TrlNoticesComponent } from '../dialogs/notices/trl-notices.component';
import { TrlSeasonChartComponent } from '../shared/trl-season-chart.component';
import { errorText } from '../trl-utils';

/**
 * Home (TRL-T07, T20): the renewal season answered in one sentence, as one picture day by day, and what needs the licensing
 * section today: applications, inspections, places that may be unlicensed, and hearings.
 */
@Component({
  selector: 'app-trl-home',
  standalone: true,
  imports: [IconComponent, ErrorStateComponent, SkeletonComponent, TrlNoticesComponent, TrlSeasonChartComponent],
  template: `
    @if (failed()) {
      <pj-error-state heading="We could not load the renewal season" [todo]="failed()" (retry)="load()" />
    } @else if (season(); as s) {
      <header class="trl-home-head">
        <div>
          <h2 class="trl-home-title">{{ headline() }}</h2>
          <p class="trl-home-lede">{{ lede() }}</p>
        </div>
        @if (canNotify() && s.notRenewed) {
          <button type="button" class="pj-btn pj-btn-main" [disabled]="sentToday()" (click)="noticesOpen.set(true)">
            {{ sentToday() ? 'Notices sent today' : 'Send ' + n(s.notRenewed) + ' notices' }}</button>
        }
      </header>

      <section class="trl-card trl-season-card" aria-labelledby="trl-season-h">
        <div class="trl-card-head">
          <h3 id="trl-season-h" class="trl-h">Renewals for {{ s.yearLabel }}, day by day</h3>
          <span class="trl-note">New this year: {{ n(s.newThisYear) }} licences, {{ n(s.newAtOnce) }} issued the moment they were paid for</span>
        </div>
        @if (curve(); as c) { <app-trl-season-chart [season]="s" [curve]="c" /> }
        <ul class="trl-keys" aria-label="Show these trades">
          <li><button type="button" (click)="navigate.emit('trades?show=ontime')"><i class="trl-key-swatch ok"></i><span><small>Renewed on time</small><b>{{ n(s.onTime) }}</b></span></button></li>
          @for (l of s.late; track l.percent) {
            <li><button type="button" (click)="navigate.emit('trades?show=late')"><i [class]="'trl-key-swatch ' + (l.percent >= 50 ? 'hi' : 'late')"></i><span><small>Paid {{ l.percent }}% more</small><b>{{ n(l.count) }}</b></span></button></li>
          }
          <li><button type="button" (click)="navigate.emit('renewals')"><i class="trl-key-swatch none"></i><span><small>Not renewed yet</small><b>{{ n(s.notRenewed) }}</b></span></button></li>
        </ul>
      </section>

      <div class="trl-tiles">
        <button type="button" class="trl-tile" (click)="navigate.emit('applications')">
          <small>Applications waiting</small><b>{{ desk() ? n(desk()!.withDesk) : '…' }}</b>
          <span>@if (desk()?.late) { <span class="trl-clock-late">{{ desk()!.late }} past their service time</span> } @else { All within their service time }</span>
          <app-icon name="ri-inbox-line" [size]="24"></app-icon>
        </button>
        @if (canCases()) {
          <button type="button" class="trl-tile" (click)="navigate.emit('hearings')">
            <small>Hearings to come</small><b>{{ cases() ? n(cases()!.open) : '…' }}</b>
            <span>{{ cases() ? cases()!.hearingsThisWeek + ' within a week' + (cases()!.advised ? ', ' + cases()!.advised + ' advised' : '') : '' }}</span>
            <app-icon name="ri-scales-3-line" [size]="24"></app-icon>
          </button>
        }
        @if (insp(); as i) {
          <button type="button" class="trl-tile" (click)="navigate.emit('inspections')">
            <small>Inspections this week</small><b>{{ n(i.week) }}</b>
            <span>@if (i.overdue) { <span class="trl-clock-late">{{ i.overdue }} overdue</span>, } {{ i.high }} high-risk</span>
            <app-icon name="ri-clipboard-line" [size]="24"></app-icon>
          </button>
        }
        @if (unl(); as u) {
          <button type="button" class="trl-tile" (click)="navigate.emit('unlicensed')">
            <small>Places that may be unlicensed</small><b>{{ n(u.open) }}</b>
            <span>{{ u.foundLast30 }} found in the last 30 days</span>
            <app-icon name="ri-search-eye-line" [size]="24"></app-icon>
          </button>
        }
      </div>
    } @else {
      <div class="trl-card" aria-busy="true"><pj-skeleton width="55%" height="28px" /><pj-skeleton shape="block" height="300px" /></div>
    }
    <app-trl-notices [open]="noticesOpen()" (closed)="noticesOpen.set(false)" (done)="load()" />
  `,
})
export class TrlHomeComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  readonly navigate = output<string>();
  private trl = inject(TrlService);
  readonly season = signal<TrlSeason | null>(null);
  readonly curve = signal<TrlCurve | null>(null);
  readonly desk = signal<TrlDeskSummary | null>(null);
  readonly cases = signal<{ open: number; hearingsThisWeek: number; advised: number } | null>(null);
  readonly insp = signal<TrlInspectionsSummary | null>(null);
  readonly unl = signal<TrlUnlicensedSummary | null>(null);
  readonly failed = signal('');
  readonly noticesOpen = signal(false);
  readonly n = (v: number) => (v ?? 0).toLocaleString('en-IN');
  readonly short = moneyShort;

  readonly canNotify = computed(() => this.access().permissions.includes('renewals.notify'));
  readonly canCases = computed(() => this.access().permissions.includes('cases.view'));
  readonly sentToday = computed(() => this.season()?.noticesSentOn === this.season()?.today);
  readonly headline = computed(() => {
    const s = this.season()!;
    return s.notRenewed ? `${this.n(s.notRenewed)} trades have not renewed for ${s.yearLabel}` : `Every licence that ended is renewed for ${s.yearLabel}`;
  });
  readonly lede = computed(() => {
    const s = this.season()!;
    const base = `${this.n(s.renewed)} of the ${this.n(s.ended)} licences that ended on 31 March are renewed.`;
    if (!s.notRenewed) return base;
    const owe = s.latePercentNow ? ` The other ${this.n(s.notRenewed)} now pay ${s.latePercentNow}% more, ${moneyShort(s.owed)} in all.` : ` The other ${this.n(s.notRenewed)} owe ${moneyShort(s.owed)}.`;
    const notices = this.sentToday() ? ' A notice went to each of them today.' : s.noticesSentOn ? ` The last notices went on ${dateText(s.noticesSentOn)}.` : '';
    return base + owe + notices;
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set('');
    this.trl.get<TrlSeason>('/renewals/summary').subscribe({ next: (s) => this.season.set(s), error: (e) => this.failed.set(errorText(e)) });
    this.trl.get<TrlCurve>('/renewals/curve').subscribe({ next: (c) => this.curve.set(c) });
    if (this.access().permissions.includes('applications.view')) this.trl.get<TrlDeskSummary>('/applications/summary').subscribe({ next: (d) => this.desk.set(d) });
    if (this.canCases()) this.trl.get<{ open: number; hearingsThisWeek: number; advised: number }>('/cases/summary').subscribe({ next: (c) => this.cases.set(c) });
    const p = this.access().permissions;
    if (p.includes('inspections.view')) this.trl.get<TrlInspectionsSummary>('/inspections/summary').subscribe({ next: (i) => this.insp.set(i) });
    if (p.includes('unlicensed.view')) this.trl.get<TrlUnlicensedSummary>('/unlicensed/summary').subscribe({ next: (u) => this.unl.set(u) });
  }
}
