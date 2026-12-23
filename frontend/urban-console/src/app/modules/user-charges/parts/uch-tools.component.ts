import { Component, computed, effect, inject, input, output, signal } from '@angular/core';
import * as QRCode from 'qrcode';
import { UchDue, UchOptions } from '../../../core/models/uch.model';
import { KeycloakAuthService } from '../../../core/services/keycloak.service';
import { UchService } from '../../../core/services/uch.service';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { Ask, AskDialogComponent, refusalText } from '../../../shared/register';
import { SidePanelComponent, SkeletonComponent } from '../../../shared/ui';
import { printArea } from '../../property-tax/ptx-utils';
import { newKey } from '../../water/water-utils';
import { payAsk } from '../uch-asks';
import { PAPER_PATH, UchPaper, UchPaperKind, uchPaper } from '../uch-paper';
import { can } from '../uch-utils';

/** A paper as it prints: the city's mark, both languages, and on receipts and permits a code anyone can scan to check it. */
@Component({
  selector: 'app-uch-paper',
  standalone: true,
  template: `
    @let p = paper();
    <article class="ptx-doc ptx-print-area" [attr.aria-label]="p.heading">
      <header class="ptx-doc-head">
        <div class="ptx-doc-logo" aria-hidden="true">{{ frame.cityShort() }}</div>
        <div><div class="ptx-doc-org">{{ frame.cityName() }}</div><div class="ptx-doc-sub">వినియోగ రుసుములు / User charges</div></div>
        <div class="ptx-doc-kind">{{ p.te }}<br />{{ p.heading }}</div>
      </header>
      @if (p.void) { <p class="uch-void" role="status">{{ p.void }}</p> }
      <div class="ptx-doc-grid">@for (f of p.facts; track f.en) { <div><span>{{ f.te }} / {{ f.en }}</span><b>{{ f.value }}</b></div> }</div>
      @if (p.lead; as l) { @if (l.te) { <p class="ptx-doc-lead">{{ l.te }}</p> } <p class="ptx-doc-lead">{{ l.en }}</p> }
      @if (p.sums.length) { <div class="ptx-doc-sums">@for (s of p.sums; track s.text) { <div [class]="s.tone || ''"><span>{{ s.text }}</span><b>{{ s.value }}</b></div> }</div> }
      @if (p.list; as l) { @if (l.items.length) { <div class="uch-doc-list"><b>{{ l.heading }}</b><ol>@for (i of l.items; track $index) { <li>{{ i }}</li> }</ol></div> } }
      @if (qr()) {
        <footer class="ptx-doc-foot"><div class="ptx-qr"><img [src]="qr()" alt="Code to check this paper is genuine" /><small>నిజమైనదో కాదో తెలుసుకోవడానికి స్కాన్ చేయండి<br />Scan to check it is genuine<br />Code: <b>{{ p.check?.code }}</b></small></div></footer>
      }
      <p class="ptx-doc-note">కంప్యూటర్ ద్వారా రూపొందించబడింది; సంతకం అవసరం లేదు. Made by computer; no signature is needed.</p>
    </article>
  `,
})
export class UchPaperComponent {
  readonly paper = input.required<UchPaper>();
  readonly frame = inject(FrameContextService);
  private auth = inject(KeycloakAuthService);
  readonly qr = signal('');

  constructor() {
    effect(() => {
      const c = this.paper().check;
      if (!c) return this.qr.set('');
      const city = this.auth.getSubTenantId() || this.auth.getTenantId();
      const url = `${window.location.origin}/public/charge/${encodeURIComponent(c.no)}?code=${encodeURIComponent(c.code)}&tenant=${encodeURIComponent(city)}`;
      QRCode.toDataURL(url, { margin: 1, width: 220 }).then((d) => this.qr.set(d)).catch(() => this.qr.set(''));
    });
  }
}

/**
 * Taking a payment and showing a printed paper, for any page of the staff's: `pay('FINE', no)` asks what is due and opens the
 * payment form; the receipt opens when it is taken. `paper('bill', no)` shows a paper to print.
 */
@Component({
  selector: 'app-uch-tools',
  standalone: true,
  imports: [AskDialogComponent, SidePanelComponent, SkeletonComponent, UchPaperComponent],
  template: `
    @if (problem()) { <div class="ptx-alert ptx-notice error" role="alert"><span>{{ problem() }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="problem.set('')">Dismiss</button></div> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="paid($event)" /> }
    <pj-side-panel class="uch-paper-panel" [open]="open()" [heading]="title()" (closed)="open.set(false)">
      @if (doc(); as d) { <app-uch-paper [paper]="d" /> } @else { <pj-skeleton shape="block" height="320px" /> }
      <div pjPanelFoot class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" [disabled]="!doc()" (click)="print()">Print it</button><button type="button" class="pj-btn pj-btn-secondary" (click)="open.set(false)">Close</button></div>
    </pj-side-panel>
  `,
})
export class UchToolsComponent {
  readonly o = input.required<UchOptions>();
  /** Money was taken: what is on the page is out of date. */
  readonly changed = output<void>();
  /** Someone who pays online, not at a counter, is sent to the payment page. */
  readonly navigate = output<string>();
  readonly api = inject(UchService);
  readonly asking = signal<Ask | null>(null);
  readonly problem = signal('');
  readonly open = signal(false);
  readonly doc = signal<UchPaper | null>(null);
  private readonly no = signal('');
  readonly title = computed(() => (this.doc() ? `${this.doc()!.heading} ${this.no()}` : this.no()));

  pay(refType: string, refNo: string): void {
    this.problem.set('');
    if (!can(this.o(), 'payment.collect', 'payment.field')) return this.navigate.emit(`pay?type=${refType}&no=${encodeURIComponent(refNo)}`);
    this.api.get<UchDue>(`/due/${refType}/${encodeURIComponent(refNo)}`).subscribe({
      next: (d) => {
        if (!d.payable && !(d.partAllowed && refType === 'USER')) this.problem.set(`Nothing is waiting to be paid on ${refNo}.`);
        else this.asking.set(payAsk(this.o(), d, newKey()));
      },
      error: (e) => this.problem.set(refusalText(e)),
    });
  }

  paid(done: { answer: any } | null): void {
    this.asking.set(null);
    if (!done) return;
    this.changed.emit();
    this.paper('receipt', done.answer.receiptNo);
  }

  paper(kind: UchPaperKind, no: string): void {
    this.problem.set('');
    this.no.set(no);
    this.doc.set(null);
    this.open.set(true);
    this.api.get(`${PAPER_PATH[kind]}${encodeURIComponent(no)}`).subscribe({
      next: (x) => this.doc.set(uchPaper(kind, x)),
      error: (e) => { this.open.set(false); this.problem.set(refusalText(e)); },
    });
  }

  print(): void {
    printArea();
  }
}
