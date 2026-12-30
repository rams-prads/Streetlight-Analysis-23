import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { forkJoin } from 'rxjs';
import { InvItem, InvOptions, InvPurchase } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PageHeaderComponent } from '../../../shared/frame/page-header.component';
import { refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { InvPickComponent } from '../parts/inv-pick.component';
import { dayFrom, qty, roughly, rupees, unitWord } from '../inv-utils';

interface Line { x: Pick<InvItem, 'code' | 'name' | 'unit' | 'rate'> & Partial<InvItem>; quantity: number | null; spec: string }

/** "CODE:12,CODE2:4" as it stands in the address, from the page of what is to be bought. */
export function linesOf(text: string | null): { code: string; quantity: number | null }[] {
  return (text || '').split(',').map((p) => p.split(':')).filter(([code]) => /^[\w./-]{1,40}$/.test(code || '')).slice(0, 50).map(([code, n]) => ({ code, quantity: Number(n) > 0 ? Number(n) : null }));
}
export const titleFor = (names: string[]): string => (!names.length ? '' : `${names[0]}${names.length > 1 ? ` and ${names.length - 1} more` : ''}`);

/** Starting a purchase, or changing one that has not been sent yet (SRS INV-FR-005). The rules then propose how it is bought. */
@Component({
  selector: 'app-inv-buy',
  standalone: true,
  imports: [...PJ_UI, FormsModule, IconComponent, InvPickComponent, PageHeaderComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="back()"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> {{ no() ? 'Back to the purchase' : 'All purchases' }}</button>
    <pj-page-header [title]="no() ? 'Change what is bought' : 'Start a purchase'" [hint]="no() ? 'Offers already entered are taken out if the items or quantities change.' : 'From what it is worth, the rules then say how it has to be bought.'" />
    @if (failed()) { <pj-error-state heading="We could not open the form" [todo]="failed()" (retry)="load()" /> } @else if (!ready()) { <pj-skeleton shape="block" height="320px" /> } @else {
    <form class="inv-ask" (submit)="$event.preventDefault(); send()" novalidate>
      <section class="uch-card" aria-labelledby="ib-what"><h2 id="ib-what">What to buy</h2>
        <app-inv-pick label="Find an item to add" [without]="codes()" (picked)="add($event)" />
        <ul class="inv-basket">@for (l of lines(); track l.x.code; let i = $index) {
          <li><div class="inv-basket-name"><b>{{ l.x.name }}</b><small>{{ about(l) }}</small></div>
            <label class="inv-basket-n"><span class="pj-sr-only">How much {{ l.x.name }}, in {{ l.x.unit }}</span><input class="pj-input" type="number" inputmode="decimal" min="0.001" step="any" [name]="'q' + l.x.code" [ngModel]="l.quantity" (ngModelChange)="put(i, { quantity: $event })" [attr.aria-invalid]="tried() && !(l.quantity! > 0)" /><span>{{ unitWord(l.x.unit, l.quantity) }}</span></label>
            <button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-label]="'Take off ' + l.x.name" (click)="off(i)">Remove</button>
            <label class="inv-spec"><span class="pj-sr-only">What {{ l.x.name }} has to meet</span><input class="pj-input" maxlength="500" placeholder="What it has to meet, such as IS 4985, if anything" [name]="'s' + l.x.code" [ngModel]="l.spec" (ngModelChange)="put(i, { spec: $event })" /></label></li>
        } @empty { <li class="uch-none">Nothing chosen yet. Search for an item above.</li> }</ul>
        @if (tried() && linesError()) { <p class="uch-bad" role="alert">{{ linesError() }}</p> }
        @if (worth()) { <p class="inv-total"><span>About, at the last prices with tax</span> <b>{{ roughly(worth()) }}</b></p> }
      </section>
      <section class="uch-card" aria-labelledby="ib-for"><h2 id="ib-for">What for</h2>
        <div class="uch-form">
          <pj-field label="Title" [error]="err('title')"><input class="pj-input" name="title" maxlength="200" [placeholder]="suggested()" [(ngModel)]="f.title" /></pj-field>
          <pj-field label="Deliver to" [error]="err('store')"><select class="pj-input" name="store" [(ngModel)]="f.store"><option value="">Choose</option>@for (s of o().stores; track s.code) { <option [value]="s.code">{{ s.name }}</option> }</select></pj-field>
          <pj-field label="Needed by" [error]="err('neededBy')"><input class="pj-input" type="date" name="neededBy" [min]="today" [(ngModel)]="f.neededBy" /></pj-field>
        </div>
        <pj-field label="Why it is needed" [error]="err('reason')"><textarea class="pj-input" rows="2" name="reason" maxlength="500" [(ngModel)]="f.reason"></textarea></pj-field>
        <label class="inv-tick"><input type="checkbox" name="onGem" [(ngModel)]="f.onGem" /> <span>These can be had on GeM, the government’s marketplace</span></label>
        @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
        <div class="pj-btn-row"><button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ no() ? 'Save the change' : 'Start it' }}</button><button type="button" class="pj-btn pj-btn-secondary" (click)="back()">Cancel</button></div>
      </section>
    </form> }
  `,
})
export class InvBuyComponent implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly navigate = output<string>();
  private api = inject(InvService);
  private route = inject(ActivatedRoute, { optional: true });
  private pick = viewChild(InvPickComponent);
  readonly no = signal('');
  readonly lines = signal<Line[]>([]);
  readonly ready = signal(false);
  readonly failed = signal('');
  readonly tried = signal(false);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly today = dayFrom(0);
  readonly roughly = roughly;
  readonly unitWord = unitWord;
  readonly codes = computed(() => this.lines().map((l) => l.x.code));
  readonly worth = computed(() => this.lines().reduce((s, l) => s + (Number(l.quantity) || 0) * (Number(l.x.rate) || 0), 0));
  readonly suggested = computed(() => titleFor(this.lines().map((l) => l.x.name)));
  f = { title: '', reason: '', store: '', neededBy: dayFrom(21), onGem: false };

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    const q = this.route?.snapshot.queryParamMap, change = q?.get('change') || '', asked = linesOf(q?.get('items') || '');
    this.failed.set('');
    this.no.set(change);
    if (change) {
      this.api.get<InvPurchase>(`/purchases/${encodeURIComponent(change)}`).subscribe({
        next: (x) => {
          this.f = { title: x.title, reason: x.reason, store: x.store || '', neededBy: x.neededBy, onGem: x.onGem };
          this.lines.set(x.lines.map((l) => ({ x: { code: l.code, name: l.name, unit: l.unit, rate: l.estRate }, quantity: l.quantity, spec: l.spec || '' })));
          this.ready.set(true);
        }, error: (e) => this.failed.set(refusalText(e)),
      });
      return;
    }
    this.f.store = (this.o().stores.find((s) => s.kind === 'CENTRAL') || this.o().stores[0])?.code || '';
    if (!asked.length) { this.ready.set(true); return; }
    forkJoin(asked.map((a) => this.api.get<InvItem>(`/items/${encodeURIComponent(a.code)}`))).subscribe({
      next: (all) => {
        this.lines.set(all.map((x, i) => ({ x, quantity: asked[i].quantity, spec: '' })));
        this.f.onGem = all.every((x) => !!x.gemCategory);
        this.f.reason = 'Stock has come down to the level at which it is ordered, or a request waits for it';
        this.ready.set(true);
      }, error: (e) => this.failed.set(refusalText(e)),
    });
  }

  about(l: Line): string {
    return [l.x.rate ? `last price ${rupees(l.x.rate)} for one ${l.x.unit}` : 'no price known yet', l.x.free != null ? `${qty(l.x.free, l.x.unit)} in the stores` : ''].filter(Boolean).join(', ').replace(/^./, (c) => c.toUpperCase());
  }

  add(x: InvItem): void {
    this.lines.update((all) => [...all, { x, quantity: null, spec: '' }]);
    if (this.lines().length === 1) this.f.onGem = !!x.gemCategory;
    setTimeout(() => (document.querySelector('.inv-basket li:last-child input') as HTMLElement | null)?.focus());
  }

  put(i: number, v: Partial<Line>): void {
    this.lines.update((all) => all.map((l, k) => (k === i ? { ...l, ...v } : l)));
  }

  off(i: number): void {
    this.lines.update((all) => all.filter((_, k) => k !== i));
    this.pick()?.focus();
  }

  linesError(): string {
    return !this.lines().length ? 'Add at least one item' : this.lines().some((l) => !(l.quantity! > 0)) ? 'Enter how much of each item to buy' : '';
  }

  private title(): string {
    return (this.f.title.trim() || this.suggested()).slice(0, 200);
  }

  err(k: string): string {
    if (!this.tried()) return '';
    if (k === 'title') return this.title().length >= 5 ? '' : 'Say in a few words what is bought';
    if (k === 'store') return this.f.store ? '' : 'Choose the store';
    if (k === 'reason') return this.f.reason.trim().length >= 5 ? '' : 'Say why it is needed';
    return !this.f.neededBy ? 'Choose a day' : !this.no() && this.f.neededBy < this.today ? 'Choose today or a later day' : '';
  }

  back(): void {
    this.navigate.emit(this.no() ? `purchases/${this.no()}` : 'purchases');
  }

  send(): void {
    this.tried.set(true);
    if (this.busy() || this.linesError() || ['title', 'store', 'reason', 'neededBy'].some((k) => this.err(k))) return;
    this.busy.set(true);
    this.problem.set('');
    const body = { ...this.f, title: this.title(), reason: this.f.reason.trim(), lines: this.lines().map((l) => ({ item: l.x.code, quantity: l.quantity, spec: l.spec.trim() || null })) };
    (this.no() ? this.api.put<{ purchaseNo: string }>(`/purchases/${encodeURIComponent(this.no())}`, body) : this.api.post<{ purchaseNo: string }>('/purchases', body)).subscribe({
      next: (r) => { this.busy.set(false); this.navigate.emit(`purchases/${r.purchaseNo}`); }, error: (e) => { this.busy.set(false); this.problem.set(refusalText(e)); },
    });
  }
}
