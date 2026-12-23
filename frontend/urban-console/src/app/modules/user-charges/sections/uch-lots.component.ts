import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { UchMoney, UchOptions } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { dateText, monthText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent, refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { returnAsk } from '../uch-registers';
import { can, dayFrom, num, rupees } from '../uch-utils';
import { UchListComponent } from './uch-list.component';

interface Lot { code: string; name: string; leaseNo: string; leaseTo: string | null; leaseMonth: UchMoney; sharePercent: UchMoney; sentYesterday: boolean }
interface Due { leaseBillNo: string; placeName: string; month: string; due: UchMoney; dueDate: string }

/** A parking contractor's home (UCH-FR-018): the day still to send for each lot, and what is owed to the city. */
@Component({
  selector: 'app-uch-lots',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent],
  template: `
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not load your parking lots" (retry)="load()" /> }
    @else if (d(); as h) {
      @if (h.dues.length) {
        <section class="uch-block" aria-labelledby="ul-due"><h2 id="ul-due">To pay the city</h2>
          <ul class="uch-days">@for (x of h.dues; track x.leaseBillNo) { <li class="uch-card"><div><b>{{ x.placeName }}, {{ month(x.month) }}</b><span [class.uch-bad]="x.dueDate < today">Pay by {{ date(x.dueDate) }}</span></div><b class="uch-sum">{{ rupees(x.due) }}</b><button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('pay?type=LEASE&no=' + x.leaseBillNo)">Pay</button></li> }</ul></section>
      }
      <section class="uch-block" aria-labelledby="ul-lots"><h2 id="ul-lots">Your lots</h2>
        <ul class="uch-days">@for (x of h.lots; track x.code) {
          <li class="uch-card"><div><b>{{ x.name }}</b><span>{{ terms(x) }}</span><span>Agreement {{ x.leaseNo }}@if (x.leaseTo) {, until {{ date(x.leaseTo) }}}</span></div>
            <pj-tag [tone]="x.sentYesterday ? 'done' : 'pending'">{{ x.sentYesterday ? 'Yesterday is sent' : 'Yesterday is not sent' }}</pj-tag>
            <button type="button" class="pj-btn" [class.pj-btn-main]="!x.sentYesterday" [class.pj-btn-secondary]="x.sentYesterday" (click)="asking.set(send(api, x.code))">Send a day<span class="pj-sr-only"> for {{ x.name }}</span></button></li>
        } @empty { <li><pj-empty-state icon="ri-parking-line" heading="No lots under your sign-in" text="Ask the revenue officer to add your sign-in to the lot’s agreement." /></li> }</ul></section>
    } @else { <pj-skeleton shape="block" height="240px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class UchLotsComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly navigate = output<string>();
  readonly api = inject(UchService);
  readonly d = signal<{ lots: Lot[]; dues: Due[] } | null>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly send = returnAsk;
  readonly rupees = rupees;
  readonly date = dateText;
  readonly today = dayFrom(0);
  readonly month = (m: string) => monthText(`${m}-01`);

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<any>('/home').subscribe({ next: (h) => this.d.set(h.contractor || { lots: [], dues: [] }), error: () => this.failed.set(true) });
  }

  terms(x: Lot): string {
    const rent = num(x.leaseMonth) ? `${rupees(x.leaseMonth)} a month` : '', share = num(x.sharePercent) ? `${Number(x.sharePercent)}% of what is collected` : '';
    return `The city gets ${rent && share ? `${rent} or ${share}, whichever is more` : rent || share || 'nothing'}`;
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }
}

/** Contractors' months (UCH-FR-018): what each month comes to before it is closed, then the bills. A contractor sees only their own bills. */
@Component({
  selector: 'app-uch-leases',
  standalone: true,
  imports: [...PJ_UI, UchListComponent],
  template: `
    @if (done(); as t) { <div [class]="'ptx-alert ptx-notice ' + t.tone" role="status"><span>{{ t.text }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set(null)">Dismiss</button></div> }
    @if (toClose().length) {
      <section class="uch-block" aria-labelledby="le-close"><h2 id="le-close">Months to close</h2>
        <ul class="uch-days">@for (m of toClose(); track m.placeCode + m.month) {
          <li class="uch-card"><div><b>{{ m.placeName }}, {{ m.monthText }}</b><span>{{ m.contractor }}</span><span [class.uch-bad]="m.missingDays">{{ missing(m) }}</span></div>
            <dl><div><dt>Collected from {{ m.vehicles }} vehicles</dt><dd>{{ rupees(m.collected) }}</dd></div><div><dt>Owed to the city, with GST</dt><dd>{{ rupees(m.total) }}</dd></div></dl>
            <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="closing.set(m)">Close the month<span class="pj-sr-only"> for {{ m.placeName }}</span></button></li>
        }</ul></section>
    }
    <app-uch-list kind="leases" [o]="o()" (navigate)="navigate.emit($event)" />
    <pj-confirm-dialog [open]="!!closing()" [heading]="closing() ? 'Close ' + closing().monthText + ' for ' + closing().placeName + '?' : ''" confirmLabel="Close the month" [destructive]="false" (confirm)="close()" (cancel)="closing.set(null)">
      @if (closing(); as m) { <p>{{ m.contractor }} is billed {{ rupees(m.total) }}. The daily returns of this month cannot be changed afterwards.@if (m.missingDays) { {{ missing(m) }}.}</p> }
    </pj-confirm-dialog>
  `,
})
export class UchLeasesComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly navigate = output<string>();
  private api = inject(UchService);
  readonly toClose = signal<any[]>([]);
  readonly closing = signal<any>(null);
  readonly busy = signal(false);
  readonly done = signal<{ tone: 'ok' | 'error'; text: string } | null>(null);
  readonly rupees = rupees;
  private list = viewChild.required(UchListComponent);
  readonly manage = computed(() => can(this.o(), 'parking.manage'));

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    if (this.manage()) this.api.get<any>('/parking/lease-months', { month: dayFrom(-new Date().getDate()).slice(0, 7), limit: 1 }).subscribe({ next: (p) => this.toClose.set(p.toClose || []) });
  }

  missing(m: any): string {
    return m.missingDays ? `${m.missingDays} of ${m.daysOpen} days were not reported` : `All ${m.daysOpen} days reported`;
  }

  close(): void {
    const m = this.closing();
    this.closing.set(null);
    this.busy.set(true);
    this.api.post<any>('/parking/lease-months', { placeCode: m.placeCode, month: m.month }).subscribe({
      next: (r) => { this.busy.set(false); this.done.set({ tone: 'ok', text: r.message }); this.load(); this.list().reload(); },
      error: (e) => { this.busy.set(false); this.done.set({ tone: 'error', text: refusalText(e) }); },
    });
  }
}
