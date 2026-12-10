import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { TrlCase } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText, moneyWhole, timeText } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, PjTone, SidePanelComponent, SkeletonComponent, TagComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

type Choice = 'DROP' | 'SUSPEND' | 'CANCEL' | 'KEEP' | 'REDUCE' | 'WAIVE';

/**
 * One hearing (TRL-T10, T15): what the case is about, the notice that went, the late fee in question, every note in order,
 * and the next step for whoever opens it: the licensing officer advises on a petition, the Commissioner decides.
 */
@Component({
  selector: 'app-trl-case-panel',
  standalone: true,
  imports: [FormsModule, RouterLink, ConfirmationComponent, FieldComponent, SidePanelComponent, SkeletonComponent, TagComponent],
  template: `
    <pj-side-panel class="trl-wide-panel" [open]="open()" [heading]="c()?.tradeName ? c()!.kindText + ': ' + c()!.tradeName : 'Case ' + caseNo()" (closed)="closed.emit()">
      @if (c()) { <pj-tag pjPanelTag [tone]="tone()">{{ stateText() }}</pj-tag> }
      @if (c(); as k) {
        <div class="trl-panel">
          <p class="trl-note"><span class="pj-mono">{{ k.caseNo }}</span>, filed {{ date(k.filedOn) }}. Licence
            <a class="pj-link pj-mono" [routerLink]="['/modules/trl/trades', k.licenceNo]">{{ k.licenceNo }}</a>, {{ k.trade }}, {{ k.owner }}.</p>
          @if (k.status !== 'DECIDED') {
            <p class="trl-now-line">{{ k.kind === 'SHOW_CAUSE' ? 'Hearing on ' + date(k.hearingOn) + '. The licence stays in force until then.'
              : 'To be decided by ' + date(k.hearingOn) + '.' }}</p>
          }
          @if (k.kind === 'SHOW_CAUSE') {
            <dl class="pj-summary">
              <div class="pj-summary-row"><dt>Proposed</dt><dd>{{ k.proposal === 'CANCEL' ? 'Cancel the licence' : 'Suspend the licence' }}</dd></div>
              <div class="pj-summary-row"><dt>Why</dt><dd>{{ k.reason }}</dd></div>
              <div class="pj-summary-row"><dt>What was found</dt><dd>{{ k.found }}</dd></div>
              <div class="pj-summary-row"><dt>Reply by</dt><dd>{{ date(k.replyBy) }}</dd></div>
            </dl>
            @if (k.notice) {
              <h3 class="trl-h3">Notice {{ k.notice.no }}, sent by {{ k.notice.channelText }}</h3>
              <blockquote class="trl-quote">{{ k.notice.text }}</blockquote>
            }
          } @else {
            <h3 class="trl-h3">What the petition says</h3>
            <blockquote class="trl-quote">{{ k.reason }}</blockquote>
            @if (k.licenceYear; as y) {
              <dl class="pj-summary">
                <div class="pj-summary-row"><dt>Licence fee for {{ k.yearLabel }}</dt><dd>{{ money(y.fee) }}</dd></div>
                <div class="pj-summary-row"><dt>Late fee {{ k.status === 'DECIDED' ? 'now' : 'paid' }}</dt><dd>{{ money(y.lateFee) }}, {{ y.latePercent }}% of the fee</dd></div>
                @if (y.receiptNo) { <div class="pj-summary-row"><dt>Paid</dt><dd>{{ date(y.paidOn) }}, receipt <span class="pj-mono">{{ y.receiptNo }}</span></dd></div> }
              </dl>
            }
            @if (k.recommendation) {
              <p class="trl-done">The licensing officer advises: {{ advice(k.recommendation, k.recommendedPercent) }}.</p>
            }
          }
          @if (k.status === 'DECIDED') {
            <p class="trl-now-line">{{ k.decisionText }}{{ k.refund ? ': ' + money(k.refund) + ' refunded' : '' }}{{ k.suspendUntil ? ', to ' + date(k.suspendUntil) : '' }}. Decided {{ date(k.decidedOn) }}.</p>
            @if (k.appeal) { <p class="trl-note">{{ k.appeal }}</p> }
          }
          @if (k.notes.length) {
            <h3 class="trl-h3">Notes</h3>
            <ol class="trl-log">@for (n of k.notes; track $index) { <li class="trl-log-note"><small>{{ date(n.at) }}, {{ time(n.at) }}, {{ n.by }}</small>{{ n.text }}</li> }</ol>
          }

          @if (outcome()) {
            <pj-confirmation [heading]="outcomeHeading()" refLabel="Case" [reference]="k.caseNo"><p>{{ outcome() }}</p></pj-confirmation>
          } @else if (k.status !== 'DECIDED' && (canAdvise() || canDecide())) {
            <form class="pj-form-stack trl-case-form" (submit)="$event.preventDefault()" novalidate>
              @if (choices().length) {
                <fieldset class="trl-fieldset">
                  <legend>{{ canDecide() ? 'Your decision' : 'Your advice to the Commissioner' }}</legend>
                  @for (ch of choices(); track ch.value) {
                    <label class="pj-choice"><input type="radio" name="choice" [value]="ch.value" [(ngModel)]="choice" /><span>{{ ch.label }}</span></label>
                  }
                  @if (choice === 'REDUCE') {
                    <pj-field label="Reduce the late fee to" hint="Percent of the fee"><input class="pj-input short" type="number" min="0" name="pct" [(ngModel)]="percent" /></pj-field>
                  }
                </fieldset>
              }
              <pj-field [label]="choices().length ? 'Your note' : 'Add a note'" [hint]="choices().length ? 'Kept on the case; the trader is told the decision' : 'Such as the trader\\'s reply, as received'">
                <textarea class="pj-input" name="note" rows="3" maxlength="2000" [(ngModel)]="note"></textarea>
              </pj-field>
              @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
              <p class="trl-row-actions">
                @if (canDecide()) { <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="decide()">Record the decision</button> }
                @else if (k.kind === 'REVISION') { <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="advise()">Send your advice</button> }
                <button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="addNote()">Only add the note</button>
              </p>
            </form>
          }
          @if (canLift()) {
            <p><button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="lift()">End the suspension</button></p>
          }
        </div>
      } @else if (problem()) {
        <p class="trl-problem" role="alert">{{ problem() }}</p>
      } @else {
        <div aria-busy="true"><pj-skeleton width="60%" /><pj-skeleton shape="block" height="180px" /></div>
      }
      <div pjPanelFoot class="trl-foot"><button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button></div>
    </pj-side-panel>
  `,
})
export class TrlCasePanelComponent {
  readonly open = input(false);
  readonly caseNo = input.required<string>();
  readonly permissions = input<string[]>([]);
  readonly today = input<string>('');
  readonly closed = output<void>();
  readonly changed = output<void>();
  private trl = inject(TrlService);
  readonly c = signal<TrlCase | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly outcome = signal('');
  readonly outcomeHeading = signal('');
  readonly money = moneyWhole;
  readonly date = dateText;
  readonly time = timeText;
  choice: Choice | '' = '';
  percent: number | null = null;
  note = '';

  readonly canDecide = computed(() => this.permissions().includes('cases.decide'));
  readonly canAdvise = computed(() => this.permissions().includes('cases.raise'));
  readonly canLift = computed(() => {
    const k = this.c();
    return !!k && this.canAdvise() && k.decision === 'SUSPEND' && k.licenceStatus === 'SUSPENDED' && !!k.suspendUntil && k.suspendUntil < this.today();
  });
  readonly choices = computed(() => {
    const k = this.c();
    if (!k) return [];
    if (this.canDecide()) {
      return k.kind === 'SHOW_CAUSE'
        ? [{ value: 'DROP', label: 'Drop it: the licence continues' }, { value: 'SUSPEND', label: 'Suspend the licence' }, { value: 'CANCEL', label: 'Cancel the licence' }]
        : [{ value: 'KEEP', label: 'Keep the late fee' }, { value: 'REDUCE', label: 'Reduce the late fee' }, { value: 'WAIVE', label: 'Waive the late fee' }];
    }
    return k.kind === 'REVISION' ? [{ value: 'KEEP', label: 'Keep the late fee' }, { value: 'REDUCE', label: 'Reduce the late fee' }, { value: 'WAIVE', label: 'Waive the late fee' }] : [];
  });
  readonly tone = computed<PjTone>(() => (this.c()?.status === 'DECIDED' ? 'neutral' : this.c()?.status === 'RECOMMENDED' ? 'info' : 'pending'));
  readonly stateText = computed(() => ({ OPEN: 'To be heard', RECOMMENDED: 'Advised', DECIDED: 'Decided' })[this.c()?.status ?? 'OPEN']);

  constructor() {
    effect(() => {
      const open = this.open();
      const no = this.caseNo();
      untracked(() => {
        if (!open || !no) return;
        this.c.set(null);
        this.problem.set('');
        this.outcome.set('');
        this.note = '';
        this.percent = null;
        this.choice = '';
        this.load(no);
      });
    });
  }

  private load(no: string): void {
    this.trl.get<TrlCase>(`/cases/${encodeURIComponent(no)}`).subscribe({
      next: (k) => {
        this.c.set(k);
        if (k.recommendation && this.canDecide()) {
          this.choice = k.recommendation;
          this.percent = k.recommendedPercent;
        }
      },
      error: (e) => this.problem.set(errorText(e)),
    });
  }

  advice(choice: string, percent: number | null): string {
    return { KEEP: 'keep the late fee', WAIVE: 'waive the late fee', REDUCE: `reduce the late fee to ${percent}%` }[choice] ?? choice;
  }

  private act(path: string, body: object, heading: string): void {
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ case: TrlCase; message: string }>(path, body).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.c.set(r.case);
        this.outcomeHeading.set(heading);
        this.outcome.set(r.message);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  decide(): void {
    if (!this.choice) return this.problem.set('Choose the decision.');
    if (this.note.trim().length < 10) return this.problem.set('Write a note of at least 10 characters for the record.');
    this.act(`/cases/${encodeURIComponent(this.caseNo())}/decide`, { decision: this.choice, percent: this.percent, note: this.note.trim() }, 'Decision recorded');
  }

  advise(): void {
    if (!this.choice) return this.problem.set('Choose your advice.');
    if (this.note.trim().length < 10) return this.problem.set('Write a note of at least 10 characters saying why.');
    this.act(`/cases/${encodeURIComponent(this.caseNo())}/recommend`, { recommendation: this.choice, percent: this.percent, note: this.note.trim() }, 'Advice sent');
  }

  addNote(): void {
    if (this.note.trim().length < 3) return this.problem.set('Write the note first.');
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<TrlCase>(`/cases/${encodeURIComponent(this.caseNo())}/notes`, { text: this.note.trim() }).subscribe({
      next: (k) => {
        this.busy.set(false);
        this.c.set(k);
        this.note = '';
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  lift(): void {
    this.act(`/cases/${encodeURIComponent(this.caseNo())}/lift`, {}, 'Suspension ended');
  }
}
