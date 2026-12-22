import { Component, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RtiApplicationDetail, RtiThirdParty } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FieldComponent, TagComponent } from '../../../shared/ui';
import { PtxOutcome } from '../../property-tax/shared/ptx-register';
import { dayText, grvErrorText } from '../grv-utils';
import { thirdPartyTag, todayInIndia } from '../rti-utils';

/**
 * Third parties of an RTI application (Section 11, SRS GRV-FR-021), for staff only: who was written to, by when they are to
 * answer, what they said and what was decided. The PIO writes to them; the PIO or the RTI cell records the answer.
 */
@Component({
  selector: 'app-rti-third-parties',
  standalone: true,
  imports: [FormsModule, IconComponent, FieldComponent, TagComponent],
  template: `
    @if (list().length || app().can.thirdParty) {
      <section class="ptx-home-panel wtr-section" aria-labelledby="rti-third">
        <h3 id="rti-third" class="wtr-block-title">Third parties</h3>
        @if (!list().length && !writing()) {
          <p class="ptx-muted">Does it ask for someone else’s confidential information? Write to them first (Section 11): they have {{ days('thirdPartyAnswerDays', 10) }} days to agree or object.</p>
        }
        @for (t of list(); track t.id) {
          <div class="rti-appeal">
            <div class="rti-appeal-head"><b>{{ t.name }}</b><pj-tag [tone]="tag(t).tone">{{ tag(t).text }}</pj-tag>
              @if (t.noticeLate) { <pj-tag tone="problem">Notice sent late</pj-tag> }</div>
            <dl class="wtr-kv">
              <div class="grv-kv-wide"><dt>What concerns them</dt><dd>{{ t.information }}</dd></div>
              <div><dt>Notice sent</dt><dd>{{ dayText(t.noticeAt) }}<span class="ptx-cell-note">by {{ t.noticeByName }}</span></dd></div>
              <div><dt>{{ t.response ? 'Answered' : 'To answer by' }}</dt><dd>{{ dayText(t.response ? t.respondedAt : t.respondBy) }}</dd></div>
              <div class="grv-kv-wide"><dt>Written to at</dt><dd>{{ t.address }}@if (t.mobileMasked) { · <span class="pj-mono">{{ t.mobileMasked }}</span> }@if (t.email) { · {{ t.email }} }</dd></div>
              @if (t.responseText) { <div class="grv-kv-wide"><dt>What they said</dt><dd>{{ t.responseText }}</dd></div> }
            </dl>
            @if (t.canRecord && answering() !== t.id) {
              <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="startAnswer(t)">Record their answer</button></div>
            }
            @if (answering() === t.id) {
              <div class="wtr-inline-form">
                <fieldset class="pj-choices">
                  <legend>{{ t.name }}</legend>
                  <label class="pj-choice"><input type="radio" name="rti-3p-answer" value="AGREES" [(ngModel)]="f.response" /><span>Agrees to it being given</span></label>
                  <label class="pj-choice"><input type="radio" name="rti-3p-answer" value="OBJECTS" [(ngModel)]="f.response" /><span>Objects</span></label>
                </fieldset>
                <pj-field label="What they said" [optional]="f.response === 'AGREES'" [error]="err('text')"><textarea class="pj-input" rows="3" maxlength="2000" [(ngModel)]="f.text"></textarea></pj-field>
                <pj-field label="Received on"><input class="pj-input short" type="date" [min]="t.noticeAt.slice(0, 10)" [max]="today" [(ngModel)]="f.receivedOn" /></pj-field>
                <div class="pj-btn-row">
                  <button type="button" class="pj-btn pj-btn-main" (click)="saveAnswer(t)" [disabled]="busy()" [attr.aria-busy]="busy()">Save the answer</button>
                  <button type="button" class="pj-btn pj-btn-tertiary" (click)="answering.set('')" [disabled]="busy()">Cancel</button>
                </div>
              </div>
            }
          </div>
        }
        @if (app().can.thirdParty) {
          @if (writing()) {
            <div class="wtr-inline-form">
              <div class="wtr-form-grid">
                <pj-field label="Name of the person or firm" [error]="err('name')"><input class="pj-input" maxlength="150" [(ngModel)]="f.name" autocomplete="off" /></pj-field>
                <pj-field label="Mobile number" [optional]="true" hint="Told by SMS as well" [error]="err('mobile')"><input class="pj-input short" type="tel" inputmode="numeric" maxlength="10" [(ngModel)]="f.mobile" autocomplete="off" /></pj-field>
              </div>
              <pj-field label="Postal address" [error]="err('address')"><textarea class="pj-input" rows="2" maxlength="500" [(ngModel)]="f.address"></textarea></pj-field>
              <pj-field label="What of theirs is asked for" hint="They read this in the notice. Do not name the applicant." [error]="err('information')">
                <textarea class="pj-input" rows="3" maxlength="2000" [(ngModel)]="f.information"></textarea></pj-field>
              <p class="ptx-muted">{{ timeNote() }}</p>
              <div class="pj-btn-row">
                <button type="button" class="pj-btn pj-btn-main" (click)="send()" [disabled]="busy()" [attr.aria-busy]="busy()">Send the notice</button>
                <button type="button" class="pj-btn pj-btn-tertiary" (click)="writing.set(false)" [disabled]="busy()">Cancel</button>
              </div>
            </div>
          } @else {
            <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="startNotice()">
              <app-icon name="ri-mail-send-line" [size]="18"></app-icon> {{ list().length ? 'Write to another third party' : 'Write to a third party' }}</button></div>
          }
        }
      </section>
    }`,
})
export class RtiThirdPartiesComponent {
  readonly app = input.required<RtiApplicationDetail>();
  readonly time = input<{ [key: string]: number }>({});
  /** The application after the change, and what to tell the person. */
  readonly saved = output<{ app: RtiApplicationDetail; notice: PtxOutcome }>();
  readonly failed = output<PtxOutcome>();

  private grv = inject(GrvService);
  readonly dayText = dayText;
  readonly tag = thirdPartyTag;
  readonly today = todayInIndia();
  readonly list = computed<RtiThirdParty[]>(() => this.app().thirdParties ?? []);
  readonly writing = signal(false);
  readonly answering = signal('');
  readonly busy = signal(false);
  private tried = signal(false);
  f: any = {};

  days(key: string, usual: number): number {
    return this.time()[key] ?? usual;
  }

  timeNote(): string {
    if (this.app().lifeLiberty) return 'The 48-hour limit does not change: it concerns life or liberty.';
    const more = this.app().receivedByApio ? this.days('apioExtraDays', 5) : 0;
    return `The reply is then due within ${this.days('thirdPartyReplyDays', 40) + more} days of receipt instead of ${this.days('replyDays', 30) + more}. The applicant is told of the new date, not who was asked.`;
  }

  startNotice(): void {
    this.f = { name: '', mobile: '', address: '', information: '' };
    this.open(true, '');
  }

  startAnswer(t: RtiThirdParty): void {
    this.f = { response: 'AGREES', text: '', receivedOn: this.today };
    this.open(false, t.id);
  }

  private open(writing: boolean, answering: string): void {
    this.tried.set(false);
    this.writing.set(writing);
    this.answering.set(answering);
  }

  problem(): { field: string; text: string } | null {
    const f = this.f;
    const len = (v: string) => (v || '').trim().length;
    if (this.answering()) return f.response === 'OBJECTS' && len(f.text) < 10 ? { field: 'text', text: 'Write why they object (10 letters or more).' } : null;
    if (len(f.name) < 2) return { field: 'name', text: 'Enter their name.' };
    if (len(f.mobile) && !/^[6-9]\d{9}$/.test(f.mobile.trim())) return { field: 'mobile', text: 'Enter a 10-digit mobile number that starts with 6, 7, 8 or 9.' };
    if (len(f.address) < 10) return { field: 'address', text: 'Enter the full address, where the notice can be posted.' };
    return len(f.information) < 10 ? { field: 'information', text: 'Say what of theirs is asked for (10 letters or more).' } : null;
  }

  err(field: string): string {
    const p = this.tried() ? this.problem() : null;
    return p?.field === field ? p.text : '';
  }

  send(): void {
    const f = this.f;
    this.post('', { name: f.name.trim(), address: f.address.trim(), mobile: f.mobile.trim() || null, information: f.information.trim() },
      (d) => `Notice sent to ${f.name.trim()}. The reply is due ${dayText(d.dueAt)}.`);
  }

  saveAnswer(t: RtiThirdParty): void {
    const f = this.f;
    this.post(`/${t.id}/answer`, { response: f.response, text: f.text.trim() || null, receivedOn: f.receivedOn || null },
      () => `Recorded: ${t.name} ${f.response === 'AGREES' ? 'agrees' : 'objects'}.`);
  }

  private post(path: string, body: any, done: (d: RtiApplicationDetail) => string): void {
    this.tried.set(true);
    if (this.problem()) return;
    this.busy.set(true);
    this.grv.post<RtiApplicationDetail>(`/rti/applications/${encodeURIComponent(this.app().rtiNo)}/third-parties${path}`, body).subscribe({
      next: (d) => {
        this.busy.set(false);
        this.open(false, '');
        this.saved.emit({ app: d, notice: { tone: 'ok', text: done(d) } });
      },
      error: (e) => {
        this.busy.set(false);
        this.failed.emit({ tone: 'error', text: `Nothing was changed: ${grvErrorText(e)}` });
      },
    });
  }
}
