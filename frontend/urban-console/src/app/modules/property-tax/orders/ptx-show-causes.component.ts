import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { Notice, PtxAccess } from '../../../core/models/ptx.model';
import { ShowCause, ShowCauseAction, ShowCausePurpose, ShowCauseSummary } from '../../../core/models/ptx-more.model';
import { PtxService } from '../../../core/services/ptx.service';
import { dateText, moneyExact } from '../../../shared/format/pj-format';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxDocumentComponent } from '../shared/ptx-document.component';
import { PtxChoice, PtxColumn, PtxListComponent, fact, placeFacts, ptxList, wardChoice } from '../shared/ptx-list.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { PtxTrailComponent } from '../shared/ptx-trail.component';
import { dmy, errorText, sentence } from '../ptx-utils';
import { ShowCauseNewComponent } from './dialogs/show-cause-new.component';
import { ShowCauseStepComponent } from './dialogs/show-cause-step.component';
import { OUTCOME_WORDS, PURPOSES, SHOW_CAUSE_STEPS, showCauseTag } from './order-words';

const BUTTON: Record<ShowCauseAction, string> = {
  ISSUE: 'Check and send', DECIDE: 'Decide', RECORD_HEARING: 'Record the hearing', SET_HEARING: 'Fix the hearing', REPLY: 'Record a reply', CANCEL: 'Withdraw',
};
const ORDER: ShowCauseAction[] = ['ISSUE', 'DECIDE', 'RECORD_HEARING', 'SET_HEARING', 'REPLY', 'CANCEL'];

/** Show-cause notices: the owner is asked for reasons, can reply and be heard, and a second officer decides (SRS PTX-FR-008, 013, 014, 016). */
@Component({
  selector: 'app-ptx-show-causes',
  standalone: true,
  imports: [...PJ_UI, IconComponent, PtxListComponent, PtxTrailComponent, PtxOutcomeComponent, PtxDocumentComponent, ShowCauseNewComponent, ShowCauseStepComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    @if (paper(); as n) {
      <button type="button" class="pj-btn pj-btn-tertiary ptx-back-link" (click)="paper.set(null)"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> Back to the notices</button>
      <app-ptx-document kind="NOTICE" [notice]="n"></app-ptx-document>
    } @else {
      @if (counts(); as c) {
        <div class="ptx-steps-bar" role="group" aria-label="Notices by step">
          @for (s of steps; track s.key) {
            <button type="button" [class.on]="list.filters()['status'] === s.status" [attr.aria-pressed]="list.filters()['status'] === s.status" (click)="list.setFilter('status', list.filters()['status'] === s.status ? 'OPEN' : s.status)">
              <b>{{ c[s.key] }}</b><span>{{ s.label }}</span>
            </button>
          }
        </div>
      }
      <app-ptx-list [list]="list" label="Show-cause notices" one="notice" many="notices" icon="ri-questionnaire-line" [columns]="columns" [choices]="choices"
        placeholder="Notice, case, property or address" emptyText="The system prepares one when it finds a reason. You can also prepare one yourself."
        [heading]="heading" [panelTag]="tag" [facts]="facts">
        @if (can('showcause.manage')) { <button listBar type="button" class="pj-btn pj-btn-main" (click)="adding.set({ purpose: 'RECOVERY', ref: '' })"><app-icon name="ri-add-line" [size]="18"></app-icon> Prepare a notice</button> }
        @if (shown(); as s) { <p panelLead class="ptx-panel-note">{{ s.statusText }}</p> }
        <div panel>
          @if (shown(); as s) {
            <h3 class="ptx-pay-sub">Why it was sent</h3>
            <p>{{ s.grounds }}</p>
            <p class="ptx-muted">{{ s.proposed }}</p>
            @if (s.replyText) { <blockquote class="ptx-quote"><b>The owner replied, {{ dmy(s.repliedAt) }}</b>{{ s.replyText }}</blockquote> }
            @if (s.replyDocuments.length) { <p class="ptx-muted">Papers given: {{ s.replyDocuments.join(', ') }}</p> }
            @if (s.orderText) { <blockquote class="ptx-quote"><b>Order {{ s.orderNo }}</b>{{ s.orderText }}</blockquote> }
            <app-ptx-trail [events]="s.timeline || []" />
          }
        </div>
        <ng-container panelFoot>
          @for (a of actions(); track a; let first = $first) {
            <button type="button" class="pj-btn" [class.pj-btn-main]="first && a !== 'CANCEL'" [class.pj-btn-secondary]="!first && a !== 'CANCEL'" [class.pj-btn-tertiary]="a === 'CANCEL'" (click)="act(a)">{{ button[a] }}</button>
          }
          @if (shown()?.noticeNo) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="show()">See the notice</button> }
        </ng-container>
      </app-ptx-list>
    }
    @if (adding(); as start) { <app-show-cause-new [start]="start" (closed)="prepared($event)" /> }
    @if (doing(); as d) { <app-show-cause-step [notice]="d.notice" [action]="d.action" (closed)="done($event)" /> }
  `,
})
export class PtxShowCausesComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private route = inject(ActivatedRoute);
  readonly dmy = dmy;
  readonly button = BUTTON;
  readonly tag = showCauseTag;
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly counts = signal<ShowCauseSummary | null>(null);
  readonly adding = signal<{ purpose: ShowCausePurpose; ref: string } | null>(null);
  readonly doing = signal<{ notice: ShowCause; action: ShowCauseAction } | null>(null);
  readonly paper = signal<Notice | null>(null);
  /** The whole record of the row in the panel; the list row stands in until it arrives. */
  private readonly detail = signal<ShowCause | null>(null);
  readonly steps: { key: keyof ShowCauseSummary; status: string; label: string }[] = [
    { key: 'toSend', status: 'DRAFT', label: 'To send' }, { key: 'waiting', status: 'ISSUED', label: 'Waiting for a reply' }, { key: 'replied', status: 'REPLIED', label: 'Owner replied' },
    { key: 'hearing', status: 'HEARING', label: 'Hearing fixed' }, { key: 'toDecide', status: 'HEARD', label: 'To decide' }, { key: 'decided', status: 'DECIDED', label: 'Decided' },
  ];
  choices: PtxChoice[] = [];
  list!: ReturnType<typeof ptxList<ShowCause>>;

  readonly columns: PtxColumn<ShowCause>[] = [
    { head: 'Notice', text: (s) => s.purposeName, sub: (s) => s.caseNo },
    { head: 'Property', text: (s) => s.upin || '', sub: (s) => s.address || '', from: 'md' },
    { head: 'Amount', text: (s) => (s.finalAmount ?? s.proposedAmount) === null ? '' : moneyExact(s.finalAmount ?? s.proposedAmount), num: true, from: 'lg' },
    { head: 'What is next', text: (s) => s.statusText },
    { head: 'Step', tag: showCauseTag },
  ];

  readonly shown = computed(() => {
    const row = this.list.panelRow();
    const full = this.detail();
    return row && full?.caseNo === row.caseNo ? full : row;
  });
  readonly actions = computed(() => ORDER.filter((a) => this.shown()?.actions.includes(a)));

  ngOnInit(): void {
    this.choices = [{ key: 'status', label: 'Step', options: SHOW_CAUSE_STEPS }, { key: 'purpose', label: 'Reason', options: PURPOSES }, wardChoice(this.access)];
    const params = this.route.snapshot.queryParamMap;
    const no = params.get('no');
    // sent here from a recovery case, an application or a property to prepare the notice for it
    const purpose = PURPOSES.find((p) => p.value === params.get('purpose'))?.value;
    if (purpose && params.get('ref') && this.can('showcause.manage')) this.adding.set({ purpose, ref: params.get('ref')! });
    this.list = ptxList<ShowCause>(this.ptx, '/show-causes', this.choices, { status: no ? '' : 'OPEN' });
    const open = this.list.open.bind(this.list);
    this.list.open = (row) => {
      open(row);
      this.load(row.caseNo);
    };
    if (no) {
      this.list.search.set(no);
      this.ptx.get<ShowCause>(`/show-causes/${encodeURIComponent(no)}`).subscribe({ next: (s) => this.list.open(s), error: (e) => this.fail(e) });
    }
    this.refresh();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  private refresh(): void {
    this.list.load();
    this.ptx.get<ShowCauseSummary>('/show-causes/summary').subscribe({ next: (c) => this.counts.set(c), error: () => this.counts.set(null) });
  }

  private load(no: string): void {
    this.ptx.get<ShowCause>(`/show-causes/${encodeURIComponent(no)}`).subscribe({ next: (s) => this.detail.set(s), error: (e) => this.fail(e) });
  }

  private fail(e: unknown): void {
    this.outcome.set({ tone: 'error', text: errorText(e) });
  }

  readonly heading = (s: ShowCause): string => s.purposeName;

  readonly facts = (s: ShowCause): PjSummaryRow[] => [
    ...fact('Number', s.caseNo, true), ...placeFacts(s), ...fact('For', s.refNo === s.upin ? '' : s.refNo, true),
    ...fact('Amount proposed', s.proposedAmount === null ? '' : moneyExact(s.proposedAmount)),
    ...fact('Notice', s.noticeNo, true), ...fact('Sent', s.issuedAt ? `${dateText(s.issuedAt)}${s.issuedBy ? `, by ${s.issuedBy}` : ''}` : ''),
    ...fact('Served', s.servedAt ? dateText(s.servedAt) : ''), ...fact('Reply by', s.replyUntil ? dateText(s.replyUntil) : ''),
    ...fact('Hearing', s.hearingAt ? `${dmy(s.hearingAt)}, ${s.hearingPlace}` : ''),
    ...fact('Order', s.outcome ? `${OUTCOME_WORDS[s.outcome]}${s.finalAmount !== null ? `, ${moneyExact(s.finalAmount)}` : ''}` : ''),
    ...fact('Decided', s.decidedAt ? `${dateText(s.decidedAt)}${s.decidedBy ? `, by ${s.decidedBy}` : ''}` : ''),
    ...fact('Applies from', s.appliesFrom ? dateText(s.appliesFrom) : ''), ...fact('Ended', s.endedOn ? dateText(s.endedOn) : ''),
  ];

  act(action: ShowCauseAction): void {
    const notice = this.shown();
    this.list.closePanel();
    if (notice) this.doing.set({ notice, action });
  }

  show(): void {
    const no = this.shown()?.noticeNo;
    this.list.closePanel();
    this.ptx.get<Notice>(`/notices/${encodeURIComponent(no!)}`).subscribe({ next: (n) => this.paper.set(n), error: (e) => this.fail(e) });
  }

  /** A prepared notice opens at once, so its reasons are checked and it is sent. */
  prepared(s: ShowCause | null): void {
    this.adding.set(null);
    if (!s) return;
    this.outcome.set({ tone: 'ok', text: `${s.caseNo} is prepared for ${s.upin}. Check the reasons, then send it.` });
    this.refresh();
    this.doing.set(s.actions.includes('ISSUE') ? { notice: s, action: 'ISSUE' } : null);
  }

  done(s: ShowCause | null): void {
    this.doing.set(null);
    if (!s) return;
    const text = s.status === 'DECIDED' ? `Order ${s.orderNo} is given. ${sentence(s.effect)}` : s.status === 'CANCELLED' ? `${s.caseNo} is withdrawn.` : `${s.caseNo}: ${s.statusText}`;
    this.outcome.set({ tone: 'ok', text });
    this.refresh();
  }
}
