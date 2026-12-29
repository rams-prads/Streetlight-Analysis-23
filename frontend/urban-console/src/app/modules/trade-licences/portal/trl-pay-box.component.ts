import { Component, inject, input, output, signal } from '@angular/core';
import { TrlPaid } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { ConfirmationComponent } from '../../../shared/ui';
import { TrlCertificateComponent } from '../shared/trl-certificate.component';
import { rupees } from '../shared/trl-total.component';
import { GrvRateComponent } from '../../grievance/parts/grv-rate.component';
import { errorText } from '../trl-utils';

const MODES = [
  { code: 'UPI', label: 'UPI' },
  { code: 'CARD', label: 'Card' },
  { code: 'NETBANKING', label: 'Net banking' },
];

/**
 * Paying a licence fee (TRL-T19) and the licence that comes with it. Until the city's payment gateway is connected this is a
 * stand-in that moves no money, and it says so. A payment is sent once: the same reference is used if the button is pressed
 * twice.
 */
@Component({
  selector: 'app-trl-pay-box',
  standalone: true,
  imports: [ConfirmationComponent, GrvRateComponent, TrlCertificateComponent],
  template: `
    @if (paid(); as p) {
      <pj-confirmation [heading]="doneHeading()" refLabel="Receipt number" [reference]="p.receiptNo">
        <p>Licence <b class="pj-mono">{{ p.licenceNo }}</b> for {{ p.application?.title || title() }} is in force to {{ dateLong(p.validTo) }}. Display it where customers can see it.</p>
        <app-grv-rate kind="PAYMENT" [reference]="p.receiptNo" question="How was paying today?" />
      </pj-confirmation>
      @if (p.certificate) {
        <app-trl-certificate [cert]="p.certificate" />
        <p class="trl-pay-acts no-print"><button type="button" class="pj-btn pj-btn-secondary" (click)="print()">Print the licence</button></p>
      }
    } @else {
      <h3 class="trl-h">Pay {{ money(amount()) }}</h3>
      <div class="trl-quick" role="group" aria-label="How to pay">
        @for (m of modes; track m.code) {
          <button type="button" [attr.aria-pressed]="mode() === m.code" (click)="mode.set(m.code)">{{ m.label }}</button>
        }
      </div>
      <p class="trl-note">Sample payment: the city's payment gateway is not connected yet, so no money moves.</p>
      @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
      <p><button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="pay()">Pay {{ money(amount()) }}</button></p>
    }
  `,
})
export class TrlPayBoxComponent {
  /** An application to pay for; or `path` for anything else, such as a renewal. */
  readonly applicationNo = input<string>('');
  readonly path = input<string>('');
  readonly amount = input.required<number>();
  /** Licence years paid for together, for a renewal. */
  readonly years = input(1);
  /** What is paid for, named in the confirmation. */
  readonly title = input<string>('');
  readonly doneHeading = input<string>('Your licence is issued');
  readonly done = output<TrlPaid>();
  private trl = inject(TrlService);
  readonly modes = MODES;
  readonly mode = signal('UPI');
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly paid = signal<TrlPaid | null>(null);
  readonly money = rupees;
  private key = crypto.randomUUID();

  pay(): void {
    this.busy.set(true);
    this.problem.set('');
    const path = this.path() || `/portal/applications/${encodeURIComponent(this.applicationNo())}/pay`;
    this.trl.post<TrlPaid>(path, { mode: this.mode(), idempotencyKey: this.key, ...(this.years() > 1 ? { years: this.years() } : {}) }).subscribe({
      next: (p) => {
        this.busy.set(false);
        this.paid.set(p);
        this.done.emit(p);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  dateLong(value: string): string {
    return new Date(`${value}T00:00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });
  }

  print(): void {
    document.body.classList.add('ptx-printing');
    window.print();
    document.body.classList.remove('ptx-printing');
  }
}
