import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { InvOrder, InvOrderLine } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { newKey } from '../../water/water-utils';
import { InvPaper, InvPapersComponent } from '../parts/inv-papers.component';
import { dayFrom, qty, sum } from '../inv-utils';

export interface CountLine { l: InvOrderLine; challan: number | null; counted: number | null; lotNo: string; expiresOn: string; bin: string }

/** What a count says of one item, against its papers and against the order. */
export function countSays(c: Pick<CountLine, 'l' | 'challan' | 'counted'>): string {
  if (c.counted == null) return '';
  const short = c.challan != null ? sum(c.challan, -c.counted) : 0, extra = sum(c.counted, -c.l.left);
  return [short > 0 ? `${qty(short, c.l.unit)} less than the challan says` : short < 0 ? `${qty(-short, c.l.unit)} more than the challan says` : '', extra > 0 ? `${qty(extra, c.l.unit)} more than was ordered: that goes back` : ''].filter(Boolean).join('. ');
}

/** Goods have come: what the supplier's challan says and what was counted (SRS INV-FR-007). Someone else then inspects them. */
@Component({
  selector: 'app-inv-count-in',
  standalone: true,
  imports: [...PJ_UI, FormsModule, InvPapersComponent],
  template: `
    <pj-side-panel class="inv-count" [open]="open()" heading="Count the goods in" (closed)="closed.emit(null)">
      <form class="inv-count-form" (submit)="$event.preventDefault(); save()" novalidate>
        <div class="uch-form">
          <pj-field label="Challan or invoice number" [error]="tried() && !f.challanNo.trim() ? 'Enter the number on the supplier’s paper' : ''"><input class="pj-input" name="challanNo" maxlength="60" autocomplete="off" [(ngModel)]="f.challanNo" /></pj-field>
          <pj-field label="Its date" [error]="tried() && (!f.challanOn || f.challanOn > f.cameOn) ? 'Choose a day no later than the day they came' : ''"><input class="pj-input" type="date" name="challanOn" [max]="today" [(ngModel)]="f.challanOn" /></pj-field>
          <pj-field label="Came on" [error]="tried() && (!f.cameOn || f.cameOn > today) ? 'Choose today or an earlier day' : ''"><input class="pj-input" type="date" name="cameOn" [min]="order().orderedOn" [max]="today" [(ngModel)]="f.cameOn" /></pj-field>
          <pj-field label="Vehicle number" [optional]="true"><input class="pj-input" name="vehicleNo" maxlength="20" autocomplete="off" [(ngModel)]="f.vehicleNo" /></pj-field>
        </div>
        @for (c of lines(); track c.l.lineNo) {
          <fieldset class="inv-count-line"><legend>{{ c.l.name }} <small>{{ qty(c.l.left, c.l.unit) }} to come</small></legend>
            <label><span>On the challan</span><input class="pj-input" type="number" inputmode="decimal" min="0" step="any" [name]="'c' + c.l.lineNo" [(ngModel)]="c.challan" /></label>
            <label><span>Counted</span><input class="pj-input" type="number" inputmode="decimal" min="0" step="any" [name]="'n' + c.l.lineNo" [(ngModel)]="c.counted" /></label>
            <label><span>Lot number</span><input class="pj-input" maxlength="40" autocomplete="off" [name]="'l' + c.l.lineNo" [(ngModel)]="c.lotNo" /></label>
            @if (c.l.shelfDays) { <label><span>Last day to use it</span><input class="pj-input" type="date" [min]="today" [name]="'e' + c.l.lineNo" [(ngModel)]="c.expiresOn" /></label> }
            @if (bins().length) { <label><span>Shelf</span><select class="pj-input" [name]="'b' + c.l.lineNo" [(ngModel)]="c.bin"><option value="">None</option>@for (b of bins(); track b.code) { <option [value]="b.code">{{ b.code }}@if (b.name) {, {{ b.name }}}</option> }</select></label> }
            @if (says(c); as t) { <p class="inv-says" role="status">{{ t }}</p> }
            @if (tried() && half(c)) { <p class="uch-bad" role="alert">Enter both, or leave both empty if it did not come</p> }
          </fieldset>
        }
        <app-inv-papers label="Photo of the challan" [(papers)]="papers" (waiting)="sending.set($event)" />
        @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
        <button type="submit" hidden></button>
      </form>
      <div pjPanelFoot class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" [disabled]="busy() || sending()" [attr.aria-busy]="busy()" (click)="save()">Keep the count</button><button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit(null)">Cancel</button></div>
    </pj-side-panel>
  `,
})
export class InvCountInComponent {
  readonly order = input.required<InvOrder>();
  readonly open = input(false);
  /** The new goods received note, or nothing when it was left. */
  readonly closed = output<{ receiptNo: string; message: string } | null>();
  private api = inject(InvService);
  readonly bins = signal<{ code: string; name: string | null }[]>([]);
  readonly lines = signal<CountLine[]>([]);
  readonly papers = signal<InvPaper[]>([]);
  readonly tried = signal(false);
  readonly busy = signal(false);
  readonly sending = signal(false);
  readonly problem = signal('');
  readonly today = dayFrom(0);
  readonly qty = qty;
  readonly says = countSays;
  readonly toCome = computed(() => this.order().lines.filter((l) => l.left > 0));
  private key = newKey();
  f = { challanNo: '', challanOn: this.today, cameOn: this.today, vehicleNo: '' };

  constructor() {
    effect(() => { if (this.open()) untracked(() => this.start()); });
  }

  private start(): void {
    this.f = { challanNo: '', challanOn: this.today, cameOn: this.today, vehicleNo: '' };
    this.lines.set(this.toCome().map((l) => ({ l, challan: null, counted: null, lotNo: '', expiresOn: '', bin: '' })));
    this.papers.set([]);
    this.tried.set(false);
    this.problem.set('');
    this.key = newKey();
    this.api.get<{ bins?: { code: string; name: string | null; isActive: boolean }[] }>(`/stores/${encodeURIComponent(this.order().store)}`).subscribe({ next: (s) => this.bins.set((s.bins || []).filter((b) => b.isActive)), error: () => this.bins.set([]) });
  }

  half(c: CountLine): boolean {
    return (c.challan == null) !== (c.counted == null) || c.challan! < 0 || c.counted! < 0;
  }

  save(): void {
    this.tried.set(true);
    this.problem.set('');
    const f = this.f, came = this.lines().filter((c) => c.challan != null && c.counted != null);
    if (this.busy() || this.sending() || !f.challanNo.trim() || !f.challanOn || f.challanOn > f.cameOn || !f.cameOn || f.cameOn > this.today || this.lines().some((c) => this.half(c))) return;
    if (!came.some((c) => c.counted! > 0)) { this.problem.set('Enter how much came of at least one item'); return; }
    this.busy.set(true);
    this.api.post<{ receiptNo: string; message: string }>(`/orders/${encodeURIComponent(this.order().orderNo)}/receipts`, {
      challanNo: f.challanNo.trim(), challanOn: f.challanOn, cameOn: f.cameOn, vehicleNo: f.vehicleNo.trim() || null, clientKey: this.key, papers: this.papers().map((p) => p.ref),
      lines: came.map((c) => ({ lineNo: c.l.lineNo, challanQty: c.challan, counted: c.counted, lotNo: c.lotNo.trim() || null, expiresOn: c.expiresOn || null, bin: c.bin || null })),
    }).subscribe({ next: (r) => { this.busy.set(false); this.closed.emit(r); }, error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); } });
  }
}
