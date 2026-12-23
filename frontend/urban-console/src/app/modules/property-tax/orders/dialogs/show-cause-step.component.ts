import { Component, OnInit, computed, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ShowCause, ShowCauseAction, ShowCauseOutcome } from '../../../../core/models/ptx-more.model';
import { dateText, moneyExact } from '../../../../shared/format/pj-format';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';

const STEP: Record<ShowCauseAction, { heading: string; save: string; path: string }> = {
  ISSUE: { heading: 'Check and send the notice', save: 'Send the notice', path: 'issue' },
  REPLY: { heading: 'Record the owner’s reply', save: 'Save the reply', path: 'reply' },
  SET_HEARING: { heading: 'Fix the hearing', save: 'Fix it and tell the owner', path: 'hearing' },
  RECORD_HEARING: { heading: 'What happened at the hearing', save: 'Save', path: 'heard' },
  DECIDE: { heading: 'Decide the notice', save: 'Give the order', path: 'decide' },
  CANCEL: { heading: 'Withdraw the notice', save: 'Withdraw it', path: 'cancel' },
};

/** One step of a show-cause notice: sending it, the reply, the hearing, or the order. */
@Component({
  selector: 'app-show-cause-step',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent],
  template: `
    @let n = notice();
    <app-ptx-dialog [heading]="step().heading" [saveText]="step().save" [danger]="action() === 'CANCEL'" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <p class="ptx-panel-note">{{ n.purposeName }}, {{ n.upin }}. {{ n.proposed }}</p>
      @switch (action()) {
        @case ('ISSUE') {
          <pj-field label="Reasons" hint="The owner reads these on the notice" [error]="err('sc-text')"><textarea id="sc-text" class="pj-input" rows="5" maxlength="2000" name="text" [(ngModel)]="f.text"></textarea></pj-field>
          <pj-field label="Days to answer" hint="7 to 60, counted from the day the notice is served" [error]="err('sc-days')"><input id="sc-days" class="pj-input short" type="number" min="7" max="60" inputmode="numeric" name="days" [(ngModel)]="f.days" /></pj-field>
          @if (n.warning) { <p class="ptx-panel-note">{{ n.warning }}</p> }
        }
        @case ('REPLY') {
          <pj-field label="What the owner says" [error]="err('sc-text')"><textarea id="sc-text" class="pj-input" rows="5" maxlength="4000" name="text" [(ngModel)]="f.text"></textarea></pj-field>
          <pj-field label="Papers given" hint="One on each line" [optional]="true"><textarea class="pj-input" rows="3" name="papers" [(ngModel)]="f.papers"></textarea></pj-field>
        }
        @case ('SET_HEARING') {
          <div class="ptx-form-grid">
            <pj-field label="Date" [error]="err('sc-date')"><input id="sc-date" class="pj-input" type="date" name="date" [(ngModel)]="f.date" /></pj-field>
            <pj-field label="Time" [error]="err('sc-time')"><input id="sc-time" class="pj-input" type="time" name="time" [(ngModel)]="f.time" /></pj-field>
          </div>
          <pj-field label="Place" [error]="err('sc-place')"><input id="sc-place" class="pj-input" name="place" maxlength="200" [(ngModel)]="f.place" autocomplete="off" /></pj-field>
        }
        @case ('RECORD_HEARING') {
          <fieldset class="pj-choices"><legend>Did the owner or their agent come?</legend>
            <label class="pj-choice"><input type="radio" name="came" [value]="true" [(ngModel)]="f.attended" /><span>Yes</span></label>
            <label class="pj-choice"><input type="radio" name="came" [value]="false" [(ngModel)]="f.attended" /><span>No</span></label>
          </fieldset>
          <pj-field label="What was said" [error]="err('sc-text')"><textarea id="sc-text" class="pj-input" rows="4" maxlength="4000" name="text" [(ngModel)]="f.text"></textarea></pj-field>
        }
        @case ('DECIDE') {
          @if (n.replyText) { <blockquote class="ptx-quote"><b>The owner replied</b>{{ n.replyText }}</blockquote> } @else { <p class="ptx-panel-note">The owner has not replied.</p> }
          @if (n.hearingNote) { <blockquote class="ptx-quote"><b>{{ n.attended ? 'At the hearing' : 'The owner did not come to the hearing' }}</b>{{ n.hearingNote }}</blockquote> }
          <fieldset class="pj-choices"><legend>Order</legend>
            @for (o of outcomes(); track o.value) {
              <label class="pj-choice"><input type="radio" name="outcome" [value]="o.value" [(ngModel)]="f.outcome" /><span>{{ o.label }}<span class="ptx-cell-note">{{ o.hint }}</span></span></label>
            }
          </fieldset>
          @if (f.outcome === 'REDUCED') {
            @if (n.purpose === 'BACK_ASSESSMENT') {
              <pj-field label="Charge only from" [hint]="'Later than ' + from()" [error]="err('sc-amount')"><input id="sc-amount" class="pj-input" type="date" name="from" [(ngModel)]="f.from" /></pj-field>
            } @else {
              <pj-field label="Penalty (₹)" [hint]="'Less than ' + proposed()" [error]="err('sc-amount')"><input id="sc-amount" class="pj-input short" type="number" min="0" step="0.01" inputmode="decimal" name="amount" [(ngModel)]="f.amount" /></pj-field>
            }
          }
          <pj-field label="Reasons for the order" hint="The owner reads these" [error]="err('sc-text')"><textarea id="sc-text" class="pj-input" rows="5" maxlength="4000" name="text" [(ngModel)]="f.text"></textarea></pj-field>
          <p class="ptx-muted">The order takes effect as soon as you give it.</p>
        }
        @case ('CANCEL') {
          <pj-field label="Why it is withdrawn" [error]="err('sc-text')"><textarea id="sc-text" class="pj-input" rows="3" maxlength="500" name="text" [(ngModel)]="f.text"></textarea></pj-field>
          @if (n.status !== 'DRAFT') { <p class="ptx-muted">The owner is told that the notice is withdrawn.</p> }
        }
      }
    </app-ptx-dialog>
  `,
})
export class ShowCauseStepComponent extends PtxForm<ShowCause> implements OnInit {
  readonly notice = input.required<ShowCause>();
  readonly action = input.required<ShowCauseAction>();
  readonly step = computed(() => STEP[this.action()]);
  readonly outcomes = computed(() => {
    const words: Record<ShowCauseOutcome, [string, string]> = {
      CONFIRMED: ['Confirm it', this.notice().proposed],
      REDUCED: ['Reduce it', this.notice().purpose === 'BACK_ASSESSMENT' ? 'Charge fewer of the earlier years' : 'A smaller penalty'],
      DROPPED: ['Drop it', 'The owner’s answer is accepted'],
    };
    return this.notice().outcomes.map((value) => ({ value, label: words[value][0], hint: words[value][1] }));
  });
  readonly from = computed(() => dateText((this.notice() as any).facts?.from));
  readonly proposed = computed(() => moneyExact(this.notice().proposedAmount));
  f = { text: '', days: 15, papers: '', date: '', time: '11:00', place: '', attended: true, outcome: 'CONFIRMED' as ShowCauseOutcome, amount: null as number | null, from: '' };

  ngOnInit(): void {
    const n = this.notice();
    if (this.action() === 'ISSUE') this.f.text = n.grounds;
    this.f.days = n.replyDays;
    if (n.hearingPlace) this.f.place = n.hearingPlace;
  }

  save(): void {
    const f = this.f;
    const a = this.action();
    const reduced = a === 'DECIDE' && f.outcome === 'REDUCED';
    const years = this.notice().purpose === 'BACK_ASSESSMENT';
    const least = { ISSUE: 15, REPLY: 10, SET_HEARING: 0, RECORD_HEARING: 5, DECIDE: 10, CANCEL: 5 }[a];
    const text = f.text.trim();
    if (!this.fine([
      [a === 'SET_HEARING' && !f.date, 'sc-date', 'Choose the date'], [a === 'SET_HEARING' && !f.time, 'sc-time', 'Choose the time'],
      [a === 'SET_HEARING' && f.place.trim().length < 3, 'sc-place', 'Say where the hearing is'],
      [a === 'ISSUE' && !(f.days >= 7 && f.days <= 60), 'sc-days', 'Give between 7 and 60 days'],
      [reduced && years && !f.from, 'sc-amount', 'Choose the date'], [reduced && !years && !(f.amount !== null && f.amount >= 0), 'sc-amount', 'Enter the reduced penalty'],
      [text.length < least, 'sc-text', `Write this in a few words (${least} letters or more)`],
    ])) return;
    const body: Record<ShowCauseAction, any> = {
      ISSUE: { grounds: text, replyDays: f.days },
      REPLY: { text, documents: f.papers.split('\n').map((x) => x.trim()).filter(Boolean).slice(0, 10) },
      // the time typed is the office's own time, wherever the browser is
      SET_HEARING: { at: `${f.date}T${f.time}:00+05:30`, place: f.place.trim() },
      RECORD_HEARING: { attended: f.attended, note: text },
      DECIDE: { outcome: f.outcome, orderText: text, amount: reduced && !years ? f.amount : null, effectiveFrom: reduced && years ? f.from : null },
      CANCEL: { reason: text },
    };
    this.send(this.ptx.post<ShowCause>(`/show-causes/${encodeURIComponent(this.notice().caseNo)}/${STEP[a].path}`, body[a]), a === 'SET_HEARING' ? 'sc-date' : reduced ? 'sc-amount' : 'sc-text');
  }
}
