import { Component, OnInit, computed, effect, signal, untracked } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjSummaryRow, SummaryListComponent, TagComponent } from '../../../shared/ui';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinForm } from '../dialogs/form-panel/fin-form-panel.component';
import { FinRecord } from '../dialogs/record-panel/fin-record-panel.component';
import { monthName, saveBlob } from '../fin-utils';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';
import { FinColumn, FinTableComponent } from './fin-table.component';
import { FinTabsComponent } from './fin-tabs.component';

const TAXES = ['IGST', 'CGST', 'SGST'] as const;

function lastMonth(): string {
  const now = new Date();
  const d = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

/** GST (FIN-F19 to F21): tax invoices, input credit, the monthly return and its payment, and GST deducted from suppliers. */
@Component({
  selector: 'app-fin-gst',
  standalone: true,
  imports: [IconComponent, SummaryListComponent, TagComponent, PtxOutcomeComponent, FinTableComponent, FinPanelsComponent, FinTabsComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="fin-switches">
      <app-fin-tabs [tabs]="tabs" [(value)]="tab" label="Part of GST" />
      <div class="pj-btn-row">
        @switch (tab()) {
          @case ('invoices') { @if (can('gst.manage')) { <button type="button" class="pj-btn pj-btn-main" (click)="newInvoice()"><app-icon name="ri-add-line" [size]="18"></app-icon> Raise a tax invoice</button> } }
          @case ('credit') {
            @if (can('gst.manage')) {
              <button type="button" class="pj-btn pj-btn-secondary" (click)="matchStatement()">Check supplier statement</button>
              <button type="button" class="pj-btn pj-btn-main" (click)="claim()">Claim from bills</button>
            }
          }
          @case ('services') {
            @if (can('gst.setup')) {
              <button type="button" class="pj-btn pj-btn-secondary" (click)="registration()">Registration</button>
              <button type="button" class="pj-btn pj-btn-main" (click)="editService(null)"><app-icon name="ri-add-line" [size]="18"></app-icon> Add a service</button>
            }
          }
          @default {
            @if (tab() === 'tds') { <button type="button" class="pj-btn pj-btn-secondary" (click)="download('tds')">Deduction return</button> }
            <label class="fin-month">Month <input class="pj-input" type="month" [value]="month()" (change)="pickMonth($any($event.target).value)" /></label>
          }
        }
      </div>
    </div>
    @switch (tab()) {
      @case ('invoices') {
        <app-fin-table [register]="invoices" [columns]="invoiceColumns" label="Tax invoices" placeholder="Number, recipient, GSTIN or reference" one="invoice" many="invoices" icon="ri-file-list-3-line"
          emptyHeading="No tax invoices" (chosen)="openRecord('/gst/invoices/' + $event.id)" />
      }
      @case ('credit') {
        <app-fin-table [register]="credits" [columns]="creditColumns" label="Input tax credit" placeholder="Bill, supplier, GSTIN or invoice" one="claim" many="claims" icon="ri-percent-line"
          emptyHeading="No input credit claimed" (chosen)="$event.voucher && openVoucher($event.voucher.id)" />
        @if (unmatched().length) {
          <section class="ptx-home-panel fin-pad" aria-label="Lines of the statement that did not match">
            <h3 class="fin-subhead">Statement lines that did not match</h3>
            <pj-summary-list [rows]="unmatched()" />
          </section>
        }
      }
      @case ('returns') {
        @if (summary(); as s) {
          <section class="ptx-home-panel fin-pad" [attr.aria-label]="'Return for ' + monthText()">
            <div class="fin-foot">
              @if (s.filing) { <pj-tag tone="done">Recorded as filed</pj-tag> } @else if (s.waiting) { <pj-tag tone="pending">{{ s.waiting }} {{ s.waiting === 1 ? 'invoice' : 'invoices' }} waiting for approval</pj-tag> }
              @else { <pj-tag tone="neutral">Not filed</pj-tag> }
              <pj-tag [tone]="s.agrees ? 'done' : 'problem'">{{ s.agrees ? 'Agrees with the books' : 'Differs from the books' }}</pj-tag>
            </div>
            <p class="fin-note">{{ monthText() }} · {{ s.invoiceCount }} {{ s.invoiceCount === 1 ? 'invoice' : 'invoices' }}. Figures only: file them on the GST portal, which is not connected.</p>
            <div class="pj-table-wrap">
              <table class="pj-table">
                <caption class="pj-sr-only">Tax of the month</caption>
                <thead><tr><th scope="col">Particulars</th>@for (t of taxes; track t) { <th scope="col" class="pj-num">{{ t }}</th> }</tr></thead>
                <tbody>
                  @for (row of taxRows(); track row.label) { <tr><td>{{ row.label }}</td>@for (v of row.values; track $index) { <td class="pj-num">{{ money(v) }}</td> }</tr> }
                </tbody>
              </table>
            </div>
            <pj-summary-list [rows]="returnRows()" />
            <div class="pj-btn-row">
              @if (s.canFile) { <button type="button" class="pj-btn pj-btn-main" (click)="file()">Record as filed</button> }
              @if (s.filing?.voucher) { <button type="button" class="pj-btn pj-btn-secondary" (click)="openVoucher(s.filing.voucher.id)">Set-off voucher</button> }
              <button type="button" class="pj-btn pj-btn-secondary" (click)="download('outward')">Outward supplies</button>
              <button type="button" class="pj-btn pj-btn-secondary" (click)="download('summary')">Summary return</button>
              <button type="button" class="pj-btn pj-btn-secondary" (click)="download('annual')">Annual figures</button>
            </div>
          </section>
        }
      }
      @case ('tds') {
        <app-fin-table [register]="tds" [columns]="tdsColumns" label="GST deducted from suppliers" placeholder="Supplier or GSTIN" one="supplier" many="suppliers" icon="ri-government-line"
          emptyHeading="No GST deducted in this month" emptyText="Deductions come from bills passed with GST TDS." (chosen)="certificate($event)" />
      }
      @default {
        <app-fin-table [register]="services" [columns]="serviceColumns" label="Services and their tax" placeholder="Code, name or SAC" one="service" many="services" icon="ri-list-settings-line"
          emptyHeading="No services set up" [clickable]="can('gst.setup')" (chosen)="editService($event)" />
        @if (registrationRows().length) { <section class="ptx-home-panel fin-pad fin-narrow" aria-label="Registration"><pj-summary-list [rows]="registrationRows()" /></section> }
      }
    }
    <app-fin-panels [screen]="this" [describe]="describe" />
  `,
})
export class FinGstComponent extends FinRegisterScreen implements OnInit {
  readonly tabs = [
    { id: 'invoices', label: 'Invoices' }, { id: 'credit', label: 'Input credit' }, { id: 'returns', label: 'Monthly return' },
    { id: 'tds', label: 'GST deducted' }, { id: 'services', label: 'Services and registration' },
  ];
  readonly taxes = TAXES;
  readonly tab = signal('invoices');
  readonly month = signal(lastMonth());
  readonly monthText = computed(() => monthName(this.month()));
  readonly summary = signal<any>(null);
  readonly setup = signal<any>(null);
  readonly serviceList = signal<any[]>([]);
  readonly unmatched = signal<PjSummaryRow[]>([]);

  readonly invoices = this.register('/gst/invoices');
  readonly credits = this.register('/gst/credits');
  readonly tds = this.register('/gst/tds', () => ({ month: this.month() }));
  readonly services = this.register('/gst/services');

  readonly taxRows = computed(() => {
    const s = this.summary();
    if (!s) return [];
    const row = (label: string, from: any) => ({ label, values: TAXES.map((t) => from[t]) });
    return [
      row('Tax on supplies', s.output), row('As the books show it', s.books), row('Input credit of the month', s.credit),
      row('Input credit brought forward', s.broughtForward), row('To pay in cash', s.payable), row('Credit carried forward', s.carried),
    ];
  });
  readonly returnRows = computed<PjSummaryRow[]>(() => {
    const s = this.summary();
    if (!s) return [];
    return [
      { label: 'Taxable supplies', value: this.money(s.outward.taxable) }, { label: 'Exempt supplies', value: this.money(s.outward.exempt) },
      { label: 'Reverse charge supplies', value: this.money(s.outward.reverse) },
      ...(s.filing ? [
        { label: 'Acknowledgement', value: `${s.filing.acknowledgement}, recorded by ${this.who(s.filing.filedBy)}` },
        ...s.filing.dues.map((d: any) => ({ label: `${d.tax} payable`, value: `${this.money(d.amount)} · ${this.payTag(d.status).text}${d.utr ? ' · ' + d.utr : ''}` })),
      ] : []),
    ];
  });
  readonly registrationRows = computed<PjSummaryRow[]>(() => {
    const s = this.setup();
    if (!s?.gstin) return [];
    const head = (h: any) => (h ? `${h.code} ${h.name}` : 'Not chosen');
    return [
      { label: 'GSTIN', value: s.gstin }, { label: 'Registered name', value: s.legalName }, { label: 'E-invoicing', value: s.eInvoice ? 'Applies' : 'Does not apply' },
      { label: 'CGST', value: head(s.cgstHead) }, { label: 'SGST', value: head(s.sgstHead) }, { label: 'IGST', value: head(s.igstHead) },
      { label: 'Invoices owed in', value: head(s.receivableHead) }, { label: 'Input credit held in', value: head(s.creditHead) },
    ];
  });

  readonly invoiceColumns: FinColumn[] = [
    { head: 'Invoice', text: (x) => x.invoiceNo, sub: (x) => `${this.date(x.invoiceDate)} · ${x.recipientName}` },
    { head: 'Service', hide: 'lg', text: (x) => x.serviceName },
    { head: 'Taxable', num: true, hide: 'md', text: (x) => this.money(x.taxable) },
    { head: 'Tax', num: true, hide: 'md', text: (x) => this.money(x.cgst + x.sgst + x.igst) },
    { head: 'Total', num: true, text: (x) => this.money(x.total) },
    { head: 'Status', tag: (x) => this.invoiceTag(x) },
  ];
  readonly creditColumns: FinColumn[] = [
    { head: 'Bill', text: (c) => c.billNo, sub: (c) => `${c.vendorName} · invoice ${c.invoiceNo}` },
    { head: 'Claimed on', hide: 'md', text: (c) => this.date(c.claimedOn) },
    { head: 'Taxable', num: true, hide: 'lg', text: (c) => this.money(c.taxable) },
    { head: 'Credit', num: true, text: (c) => this.money(c.tax) },
    { head: 'Status', tag: (c) => (c.state !== 'posted' ? this.stateTag(c.state) : c.matchedOn ? { tone: 'done', text: 'In supplier’s return' } : { tone: 'pending', text: 'Not yet checked' }) },
  ];
  readonly tdsColumns: FinColumn[] = [
    { head: 'Supplier', text: (r) => r.vendorName, sub: (r) => `${r.gstin || 'No GSTIN'} · ${r.bills} ${r.bills === 1 ? 'bill' : 'bills'}` },
    { head: 'Paid amount', num: true, hide: 'md', text: (r) => this.money(r.base) },
    { head: 'Deducted', num: true, text: (r) => this.money(r.tax) },
    { head: 'Remitted', num: true, hide: 'lg', text: (r) => this.money(r.remitted) },
    { head: 'Certificate', tag: (r) => (r.certificate ? { tone: 'done', text: r.certificate } : r.canCertify ? { tone: 'pending', text: 'Ready to issue' } : r.remitted < r.tax ? { tone: 'problem', text: 'Not all remitted' } : { tone: 'neutral', text: 'Not issued' }) },
  ];
  readonly serviceColumns: FinColumn[] = [
    { head: 'Service', text: (s) => s.name, sub: (s) => `${s.code} · SAC ${s.sac}` },
    { head: 'Treatment', hide: 'md', text: (s) => s.treatmentName },
    { head: 'Rate', num: true, text: (s) => (s.treatment === 'EXEMPT' ? '—' : `${s.rate}%`) },
    { head: 'Income account', hide: 'lg', text: (s) => `${s.incomeHead.code} ${s.incomeHead.name}` },
    { head: 'Status', tag: (s) => (s.isActive ? { tone: 'done', text: 'In use' } : { tone: 'neutral', text: 'Not in use' }) },
  ];

  constructor() {
    super();
    effect(() => {
      this.tab();
      untracked(() => this.refresh());
    });
  }

  ngOnInit(): void {
    this.loadChoices();
    this.loadServices();
  }

  refresh(): void {
    switch (this.tab()) {
      case 'invoices': this.invoices.load(); break;
      case 'credit': this.credits.load(); break;
      case 'returns': this.loadSummary(); break;
      case 'tds': this.tds.load(); break;
      default:
        this.services.load();
        this.loadServices();
        this.fin.get('/gst/setup').subscribe({ next: (s) => this.setup.set(s), error: (e) => this.failed(e) });
    }
  }

  private loadServices(): void {
    this.fin.get<any>('/gst/services', { activeOnly: true, limit: 100 }).subscribe({ next: (p) => this.serviceList.set(p.items) });
  }

  private loadSummary(): void {
    this.summary.set(null);
    this.fin.get('/gst/summary', { month: this.month() }).subscribe({ next: (s) => this.summary.set(s), error: (e) => this.failed(e) });
  }

  pickMonth(month: string): void {
    if (!month) return;
    this.month.set(month);
    if (this.tab() === 'returns') this.loadSummary();
    else this.tds.reload();
  }

  private invoiceTag(x: any) {
    if (x.status === 'WAITING') return { tone: 'pending' as const, text: 'Waiting for approval' };
    if (x.status === 'CANCELLED') return { tone: 'neutral' as const, text: 'Cancelled' };
    if (x.receiptWaiting) return { tone: 'pending' as const, text: 'Receipt waiting' };
    return x.outstanding ? { tone: 'info' as const, text: 'To be received' } : { tone: 'done' as const, text: 'Received' };
  }

  newInvoice(): void {
    const fields = () => [
      { key: 'serviceId', label: 'Service', type: 'select' as const, options: this.serviceList().map((s) => ({ value: s.id, label: s.treatment === 'EXEMPT' ? `${s.name} (exempt)` : `${s.name} (${s.rate}%)` })) },
      { key: 'invoiceDate', label: 'Invoice date', type: 'date' as const, max: this.today }, { key: 'recipientName', label: 'Billed to' },
      { key: 'recipientGstin', label: 'Their GSTIN', optional: true }, { key: 'placeOfSupply', label: 'Place of supply (state code)', optional: true, hint: 'Leave empty to take it from the GSTIN, or this state' },
      { key: 'description', label: 'For' }, { key: 'taxable', label: 'Value before tax (₹)', type: 'number' as const },
      { key: 'moduleRef', label: 'Lease, permit or demand reference', optional: true },
    ];
    this.openForm({
      heading: 'Raise a tax invoice', submit: 'Raise and send for approval', get fields() { return fields(); }, values: { invoiceDate: this.today },
      send: (v) => this.post('/gst/invoices', v), done: (x: any) => `Invoice ${x.invoiceNo} for ${this.money(x.total)} is waiting for approval.`,
    });
  }

  claim(): void {
    this.openPick({
      heading: 'Claim input credit', submit: 'Claim', path: '/gst/eligible-bills', placeholder: 'Bill, invoice, supplier or GSTIN', empty: 'No bill is waiting to be claimed',
      note: 'Passed bills carrying GST from registered suppliers. Claim only where the purchase serves a taxable supply.',
      title: (b) => `${b.billNo} · ${b.vendorName}`, sub: (b) => `Invoice ${b.invoiceNo} of ${this.date(b.invoiceDate)} · bill ${this.money(b.gross)}`, amount: (b) => b.gst,
      send: (billIds) => this.post('/gst/credits', { billIds }), done: 'The claim was sent for approval.',
    });
  }

  matchStatement(): void {
    this.openForm({
      heading: 'Check against the supplier statement', submit: 'Check',
      note: 'First line of the file: gstin,invoiceNo,taxable,tax. Take it from the statement of inward supplies on the portal.',
      fields: [{ key: 'csv', label: 'Statement (CSV)', type: 'csv' }],
      send: (v) => this.post('/gst/credits/match', v),
      done: (r: any) => {
        this.unmatched.set(r.unmatched.map((u: any) => ({ label: `${u.gstin} · ${u.invoiceNo}`, value: `${this.money(u.tax)} · ${u.why}` })));
        return `${r.matched} matched, ${r.unmatchedCount} not matched; ${r.claimsNotInStatement} ${r.claimsNotInStatement === 1 ? 'claim is' : 'claims are'} not in the statement.`;
      },
    });
  }

  file(): void {
    const month = this.month();
    this.openForm({
      heading: `Record ${monthName(month)} as filed`, submit: 'Record', note: 'File the return on the portal first. Input credit is then set off by a journal and what is left appears in Payments.',
      fields: [{ key: 'acknowledgement', label: 'Acknowledgement number from the portal' }],
      send: (v) => this.post('/gst/filings', { ...v, month }), done: () => `The return for ${monthName(month)} is recorded.`,
    });
  }

  download(kind: 'outward' | 'summary' | 'tds' | 'annual'): void {
    const month = this.month();
    const [y, m] = month.split('-').map(Number);
    const year = m >= 4 ? y : y - 1;
    const query = kind === 'annual' ? { year } : { month };
    this.fin.download(`/gst/returns/${kind}/export`, query).subscribe({
      next: (b) => saveBlob(b, `gst-${kind}-${kind === 'annual' ? year : month}.csv`),
      error: (e) => this.failed(e),
    });
  }

  certificate(r: any): void {
    const month = this.month();
    if (r.certificate) {
      this.fin.download('/gst/tds/certificates/export', { month, vendorId: r.vendorId }).subscribe({ next: (b) => saveBlob(b, `${r.certificate.replace(/\//g, '-')}.csv`), error: (e) => this.failed(e) });
    } else if (r.canCertify) {
      this.openForm({
        heading: 'Issue a deduction certificate', submit: 'Issue', note: `${r.vendorName}, ${monthName(month)}: ${this.money(r.tax)} deducted and remitted.`,
        fields: [], send: () => this.post('/gst/tds/certificates', { month, vendorId: r.vendorId }), done: (c: any) => `Certificate ${c.number} is issued. Choose the supplier again to download it.`,
      });
    } else {
      this.outcome.set({ tone: 'warn', text: r.remitted < r.tax ? `Remit all of ${r.vendorName}’s deduction through Payments before certifying it.` : 'A certificate is issued after the month ends, by someone who files returns.' });
    }
  }

  editService(s: any): void {
    const fields = () => [
      { key: 'code', label: 'Short code' }, { key: 'name', label: 'Name' }, { key: 'sac', label: 'Service accounting code (SAC)' },
      { key: 'treatment', label: 'Treatment', type: 'select' as const, options: [{ value: 'FORWARD', label: 'Tax charged by the city' }, { value: 'REVERSE', label: 'Tax payable by the recipient' }, { value: 'EXEMPT', label: 'Exempt' }] },
      { key: 'rate', label: 'Rate (%)', type: 'number' as const, show: (v: any) => v.treatment !== 'EXEMPT' },
      { key: 'incomeHeadId', label: 'Income account', type: 'head' as const, query: { headType: 'INCOME' } },
      { key: 'fundId', label: 'Fund', type: 'select' as const, options: this.funds() }, { key: 'functionId', label: 'Function', type: 'select' as const, options: this.functions() },
      { key: 'isActive', label: 'In use', type: 'checkbox' as const },
    ];
    const form: FinForm = {
      heading: s ? `Change ${s.name}` : 'Add a service', submit: 'Save', note: 'Confirm treatment and rate with the tax advisor. A change applies to invoices raised from now on.',
      get fields() { return fields(); }, values: s ? { ...s, incomeHeadId: s.incomeHead } : { treatment: 'FORWARD', isActive: true },
      send: (v) => {
        const body = { ...v, rate: v['rate'] || 0 };
        return s ? this.put(`/gst/services/${s.id}`, body) : this.post('/gst/services', body);
      },
      done: () => 'The service is saved.',
    };
    this.openForm(form);
  }

  registration(): void {
    this.fin.get<any>('/gst/setup').subscribe({
      next: (s) => this.openForm({
        heading: 'GST registration', submit: 'Save',
        fields: [
          { key: 'gstin', label: 'GSTIN' }, { key: 'legalName', label: 'Registered name' }, { key: 'eInvoice', label: 'E-invoicing applies', type: 'checkbox' },
          { key: 'cgstHeadId', label: 'CGST account', type: 'head', query: { headType: 'LIABILITY' } },
          { key: 'sgstHeadId', label: 'SGST account', type: 'head', query: { headType: 'LIABILITY' } },
          { key: 'igstHeadId', label: 'IGST account', type: 'head', query: { headType: 'LIABILITY' } },
          { key: 'receivableHeadId', label: 'Invoices are owed in', type: 'head', query: { headType: 'ASSET' } },
          { key: 'creditHeadId', label: 'Input credit is held in', type: 'head', query: { headType: 'ASSET' } },
        ],
        values: { ...s, cgstHeadId: s.cgstHead, sgstHeadId: s.sgstHead, igstHeadId: s.igstHead, receivableHeadId: s.receivableHead, creditHeadId: s.creditHead },
        send: (v) => this.put('/gst/setup', v), done: () => 'The registration is saved.',
      }),
      error: (e) => this.failed(e),
    });
  }

  readonly describe = (x: any): FinRecord => ({
    heading: x.invoiceNo,
    tag: this.invoiceTag(x),
    warnings: x.eInvoiceDue ? ['An invoice reference number (IRN) is due from the e-invoice portal.'] : [],
    rows: [
      { label: 'Total', value: this.money(x.total) }, { label: 'Billed to', value: x.recipientName + (x.recipientGstin ? ` · ${x.recipientGstin}` : '') },
      { label: 'Issued by', value: `${x.supplierName} · ${x.supplierGstin}` }, { label: 'Date', value: this.date(x.invoiceDate) },
      { label: 'For', value: x.description }, { label: 'Service', value: `${x.serviceName} · SAC ${x.sac}` },
      { label: 'Treatment', value: x.treatmentName + (x.treatment === 'EXEMPT' ? '' : ` at ${x.rate}%`) }, { label: 'Place of supply', value: x.placeOfSupply },
      { label: 'Value before tax', value: this.money(x.taxable) },
      { label: 'CGST, SGST, IGST', value: `${this.money(x.cgst)} · ${this.money(x.sgst)} · ${this.money(x.igst)}` },
      { label: 'Received', value: this.money(x.received) }, { label: 'To be received', value: this.money(x.outstanding) },
      ...(x.moduleRef ? [{ label: 'Reference', value: x.moduleRef }] : []), ...(x.irn ? [{ label: 'IRN', value: x.irn }] : []),
    ],
    lists: [{ title: 'Money received', empty: 'Nothing received yet.', items: x.receipts.map((r: any) => ({ title: this.date(r.date), amount: this.money(r.amount), tag: this.stateTag(r.state), voucher: r.voucher })) }],
    actions: [
      ...(x.can.receive ? [{ label: 'Record money received', main: true, open: () => this.receive(x) }] : []),
      ...(x.can.irn && (x.eInvoiceDue || x.irn) ? [{ label: x.irn ? 'Correct the IRN' : 'Enter the IRN', ask: 'IRN from the e-invoice portal', run: (irn: string) => this.post(`/gst/invoices/${x.id}/irn`, { irn }) }] : []),
      ...(x.voucher ? [{ label: 'Open the voucher', open: () => this.openVoucher(x.voucher.id) }] : []),
    ],
  });

  private receive(x: any): void {
    const today = this.today;
    this.openForm({
      heading: 'Money received', submit: 'Send for approval', note: `${x.invoiceNo}: ${this.money(x.outstanding - x.receiptWaiting)} to be received.`,
      fields: [
        { key: 'receivedOn', label: 'Received on', type: 'date', max: today }, { key: 'amount', label: 'Amount (₹)', type: 'number' },
        { key: 'moneyHeadId', label: 'Received into', type: 'head', query: { cashOnly: true } }, { key: 'reference', label: 'Bank or receipt reference', optional: true },
      ],
      values: { receivedOn: today, amount: Math.round((x.outstanding - x.receiptWaiting) * 100) / 100 },
      send: (v) => this.post(`/gst/invoices/${x.id}/receipts`, v), done: () => 'The receipt was sent for approval.',
    });
  }
}
