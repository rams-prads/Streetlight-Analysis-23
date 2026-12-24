import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { TplDue, TplOptions } from '../../../core/models/tpl.model';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { TplService } from '../../../core/services/tpl.service';
import { OweComponent } from '../../../shared/citizen/citizen-ui.components';
import { moneyExact } from '../../../shared/format/pj-format';
import { refusalText } from '../../../shared/register';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { TplToolsComponent } from '../parts/tpl-tools.component';
import { num } from '../tpl-utils';

/** Paying a planning fee online: what is owed and what it is made of, the payment gateway, and the receipt. Always the whole amount. */
@Component({
  selector: 'app-tpl-pay',
  standalone: true,
  imports: [...PJ_UI, OweComponent, TplToolsComponent],
  host: { class: 'pj-citizen-section' },
  template: `
    <app-tpl-tools #tools [o]="o()" [te]="te()" />
    <button type="button" class="pj-link pj-citizen-back" (click)="navigate.emit('applications/' + no())">{{ L('Back to the application', 'దరఖాస్తుకు తిరిగి') }}</button>
    @if (problem()) { <div class="ptx-alert ptx-notice error" role="alert"><span>{{ problem() }}</span></div> }
    @if (receipt(); as r) {
      <pj-confirmation [heading]="L('Payment received', 'చెల్లింపు అందింది')" [refLabel]="L('Your receipt number', 'మీ రసీదు సంఖ్య')" [reference]="r.receiptNo">
        <p>{{ exact(r.amount) }} {{ L('paid for application', 'చెల్లించారు, దరఖాస్తు') }} {{ r.refNo }}.</p>
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="tools.paper('receipt', r.receiptNo)">{{ L('See the receipt', 'రసీదు చూడండి') }}</button><button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('applications/' + no())">{{ L('See what happens next', 'తర్వాత ఏమి జరుగుతుందో చూడండి') }}</button></div>
      </pj-confirmation>
    } @else if (order(); as x) {
      <section class="pj-citizen-card"><h2 class="pj-heading">{{ L('Confirm your payment', 'మీ చెల్లింపును నిర్ధారించండి') }}</h2>
        <p class="pj-citizen-note">{{ L('Stand-in payment gateway in this release.', 'ఈ విడుదలలో తాత్కాలిక చెల్లింపు గేట్‌వే.') }} {{ x.orderId }}</p>
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="confirm(true)" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Pay', 'చెల్లించండి') }} {{ exact(x.amount) }}</button><button type="button" class="pj-btn pj-btn-secondary" (click)="confirm(false)" [disabled]="busy()">{{ L('Cancel', 'రద్దు') }}</button></div></section>
    } @else if (due(); as d) {
      <pj-owe [label]="d.payable ? L('You owe', 'మీరు చెల్లించాల్సింది') : L('Nothing to pay', 'చెల్లించాల్సింది లేదు')" [amount]="owed()" [line]="(te() ? d.kindTextTe : d.kindText) + ' ' + d.refNo" />
      @if (d.payable) {
        <div class="pj-cols even">
          <section class="pj-citizen-card"><h2 class="pj-heading">{{ L('What it is made of', 'ఇందులో ఏముంది') }}</h2><pj-summary-list [rows]="makeUp()" /></section>
          <section class="pj-citizen-card"><h2 class="pj-heading">{{ te() ? d.titleTe : d.title }}</h2><p>{{ L('The office starts on it as soon as it is paid.', 'చెల్లించిన వెంటనే కార్యాలయం పని మొదలుపెడుతుంది.') }}</p>
            <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="start()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Pay', 'చెల్లించండి') }} {{ exact(owed()) }}</button></div>
            <p class="pj-muted">{{ L('UPI, cards and net banking go through the payment gateway.', 'UPI, కార్డులు, నెట్ బ్యాంకింగ్ చెల్లింపు గేట్‌వే ద్వారా.') }}</p></section>
        </div>
      }
    } @else if (!problem()) { <pj-skeleton shape="block" height="200px" /> }
  `,
})
export class TplPayComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly no = input.required<string>();
  readonly navigate = output<string>();
  private api = inject(TplService);
  private i18n = inject(PtxI18nService);
  readonly tools = viewChild.required(TplToolsComponent);
  readonly te = computed(() => this.i18n.lang() === 'te');
  readonly due = signal<TplDue | null>(null);
  readonly order = signal<any>(null);
  readonly receipt = signal<any>(null);
  readonly problem = signal('');
  readonly busy = signal(false);
  readonly owed = computed(() => Math.max(0, num(this.due()?.due) || 0));
  readonly exact = (v: any) => moneyExact(num(v));
  readonly makeUp = computed<PjSummaryRow[]>(() => (this.due()?.parts || []).map((p) => ({ label: this.te() ? p.textTe : p.text, value: this.exact(p.amount) })));

  ngOnInit(): void {
    this.api.get(`/due/${encodeURIComponent(this.no())}`).subscribe({ next: (d) => this.due.set(d), error: (e) => this.problem.set(refusalText(e)) });
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  start(): void {
    this.busy.set(true);
    this.problem.set('');
    this.api.post('/payments/online', { refNo: this.no(), amount: this.due()!.due }).subscribe({ next: (x) => { this.busy.set(false); this.order.set(x); }, error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); } });
  }

  confirm(success: boolean): void {
    this.busy.set(true);
    this.problem.set('');
    this.api.post<any>(`/payments/online/${this.order().orderId}/pay`, { success }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.order.set(null);
        if (r.receiptNo) this.receipt.set(r);
        else this.problem.set(this.L('The payment did not go through. No money was taken. You can try again.', 'చెల్లింపు జరగలేదు. డబ్బు తీసుకోలేదు. మళ్లీ ప్రయత్నించవచ్చు.'));
      },
      error: (e) => { this.busy.set(false); this.order.set(null); this.problem.set(refusalText(e)); },
    });
  }
}
