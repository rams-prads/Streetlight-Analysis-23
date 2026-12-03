import { Component, EventEmitter, HostListener, Input, OnDestroy, OnInit, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterReading } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { dateText } from '../../../../shared/format/pj-format';
import { ErrorSummaryComponent, FieldComponent, PjFormError, PjSummaryRow, SummaryListComponent } from '../../../../shared/ui';
import { errorText } from '../../water-utils';

/** Why a reading was held back, in plain words. */
export function readingFlagText(flag: string): string {
  return ({
    LOWER_THAN_LAST: 'Lower than the last reading',
    HIGH: 'Much more water than usual',
    LOW: 'Much less water than usual',
    NO_READING: 'No reading taken',
  } as Record<string, string>)[flag] || (flag || '').toLowerCase().replace(/_/g, ' ');
}

/** Where a reading came from. */
export function readingSourceText(source: string): string {
  return ({ FIELD: 'Meter reader', BULK: 'Bulk file', AMR: 'Automatic meter', OFFICE: 'Office entry', CITIZEN: 'Consumer' } as Record<string, string>)[source]
    || (source || '').toLowerCase();
}

/**
 * Check a reading that was held back (WB-15): the reading beside the last one, the photo, then accept it for the bill or
 * reject it, in which case the bill is worked out from past use. Replaces the old prompt.
 */
@Component({
  selector: 'app-water-reading-review-dialog',
  standalone: true,
  imports: [FormsModule, FieldComponent, ErrorSummaryComponent, SummaryListComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="closed.emit(null)"></div>
    <section class="ptx-modal" role="dialog" aria-modal="true" aria-labelledby="wtr-review-title">
      <div class="ptx-modal-head"><h2 id="wtr-review-title">Check the reading: {{ reading.consumerName || reading.consumerNo }}</h2></div>
      <div class="ptx-modal-body">
        <p class="ptx-alert warn" role="note">{{ flagText(reading.flag) }}. Its bill waits until the reading is checked.</p>
        <pj-summary-list [rows]="facts()" />
        @if (reading.photoRef) {
          @if (photoUrl()) {
            <img class="wtr-meter-photo" [src]="photoUrl()" [alt]="'Meter photo for ' + reading.consumerNo" />
          } @else {
            <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="loadPhoto()">Show the meter photo</button></div>
          }
          @if (photoNote()) { <p class="ptx-muted">{{ photoNote() }}</p> }
        }
        @if (canReview) {
          <form class="ptx-modal-form" (submit)="$event.preventDefault(); submit()" novalidate>
            <pj-error-summary [errors]="errors()" />
            <fieldset class="pj-choices">
              <legend>Your decision</legend>
              <label class="pj-choice">
                <input type="radio" name="decision" value="ACCEPT" [(ngModel)]="decision" [disabled]="reading.flag === 'LOWER_THAN_LAST'" />
                <span>Accept it: the bill uses this reading@if (reading.flag === 'LOWER_THAN_LAST') { (not possible when it is lower than the last) }</span>
              </label>
              <label class="pj-choice"><input type="radio" name="decision" value="REJECT" [(ngModel)]="decision" /><span>Reject it: the bill is worked out from past use</span></label>
            </fieldset>
            <pj-field label="Note" hint="Kept on the record" [error]="err('review-remark')">
              <textarea id="review-remark" class="pj-input" rows="2" name="remark" [(ngModel)]="remark"></textarea>
            </pj-field>
          </form>
        }
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        @if (canReview) {
          <button type="button" class="pj-btn pj-btn-main" (click)="submit()" [disabled]="busy()" [attr.aria-busy]="busy()">
            {{ busy() ? 'Saving…' : decision === 'ACCEPT' ? 'Accept the reading' : 'Reject the reading' }}</button>
        }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit(null)" [disabled]="busy()">{{ canReview ? 'Go back' : 'Close' }}</button>
      </div>
    </section>
  `,
})
export class WaterReadingReviewDialogComponent implements OnInit, OnDestroy {
  @Input({ required: true }) reading!: WaterReading;
  @Input() canReview = false;
  /** The outcome to show on the page once decided, or null when closed without deciding. */
  @Output() closed = new EventEmitter<string | null>();
  private water = inject(WaterService);
  readonly flagText = readingFlagText;

  decision: 'ACCEPT' | 'REJECT' = 'REJECT';
  remark = '';
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  readonly photoUrl = signal('');
  readonly photoNote = signal('');
  readonly facts = signal<PjSummaryRow[]>([]);

  ngOnInit(): void {
    const r = this.reading;
    this.decision = r.flag === 'LOWER_THAN_LAST' ? 'REJECT' : 'ACCEPT';
    const rows: PjSummaryRow[] = [{ label: 'Consumer number', value: r.consumerNo || '–', mono: true }, { label: 'Cycle', value: r.cycle }];
    if (r.readingValue != null) rows.push({ label: 'This reading', value: String(r.readingValue), mono: true });
    if (r.previousValue != null) rows.push({ label: 'Last reading', value: String(r.previousValue), mono: true });
    if (r.consumptionKl != null) rows.push({ label: 'Water used', value: `${r.consumptionKl} kilolitres` });
    if (r.noReadingReason) rows.push({ label: 'No reading because', value: r.noReadingReason });
    rows.push({ label: 'Taken', value: `${dateText(r.readingAt)}, ${readingSourceText(r.source)} (${r.capturedBy})` });
    this.facts.set(rows);
  }

  ngOnDestroy(): void {
    if (this.photoUrl()) URL.revokeObjectURL(this.photoUrl());
  }

  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (!this.busy()) this.closed.emit(null);
  }

  err(fieldId: string): string {
    return this.errors().find((e) => e.fieldId === fieldId)?.text || '';
  }

  loadPhoto(): void {
    this.water.getBlob(`/uploads/${this.reading.photoRef}`).subscribe({
      next: (b) => this.photoUrl.set(URL.createObjectURL(b)),
      error: () => this.photoNote.set('The photo is not in storage.'),
    });
  }

  submit(): void {
    if (this.remark.trim().length < 3) {
      this.errors.set([{ fieldId: 'review-remark', text: 'Write a short note on why (3 letters or more)' }]);
      return;
    }
    this.errors.set([]);
    this.busy.set(true);
    this.water.post<any>(`/readings/${this.reading.id}/review`, { decision: this.decision, remark: this.remark.trim() }).subscribe({
      next: () => {
        this.busy.set(false);
        this.closed.emit(this.decision === 'ACCEPT'
          ? `The reading for ${this.reading.consumerNo} is accepted. Its bill is raised at the next bill run.`
          : `The reading for ${this.reading.consumerNo} is rejected. Its bill is worked out from past use.`);
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'review-remark', text: `Nothing was changed: ${errorText(e)}` }]);
      },
    });
  }
}
