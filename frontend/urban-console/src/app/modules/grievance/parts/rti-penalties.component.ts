import { Component, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RtiApplicationDetail, RtiPenalty, RtiPenaltyChoices } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FieldComponent, TagComponent } from '../../../shared/ui';
import { PtxOutcome } from '../../property-tax/shared/ptx-register';
import { dayText, grvErrorText } from '../grv-utils';
import { penaltyTag, rupees, todayInIndia } from '../rti-utils';

/**
 * Penalties the Information Commission put on officers in this application's second appeal (Section 20, SRS GRV-FR-023). The RTI
 * cell records the order as the Commission wrote it; the officer sees their own.
 */
@Component({
  selector: 'app-rti-penalties',
  standalone: true,
  imports: [FormsModule, IconComponent, FieldComponent, TagComponent],
  template: `
    @if (list().length || appealNo()) {
      <section class="ptx-home-panel wtr-section" aria-labelledby="rti-penalties">
        <h3 id="rti-penalties" class="wtr-block-title">Penalties from the Commission</h3>
        @if (!list().length && !recording()) { <p class="ptx-muted">None recorded. If the Commission’s order puts a penalty on an officer, record it here.</p> }
        @for (n of list(); track n.id) {
          <div class="rti-appeal">
            <div class="rti-appeal-head"><b>{{ n.officerName }}</b><pj-tag [tone]="tag(n).tone">{{ tag(n).text }}</pj-tag></div>
            <dl class="wtr-kv">
              <div><dt>Penalty</dt><dd>{{ n.amount ? rupees(n.amount) : 'None' }}@if (n.days) { <span class="ptx-cell-note">{{ n.days }} days late</span> }</dd></div>
              <div><dt>Order</dt><dd class="pj-mono">{{ n.orderRef }}<span class="ptx-cell-note">{{ dayText(n.orderDate) }}</span></dd></div>
              @if (n.disciplinary) { <div><dt>Service rules</dt><dd>Disciplinary action recommended</dd></div> }
              @if (n.statusRef) { <div><dt>{{ tag(n).text }}</dt><dd>{{ dayText(n.statusDate) }}<span class="ptx-cell-note">{{ n.statusRef }}</span></dd></div> }
              <div class="grv-kv-wide"><dt>Why</dt><dd>{{ n.reason }}</dd></div>
            </dl>
          </div>
        }
        @if (appealNo()) {
          @if (recording()) {
            <div class="wtr-inline-form">
              <div class="wtr-form-grid">
                <pj-field label="Officer" [error]="err('officer')">
                  <select class="pj-input" [(ngModel)]="f.officerUsername">
                    <option value="">Choose the officer</option>
                    @for (o of choices()?.officers ?? []; track o.username) { <option [value]="o.username">{{ o.name }}</option> }
                  </select>
                </pj-field>
                <pj-field label="Penalty in rupees" [optional]="f.disciplinary" [hint]="limits()" [error]="err('amount')"><input class="pj-input short" type="number" min="0" step="0.01" [(ngModel)]="f.amount" /></pj-field>
                <pj-field label="Days of delay" [optional]="true" hint="If the order gives them"><input class="pj-input short" type="number" min="1" [(ngModel)]="f.days" /></pj-field>
                <pj-field label="Order number" [error]="err('order')"><input class="pj-input pj-mono" maxlength="80" [(ngModel)]="f.orderRef" autocomplete="off" /></pj-field>
                <pj-field label="Date of the order" [error]="err('date')"><input class="pj-input short" type="date" [max]="today" [(ngModel)]="f.orderDate" /></pj-field>
              </div>
              <label class="pj-choice"><input type="checkbox" [(ngModel)]="f.disciplinary" /><span>The Commission also recommended disciplinary action (Section 20(2))</span></label>
              <pj-field label="Why, as the order says" [error]="err('reason')"><textarea class="pj-input" rows="3" maxlength="2000" [(ngModel)]="f.reason"></textarea></pj-field>
              <div class="pj-btn-row">
                <button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">Record the penalty</button>
                <button type="button" class="pj-btn pj-btn-tertiary" (click)="recording.set(false)" [disabled]="busy()">Cancel</button>
              </div>
            </div>
          } @else {
            <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="start()"><app-icon name="ri-auction-line" [size]="18"></app-icon> Record a penalty</button></div>
          }
        }
      </section>
    }`,
})
export class RtiPenaltiesComponent {
  readonly app = input.required<RtiApplicationDetail>();
  readonly saved = output<{ app: RtiApplicationDetail; notice: PtxOutcome }>();
  readonly failed = output<PtxOutcome>();

  private grv = inject(GrvService);
  readonly dayText = dayText;
  readonly rupees = rupees;
  readonly tag = penaltyTag;
  readonly today = todayInIndia();
  readonly list = computed<RtiPenalty[]>(() => this.app().penalties ?? []);
  /** The second appeal this person may record a penalty in, if any. */
  readonly appealNo = computed(() => this.app().appeals.find((p) => p.can?.penalty)?.appealNo || '');
  readonly choices = signal<RtiPenaltyChoices | null>(null);
  readonly recording = signal(false);
  readonly busy = signal(false);
  private tried = signal(false);
  f: any = {};

  start(): void {
    this.f = { officerUsername: '', amount: null, days: null, orderRef: '', orderDate: this.today, disciplinary: false, reason: '' };
    this.tried.set(false);
    this.recording.set(true);
    this.grv.get<RtiPenaltyChoices>(`/rti/appeals/${encodeURIComponent(this.appealNo())}/officers`).subscribe({
      next: (c) => {
        this.choices.set(c);
        if (c.officers.length === 1) this.f.officerUsername = c.officers[0].username;
      },
      error: (e) => this.failed.emit({ tone: 'error', text: `The officers could not be loaded: ${grvErrorText(e)}` }),
    });
  }

  limits(): string {
    const c = this.choices();
    return c ? `Up to ${rupees(c.perDay)} a day, ${rupees(c.maximum)} in all` : '';
  }

  problem(): { field: string; text: string } | null {
    const f = this.f;
    const c = this.choices();
    const amount = Number(f.amount) || 0;
    if (!f.officerUsername) return { field: 'officer', text: 'Choose the officer the order is on.' };
    if (amount < 0 || (!amount && !f.disciplinary)) return { field: 'amount', text: 'Enter the penalty, or tick that disciplinary action was recommended.' };
    if (c && amount > c.maximum) return { field: 'amount', text: `The most the Act allows is ${rupees(c.maximum)}.` };
    if (c && f.days && amount > c.perDay * f.days) return { field: 'amount', text: `${f.days} days at ${rupees(c.perDay)} a day is ${rupees(c.perDay * f.days)}.` };
    if ((f.orderRef || '').trim().length < 2) return { field: 'order', text: 'Enter the order number.' };
    if (!f.orderDate || f.orderDate > this.today) return { field: 'date', text: 'Enter the date on the order.' };
    return (f.reason || '').trim().length < 10 ? { field: 'reason', text: 'Write why, as the order says (10 letters or more).' } : null;
  }

  err(field: string): string {
    const p = this.tried() ? this.problem() : null;
    return p?.field === field ? p.text : '';
  }

  save(): void {
    this.tried.set(true);
    if (this.problem()) return;
    this.busy.set(true);
    const f = this.f;
    this.grv.post<RtiApplicationDetail>(`/rti/appeals/${encodeURIComponent(this.appealNo())}/penalties`, {
      officerUsername: f.officerUsername, amount: Number(f.amount) || 0, days: f.days || null, disciplinary: f.disciplinary,
      orderRef: f.orderRef.trim(), orderDate: f.orderDate, reason: f.reason.trim(),
    }).subscribe({
      next: (d) => {
        this.busy.set(false);
        this.recording.set(false);
        this.saved.emit({ app: d, notice: { tone: 'ok', text: 'Recorded. The officer is told.' } });
      },
      error: (e) => {
        this.busy.set(false);
        this.failed.emit({ tone: 'error', text: `Nothing was recorded: ${grvErrorText(e)}` });
      },
    });
  }
}
