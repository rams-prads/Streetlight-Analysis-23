import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

interface Setup { reasons: string[]; replyDays: number; hearingDays: number; suspendDays: number; replyBy: string; hearingOn: string }

/**
 * Suspend or cancel (TRL-T10): only after a show-cause notice and a hearing. The notice says why and what was found, word for
 * word; the hearing is registered with Legal, and the licence stays in force until the Commissioner decides.
 */
@Component({
  selector: 'app-trl-show-cause',
  standalone: true,
  imports: [FormsModule, ConfirmationComponent, FieldComponent, SidePanelComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="'Suspend or cancel ' + licenceNo()" (closed)="closed.emit()">
      @if (message(); as m) {
        <pj-confirmation heading="Show-cause notice issued" refLabel="Case" [reference]="caseNo()"><p>{{ m }}</p></pj-confirmation>
      } @else {
        <form class="pj-form-stack" id="trl-scn-form" (submit)="$event.preventDefault(); send()" novalidate>
          <p>A licence is suspended or cancelled only after a show-cause notice and a hearing. The hearing is registered with Legal, and the licence stays in force until it is decided.</p>
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
          <fieldset class="trl-fieldset">
            <legend>Why</legend>
            @for (r of setup()?.reasons ?? []; track r) {
              <label class="pj-choice"><input type="radio" name="why" [value]="r" [(ngModel)]="reason" /><span>{{ r }}</span></label>
            }
          </fieldset>
          <fieldset class="trl-fieldset">
            <legend>What you propose</legend>
            <label class="pj-choice"><input type="radio" name="proposal" value="SUSPEND" [(ngModel)]="proposal" /><span>Suspend the licence for {{ setup()?.suspendDays ?? 30 }} days</span></label>
            <label class="pj-choice"><input type="radio" name="proposal" value="CANCEL" [(ngModel)]="proposal" /><span>Cancel the licence</span></label>
          </fieldset>
          <pj-field label="What was found" hint="Goes into the notice word for word">
            <textarea class="pj-input" name="found" rows="3" maxlength="2000" [(ngModel)]="found"></textarea>
          </pj-field>
          @if (setup(); as s) {
            <dl class="pj-summary">
              <div class="pj-summary-row"><dt>The trader replies by</dt><dd>{{ date(s.replyBy) }}</dd></div>
              <div class="pj-summary-row"><dt>Hearing before the Commissioner</dt><dd>{{ date(s.hearingOn) }}</dd></div>
            </dl>
          }
        </form>
      }
      <div pjPanelFoot class="trl-foot">
        @if (!message()) { <button type="submit" form="trl-scn-form" class="pj-btn pj-btn-main" [disabled]="busy()">Issue the show-cause notice</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlShowCauseComponent {
  readonly open = input(false);
  readonly licenceNo = input.required<string>();
  readonly closed = output<void>();
  readonly done = output<void>();
  private trl = inject(TrlService);
  readonly setup = signal<Setup | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly message = signal('');
  readonly caseNo = signal('');
  readonly date = dateText;
  reason = '';
  proposal = 'SUSPEND';
  found = '';

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.reason = '';
        this.proposal = 'SUSPEND';
        this.found = '';
        this.message.set('');
        this.problem.set('');
        this.trl.get<Setup>('/cases/setup').subscribe({ next: (s) => this.setup.set(s), error: (e) => this.problem.set(errorText(e)) });
      });
    });
  }

  send(): void {
    if (!this.reason) return this.problem.set('Choose why the licence may be suspended or cancelled.');
    if (this.found.trim().length < 10) return this.problem.set('Write what was found; it goes into the notice.');
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ message: string; case: { caseNo: string } }>(`/establishments/${encodeURIComponent(this.licenceNo())}/show-cause`,
      { reason: this.reason, proposal: this.proposal, found: this.found.trim() }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.caseNo.set(r.case.caseNo);
        this.message.set(r.message);
        this.done.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
