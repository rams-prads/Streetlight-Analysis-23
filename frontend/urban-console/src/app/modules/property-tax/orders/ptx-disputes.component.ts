import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { PtxAccess } from '../../../core/models/ptx.model';
import { Dispute, DisputeSummary } from '../../../core/models/ptx-more.model';
import { PtxService } from '../../../core/services/ptx.service';
import { dateText, moneyExact, moneyShort } from '../../../shared/format/pj-format';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxChoice, PtxColumn, PtxListComponent, fact, placeFacts, ptxList, wardChoice } from '../shared/ptx-list.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { PtxTrailComponent } from '../shared/ptx-trail.component';
import { errorText } from '../ptx-utils';
import { DisputeNewComponent } from './dialogs/dispute-new.component';
import { DISPUTE_STEP, DisputeStep, DisputeStepComponent } from './dialogs/dispute-step.component';
import { disputeTag } from './order-words';

/** Objections, petitions, appeals and court cases in one list, with what each holds out of recovery and any stay (SRS PTX-FR-022). */
@Component({
  selector: 'app-ptx-disputes',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxListComponent, PtxTrailComponent, PtxOutcomeComponent, DisputeNewComponent, DisputeStepComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    @if (summary(); as s) {
      <div class="ptx-figures">
        <pj-figure label="Open disputes" [value]="s.open + ''" />
        <pj-figure label="In court" [value]="s.courtCases + ''" />
        <pj-figure label="Held out of recovery" [value]="short(s.held)" [exact]="exact(s.held)" />
        <pj-figure label="Stays in force" [value]="s.stays + ''" />
        <pj-figure label="Hearings in 14 days" [value]="s.hearingsSoon + ''" />
      </div>
    }
    <app-ptx-list [list]="list" label="Disputes and stays" one="dispute" many="disputes" icon="ri-scales-3-line" [columns]="columns" [choices]="choices"
      placeholder="Dispute, case, court, property or address" emptyText="Objections, petitions and appeals come here by themselves when they are filed." [heading]="heading" [panelTag]="tag" [facts]="facts">
      @if (can('dispute.manage')) { <button listBar type="button" class="pj-btn pj-btn-main" (click)="adding.set(true)"><app-icon name="ri-add-line" [size]="18"></app-icon> Record a court case</button> }
      @if (shown()?.stayActive) { <p panelLead class="ptx-panel-note">A stay is in force{{ shown()!.stayUntil ? ' until ' + date(shown()!.stayUntil) : ' until further orders' }}. Reminders, notices and recovery are stopped for this property.</p> }
      <div panel>
        @if (shown(); as d) {
          <h3 class="ptx-pay-sub">What it is about</h3>
          <p>{{ d.subject }}</p>
          @if (d.status === 'OPEN' && d.kind !== 'COURT_CASE') { <p class="ptx-muted">This closes by itself when the {{ d.kindName.toLowerCase() }} is decided.</p> }
          <app-ptx-trail [events]="d.timeline || []" />
        }
      </div>
      <ng-container panelFoot>
        @for (s of steps(); track s; let first = $first) { <button type="button" class="pj-btn" [class.pj-btn-main]="first" [class.pj-btn-secondary]="!first" (click)="act(s)">{{ words[s].button }}</button> }
      </ng-container>
    </app-ptx-list>
    @if (adding()) { <app-dispute-new [upin]="forUpin" (closed)="saved($event)" /> }
    @if (doing(); as d) { <app-dispute-step [access]="access" [dispute]="d.dispute" [step]="d.step" (closed)="saved($event)" /> }
  `,
})
export class PtxDisputesComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private route = inject(ActivatedRoute);
  readonly words = DISPUTE_STEP;
  readonly tag = disputeTag;
  readonly date = dateText;
  readonly short = moneyShort;
  readonly exact = moneyExact;
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly summary = signal<DisputeSummary | null>(null);
  readonly adding = signal(false);
  readonly doing = signal<{ dispute: Dispute; step: DisputeStep } | null>(null);
  private readonly detail = signal<Dispute | null>(null);
  forUpin = '';
  choices: PtxChoice[] = [];
  list!: ReturnType<typeof ptxList<Dispute>>;

  readonly columns: PtxColumn<Dispute>[] = [
    { head: 'Dispute', text: (d) => d.kindName, sub: (d) => d.externalNo || d.refNo || d.disputeNo },
    { head: 'Property', text: (d) => d.upin || '', sub: (d) => d.address || '', from: 'md' },
    { head: 'Before', text: (d) => d.authority, from: 'lg' },
    { head: 'In dispute', text: (d) => moneyExact(d.heldAmount), num: true },
    { head: 'Next hearing', text: (d) => (d.nextHearingOn && d.status === 'OPEN' ? dateText(d.nextHearingOn) : ''), from: 'md' },
    { head: 'State', tag: disputeTag },
  ];

  readonly shown = computed(() => {
    const row = this.list.panelRow();
    const full = this.detail();
    return row && full?.disputeNo === row.disputeNo ? full : row;
  });

  readonly steps = computed<DisputeStep[]>(() => {
    const d = this.shown();
    if (!d?.canManage) return [];
    return [...(d.kind === 'COURT_CASE' ? (['CLOSE'] as DisputeStep[]) : []), d.stayActive ? 'STAY_LIFTED' : 'STAY', 'HEARING', 'HOLD', 'ORDER'];
  });

  ngOnInit(): void {
    this.choices = [
      { key: 'status', label: 'State', options: [{ value: 'OPEN', label: 'Open' }, { value: 'CLOSED', label: 'Closed' }] },
      { key: 'kind', label: 'Kind', options: [{ value: 'OBJECTION', label: 'Objection' }, { value: 'REVISION_PETITION', label: 'Revision petition' }, { value: 'APPEAL', label: 'Appeal' }, { value: 'COURT_CASE', label: 'Court case' }] },
      { key: 'stayed', label: 'Stay', options: [{ value: 'true', label: 'Stay in force' }] }, wardChoice(this.access),
    ];
    const q = this.route.snapshot.queryParamMap;
    const no = q.get('no');
    this.list = ptxList<Dispute>(this.ptx, '/disputes', this.choices, { status: no ? '' : 'OPEN' });
    const open = this.list.open.bind(this.list);
    this.list.open = (row) => {
      open(row);
      this.ptx.get<Dispute>(`/disputes/${encodeURIComponent(row.disputeNo)}`).subscribe({ next: (d) => this.detail.set(d), error: (e) => this.fail(e) });
    };
    if (no) {
      this.list.search.set(no);
      this.ptx.get<Dispute>(`/disputes/${encodeURIComponent(no)}`).subscribe({ next: (d) => this.list.open(d), error: (e) => this.fail(e) });
    }
    this.forUpin = q.get('upin') || '';
    this.adding.set(!!this.forUpin && this.can('dispute.manage'));
    this.refresh();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  private refresh(): void {
    this.list.load();
    this.ptx.get<DisputeSummary>('/disputes/summary').subscribe({ next: (s) => this.summary.set(s), error: () => this.summary.set(null) });
  }

  private fail(e: unknown): void {
    this.outcome.set({ tone: 'error', text: errorText(e) });
  }

  readonly heading = (d: Dispute): string => `${d.kindName}, ${d.authority}`;

  readonly facts = (d: Dispute): PjSummaryRow[] => {
    const full = this.detail()?.disputeNo === d.disputeNo ? this.detail()! : d;
    return [
      ...fact('Number', d.disputeNo, true), ...fact('Case number', d.externalNo, true), ...fact('Application', d.applicationNo || d.refNo, true), ...placeFacts(d),
      ...fact('Owed in all', full.totalDue === undefined ? '' : moneyExact(full.totalDue)), ...fact('In dispute', moneyExact(d.heldAmount)),
      ...fact('Can be recovered now', full.recoverable === undefined ? '' : moneyExact(full.recoverable)),
      ...fact('Stay order', d.stayOrderNo ? `${d.stayOrderNo}, from ${dateText(d.stayFrom)}${d.stayLiftedOn ? `, lifted ${dateText(d.stayLiftedOn)}` : ''}` : ''),
      ...fact('Next hearing', d.nextHearingOn && d.status === 'OPEN' ? dateText(d.nextHearingOn) : ''), ...fact('Opened', dateText(d.openedAt)),
      ...fact('Closed', d.closedAt ? `${dateText(d.closedAt)}${d.orderNo ? `, order ${d.orderNo}` : ''}` : ''), ...fact('Result', d.orderNote),
    ];
  };

  act(step: DisputeStep): void {
    const dispute = this.shown();
    this.list.closePanel();
    if (dispute) this.doing.set({ dispute, step });
  }

  saved(d: Dispute | null): void {
    this.adding.set(false);
    this.doing.set(null);
    if (!d) return;
    const now = d.result ? ` The yearly tax is now ${moneyExact(d.result.annualTax)}, from ${dateText(d.result.effectiveFrom)}.` : '';
    this.outcome.set({ tone: 'ok', text: d.status === 'CLOSED' ? `${d.externalNo || d.disputeNo} is closed.${now}` : `${d.externalNo || d.disputeNo} is saved. ${moneyExact(d.recoverable)} of ${moneyExact(d.totalDue)} can be recovered now.` });
    this.refresh();
  }
}
