import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { UchDue, UchOptions, UchReceipt } from '../../../core/models/uch.model';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { UchService } from '../../../core/services/uch.service';
import { OweComponent } from '../../../shared/citizen/citizen-ui.components';
import { moneyExact } from '../../../shared/format/pj-format';
import { refusalText } from '../../../shared/register';
import { PJ_UI, PjFormError, PjSummaryRow } from '../../../shared/ui';
import { GrvRateComponent } from '../../grievance/parts/grv-rate.component';
import { UchToolsComponent } from '../parts/uch-tools.component';
import { BUCKET_TEXT, PART_TEXT, num, rupees } from '../uch-utils';

/** Where each kind of payment came from, to go back to. */
const HOME: Record<string, string> = { USER: 'mine', FINE: 'mine', BOOKING: 'book', EVENT: 'road', PASS: 'park', ACTION: 'park', TICKET: 'park', PICKUP: 'pickup', LEASE: 'my-lots' };
const TE: Record<string, string> = { CURRENT: 'ఈ బిల్లు', ARREAR: 'పాత బకాయి', PENALTY: 'ఆలస్య రుసుము', FEE: 'రుసుము', DEPOSIT: 'డిపాజిట్' };

/** Paying online for anything of this module: what is owed and what it is made of, the payment gateway, and the receipt. */
@Component({
  selector: 'app-uch-pay',
  standalone: true,
  imports: [...PJ_UI, FormsModule, GrvRateComponent, OweComponent, UchToolsComponent],
  host: { class: 'pj-citizen-section' },
  template: `
    <app-uch-tools #tools [o]="o()" />
    <button type="button" class="pj-link pj-citizen-back" (click)="back()">{{ L('Back', 'వెనక్కి') }}</button>
    @if (problem()) { <div class="ptx-alert ptx-notice error" role="alert"><span>{{ problem() }}</span></div> }
    @if (receipt(); as r) {
      <pj-confirmation [heading]="L('Payment received', 'చెల్లింపు అందింది')" [refLabel]="L('Your receipt number', 'మీ రసీదు సంఖ్య')" [reference]="r.receiptNo">
        <p>{{ exact(r.amount) }} {{ L('paid for', 'చెల్లించారు:') }} {{ r.kindText.toLowerCase() }} {{ r.refNo }}.</p>
        <div class="pj-btn-row">
          <button type="button" class="pj-btn pj-btn-main" (click)="tools.paper('receipt', r.receiptNo)">{{ L('See the receipt', 'రసీదు చూడండి') }}</button>
          @if (type === 'EVENT') { <button type="button" class="pj-btn pj-btn-secondary" (click)="tools.paper('permit', no)">{{ L('See the permit', 'అనుమతి చూడండి') }}</button> }
          <button type="button" class="pj-btn pj-btn-secondary" (click)="back()">{{ L('Done', 'పూర్తయింది') }}</button>
        </div>
        @if (type !== 'LEASE') { <app-grv-rate kind="PAYMENT" [reference]="r.receiptNo" [question]="L('How was paying today?', 'ఈ రోజు చెల్లింపు ఎలా జరిగింది?')" /> }
      </pj-confirmation>
    } @else if (order(); as x) {
      <section class="pj-citizen-card">
        <h2 class="pj-heading">{{ L('Confirm your payment', 'మీ చెల్లింపును నిర్ధారించండి') }}</h2>
        <p class="pj-citizen-note">{{ L('Stand-in payment gateway in this release.', 'ఈ విడుదలలో తాత్కాలిక చెల్లింపు గేట్‌వే.') }} {{ x.orderId }}</p>
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="confirm(true)" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Pay', 'చెల్లించండి') }} {{ exact(x.amount) }}</button><button type="button" class="pj-btn pj-btn-secondary" (click)="confirm(false)" [disabled]="busy()">{{ L('Cancel', 'రద్దు') }}</button></div>
      </section>
    } @else if (due(); as d) {
      <pj-owe [label]="d.payable ? L('You owe', 'మీరు చెల్లించాల్సింది') : L('Nothing to pay', 'చెల్లించాల్సింది లేదు')" [amount]="owed()" [line]="d.kindText + ' ' + d.refNo" />
      @if (d.payable) {
        <div class="pj-cols even">
          <section class="pj-citizen-card"><h2 class="pj-heading">{{ L('What it is made of', 'ఇందులో ఏముంది') }}</h2><pj-summary-list [rows]="makeUp()" /></section>
          <form class="pj-citizen-card" (submit)="$event.preventDefault(); start()" novalidate>
            <pj-error-summary [errors]="errors()" />
            @if (d.partAllowed) { <pj-field [label]="L('Amount to pay (₹)', 'చెల్లించే మొత్తం (₹)')" [hint]="L('You can pay part of it', 'కొంత భాగం చెల్లించవచ్చు')" [error]="errors()[0]?.text || ''"><input id="pay-amount" class="pj-input short" name="amount" type="number" min="1" step="0.01" inputmode="decimal" [(ngModel)]="amount" /></pj-field> }
            <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Pay', 'చెల్లించండి') }} {{ amount > 0 ? exact(+amount) : '' }}</button></div>
            <p class="pj-muted">{{ L('UPI, cards and net banking go through the payment gateway.', 'UPI, కార్డులు, నెట్ బ్యాంకింగ్ చెల్లింపు గేట్‌వే ద్వారా.') }}</p>
          </form>
        </div>
      }
    } @else if (!problem()) { <pj-skeleton shape="block" height="200px" /> }
  `,
})
export class UchPayComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly navigate = output<string>();
  private api = inject(UchService);
  private i18n = inject(PtxI18nService);
  private query = inject(ActivatedRoute).snapshot.queryParamMap;
  readonly tools = viewChild.required(UchToolsComponent);
  readonly type = (this.query.get('type') || 'USER').toUpperCase();
  readonly no = this.query.get('no') || '';
  readonly due = signal<UchDue | null>(null);
  readonly order = signal<any>(null);
  readonly receipt = signal<UchReceipt | null>(null);
  readonly problem = signal('');
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  readonly owed = computed(() => Math.max(0, num(this.due()?.due) || 0));
  readonly exact = (v: any) => moneyExact(num(v));
  amount = 0;

  readonly makeUp = computed<PjSummaryRow[]>(() => {
    const d = this.due()!, te = this.i18n.lang() === 'te';
    const rows = this.type === 'USER' ? Object.entries(d.buckets).map(([k, v]) => [te ? TE[k] || BUCKET_TEXT[k] : BUCKET_TEXT[k] || k, v]) : d.parts.map((p) => [PART_TEXT[p.component] || p.component, p.amount]);
    return rows.filter(([, v]) => num(v as any)).map(([label, v]) => ({ label: String(label), value: Number(v) < 0 ? `– ${rupees(-Number(v))}` : rupees(v as any) }));
  });

  ngOnInit(): void {
    this.api.get<UchDue>(`/due/${this.type}/${encodeURIComponent(this.no)}`).subscribe({ next: (d) => { this.due.set(d); this.amount = this.owed(); }, error: (e) => this.problem.set(refusalText(e)) });
  }

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  back(): void {
    this.navigate.emit(HOME[this.type] || 'mine');
  }

  start(): void {
    const amount = this.due()!.partAllowed ? Number(this.amount) : this.owed();
    this.errors.set(amount > 0 && amount <= this.owed() ? [] : [{ fieldId: 'pay-amount', text: this.L(`Enter an amount up to ${this.exact(this.owed())}`, `${this.exact(this.owed())} వరకు మొత్తం ఇవ్వండి`) }]);
    if (this.errors().length) return;
    this.busy.set(true);
    this.problem.set('');
    this.api.post('/payments/online', { refType: this.type, refNo: this.no, amount }).subscribe({ next: (x) => { this.busy.set(false); this.order.set(x); }, error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); } });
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
