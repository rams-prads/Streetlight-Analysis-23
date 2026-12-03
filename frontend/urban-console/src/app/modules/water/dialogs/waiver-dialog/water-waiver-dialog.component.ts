import { Component, EventEmitter, HostListener, Input, OnInit, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterService } from '../../../../core/services/water.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../shared/ui';
import { WaterDefaulter } from '../defaulter-panel/water-defaulter-panel.component';
import { errorText } from '../../water-utils';

/**
 * Ask for a waiver or a write-off of part of a connection's dues (WB-46). Nothing is taken off until the approver agrees;
 * the request goes to the approvals list with the reason. Replaces the old chain of four prompts.
 */
@Component({
  selector: 'app-water-waiver-dialog',
  standalone: true,
  imports: [FormsModule, FieldComponent, ErrorSummaryComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="closed.emit(null)"></div>
    <section class="ptx-modal" role="dialog" aria-modal="true" aria-labelledby="wtr-waiver-title">
      <div class="ptx-modal-head"><h2 id="wtr-waiver-title">Ask for a waiver: {{ who.consumerName || who.consumerNo }}</h2></div>
      <div class="ptx-modal-body">
        <form class="ptx-modal-form" (submit)="$event.preventDefault(); submit()" novalidate>
          <pj-error-summary [errors]="errors()" />
          <p class="ptx-muted">Nothing is taken off until the approver agrees. The request and your reason are kept on the record.</p>
          <fieldset class="pj-choices">
            <legend>What kind</legend>
            <label class="pj-choice"><input type="radio" name="kind" value="WAIVER" [(ngModel)]="form.kind" /><span>Waiver: the dues are forgiven</span></label>
            <label class="pj-choice"><input type="radio" name="kind" value="WRITE_OFF" [(ngModel)]="form.kind" /><span>Write-off: the dues cannot be collected</span></label>
          </fieldset>
          <pj-field label="Which dues">
            <select id="waiver-bucket" class="pj-input" name="bucket" [(ngModel)]="form.bucket" (ngModelChange)="form.amount = owed(form.bucket) || null">
              @for (b of buckets; track b.value) { <option [value]="b.value">{{ b.label }}, {{ money(owed(b.value)) }} owed</option> }
            </select>
          </pj-field>
          <pj-field label="Amount (₹)" [hint]="'Up to ' + money(owed(form.bucket))" [error]="err('waiver-amount')">
            <input id="waiver-amount" class="pj-input short" type="number" min="0.01" step="0.01" inputmode="decimal" name="amount" [(ngModel)]="form.amount" />
          </pj-field>
          <pj-field label="Reason" hint="The approver reads this" [error]="err('waiver-reason')">
            <textarea id="waiver-reason" class="pj-input" rows="2" name="reason" [(ngModel)]="form.reason"></textarea>
          </pj-field>
        </form>
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="submit()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ busy() ? 'Sending…' : 'Send for approval' }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit(null)" [disabled]="busy()">Go back</button>
      </div>
    </section>
  `,
})
export class WaterWaiverDialogComponent implements OnInit {
  @Input({ required: true }) who!: WaterDefaulter;
  /** The outcome to show on the page once sent, or null when closed without sending. */
  @Output() closed = new EventEmitter<string | null>();
  private water = inject(WaterService);

  readonly buckets = [
    { value: 'PENALTY', label: 'Late fee' },
    { value: 'FEE', label: 'Other charges' },
    { value: 'ARREAR', label: 'Older dues' },
    { value: 'CURRENT', label: 'This bill' },
  ];
  form: any = {};
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);

  ngOnInit(): void {
    const first = this.buckets.find((b) => this.owed(b.value) > 0)?.value || 'PENALTY';
    this.form = { kind: 'WAIVER', bucket: first, amount: this.owed(first) || null, reason: '' };
  }

  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (!this.busy()) this.closed.emit(null);
  }

  owed(bucket: string): number {
    const w = this.who;
    return ({ PENALTY: w.penalty, FEE: w.fees, ARREAR: w.arrears, CURRENT: w.current } as Record<string, number>)[bucket] || 0;
  }

  money(v: number): string {
    return moneyExact(v);
  }

  err(fieldId: string): string {
    return this.errors().find((e) => e.fieldId === fieldId)?.text || '';
  }

  submit(): void {
    const f = this.form;
    const amount = Number(f.amount);
    const list: PjFormError[] = [];
    if (!(amount > 0)) list.push({ fieldId: 'waiver-amount', text: 'Enter the amount to take off' });
    else if (amount > this.owed(f.bucket) + 0.005) list.push({ fieldId: 'waiver-amount', text: `Enter no more than the ${this.money(this.owed(f.bucket))} owed` });
    if ((f.reason || '').trim().length < 5) list.push({ fieldId: 'waiver-reason', text: 'Give the reason (5 letters or more)' });
    this.errors.set(list);
    if (list.length) return;
    this.busy.set(true);
    this.water.post<any>(`/connections/${encodeURIComponent(this.who.consumerNo)}/waivers`, { kind: f.kind, bucket: f.bucket, amount, reason: f.reason.trim() }).subscribe({
      next: () => {
        this.busy.set(false);
        const kind = f.kind === 'WAIVER' ? 'waiver' : 'write-off';
        this.closed.emit(`A ${kind} of ${this.money(amount)} for ${this.who.consumerNo} is sent for approval. The dues stay as they are until it is approved.`);
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'waiver-amount', text: `The request was not sent: ${errorText(e)}` }]);
      },
    });
  }
}
