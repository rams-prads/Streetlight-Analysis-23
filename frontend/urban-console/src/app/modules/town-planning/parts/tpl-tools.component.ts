import { Component, computed, effect, inject, input, output, signal } from '@angular/core';
import * as QRCode from 'qrcode';
import { TplDue, TplOptions } from '../../../core/models/tpl.model';
import { KeycloakAuthService } from '../../../core/services/keycloak.service';
import { TplService } from '../../../core/services/tpl.service';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { Ask, AskDialogComponent, refusalText } from '../../../shared/register';
import { SidePanelComponent, SkeletonComponent } from '../../../shared/ui';
import { printArea } from '../../property-tax/ptx-utils';
import { newKey } from '../../water/water-utils';
import { PAPER_PATH, TplPaper, TplPaperKind, outlineOf, tplPaper } from '../tpl-paper';
import { can, dayFrom, modeOptions, num, rupees } from '../tpl-utils';

/** A payment at the counter. Planning fees are always paid in full, so the amount is not asked. */
export function payAsk(o: TplOptions, d: TplDue, key: string): Ask {
  const paper = (v: any) => ['CHEQUE', 'DD'].includes(v['mode']), traced = (v: any) => ['UPI', 'CARD'].includes(v['mode']);
  return {
    heading: `Take a payment from ${d.name || d.refNo}`, intro: `${d.kindText} ${d.refNo}: ${rupees(d.due)} to pay.`, path: '/payments', saveText: 'Take the payment',
    fields: [
      { key: 'mode', label: 'Way of paying', kind: 'choice', value: o.collect[0], options: modeOptions(o.collect) }, { key: 'reference', label: 'Reference number', kind: 'text', min: 4, hint: 'From the person’s phone or the machine', when: traced },
      { key: 'chequeNo', label: 'Cheque or draft number', kind: 'text', min: 4, when: paper }, { key: 'bank', label: 'Bank', kind: 'text', min: 2, when: paper }, { key: 'instrumentDate', label: 'Date on it', kind: 'date', value: dayFrom(0), when: paper },
      { key: 'payerName', label: 'Paid by', kind: 'text', optional: true, hint: 'If somebody else pays' },
    ],
    body: ({ chequeNo, ...v }) => ({ ...v, reference: chequeNo || v['reference'] || null, amount: d.due, refNo: d.refNo, idempotencyKey: key }),
  };
}

/** A paper as it prints: the city's mark, both languages, a sketch of the land, and a code anyone can scan to check it. */
@Component({
  selector: 'app-tpl-paper',
  standalone: true,
  template: `
    @let p = paper();
    <article class="ptx-doc ptx-print-area" [attr.aria-label]="p.heading">
      <header class="ptx-doc-head">
        <div class="ptx-doc-logo" aria-hidden="true">{{ frame.cityShort() }}</div>
        <div><div class="ptx-doc-org">{{ frame.cityName() }}</div><div class="ptx-doc-sub">పట్టణ ప్రణాళిక / Town Planning</div></div>
        <div class="ptx-doc-kind">{{ p.te }}<br />{{ p.heading }}</div>
      </header>
      @if (p.void) { <p class="uch-void" role="status">{{ p.void }}</p> }
      <div class="ptx-doc-grid">@for (f of p.facts; track f.en) { <div><span>{{ f.te }} / {{ f.en }}</span><b>{{ f.value }}</b></div> }</div>
      @for (l of p.lead; track $index) { <p class="ptx-doc-lead">{{ l }}</p> }
      @if (p.rows.length) { <table class="tpl-doc-rows"><tbody>@for (r of p.rows; track $index) { <tr><th scope="row">@if (r.te) { {{ r.te }}<br /> }{{ r.en }}</th><td>{{ r.value }}</td></tr> }</tbody></table> }
      @if (p.sums.length) { <div class="ptx-doc-sums">@for (s of p.sums; track s.text) { <div [class]="s.tone || ''"><span>{{ s.text }}</span><b>{{ s.value }}</b></div> }</div> }
      <footer class="tpl-doc-foot">
        @if (qr()) { <div class="ptx-qr"><img [src]="qr()" alt="Code to check this paper is genuine" /><small>నిజమైనదో కాదో తెలుసుకోవడానికి స్కాన్ చేయండి<br />Scan to check it is genuine<br />Code: <b>{{ p.check?.code }}</b></small></div> }
        @if (outline(); as d) { <figure class="tpl-doc-plot"><svg viewBox="0 0 100 70" aria-hidden="true"><path [attr.d]="d" /></svg><figcaption>స్థల ఆకృతి / Outline of the land, north up</figcaption></figure> }
        @if (p.signedBy) { <div class="tpl-doc-sign"><span>సంతకం / Signed by</span><b>{{ p.signedBy }}</b></div> }
      </footer>
      @for (n of p.notes; track $index) { <p class="ptx-doc-note">{{ n }}</p> }
      <p class="ptx-doc-note">కంప్యూటర్ ద్వారా రూపొందించబడింది. Made by computer; the code above stands for the signature.</p>
    </article>
  `,
})
export class TplPaperComponent {
  readonly paper = input.required<TplPaper>();
  readonly frame = inject(FrameContextService);
  private auth = inject(KeycloakAuthService);
  readonly qr = signal('');
  readonly outline = computed(() => outlineOf(this.paper().plot));

  constructor() {
    effect(() => {
      const c = this.paper().check;
      if (!c) return this.qr.set('');
      const city = this.auth.getSubTenantId() || this.auth.getTenantId();
      const url = `${window.location.origin}/public/planning/paper/${encodeURIComponent(c.no)}?code=${encodeURIComponent(c.code)}&tenant=${encodeURIComponent(city)}`;
      QRCode.toDataURL(url, { margin: 1, width: 220 }).then((d) => this.qr.set(d)).catch(() => this.qr.set(''));
    });
  }
}

/** Taking a payment and showing a printed paper, for any page: `pay(no)` asks what is due and opens the payment form; the receipt opens when it is taken. */
@Component({
  selector: 'app-tpl-tools',
  standalone: true,
  imports: [AskDialogComponent, SidePanelComponent, SkeletonComponent, TplPaperComponent],
  template: `
    @if (problem()) { <div class="ptx-alert ptx-notice error" role="alert"><span>{{ problem() }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="problem.set('')">{{ te() ? 'మూసివేయండి' : 'Dismiss' }}</button></div> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="paid($event)" /> }
    <pj-side-panel class="uch-paper-panel" [open]="open()" [heading]="title()" (closed)="open.set(false)">
      @if (doc(); as d) { <app-tpl-paper [paper]="d" /> } @else { <pj-skeleton shape="block" height="320px" /> }
      <div pjPanelFoot class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" [disabled]="!doc()" (click)="print()">{{ te() ? 'ప్రింట్ చేయండి' : 'Print it' }}</button><button type="button" class="pj-btn pj-btn-secondary" (click)="open.set(false)">{{ te() ? 'మూసివేయండి' : 'Close' }}</button></div>
    </pj-side-panel>
  `,
})
export class TplToolsComponent {
  readonly o = input.required<TplOptions>();
  readonly te = input(false);
  /** Money was taken: what is on the page is out of date. */
  readonly changed = output<void>();
  /** Someone who pays online, not at a counter, is sent to the payment page. */
  readonly navigate = output<string>();
  readonly api = inject(TplService);
  readonly asking = signal<Ask | null>(null);
  readonly problem = signal('');
  readonly open = signal(false);
  readonly doc = signal<TplPaper | null>(null);
  readonly title = computed(() => { const d = this.doc(); return d ? (this.te() ? d.te : d.heading) : ''; });

  pay(refNo: string): void {
    this.problem.set('');
    if (!can(this.o(), 'payment.collect')) return this.navigate.emit(`pay/${refNo}`);
    this.api.get<TplDue>(`/due/${encodeURIComponent(refNo)}`).subscribe({
      next: (d) => (d.payable ? this.asking.set(payAsk(this.o(), d, newKey())) : this.problem.set(`Nothing is waiting to be paid on ${refNo}.`)),
      error: (e) => this.problem.set(refusalText(e)),
    });
  }

  paid(done: { answer: any } | null): void {
    this.asking.set(null);
    if (!done) return;
    this.changed.emit();
    this.paper('receipt', done.answer.receiptNo);
  }

  paper(kind: TplPaperKind, no: string): void {
    this.problem.set('');
    this.doc.set(null);
    this.open.set(true);
    this.api.get(PAPER_PATH[kind](no)).subscribe({ next: (x) => this.doc.set(tplPaper(kind, x)), error: (e) => { this.open.set(false); this.problem.set(refusalText(e)); } });
  }

  print(): void {
    printArea();
  }
}
