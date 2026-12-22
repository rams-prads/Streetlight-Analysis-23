import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvStatusLetter } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { PJ_UI } from '../../../shared/ui';
import { printArea } from '../../property-tax/ptx-utils';
import { dayText, grvErrorText } from '../grv-utils';
import { letterSummary } from '../referral-utils';

/** A status letter to a representative (SRS GRV-FR-008): read it, issue it with a number, then print it. Kept as it was sent. */
@Component({
  selector: 'app-grv-status-letter',
  standalone: true,
  imports: [...PJ_UI, FormsModule, IconComponent],
  template: `
    <div class="rti-return-bar no-print">
      <button type="button" class="pj-btn pj-btn-tertiary" (click)="back.emit()"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> Back</button>
      @if (l(); as l) {
        <div class="pj-btn-row">
          @if (l.letterNo) { <button type="button" class="pj-btn pj-btn-main" (click)="print()"><app-icon name="ri-printer-line" [size]="18"></app-icon> Print</button> }
          @else if (canIssue() && l.lines.length) { <button type="button" class="pj-btn pj-btn-main" (click)="issuing.set(true)">Issue this letter</button> }
        </div>
      }
    </div>
    @if (failed()) {
      <pj-error-state heading="We could not load the letter" (retry)="load()" />
    } @else if (l(); as l) {
      @if (!l.lines.length) {
        <div class="ptx-home-panel"><pj-empty-state icon="ri-mail-check-line" [heading]="'Nothing new to tell ' + l.to.name" text="None of the complaints they sent is open, and none has finished since the last letter." /></div>
      } @else {
        <article class="ptx-home-panel wtr-section grv-letter ptx-print-area" aria-labelledby="grv-letter-h">
          <header class="rti-return-head">
            <div><p class="rti-return-body">{{ ctx.cityName() }}</p><h2 id="grv-letter-h">Status of the complaints you sent</h2></div>
            <p class="grv-letter-ref">@if (l.letterNo) { <span class="pj-mono">{{ l.letterNo }}</span><br />{{ dayText(l.issuedAt) }} } @else { <pj-tag tone="pending">Draft</pj-tag> }</p>
          </header>
          <p class="grv-letter-to">To<br /><b>{{ l.to.name }}</b><br />{{ l.to.office }}{{ l.to.area ? ', ' + l.to.area : '' }}@if (l.to.address) { <br />{{ l.to.address }} }</p>
          <p>{{ summary() }}</p>
          <div class="pj-table-wrap" role="region" aria-label="The complaints" tabindex="0">
            <table class="pj-table">
              <thead><tr><th scope="col">Complaint</th><th scope="col">Where</th><th scope="col">Your letter</th><th scope="col">How it stands</th></tr></thead>
              <tbody>
                @for (x of l.lines; track x.ticketNo) {
                  <tr><td>{{ x.about }}<span class="pj-cell-sub pj-mono">{{ x.ticketNo }}</span><span class="ptx-cell-note">received {{ dayText(x.receivedAt) }}</span></td><td>{{ x.place }}</td>
                    <td>{{ x.letterNo || '–' }}@if (x.letterDate) { <span class="ptx-cell-note">{{ dayText(x.letterDate) }}</span> }</td><td>{{ x.state }}<span class="ptx-cell-note">{{ x.department }}</span></td></tr>
                }
              </tbody>
            </table>
          </div>
          @if (l.note) { <p>{{ l.note }}</p> }
          @if (l.letterNo) { <p class="grv-letter-sign">{{ l.issuedByName }}<br />Grievance cell, {{ ctx.cityName() }}</p> }
        </article>
      }
    } @else {
      <div class="ptx-home-panel" aria-hidden="true"><pj-skeleton width="40%" height="1.6rem" />@for (n of [1, 2, 3, 4]; track n) { <pj-skeleton width="80%" /> }</div>
    }
    <pj-side-panel [open]="issuing()" heading="Issue this letter" (closed)="issuing.set(false)">
      @if (issuing()) {
        <div class="grv-form">
          <p>It gets a number and is kept exactly as it reads now. The next letter starts from here.</p>
          <fieldset class="pj-choices"><legend>How it goes</legend>
            @for (s of ways; track s.v) { <label class="pj-choice"><input type="radio" name="grv-sent" [value]="s.v" [(ngModel)]="sentBy" /><span>{{ s.t }}</span></label> }
          </fieldset>
          <pj-field label="Add a line to the letter" [optional]="true"><textarea class="pj-input" rows="3" maxlength="1000" [(ngModel)]="note"></textarea></pj-field>
          @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
          <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="issue()" [disabled]="busy()" [attr.aria-busy]="busy()">Issue the letter</button></div>
        </div>
      }
    </pj-side-panel>`,
})
export class GrvStatusLetterComponent implements OnInit {
  /** A representative's id for the letter to come, or a number for one already sent. */
  readonly representativeId = input('');
  readonly letterNo = input('');
  readonly canIssue = input(false);
  readonly back = output<void>();
  readonly issued = output<GrvStatusLetter>();
  private grv = inject(GrvService);
  readonly ctx = inject(FrameContextService);
  readonly dayText = dayText;
  readonly ways = [{ v: 'HAND', t: 'By hand' }, { v: 'POST', t: 'By post' }, { v: 'EMAIL', t: 'By e-mail' }];
  readonly l = signal<GrvStatusLetter | null>(null);
  readonly failed = signal(false);
  readonly issuing = signal(false);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly summary = computed(() => (this.l() ? letterSummary(this.l()!) : ''));
  sentBy = 'HAND';
  note = '';

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    const path = this.letterNo() ? `/referrals/letters/${this.letterNo()}` : `/referrals/representatives/${this.representativeId()}/letter`;
    this.grv.get<GrvStatusLetter>(path).subscribe({ next: (l) => this.l.set(l), error: () => this.failed.set(true) });
  }

  issue(): void {
    this.busy.set(true);
    this.error.set('');
    this.grv.post<GrvStatusLetter>(`/referrals/representatives/${this.representativeId()}/letter`, { sentBy: this.sentBy, note: this.note.trim() || null }).subscribe({
      next: (l) => { this.busy.set(false); this.issuing.set(false); this.l.set(l); this.issued.emit(l); },
      error: (e) => { this.busy.set(false); this.error.set(`Not issued: ${grvErrorText(e)}`); },
    });
  }

  print(): void {
    printArea();
  }
}
