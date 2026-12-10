import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { TrlAccess, TrlInspectionRow, TrlInspectionsSetup, TrlInspectionsSummary } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, PjTone, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { TrlVisitComponent } from '../dialogs/visit/trl-visit.component';
import { shortDate } from '../trl-utils';

const VIEWS = [
  { key: 'week', label: 'This week' },
  { key: 'overdue', label: 'Overdue' },
  { key: 'later', label: 'Later' },
  { key: 'done', label: 'Reported' },
] as const;

/**
 * Inspections (TRL-T14): the visits due, nearest first, by risk and by inspector, with each report one click away. An
 * inspector sees only their own visits, as cards to tap on a phone; the checklist opens from each.
 */
@Component({
  selector: 'app-trl-inspections',
  standalone: true,
  imports: [IconComponent, EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, TagComponent,
    TrlVisitComponent],
  template: `
    <p class="trl-answer">{{ answer() }}</p>
    @let r = list;
    <section class="ptx-register" aria-label="Inspections">
      <div class="trl-quick" role="group" aria-label="Show">
        @for (v of views; track v.key) {
          <button type="button" [attr.aria-pressed]="view() === v.key" (click)="setView(v.key)">{{ v.label }}
            @if (v.key === 'overdue' && summary()?.overdue && !field()) { <span class="trl-quick-n">{{ summary()!.overdue }}</span> }</button>
        }
      </div>
      @if (!field() && summary(); as s) {
        <div class="trl-quick trl-people" role="group" aria-label="Inspector">
          <button type="button" [attr.aria-pressed]="!who()" (click)="setWho('')">Everyone</button>
          @for (p of s.byInspector; track p.username) {
            <button type="button" [attr.aria-pressed]="who() === p.username" (click)="setWho(p.username)">{{ p.name }}
              @if (view() === 'week') { <span class="trl-quick-n">{{ p.due }}</span> }</button>
          }
        </div>
      }
      <div class="ptx-register-bar">
        <pj-filter-bar searchLabel="Search visits" placeholder="Trade, licence number, road or case" [(query)]="r.search" (search)="r.reload()" [showFilters]="false"
          [updatedAt]="r.loadedAt()" (refresh)="refresh()" />
      </div>
      @if (r.failed()) {
        <pj-error-state heading="We could not load the visits" (retry)="r.load()" />
      } @else if (field()) {
        <!-- the inspector's phone: one card per visit -->
        <ul class="trl-visits" [attr.aria-busy]="r.loading()">
          @for (x of r.rows(); track x.id) {
            <li>
              <button type="button" class="trl-visit-card" [class.late]="x.status === 'DUE' && x.dueOn < today()" (click)="openId.set(x.id)">
                <span class="trl-visit-when">{{ whenText(x) }}</span>
                <b>{{ x.name }}</b>
                <span>{{ x.trade }}</span>
                <span class="trl-sub">{{ x.place || 'Ward ' + x.ward?.number }}{{ x.place ? ', ward ' + x.ward?.number : '' }}</span>
                <span class="trl-visit-tags"><pj-tag [tone]="riskTone(x)">{{ riskText(x) }}</pj-tag>
                  @if (x.status === 'DONE') { <pj-tag [tone]="resultTone(x)">{{ x.resultText }}</pj-tag> }</span>
                <app-icon name="ri-arrow-right-s-line" [size]="24"></app-icon>
              </button>
            </li>
          } @empty {
            @if (!r.loading()) { <li><pj-empty-state icon="ri-clipboard-line" [heading]="emptyHeading()" [text]="r.narrowed() ? 'Try a shorter word.' : ''" /></li> }
          }
        </ul>
        <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="visit" many="visits"
          (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
      } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()">
            <caption class="pj-sr-only">Visits, {{ r.total() }}</caption>
            <thead><tr><th scope="col">{{ view() === 'done' ? 'Reported' : 'Day' }}</th><th scope="col">Trade or place</th><th scope="col">Risk</th>
              <th scope="col" class="pj-col-md">Inspector</th><th scope="col">State</th></tr></thead>
            @if (r.loading()) {
              <tbody pjSkeletonRows [rows]="8" [columns]="5" [hideFrom]="{ md: [3], lg: [] }"></tbody>
            } @else {
              <tbody>
                @for (x of r.rows(); track x.id) {
                  <tr class="pj-row">
                    <td class="trl-nowrap"><button type="button" class="pj-row-link" (click)="openId.set(x.id)">{{ whenText(x) }}</button>
                      @if (x.kind !== 'ROUTINE') { <span class="trl-sub">Drive</span> }</td>
                    <td>{{ x.name }}<span class="trl-sub">{{ x.trade }}, ward {{ x.ward?.number }}@if (x.licenceNo) {, <span class="pj-mono">{{ x.licenceNo }}</span>}</span></td>
                    <td><pj-tag [tone]="riskTone(x)">{{ riskText(x) }}</pj-tag></td>
                    <td class="pj-col-md">{{ x.inspectorName }}</td>
                    <td>@if (x.status === 'DONE') { <pj-tag [tone]="resultTone(x)">{{ x.findings && x.kind !== 'DRIVE_PLACE' && x.kind !== 'DRIVE_LAPSED' ? x.findings + (x.findings === 1 ? ' finding' : ' findings') : x.resultText }}</pj-tag> }
                      @else if (x.dueOn < today()) { <pj-tag tone="problem">Overdue</pj-tag> }
                      @else { <span class="trl-muted">Not yet</span> }</td>
                  </tr>
                }
              </tbody>
            }
          </table>
          @if (!r.loading() && !r.rows().length) {
            <pj-empty-state icon="ri-clipboard-line" [heading]="emptyHeading()" [text]="r.narrowed() ? 'Try a shorter word, or everyone.' : ''" />
          }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="visit" many="visits"
            (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
    </section>
    <app-trl-visit [open]="!!openId()" [visitId]="openId()" [permissions]="access().permissions" [setup]="setup()" (closed)="openId.set('')"
      (changed)="refresh()" />
  `,
})
export class TrlInspectionsComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  private trl = inject(TrlService);
  readonly views = VIEWS;
  readonly view = signal<string>('week');
  readonly who = signal('');
  readonly openId = signal('');
  readonly summary = signal<TrlInspectionsSummary | null>(null);
  readonly setup = signal<TrlInspectionsSetup | null>(null);
  /** An inspector works from their phone: their own visits, as cards. */
  readonly field = computed(() => this.access().permissions.includes('inspections.report') && !this.access().permissions.includes('inspections.assign'));
  readonly today = computed(() => this.summary()?.today ?? this.access().today);
  readonly list = new PjRegister<TrlInspectionRow>((q) =>
    this.trl.get<PjPage<TrlInspectionRow>>('/inspections', { ...q, view: this.view(), inspector: this.field() ? 'me' : this.who() }), {});

  readonly answer = computed(() => {
    const s = this.summary();
    if (!s) return '';
    const months = (r: 'HIGH' | 'MEDIUM') => s.everyMonths[r] ?? 0;
    if (this.field()) {
      const mine = s.mine ?? 0;
      return mine ? `You have ${mine} ${mine === 1 ? 'visit' : 'visits'} to make this week.` : 'No visits for you this week.';
    }
    const base = `${s.week} ${s.week === 1 ? 'inspection is' : 'inspections are'} due this week, ${s.high} of them high-risk trades`;
    const late = s.overdue ? `; ${s.overdue} ${s.overdue === 1 ? 'is' : 'are'} overdue` : '';
    return `${base}${late}. High-risk trades are visited every ${months('HIGH')} months and medium-risk every ${months('MEDIUM')}; ` +
      'low-risk trades are checked on a sample in the monthly drive.';
  });

  readonly emptyHeading = computed(() => {
    if (this.list.narrowed()) return 'No visit matches';
    return { week: 'No visits this week', overdue: 'Nothing overdue', later: 'No later visits set', done: 'No reports yet' }[this.view()] ?? 'No visits';
  });

  ngOnInit(): void {
    this.refresh();
    this.trl.get<TrlInspectionsSetup>('/inspections/setup').subscribe({ next: (s) => this.setup.set(s) });
  }

  refresh(): void {
    this.list.load();
    this.trl.get<TrlInspectionsSummary>('/inspections/summary').subscribe({ next: (s) => this.summary.set(s) });
  }

  setView(key: string): void {
    this.view.set(key);
    this.list.skip.set(0);
    this.list.reload();
  }

  setWho(username: string): void {
    this.who.set(username);
    this.list.skip.set(0);
    this.list.reload();
  }

  whenText(x: TrlInspectionRow): string {
    if (x.status === 'DONE') return dateText(x.doneOn);
    if (x.dueOn === this.today()) return 'Today';
    return x.dueOn < this.today() ? `Was due ${shortDate(x.dueOn)}` : dateText(x.dueOn);
  }

  riskText(x: TrlInspectionRow): string {
    if (x.kind === 'DRIVE_PLACE') return 'Unlicensed?';
    if (x.kind === 'DRIVE_LAPSED') return 'Not renewed';
    return { HIGH: 'High risk', MEDIUM: 'Medium risk', LOW: 'Low risk' }[x.risk];
  }

  riskTone(x: TrlInspectionRow): PjTone {
    if (x.kind === 'DRIVE_PLACE') return 'info';
    if (x.kind === 'DRIVE_LAPSED') return 'problem';
    return x.risk === 'HIGH' ? 'problem' : x.risk === 'MEDIUM' ? 'pending' : 'neutral';
  }

  resultTone(x: TrlInspectionRow): PjTone {
    return x.result === 'CLEAR' || x.result === 'NOT_A_TRADE' || x.result === 'NOT_FOUND' ? 'done' : 'pending';
  }
}
