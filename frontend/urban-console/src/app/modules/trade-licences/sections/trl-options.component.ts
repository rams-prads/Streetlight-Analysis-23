import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { TrlAccess, TrlOptions } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { dateText, plural } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { ErrorStateComponent, PjSummaryRow, SkeletonComponent, SummaryListComponent } from '../../../shared/ui';
import { rupees } from '../shared/trl-total.component';
import { optionsAsk } from '../trl-steps';
import { errorText } from '../trl-utils';

/** Renewals and GST (TRL-FR-007, 009): whether low-risk licences renew by themselves, paying for several years, reminders, the GST on each fee and what a certificate of vending costs to renew. The Commissioner changes them, from a day and with a reason. */
@Component({
  selector: 'app-trl-options',
  standalone: true,
  imports: [AskDialogComponent, ErrorStateComponent, SkeletonComponent, SummaryListComponent],
  template: `
    @if (failed()) {
      <pj-error-state heading="We could not load the settings" [todo]="failed()" (retry)="load()" />
    } @else if (o(); as x) {
      <div class="trl-head-row">
        <p class="trl-answer">{{ answer() }}</p>
        @if (x.canChange) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(ask(x))">Change these</button> }
      </div>
      @if (said()) { <p class="trl-done" role="status">{{ said() }}</p> }
      @if (x.startsOn) { <p class="trl-how">A change is saved and starts on {{ date(x.startsOn) }}. Until then the figures below hold.</p> }
      <div class="trl-options">
        <section class="trl-card" aria-labelledby="trl-opt-ren"><h2 id="trl-opt-ren" class="trl-h">Renewing</h2><pj-summary-list [rows]="renewing()" /></section>
        <section class="trl-card" aria-labelledby="trl-opt-gst"><h2 id="trl-opt-gst" class="trl-h">GST</h2><pj-summary-list [rows]="gst()" />
          <p class="trl-note">GST is worked out on the fee only, never on a late fee or a penalty.</p></section>
        <section class="trl-card" aria-labelledby="trl-opt-vend"><h2 id="trl-opt-vend" class="trl-h">Street vending</h2><pj-summary-list [rows]="vending()" /></section>
      </div>
      <p class="trl-note">@if (x.lastChange; as c) { Last changed from {{ date(c.on) }}: {{ c.reason }} } @if (!x.canChange) { Only the Commissioner changes these. }</p>
    } @else {
      <div class="trl-card" aria-busy="true"><pj-skeleton width="55%" height="28px" /><pj-skeleton shape="block" height="200px" /></div>
    }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="trl.forms" (closed)="answered($event)" /> }
  `,
})
export class TrlOptionsComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  readonly trl = inject(TrlService);
  readonly o = signal<TrlOptions | null>(null);
  readonly asking = signal<Ask | null>(null);
  readonly said = signal('');
  readonly failed = signal('');
  readonly date = dateText;
  readonly ask = optionsAsk;

  readonly answer = computed(() => {
    const o = this.o()!;
    return `${o.autoRenewal ? 'Low-risk licences may renew by themselves' : 'Every licence is renewed by hand'}, and ${o.maxYears > 1 ? `a low-risk trade may pay for up to ${o.maxYears} years together` : 'one year is paid for at a time'}.`;
  });
  readonly renewing = computed<PjSummaryRow[]>(() => {
    const o = this.o()!;
    return [
      { label: 'Low-risk licences renew by themselves', value: o.autoRenewal ? 'Yes, if the trader agrees' : 'No' }, ...(o.autoRenewal ? [{ label: 'Time to pay after that', value: plural(o.autoPayDays, 'day') }] : []),
      { label: 'Years paid for together', value: o.maxYears > 1 ? `Up to ${o.maxYears}` : 'One' }, { label: 'Reminders before a licence ends', value: `${[...o.remindDays].sort((a, b) => b - a).join(', ')} days` },
    ];
  });
  readonly gst = computed<PjSummaryRow[]>(() => this.o()!.gst.map((g) => ({ label: g.name, value: g.percent ? `${g.percent}%` : 'None' })));
  readonly vending = computed<PjSummaryRow[]>(() => [{ label: 'Fee to renew a certificate of vending', value: rupees(this.o()!.vendingFee) }]);

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set('');
    this.trl.get<TrlOptions>('/options').subscribe({ next: (o) => this.o.set(o), error: (e) => this.failed.set(errorText(e)) });
  }

  answered(r: { text: string; answer: TrlOptions } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.said.set(r.text);
    this.o.set(r.answer);
  }
}
