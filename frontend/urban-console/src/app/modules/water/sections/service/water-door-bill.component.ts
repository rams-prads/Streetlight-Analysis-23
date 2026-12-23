import { Component, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ConnectionSummary, WaterAccess, WaterBill, WaterReceipt } from '../../../../core/models/water.model';
import { SettlementOffer } from '../../../../core/models/water-service.model';
import { WaterService } from '../../../../core/services/water.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../shared/ui';
import { dateText } from '../../call-utils';
import { WaterDocumentComponent } from '../../water-document.component';
import { compressPhoto, currentPosition, dataUrlToBlob, errorText, newKey } from '../../water-utils';

interface DoorAnswer { billed: boolean; reason: string | null; flag?: string; bill: WaterBill | null; dues?: { netPayable: number }; offer?: SettlementOffer | null; modes?: string[] }

/** One visit at the consumer's door: find them, read the meter, hand over the bill, take the payment (SRS WTR-FR-012). */
@Component({
  selector: 'app-water-door-bill',
  standalone: true,
  imports: [ErrorSummaryComponent, FieldComponent, FormsModule, IconComponent, WaterDocumentComponent],
  template: `
    @if (who(); as c) {
      <div class="wtr-section-head">
        <div><h2 class="wtr-block-title">{{ c.consumerName }}</h2><span class="pj-cell-sub">{{ c.consumerNo }}, {{ c.address }}</span></div>
        @if (!receipt()) { <button type="button" class="pj-btn pj-btn-secondary" (click)="next()">{{ answer() ? 'Next door' : 'Someone else' }}</button> }
      </div>
      @if (answer(); as r) {
        @if (r.billed && r.bill) {
          <div class="pj-cols">
            <app-water-document kind="BILL" [bill]="r.bill" />
            <section class="ptx-home-panel wtr-section" aria-labelledby="door-pay">
              @if (receipt(); as paid) {
                <h3 id="door-pay" class="wtr-block-title"><app-icon name="ri-checkbox-circle-line" [size]="20"></app-icon> {{ money(paid.amount) }} received</h3>
                <p>Receipt <span class="pj-mono">{{ paid.receiptNo }}</span>. It counts in your closing for the day.</p>
                <button type="button" class="pj-btn pj-btn-main wtr-fit" (click)="next()">Next door</button>
              } @else if (due() <= 0) {
                <h3 id="door-pay" class="wtr-block-title">Nothing to pay</h3>
                <p class="ptx-muted">The advance covers this bill.</p>
              } @else {
                <h3 id="door-pay" class="wtr-block-title">{{ money(due()) }} to pay</h3>
                <p class="ptx-muted">Due by {{ dateText(r.bill.dueDate) }}. The consumer may pay now or later.</p>
                @if (r.offer; as o) {
                  <p class="ptx-alert ok"><span>Paying {{ money(o.pay) }} in full by {{ dateText(o.until) }} settles everything: {{ money(o.waive) }} of the penalty is waived.</span>
                    <button type="button" class="pj-btn pj-btn-tertiary" (click)="amount = o.pay">Take {{ money(o.pay) }}</button></p>
                }
                @if (modes().length) {
                  <form class="wtr-inline-form" (submit)="$event.preventDefault(); take()" novalidate>
                    <pj-error-summary [errors]="errors()" />
                    <pj-field label="Amount (₹)" [error]="err('door-amount')"><input id="door-amount" class="pj-input short" type="number" min="1" step="0.01" name="amount" [(ngModel)]="amount" /></pj-field>
                    <fieldset class="pj-choices"><legend>Paid by</legend>
                      @for (m of modes(); track m) { <label class="pj-choice"><input type="radio" name="mode" [value]="m" [(ngModel)]="mode" /><span>{{ m === 'CASH' ? 'Cash' : 'UPI, with the code on the bill' }}</span></label> }
                    </fieldset>
                    @if (mode === 'UPI') { <pj-field label="UPI reference number" [error]="err('door-ref')"><input id="door-ref" class="pj-input short" name="ref" [(ngModel)]="reference" autocomplete="off" /></pj-field> }
                    <button type="submit" class="pj-btn pj-btn-main wtr-fit" [disabled]="busy()">{{ busy() ? 'Saving…' : 'Take ' + money(amount || 0) }}</button>
                  </form>
                } @else { <p class="ptx-muted">Payments are not taken at the door in this city.</p> }
              }
            </section>
          </div>
        } @else { <p class="ptx-alert warn">The reading is saved, but no bill is given now: {{ lower(r.reason) }}. The bill comes after an officer has looked at it.</p> }
      } @else {
        <form class="ptx-home-panel wtr-section wtr-inline-form" (submit)="$event.preventDefault(); bill()" novalidate>
          <pj-error-summary [errors]="errors()" />
          <pj-field label="Reading on the meter (kL)" [error]="err('door-value')"><input id="door-value" class="pj-input short" type="number" min="0" step="any" inputmode="decimal" name="value" [(ngModel)]="value" /></pj-field>
          <pj-field label="Photo of the meter" [hint]="photo() === 'sending' ? 'Adding the photo…' : photo() ? 'Photo added' : ''" [error]="err('door-photo')"><input id="door-photo" class="pj-input" type="file" accept="image/*" capture="environment" (change)="snap($event)" /></pj-field>
          <button type="submit" class="pj-btn pj-btn-main wtr-fit" [disabled]="busy() || photo() === 'sending'" [attr.aria-busy]="busy()">{{ busy() ? 'Working out the bill…' : 'Make the bill' }}</button>
        </form>
      }
    } @else {
      <section class="ptx-home-panel wtr-section" aria-labelledby="door-find">
        <h2 id="door-find" class="wtr-block-title">Whose door is it?</h2>
        <form class="wtr-inline-form" (submit)="$event.preventDefault(); find()" novalidate>
          <pj-field label="Consumer number, name or mobile" [error]="error()"><input id="door-search" class="pj-input" name="q" [(ngModel)]="query" autocomplete="off" /></pj-field>
          <button type="submit" class="pj-btn pj-btn-main wtr-fit" [disabled]="busy()">{{ busy() ? 'Looking…' : 'Find' }}</button>
        </form>
        @if (found(); as list) {
          @if (list.length) {
            <ul class="door-list">
              @for (c of list; track c.consumerNo) {
                <li><button type="button" (click)="who.set(c)" [disabled]="!c.isMetered || c.status !== 'ACTIVE'"><b>{{ c.consumerName }}</b><small>{{ c.consumerNo }}, {{ c.address }}</small>
                  @if (!c.isMetered) { <small>No meter: billed at the flat rate from the office</small> } @else if (c.status !== 'ACTIVE') { <small>The supply is off</small> }</button></li>
              }
            </ul>
          } @else { <p class="ptx-muted">Nobody found. Check the number on their last bill.</p> }
        }
      </section>
    }
  `,
  styles: `
    .door-list { display: grid; gap: var(--pj-space-2); margin: var(--pj-space-4) 0 0; padding: 0; list-style: none; }
    .door-list button { display: grid; width: 100%; min-height: var(--pj-touch-min); padding: var(--pj-space-3) var(--pj-space-4); border: 1px solid var(--pj-line); border-radius: var(--pj-radius-md); background: var(--pj-surface); font: inherit; text-align: left; cursor: pointer; }
    .door-list button:hover:enabled { border-color: var(--pj-navy); background: var(--pj-selected); }
    .door-list button:disabled { cursor: default; opacity: .7; }
  `,
})
export class WaterDoorBillComponent {
  readonly access = input.required<WaterAccess>();
  private water = inject(WaterService);
  readonly who = signal<ConnectionSummary | null>(null);
  readonly found = signal<ConnectionSummary[] | null>(null);
  readonly answer = signal<DoorAnswer | null>(null);
  readonly receipt = signal<WaterReceipt | null>(null);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly errors = signal<PjFormError[]>([]);
  readonly photo = signal('');
  readonly due = computed(() => Math.max(0, this.answer()?.dues?.netPayable ?? this.answer()?.bill?.totalPayable ?? 0));
  readonly modes = computed(() => (this.access().permissions.some((p) => p === 'spot.collect' || p === 'payment.collect') ? this.answer()?.modes || [] : []));
  readonly money = moneyExact;
  readonly dateText = dateText;
  query = '';
  value: number | null = null;
  amount: number | null = null;
  mode = '';
  reference = '';
  /** One payment, however often the button is pressed. */
  private key = newKey();

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  lower(text: string | null): string {
    const t = (text || 'it looks unusual').replace(/\.$/, '');
    return t.charAt(0).toLowerCase() + t.slice(1);
  }

  find(): void {
    const q = this.query.trim();
    this.error.set(q.length < 3 ? 'Enter at least 3 letters or numbers' : '');
    if (this.error()) return;
    this.busy.set(true);
    this.water.searchConnections({ search: q, limit: 10, skip: 0 }).subscribe({
      next: (r) => { this.busy.set(false); this.found.set(r.items); },
      error: (e) => { this.busy.set(false); this.error.set(errorText(e)); },
    });
  }

  async snap(ev: Event): Promise<void> {
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    this.photo.set('sending');
    try {
      const small = dataUrlToBlob(await compressPhoto(file));
      this.water.upload(small, file.name).subscribe({ next: (r) => { this.photo.set(r.ref); this.errors.set([]); }, error: (e) => this.noPhoto(errorText(e)) });
    } catch {
      this.noPhoto('the picture could not be read');
    }
  }

  private noPhoto(why: string): void {
    this.photo.set('');
    this.errors.set([{ fieldId: 'door-photo', text: `The photo was not added: ${why}` }]);
  }

  async bill(): Promise<void> {
    const list: PjFormError[] = [];
    if (this.value == null || `${this.value}` === '' || Number(this.value) < 0) list.push({ fieldId: 'door-value', text: 'Enter the number on the meter' });
    if (!this.photo()) list.push({ fieldId: 'door-photo', text: 'Add a photo of the meter' });
    this.errors.set(list);
    if (list.length) return;
    this.busy.set(true);
    const place = await currentPosition().catch(() => null);
    this.water.post<DoorAnswer>('/spot/bill', { consumerNo: this.who()!.consumerNo, readingValue: Number(this.value), photoRef: this.photo(), latitude: place?.lat ?? null, longitude: place?.lng ?? null }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.answer.set(r);
        this.amount = this.due();
        this.mode = this.modes()[0] || '';
      },
      error: (e) => { this.busy.set(false); this.errors.set([{ fieldId: 'door-value', text: errorText(e) }]); },
    });
  }

  take(): void {
    const list: PjFormError[] = [];
    if (!(Number(this.amount) > 0)) list.push({ fieldId: 'door-amount', text: 'Enter the amount received' });
    if (this.mode === 'UPI' && !this.reference.trim()) list.push({ fieldId: 'door-ref', text: 'Enter the reference number from the payer’s phone' });
    this.errors.set(list);
    if (list.length) return;
    this.busy.set(true);
    const body = { consumerNo: this.who()!.consumerNo, amount: Number(this.amount).toFixed(2), mode: this.mode, referenceNo: this.mode === 'UPI' ? this.reference.trim() : null, idempotencyKey: this.key };
    this.water.post<WaterReceipt>('/spot/payments', body).subscribe({
      next: (r) => { this.busy.set(false); this.receipt.set(r); },
      error: (e) => { this.busy.set(false); this.errors.set([{ fieldId: 'door-amount', text: `The payment was not recorded: ${errorText(e)}` }]); },
    });
  }

  next(): void {
    this.who.set(null);
    this.found.set(null);
    this.answer.set(null);
    this.receipt.set(null);
    this.errors.set([]);
    this.photo.set('');
    this.query = this.reference = this.mode = '';
    this.value = this.amount = null;
    this.key = newKey();
  }
}
