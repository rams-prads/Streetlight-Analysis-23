import { Component, Input, OnInit, computed, inject, output, signal } from '@angular/core';
import { GrvAccess, GrvDashboard, GrvWork } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../../shared/frame/page-header.component';
import { PJ_UI, PjTask } from '../../../shared/ui';
import { duration, plural } from '../grv-utils';

/** What each "needs your attention" row is called, and where it leads. */
const TASKS: { key: string; en: string; te: string; go: string }[] = [
  { key: 'mine', en: 'Given to me', te: 'నాకు ఇచ్చినవి', go: 'complaints/mine' },
  { key: 'late', en: 'Past the time limit', te: 'గడువు దాటినవి', go: 'complaints/late' },
  { key: 'unassigned', en: 'Not yet given to anyone', te: 'ఇంకా ఎవరికీ ఇవ్వనివి', go: 'complaints/unassigned' },
  { key: 'toHandOver', en: 'To be sent on: a number is missing, or it came back', te: 'పంపాల్సినవి: సంఖ్య లేదు, లేదా తిరిగి వచ్చాయి', go: 'complaints/stuck' },
  { key: 'extensions', en: 'More time asked', te: 'అదనపు సమయం కోరినవి', go: 'extensions' },
  { key: 'checks', en: 'Quality checks due', te: 'నాణ్యత తనిఖీలు', go: 'complaints/checks' },
  { key: 'guarantee', en: 'Penalties to decide under the services guarantee law', te: 'సేవల హామీ చట్టం కింద నిర్ణయించాల్సిన జరిమానాలు', go: 'guarantee' },
  { key: 'reopened', en: 'Reopened again and again', te: 'పదేపదే తెరిచినవి', go: 'complaints/reopened' },
  { key: 'repeats', en: 'Possible repeats', te: 'పునరావృతాలు', go: 'complaints/repeats' },
  { key: 'vip', en: 'VIP references open', te: 'VIP సూచనలు', go: 'complaints/vip' },
  { key: 'petitionReports', en: 'Action-taken reports to write', te: 'రాయాల్సిన చర్యల నివేదికలు', go: 'petitions/reports' },
  { key: 'petitionReviews', en: 'Action-taken reports to review', te: 'సమీక్షించాల్సిన చర్యల నివేదికలు', go: 'petitions/review' },
  { key: 'hearings', en: 'Hearings to record', te: 'నమోదు చేయాల్సిన విచారణలు', go: 'petitions/hearings' },
  { key: 'letters', en: 'Status letters due to representatives', te: 'ప్రజాప్రతినిధులకు పంపాల్సిన లేఖలు', go: 'referrals/due' },
  { key: 'preventive', en: 'Preventive work past its date', te: 'గడువు దాటిన నివారణ పనులు', go: 'hotspots/late' },
  { key: 'hotspots', en: 'New hotspots', te: 'కొత్తగా తరచూ సమస్య ఉన్న చోట్లు', go: 'hotspots' },
  { key: 'suggestions', en: 'Suggestions to answer', te: 'సమాధానం ఇవ్వాల్సిన సూచనలు', go: 'suggestions' },
  { key: 'questions', en: 'Questions the assistant could not answer', te: 'సహాయకుడు సమాధానం ఇవ్వలేని ప్రశ్నలు', go: 'knowledge/questions' },
  { key: 'articles', en: 'Guides to look over', te: 'సమీక్షించాల్సిన మార్గదర్శకాలు', go: 'knowledge/review' },
  { key: 'waitingRating', en: 'Fixed, waiting for the citizen’s answer', te: 'పౌరుడి సమాధానం కోసం', go: 'complaints/rating' },
  { key: 'rtiMine', en: 'RTI applications waiting for my reply', te: 'నా సమాధానం కోసం RTI దరఖాస్తులు', go: 'rti/mine' },
  { key: 'rtiInputs', en: 'RTI questions to your department', te: 'మీ విభాగానికి RTI ప్రశ్నలు', go: 'rti-inputs' },
  { key: 'rtiLate', en: 'RTI applications past the time limit', te: 'గడువు దాటిన RTI దరఖాస్తులు', go: 'rti/late' },
  { key: 'rtiAppeals', en: 'RTI appeals to decide', te: 'నిర్ణయించాల్సిన RTI అప్పీళ్లు', go: 'rti-appeals' },
  { key: 'rtiSic', en: 'Second appeals with the Information Commission', te: 'సమాచార కమిషన్ వద్ద రెండవ అప్పీళ్లు', go: 'rti-appeals' },
  { key: 'rtiReturns', en: 'RTI returns to file', te: 'దాఖలు చేయాల్సిన RTI నివేదికలు', go: 'rti-returns' },
  { key: 'rtiDisclosure', en: 'Section 4 items due for their yearly review', te: 'సమీక్షకు వచ్చిన సెక్షన్ 4 అంశాలు', go: 'rti-register' },
];

/**
 * The Grievance home for staff (PUROJAS spec 7.1): the greeting with a one-sentence answer, the main action, what needs this
 * person, and at most three figures for the last 30 days.
 */
@Component({
  selector: 'app-grv-home',
  standalone: true,
  imports: [IconComponent, PageHeaderComponent, ...PJ_UI],
  template: `
    <pj-page-header [title]="greeting" [hint]="answer()" tenancy="Level 2 — City / ULB municipal body">
      @if (can('dashboard.view')) {
        <button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('dashboard')"><app-icon name="ri-bar-chart-box-line" [size]="18"></app-icon> {{ i18n.L('Dashboard', 'డాష్‌బోర్డ్') }}</button>
      }
      @if (can('ticket.create')) {
        <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('log')"><app-icon name="ri-add-line" [size]="18"></app-icon> {{ i18n.L('Log a complaint', 'ఫిర్యాదు నమోదు') }}</button>
      }
    </pj-page-header>

    <section class="ptx-section" aria-labelledby="grv-home-tasks">
      <div class="ptx-section-head"><h2 id="grv-home-tasks">{{ i18n.L('Needs your attention', 'మీ దృష్టి అవసరం') }}</h2>
        @if (roleLine) { <span class="ptx-muted">{{ roleLine }}</span> }</div>
      @if (workFailed()) {
        <pj-error-state heading="We could not load your work" (retry)="load()" />
      } @else if (!work()) {
        <ul class="pj-tasks" aria-hidden="true">
          @for (n of [1, 2, 3]; track n) { <li><div class="pj-task"><pj-skeleton [width]="n === 2 ? '35%' : '50%'" /><span class="ptx-spacer"></span><pj-skeleton width="2rem" /></div></li> }
        </ul>
      } @else if (tasks().length) {
        <pj-task-list [tasks]="tasks()" (open)="openTask($event)" />
      } @else {
        <div class="ptx-home-panel"><pj-empty-state icon="ri-checkbox-circle-line" heading="You’re all caught up" text="No complaint is waiting for you right now." /></div>
      }
    </section>

    @if (dash(); as d) {
      <section class="ptx-section" aria-labelledby="grv-home-30">
        <div class="ptx-section-head"><h2 id="grv-home-30">{{ i18n.L('The last 30 days', 'గత 30 రోజులు') }}</h2>
          <span class="ptx-muted">{{ d.scope === 'city' ? i18n.L('Whole city', 'నగరం మొత్తం') : i18n.L('Your departments', 'మీ విభాగాలు') }}</span></div>
        <div class="pj-figures">
          <pj-figure [label]="i18n.L('Fixed within the time limit', 'గడువులోగా పరిష్కారం')" [value]="d.figures.withinLimitPct === null ? '–' : d.figures.withinLimitPct + '%'"
            [context]="plural(d.figures.resolved, 'complaint') + ' fixed of ' + d.figures.received + ' received'" />
          <pj-figure [label]="i18n.L('Open now', 'ఇప్పుడు తెరిచినవి')" [value]="'' + d.figures.open" [context]="d.figures.late + ' past the time limit'" />
          <pj-figure [label]="i18n.L('Happy citizens', 'సంతోషంగా ఉన్న పౌరులు')" [value]="d.figures.happyPct === null ? '–' : d.figures.happyPct + '%'"
            [context]="d.figures.avgHoursToFix === null ? 'of ' + plural(d.figures.ratedCount, 'answer') : 'of ' + plural(d.figures.ratedCount, 'answer') + '; fixed in ' + duration(d.figures.avgHoursToFix) + ' on average'" />
        </div>
      </section>
    }
  `,
})
export class GrvHomeComponent implements OnInit {
  @Input() access!: GrvAccess;
  @Input() greeting = '';
  @Input() roleLine = '';
  readonly navigate = output<string>();
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly plural = plural;
  readonly duration = duration;

  readonly work = signal<GrvWork | null>(null);
  readonly workFailed = signal(false);
  readonly dash = signal<GrvDashboard | null>(null);

  readonly tasks = computed<PjTask[]>(() => {
    const w = this.work();
    if (!w) return [];
    return TASKS.filter((t) => w[t.key]?.count).map((t) => ({
      id: t.key, label: this.i18n.L(t.en, t.te), count: w[t.key].count,
      ...(w[t.key].late && t.key !== 'late' ? { tag: `${w[t.key].late} late`, tone: 'problem' as const } : {}),
    }));
  });

  /** One sentence: how much is waiting, and how much of it is late. */
  readonly answer = computed(() => {
    const w = this.work();
    if (!w) return '';
    const mine = w['mine'];
    if (mine?.count) return `${plural(mine.count, 'complaint')} given to you${mine.late ? `, ${mine.late} past the time limit` : ''}.`;
    const late = w['late'];
    if (late?.count) return `${plural(late.count, 'open complaint')} past the time limit.`;
    const rti = w['rtiMine'];
    if (rti?.count) return `${plural(rti.count, 'RTI application')} waiting for your reply${rti.late ? `, ${rti.late} past the time limit` : ''}.`;
    const asked = w['rtiInputs'];
    if (asked?.late) return `${plural(asked.late, 'RTI question')} to your department past the date to answer.`;
    const appeals = w['rtiAppeals'];
    if (appeals?.count) return `${plural(appeals.count, 'RTI appeal')} for you to decide${appeals.late ? `, ${appeals.late} past the time to decide` : ''}.`;
    return 'Nothing is past its time limit.';
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.workFailed.set(false);
    this.work.set(null);
    this.grv.get<GrvWork>('/dashboard/work').subscribe({ next: (w) => this.work.set(w), error: () => this.workFailed.set(true) });
    if (this.can('dashboard.view')) this.grv.get<GrvDashboard>('/dashboard', { days: 30 }).subscribe({ next: (d) => this.dash.set(d), error: () => this.dash.set(null) });
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  openTask(t: PjTask): void {
    this.navigate.emit(TASKS.find((x) => x.key === t.id)?.go || t.id);
  }
}
