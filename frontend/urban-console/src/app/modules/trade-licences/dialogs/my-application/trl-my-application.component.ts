import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlApplication, TrlPaid } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText } from '../../../../shared/format/pj-format';
import { SidePanelComponent, SkeletonComponent, TagComponent } from '../../../../shared/ui';
import { TrlPayBoxComponent } from '../../portal/trl-pay-box.component';
import { TrlSumComponent } from '../../shared/trl-sum.component';
import { TrlTotalComponent, rupees } from '../../shared/trl-total.component';
import { appStatusOf, errorText } from '../../trl-utils';

/**
 * One of the trader's applications: where it stands and what happens next, the fee as a sum, the licensing section's
 * decisions, and the one thing to do now: pay, answer and send it again, or open the licence.
 */
@Component({
  selector: 'app-trl-my-application',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, SkeletonComponent, TagComponent, TrlPayBoxComponent, TrlSumComponent, TrlTotalComponent],
  template: `
    <pj-side-panel class="trl-wide-panel" [open]="open()" [heading]="app()?.title || 'Application ' + applicationNo()" (closed)="closed.emit()">
      @if (app()) { <pj-tag pjPanelTag [tone]="status().tone">{{ status().text }}</pj-tag> }
      @if (app(); as a) {
        <div class="trl-panel">
          <p class="trl-note"><span class="pj-mono">{{ a.applicationNo }}</span>, {{ a.kindText.toLowerCase() }}, sent {{ date(a.receivedOn) }}</p>
          <p class="trl-now-line">{{ nextStep() }}</p>
          @if (a.working; as w) {
            <app-trl-sum [working]="w" [className]="a.kind === 'TEMPORARY' ? 'Temporary stall' : a.tradeClass ? 'Class ' + a.tradeClass.code : ''" [unit]="a.tradeClass?.unit ?? null" [answer]="'Fee'" />
            @if (a.gst) { <app-trl-total [fee]="a.fee" [gst]="a.gst" [gstPercent]="a.gstPercent" /> }
          }
          @if (a.enterprise; as e) { <p class="trl-note">{{ e.kindName }}@if (e.number) {, <span class="pj-mono">{{ e.number }}</span>}: {{ e.checkText }}.</p> }
          @if (a.conditions.length) {
            <h3 class="trl-h3">Conditions on the licence</h3>
            <ol class="trl-steps">@for (c of a.conditions; track $index) { <li>{{ c }}</li> }</ol>
          }
          @if (a.notes.length) {
            <h3 class="trl-h3">What has happened</h3>
            <ol class="trl-log">@for (n of a.notes; track n.id) { <li class="trl-log-note"><small>{{ date(n.at) }}, {{ n.by }}</small>{{ n.text }}</li> }</ol>
          }

          @if (a.status === 'PAYMENT_DUE') {
            <app-trl-pay-box [applicationNo]="a.applicationNo" [amount]="a.toPay ?? a.fee" (done)="onPaid($event)" />
          } @else if (a.status === 'RETURNED') {
            <form class="pj-form-stack" (submit)="$event.preventDefault(); resend()" novalidate>
              <label class="pj-field-label" for="trl-answer">Your answer</label>
              <textarea id="trl-answer" class="pj-input" name="answer" rows="3" maxlength="1000" [(ngModel)]="answer"
                placeholder="What you have done, such as the registration number asked for"></textarea>
              @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
              <p><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()">Send it again</button></p>
            </form>
          }
          @if (done()) { <p class="trl-done" role="status">{{ done() }}</p> }
        </div>
      } @else if (problem()) {
        <p class="trl-problem" role="alert">{{ problem() }}</p>
      } @else {
        <div aria-busy="true"><pj-skeleton width="60%" /><pj-skeleton shape="block" height="160px" /></div>
      }
      <div pjPanelFoot class="trl-foot">
        @if (app()?.status === 'ISSUED' && app()?.licenceNo) {
          <button type="button" class="pj-btn pj-btn-main" (click)="licence.emit(app()!.licenceNo!)">View the licence</button>
        }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlMyApplicationComponent {
  readonly open = input(false);
  readonly applicationNo = input.required<string>();
  readonly closed = output<void>();
  readonly changed = output<void>();
  readonly licence = output<string>();
  private trl = inject(TrlService);
  readonly app = signal<TrlApplication | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly done = signal('');
  answer = '';
  readonly date = dateText;

  readonly status = computed(() => appStatusOf(this.app()?.status ?? 'WITH_DESK'));
  readonly nextStep = computed(() => {
    const a = this.app();
    if (!a) return '';
    const fee = rupees(a.toPay ?? a.fee);
    switch (a.status) {
      case 'PAYMENT_DUE':
        return a.decidedOn ? `Approved on ${dateText(a.decidedOn)}. Pay ${fee} and the licence is issued at once.` : `Pay ${fee} and the licence is issued at once.`;
      case 'WITH_DESK':
        return a.clock ? `With the licensing section, which decides by ${dateText(a.clock.dueOn)}. You pay ${fee} once it is approved.` : 'With the licensing section.';
      case 'RETURNED':
        return 'Sent back to you. Read the note below, then answer and send it again.';
      case 'REJECTED':
        return 'Rejected. The note below says why.';
      default:
        return `Licence ${a.licenceNo} issued on ${dateText(a.paidOn)}.`;
    }
  });

  constructor() {
    effect(() => {
      const open = this.open();
      const no = this.applicationNo();
      untracked(() => {
        if (!open || !no) return;
        this.app.set(null);
        this.problem.set('');
        this.done.set('');
        this.answer = '';
        this.trl.get<TrlApplication>(`/portal/applications/${encodeURIComponent(no)}`).subscribe({
          next: (a) => this.app.set(a),
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  onPaid(p: TrlPaid): void {
    this.app.set(p.application ?? null);
    this.changed.emit();
  }

  resend(): void {
    if (this.answer.trim().length < 3) {
      this.problem.set('Write your answer first.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ application: TrlApplication; message: string }>(`/portal/applications/${encodeURIComponent(this.applicationNo())}/resend`,
      { note: this.answer.trim() }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.app.set(r.application);
        this.done.set(r.message);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
