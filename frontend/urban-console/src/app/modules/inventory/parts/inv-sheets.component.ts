import { Component, computed, effect, inject, input, signal } from '@angular/core';
import * as QRCode from 'qrcode';
import { InvService } from '../../../core/services/inv.service';
import { dateText } from '../../../shared/format/pj-format';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { refusalText } from '../../../shared/register';
import { SidePanelComponent, SkeletonComponent } from '../../../shared/ui';
import { printArea } from '../../property-tax/ptx-utils';
import { InvLabel, InvPaperKind } from '../inv-registers';
import { labelUrl, qty, rupees } from '../inv-utils';

/** Labels to print and fix to shelves, items and tools (SRS INV-FR-002): scanning one with a phone's camera opens that page. */
@Component({
  selector: 'app-inv-labels',
  standalone: true,
  template: `@for (p of rows(); track p.path) {
    <figure class="uch-label inv-label">
      @if (codes()[p.path]; as src) { <img [src]="src" [alt]="'QR code for ' + p.name" width="132" height="132" /> } @else { <span class="uch-label-wait" aria-hidden="true"></span> }
      <figcaption><b class="inv-label-code">{{ p.code }}</b><b>{{ p.name }}</b>@if (p.te) { <span lang="te">{{ p.te }}</span> }@if (p.note) { <span>{{ p.note }}</span> }</figcaption>
    </figure> }`,
  host: { class: 'uch-labels' },
})
export class InvLabelsComponent {
  readonly rows = input.required<InvLabel[]>();
  readonly codes = signal<Record<string, string>>({});

  constructor() {
    effect(() => {
      Promise.all(this.rows().map(async (p) => [p.path, await QRCode.toDataURL(labelUrl(p.path), { margin: 1, width: 264, errorCorrectionLevel: 'M' })] as const)).then((all) => this.codes.set(Object.fromEntries(all)));
    });
  }
}

interface Paper { te: string; en: string; no: string; facts: { en: string; te: string; value: string }[]; heads: string[]; rows: string[][]; signs: [string, string][]; note: string }

/** The slip that goes with material, the note that goes with a transfer, and the order a supplier gets. */
export function paperOf(kind: InvPaperKind, x: any): Paper {
  const facts = (rows: [string, string, unknown][]) => rows.filter(([, , v]) => v != null && v !== '').map(([en, te, v]) => ({ en, te, value: String(v) }));
  if (kind === 'slip') {
    return {
      te: 'సామగ్రి జారీ చీటీ', en: 'Material issue slip', no: x.slipNo,
      facts: facts([['Slip number', 'చీటీ సంఖ్య', x.slipNo], ['Date', 'తేదీ', dateText(x.givenAt)], ['Request', 'అభ్యర్థన', x.requestNo], ['Store', 'స్టోరు', x.storeName], ['Given to', 'స్వీకర్త', x.givenTo], ['Department', 'విభాగం', x.departmentName], ['For', 'పని', x.jobTitle || x.jobRef]]),
      heads: ['వస్తువు / Item', 'అర / Shelf', 'పరిమాణం / Quantity'], rows: x.lines.map((l: any) => [`${l.nameTe ? `${l.nameTe} / ` : ''}${l.name}${l.lotNo ? `, lot ${l.lotNo}` : ''}${l.careNote ? `. ${l.careNote}` : ''}`, l.bin || '–', qty(l.quantity, l.unit)]),
      signs: [['ఇచ్చినవారు / Given by', x.givenBy], ['తీసుకున్నవారు / Received by', x.givenTo]], note: 'వాడని సామగ్రిని స్టోరుకు తిరిగి ఇవ్వండి. Bring back to the store what is not used.',
    };
  }
  if (kind === 'order') {
    const priced = x.amount != null, by = (l: any) => l.due.map((d: any) => (l.due.length > 1 ? `${qty(d.quantity, l.unit)}: ${dateText(d.on)}` : dateText(d.on))).join('; ');
    return {
      te: 'కొనుగోలు ఆర్డరు', en: 'Purchase order', no: x.orderNo,
      facts: facts([['Order number', 'ఆర్డరు సంఖ్య', x.orderNo], ['Date', 'తేదీ', dateText(x.orderedOn)], ['Supplier', 'సరఫరాదారు', x.vendor.name], ['GST number', 'జీఎస్టీ సంఖ్య', x.vendor.gstin], ['Supplier’s address', 'సరఫరాదారు చిరునామా', x.vendor.address],
        ['Deliver to', 'అందించవలసిన స్థలం', [x.storeName, x.storeAddress].filter(Boolean).join(', ')], ['Store’s phone', 'స్టోరు ఫోను', x.storePhone], ['Order number on GeM', 'జెమ్ ఆర్డరు సంఖ్య', x.gemNo], ['Tender or bid', 'టెండరు సంఖ్య', x.reference], ['Total with tax', 'పన్నుతో మొత్తం', priced ? rupees(x.amount) : null]]),
      heads: ['వస్తువు / Item', 'పరిమాణం / Quantity', 'గడువు / Deliver by', ...(priced ? ['ధర / Price of one', 'జీఎస్టీ / GST', 'మొత్తం / Total'] : [])],
      rows: x.lines.map((l: any) => [`${l.name}${l.spec ? `. ${l.spec}` : ''}`, qty(l.quantity, l.unit), by(l), ...(priced ? [rupees(l.rate), `${l.gstPercent}%`, rupees(l.amount)] : [])]),
      signs: [['ఆర్డరు ఇచ్చినవారు / Ordered by', x.orderedBy], ['సరఫరాదారు / For the supplier', '']],
      note: `${x.terms ? `${x.terms}. ` : ''}ఆలస్యమైతే వారానికి ${x.percentAWeek}% జరిమానా, గరిష్ఠంగా ${x.mostPercent}%. Goods that come late are paid ${x.percentAWeek}% less for each week, ${x.mostPercent}% at the most. They are paid for once inspected and accepted.`,
    };
  }
  return {
    te: 'స్టోర్ల మధ్య బదిలీ పత్రం', en: 'Transfer note', no: x.transferNo,
    facts: facts([['Number', 'సంఖ్య', x.transferNo], ['Sent', 'పంపిన తేదీ', dateText(x.sentAt)], ['From', 'నుండి', x.fromName], ['To', 'కు', x.toName], ['Why', 'కారణం', x.reason], ['Carried by', 'తీసుకెళ్లేవారు', x.carriedBy], ['Vehicle', 'వాహనం', x.vehicleNo]]),
    heads: ['వస్తువు / Item', 'పంపినది / Sent', 'అందినది / Received'], rows: x.lines.map((l: any) => [`${l.name}${l.lotNo ? `, lot ${l.lotNo}` : ''}`, qty(l.sent, l.unit), l.received ? qty(l.received, l.unit) : '']),
    signs: [['పంపినవారు / Sent by', x.sentBy], ['స్వీకరించినవారు / Received by', x.receivedBy || '']], note: 'అందిన ప్రతి వస్తువును లెక్కించండి. Count every item on arrival.',
  };
}

/** Labels and papers to print, for any page: `labels(rows)` or `paper(kind, no)` opens them at the side. */
@Component({
  selector: 'app-inv-sheets',
  standalone: true,
  imports: [InvLabelsComponent, SidePanelComponent, SkeletonComponent],
  template: `
    @if (problem()) { <div class="ptx-alert ptx-notice error" role="alert"><span>{{ problem() }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="problem.set('')">Dismiss</button></div> }
    <pj-side-panel class="uch-paper-panel" [open]="open()" [heading]="title()" (closed)="open.set(false)">
      @if (rows().length) { <p class="ptx-muted no-print">Fix each label where it belongs. Scanning it with a phone’s camera opens that page.</p><app-inv-labels class="ptx-print-area" [rows]="rows()" /> }
      @else if (doc(); as p) {
        <article class="ptx-doc ptx-print-area" [attr.aria-label]="p.en">
          <header class="ptx-doc-head"><div class="ptx-doc-logo" aria-hidden="true">{{ frame.cityShort() }}</div><div><div class="ptx-doc-org">{{ frame.cityName() }}</div><div class="ptx-doc-sub">స్టోర్లు / Stores</div></div><div class="ptx-doc-kind">{{ p.te }}<br />{{ p.en }}</div></header>
          <div class="ptx-doc-grid">@for (f of p.facts; track f.en) { <div><span>{{ f.te }} / {{ f.en }}</span><b>{{ f.value }}</b></div> }</div>
          <table class="inv-doc-rows"><thead><tr>@for (h of p.heads; track h) { <th scope="col">{{ h }}</th> }</tr></thead><tbody>@for (r of p.rows; track $index) { <tr>@for (c of r; track $index) { <td>{{ c }}</td> }</tr> }</tbody></table>
          <footer class="tpl-doc-foot">@for (s of p.signs; track s[0]) { <div class="tpl-doc-sign"><span>{{ s[0] }}</span><b>{{ s[1] }}</b></div> }</footer>
          <p class="ptx-doc-note">{{ p.note }}</p>
        </article>
      } @else { <pj-skeleton shape="block" height="320px" /> }
      <div pjPanelFoot class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" [disabled]="!rows().length && !doc()" (click)="print()">Print</button><button type="button" class="pj-btn pj-btn-secondary" (click)="open.set(false)">Close</button></div>
    </pj-side-panel>
  `,
})
export class InvSheetsComponent {
  private api = inject(InvService);
  readonly frame = inject(FrameContextService);
  readonly open = signal(false);
  readonly problem = signal('');
  readonly rows = signal<InvLabel[]>([]);
  readonly doc = signal<Paper | null>(null);
  readonly title = computed(() => (this.rows().length ? (this.rows().length === 1 ? 'Label' : `${this.rows().length} labels`) : this.doc()?.en || ''));
  readonly print = () => printArea();

  labels(rows: InvLabel[]): void {
    this.doc.set(null);
    this.rows.set(rows);
    if (rows.length) this.open.set(true);
  }

  paper(kind: InvPaperKind, no: string): void {
    this.problem.set('');
    this.rows.set([]);
    this.doc.set(null);
    this.open.set(true);
    this.api.get(`/${kind}s/${encodeURIComponent(no)}`).subscribe({ next: (x) => this.doc.set(paperOf(kind, x)), error: (e) => { this.open.set(false); this.problem.set(refusalText(e)); } });
  }
}
