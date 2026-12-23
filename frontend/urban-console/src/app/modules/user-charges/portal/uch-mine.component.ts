import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { Router } from '@angular/router';
import { UchOptions } from '../../../core/models/uch.model';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { UchService } from '../../../core/services/uch.service';
import { OweComponent, PjService, ServiceTilesComponent } from '../../../shared/citizen/citizen-ui.components';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { UchToolsComponent } from '../parts/uch-tools.component';
import { concessionAsk, linkAsk } from '../uch-asks';
import { MODE_TEXT, cityWhen, dayFrom, num, rupees } from '../uch-utils';
import { UchMineListComponent } from './uch-mine-list.component';

interface Waiting { refType: string; refNo: string; title: string; amount: any; by: string | null; pay: boolean }

/** A person's own charges: what is owed first, then their accounts, what is coming up, and what else they can ask for. */
@Component({
  selector: 'app-uch-mine',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, ServiceTilesComponent, UchMineListComponent],
  template: `
    <section class="trl-me-hero" aria-labelledby="uch-me">
      <div class="trl-me-hero-text">
        <span class="trl-me-kicker"><app-icon name="uch" [size]="18"></app-icon> {{ L('User charges', 'వినియోగ రుసుములు') }}</span>
        <h1 id="uch-me">{{ L('Your city services', 'మీ నగర సేవలు') }}</h1>
        <p>{{ L('Waste charges, places to book, road permits, parking and pickups.', 'చెత్త రుసుము, స్థలాల బుకింగ్, రహదారి అనుమతులు, పార్కింగ్, సేకరణ.') }}</p>
        @if (d(); as h) {
          <ul class="trl-me-counts">
            <li>{{ h.accounts.length }} {{ L(h.accounts.length === 1 ? 'account' : 'accounts', 'ఖాతాలు') }}</li>
            @if (owed()) { <li><i class="due" aria-hidden="true"></i>{{ rupees(owed()) }} {{ L('to pay', 'చెల్లించాలి') }}</li> } @else { <li><i class="ok" aria-hidden="true"></i>{{ L('Nothing to pay', 'చెల్లించాల్సింది లేదు') }}</li> }
          </ul>
        }
      </div>
      <div class="trl-me-hero-acts"><button type="button" class="pj-btn trl-btn-light trl-big" (click)="navigate.emit('book')"><app-icon name="ri-calendar-check-line" [size]="20"></app-icon> {{ L('Book a place', 'స్థలం బుక్ చేయండి') }}</button><button type="button" class="pj-btn trl-btn-ghost trl-big" (click)="asking.set(link())"><app-icon name="ri-links-line" [size]="20"></app-icon> {{ L('Add an account', 'ఖాతా జోడించండి') }}</button></div>
    </section>
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span></div> }
    @if (failed()) { <pj-error-state [heading]="L('We could not open your charges', 'మీ రుసుములు తెరవలేకపోయాం')" (retry)="load()" /> }
    @else if (d(); as h) {
      @if (toPay().length) {
        <section class="uch-card uch-topay" [class.late]="lateOnes()" aria-labelledby="uch-total">
          <div class="uch-topay-sum"><h2 id="uch-total">{{ L('To pay in all', 'మొత్తం చెల్లించాల్సింది') }}</h2><b>{{ rupees(owed()) }}</b>
            <p>@if (lateOnes(); as n) { <span class="uch-bad">{{ te() ? n + ' గడువు దాటాయి' : n + (n === 1 ? ' is late' : ' are late') }}</span> } @else { {{ L('Nothing is late', 'ఏదీ గడువు దాటలేదు') }} }</p></div>
          <ul class="uch-lines">@for (w of toPay(); track w.refType + w.refNo; let first = $first) {
            <li><div><b>{{ w.title }}</b>@if (w.by) { <small [class.uch-bad]="late(w)">{{ late(w) ? L('Was to be paid by', 'గడువు దాటింది:') : L('Pay by', 'గడువు:') }} {{ date(w.by.slice(0, 10), lang()) }}</small> }</div><span>{{ rupees(w.amount) }}</span>
              <button type="button" class="pj-btn" [class.pj-btn-main]="first" [class.pj-btn-secondary]="!first" (click)="navigate.emit('pay?type=' + w.refType + '&no=' + w.refNo)">{{ L('Pay', 'చెల్లించండి') }}<span class="pj-sr-only"> {{ w.title }}</span></button></li>
          }</ul>
        </section>
      }
      <section class="trl-me-sect" aria-labelledby="uch-more"><h2 id="uch-more">{{ L('Services', 'సేవలు') }}</h2><pj-service-tiles class="uch-five" [services]="tiles()" (open)="service($event.id)" /></section>
      @if (toDo().length) {
        <section class="trl-me-sect" aria-labelledby="uch-wait"><h2 id="uch-wait">{{ L('Waiting for you', 'మీ కోసం వేచి ఉన్నవి') }}</h2>
          <ul class="uch-days">@for (w of toDo(); track w.refType + w.refNo) {
            <li class="uch-card"><div><b>{{ w.title }}</b>@if (w.by) { <span [class.uch-bad]="late(w)">{{ late(w) ? L('Was to be done by', 'గడువు దాటింది:') : L('By', 'లోపు:') }} {{ date(w.by.slice(0, 10), lang()) }}</span> }</div>
              <button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('book')">{{ L('Open it', 'తెరవండి') }}</button></li>
          }</ul></section>
      }
      @if (h.parked.length || h.coming.length) {
        <section class="trl-me-sect" aria-labelledby="uch-now"><h2 id="uch-now">{{ L('Now and next', 'ఇప్పుడు, తర్వాత') }}</h2>
          <ul class="uch-days">
            @for (t of h.parked; track t.ticketNo) { <li class="uch-card"><div><b>{{ t.vehicleNo }}, {{ t.placeName }}</b><span [class.uch-bad]="t.overstayed">{{ t.passNo ? L('On your pass', 'మీ పాస్‌పై') : L('Paid until', 'సమయం వరకు') + ' ' + when(t.paidUntil, lang()) }}</span></div><button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('park')">{{ L('Open parking', 'పార్కింగ్ తెరవండి') }}</button></li> }
            @for (c of h.coming; track c.no) { <li class="uch-card"><div><b>{{ c.title }}</b><span>{{ when(c.startsAt, lang()) }}</span></div><button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit(c.kind === 'EVENT' ? 'road' : 'book')">{{ L('Open it', 'తెరవండి') }}</button></li> }
          </ul></section>
      }
      <section class="trl-me-sect" aria-labelledby="uch-acc"><h2 id="uch-acc">{{ L('Your waste charges', 'మీ చెత్త రుసుములు') }}</h2>
        @if (h.accounts.length) {
          <div class="trl-me-grid">@for (a of h.accounts; track a.userNo) {
            <article class="trl-me-card" [class.needs]="+a.due > 0" [attr.aria-labelledby]="'a-' + a.userNo">
              <header class="trl-me-head"><div><h3 [id]="'a-' + a.userNo">{{ a.name }}</h3><span class="trl-me-sub">{{ a.address }}</span></div><pj-tag [tone]="+a.due > 0 ? 'pending' : 'done'">{{ +a.due > 0 ? L('To pay', 'చెల్లించాలి') : L('Paid', 'చెల్లించారు') }}</pj-tag></header>
              <dl class="trl-me-facts"><div><dt>{{ L('Owed now', 'ఇప్పుడు బకాయి') }}</dt><dd>{{ rupees(a.due) }}</dd></div>@if (a.lastBill) { <div><dt>{{ a.lastBill.periodText }}</dt><dd>{{ rupees(a.lastBill.total) }}</dd></div> }<div><dt>{{ L('Billed as', 'రకం') }}</dt><dd>{{ (te() && a.categoryNameTe) || a.categoryName }}</dd></div></dl>
              <div class="trl-me-acts">@if (+a.due > 0) { <button type="button" class="pj-btn pj-btn-main" (click)="navigate.emit('pay?type=USER&no=' + a.userNo)">{{ L('Pay', 'చెల్లించండి') }} {{ rupees(a.due) }}</button> }<button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('mine/' + a.userNo)">{{ L('Bills and receipts', 'బిల్లులు, రసీదులు') }}<span class="pj-sr-only"> {{ a.name }}</span></button><span class="trl-me-ref pj-mono">{{ a.userNo }}</span></div>
            </article>
          }</div>
        } @else { <p class="uch-none">{{ L('No account is linked to your mobile number yet. Add one with the number on its bill.', 'మీ మొబైల్‌కు ఇంకా ఖాతా జత కాలేదు. బిల్లుపై ఉన్న సంఖ్యతో జోడించండి.') }}</p> }
      </section>
      <app-uch-mine-list what="fines" [o]="o()" (navigate)="navigate.emit($event)" />
    } @else { <pj-skeleton shape="block" height="280px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class UchMineComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly navigate = output<string>();
  readonly api = inject(UchService);
  private i18n = inject(PtxI18nService);
  readonly d = signal<any>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly rupees = rupees;
  readonly date = dateText;
  readonly when = cityWhen;
  readonly lang = computed<'en' | 'te'>(() => (this.i18n.lang() === 'te' ? 'te' : 'en'));
  readonly te = computed(() => this.lang() === 'te');
  /** What is late first, then by the last day to pay; what has no last day comes at the end. */
  readonly toPay = computed<Waiting[]>(() => (this.d()?.waiting || []).filter((w: Waiting) => w.pay).sort((a: Waiting, b: Waiting) => (a.by || '9999').localeCompare(b.by || '9999')));
  readonly toDo = computed<Waiting[]>(() => (this.d()?.waiting || []).filter((w: Waiting) => !w.pay));
  readonly owed = computed(() => this.toPay().reduce((sum, w) => sum + (num(w.amount) || 0), 0));
  readonly lateOnes = computed(() => this.toPay().filter((w) => this.late(w)).length);
  /** The five services, each with what is true of it now. */
  readonly tiles = computed<PjService[]>(() => {
    const h = this.d(), f = h?.facts || {}, next = (kind: string) => h?.coming.find((c: any) => c.kind === kind), when = (c: any) => dateText(c.startsAt.slice(0, 10), this.lang());
    const booking = next('BOOKING'), event = next('EVENT'), parked = h?.parked[0], n = h?.accounts.length || 0;
    return [
      { id: 'waste', title: this.L('Waste charges', 'చెత్త రుసుము'), icon: 'ri-recycle-line', sub: n ? this.L(`${n} ${n === 1 ? 'account' : 'accounts'}: bills and receipts`, `${n} ఖాతాలు: బిల్లులు, రసీదులు`) : this.L('Add the account on your bill', 'మీ బిల్లుపై ఉన్న ఖాతా జోడించండి') },
      { id: 'book', title: this.L('Book a place', 'స్థలం బుక్ చేయండి'), icon: 'ri-calendar-check-line', sub: booking ? this.L(`Your next: ${when(booking)}`, `మీ తదుపరి: ${when(booking)}`) : this.L(`${f.spaces} parks, grounds and halls`, `${f.spaces} పార్కులు, మైదానాలు, హాళ్లు`) },
      { id: 'road', title: this.L('Use a road', 'రహదారి వినియోగం'), icon: 'ri-road-map-line', sub: event ? this.L(`Your next: ${when(event)}`, `మీ తదుపరి: ${when(event)}`) : this.L(`Apply ${this.o().eventLeadDays} days before`, `${this.o().eventLeadDays} రోజుల ముందు దరఖాస్తు`) },
      { id: 'park', title: this.L('Parking', 'పార్కింగ్'), icon: 'ri-parking-box-line', sub: parked ? this.L(`${parked.vehicleNo} is parked now`, `${parked.vehicleNo} ఇప్పుడు పార్క్ చేసి ఉంది`) : f.freeBays ? this.L(`${f.freeBays} bays free now at ${f.freePlaces} ${f.freePlaces === 1 ? 'place' : 'places'}`, `ఇప్పుడు ${f.freePlaces} చోట్ల ${f.freeBays} ఖాళీలు`) : this.L('No free bays now', 'ఇప్పుడు ఖాళీలు లేవు') },
      { id: 'pickup', title: this.L('Waste pickup', 'చెత్త సేకరణ'), icon: 'ri-truck-line', sub: f.nextPickup ? this.L(`We come on ${dateText(f.nextPickup)}`, `${dateText(f.nextPickup, 'te')}న వస్తాం`) : this.L('Debris, garden waste, old furniture', 'నిర్మాణ, తోట వ్యర్థాలు, పాత ఫర్నిచర్') },
    ];
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get('/mine/home').subscribe({ next: (h) => this.d.set(h), error: () => this.failed.set(true) });
  }

  service(id: string): void {
    const mine = this.d().accounts;
    if (id !== 'waste') this.navigate.emit(id);
    else if (mine.length === 1) this.navigate.emit(`mine/${mine[0].userNo}`);
    else if (!mine.length) this.asking.set(this.link());
    else document.getElementById('uch-acc')?.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  late(w: Waiting): boolean {
    return !!w.by && w.by.slice(0, 10) < dayFrom(0);
  }

  link(): Ask {
    return linkAsk(this.te());
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }
}

/** One of a person's own accounts: how the charge is worked out, bills, receipts, days missed, everything on the same property, and what they can ask. */
@Component({
  selector: 'app-uch-my-account',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, OweComponent, UchToolsComponent],
  host: { class: 'pj-citizen-section' },
  template: `
    <app-uch-tools #tools [o]="o()" />
    <button type="button" class="pj-link pj-citizen-back" (click)="navigate.emit('mine')">{{ L('Back to my charges', 'నా రుసుములకు తిరిగి') }}</button>
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span></div> }
    @if (failed()) { <pj-error-state [heading]="L('We could not open this account', 'ఈ ఖాతా తెరవలేకపోయాం')" (retry)="load()" /> }
    @else if (d(); as x) {
      <pj-owe [label]="+x.due > 0 ? L('You owe', 'మీరు చెల్లించాల్సింది') : L('Nothing to pay', 'చెల్లించాల్సింది లేదు')" [amount]="+x.due" [line]="x.name + ', ' + x.userNo" [payLabel]="+x.due > 0 ? L('Pay', 'చెల్లించండి') : ''" (pay)="navigate.emit('pay?type=USER&no=' + x.userNo)" />
      <div class="pj-cols even">
        <section class="pj-citizen-card"><h2 class="pj-heading">{{ L('How your charge is worked out', 'మీ రుసుము ఎలా లెక్కించారు') }}</h2>
          @if (x.month.missing) { <p>{{ x.month.missing }}</p> } @else { <p class="uch-charge"><b>{{ rupees(x.month.amount) }}</b> {{ L('a month', 'నెలకు') }}<small>{{ x.month.working }}</small></p> }
          <p class="pj-muted">{{ (te() && x.categoryNameTe) || x.categoryName }}@if (x.sizeText) {, {{ x.sizeText }}}. {{ L('Days waste was not collected are taken off the next bill.', 'చెత్త సేకరించని రోజులు తర్వాతి బిల్లులో తగ్గిస్తారు.') }}</p>
          @if (x.missedDays.length) { <details><summary>{{ x.missedDays.length }} {{ L('days recorded as not collected', 'రోజులు సేకరించలేదని నమోదు') }}</summary><ul class="uch-dots">@for (m of x.missedDays; track $index) { <li>{{ date(m.missedOn, lang()) }}: {{ m.reason }}</li> }</ul></details> }
        </section>
        @if (x.together; as g) {
          <section class="pj-citizen-card"><h2 class="pj-heading">{{ L('Everything owed on this property', 'ఈ ఆస్తిపై మొత్తం బకాయి') }}</h2>
            <ul class="uch-lines"><li><div><b>{{ L('Property tax', 'ఆస్తి పన్ను') }}</b><small>{{ g.upin }}</small></div><span>{{ rupees(g.propertyTax) }}</span></li>@for (w of g.water; track w.consumerNo) { <li><div><b>{{ L('Water', 'నీరు') }}</b><small>{{ w.consumerNo }}</small></div><span>{{ rupees(w.due) }}</span></li> }@for (c of g.userCharges; track c.userNo) { <li><div><b>{{ L('Waste charge', 'చెత్త రుసుము') }}</b><small>{{ c.userNo }}</small></div><span>{{ rupees(c.due) }}</span></li> }<li class="total"><b>{{ L('Together', 'మొత్తం') }}</b><b>{{ rupees(g.total) }}</b></li></ul></section>
        }
      </div>
      <div class="pj-cols even">
        <section class="pj-citizen-card"><h2 class="pj-heading">{{ L('Bills', 'బిల్లులు') }}</h2>
          <ul class="uch-lines">@for (b of x.bills; track b.billNo) { <li><div><b>{{ b.periodText }}</b><small>{{ L('Pay by', 'గడువు') }} {{ date(b.dueDate, lang()) }}</small></div><span>{{ rupees(b.total) }}</span><button type="button" class="pj-btn pj-btn-secondary" (click)="tools.paper('bill', b.billNo)">{{ L('See', 'చూడండి') }}<span class="pj-sr-only"> {{ b.billNo }}</span></button></li> } @empty { <li>{{ L('No bills yet.', 'ఇంకా బిల్లులు లేవు.') }}</li> }</ul></section>
        <section class="pj-citizen-card"><h2 class="pj-heading">{{ L('Receipts', 'రసీదులు') }}</h2>
          <ul class="uch-lines">@for (r of x.receipts; track r.receiptNo) { <li><div><b>{{ date(r.receiptDate, lang()) }}</b><small>{{ mode(r.paymentMode) }}</small></div><span>{{ rupees(r.amount) }}</span><button type="button" class="pj-btn pj-btn-secondary" (click)="tools.paper('receipt', r.receiptNo)">{{ L('See', 'చూడండి') }}<span class="pj-sr-only"> {{ r.receiptNo }}</span></button></li> } @empty { <li>{{ L('No payments yet.', 'ఇంకా చెల్లింపులు లేవు.') }}</li> }</ul></section>
      </div>
      @if (x.notices.length) { <section class="pj-citizen-card"><h2 class="pj-heading">{{ L('Notices', 'నోటీసులు') }}</h2><ul class="uch-lines">@for (n of x.notices; track n.noticeNo) { <li><div><b>{{ n.stepText }}</b><small>{{ L('Answer by', 'సమాధానం గడువు') }} {{ date(n.answerBy, lang()) }}</small></div><span>{{ rupees(n.amount) }}</span><button type="button" class="pj-btn pj-btn-secondary" (click)="tools.paper('notice', n.noticeNo)">{{ L('Read', 'చదవండి') }}</button></li> }</ul></section> }
      <div class="pj-cols even">
        <section class="pj-citizen-card"><h2 class="pj-heading">{{ L('A lower charge', 'తక్కువ రుసుము') }}</h2>
          @for (c of x.concessions; track c.concessionNo) { <p><b>{{ (te() && c.nameTe) || c.name }}</b>, {{ c.percent }}%. {{ given(c) }}</p> }
          @if (x.concessionKinds.length) { <p class="pj-muted">{{ L('Some homes pay less. An officer checks your proof within a few days.', 'కొన్ని ఇళ్లకు తక్కువ రుసుము. అధికారి కొన్ని రోజుల్లో మీ రుజువు పరిశీలిస్తారు.') }}</p><button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(ask(x))">{{ L('Ask for a concession', 'రాయితీ కోసం అడగండి') }}</button> } @else { <p class="pj-muted">{{ L('No concession is offered for this kind of account.', 'ఈ రకం ఖాతాకు రాయితీ లేదు.') }}</p> }</section>
        <section class="pj-citizen-card"><h2 class="pj-heading">{{ L('Is something wrong?', 'ఏదైనా తప్పుందా?') }}</h2>
          @for (q of x.disputes; track q.disputeNo) { <p><b>{{ q.about }}</b> <span class="pj-mono">{{ q.disputeNo }}</span><br />{{ q.answer || L('We will answer by', 'సమాధానం గడువు:') + ' ' + date(q.dueAt?.slice(0, 10), lang()) }}</p> }
          <p class="pj-muted">{{ L('Tell us at the complaints desk. The part you question is not chased until we answer.', 'ఫిర్యాదుల విభాగానికి తెలియజేయండి. సమాధానం ఇచ్చే వరకు ఆ భాగాన్ని వసూలు చేయరు.') }}</p><button type="button" class="pj-btn pj-btn-secondary" (click)="complain()">{{ L('Question a charge', 'రుసుముపై ప్రశ్నించండి') }}</button></section>
      </div>
    } @else { <pj-skeleton shape="block" height="320px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class UchMyAccountComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly no = input.required<string>();
  readonly navigate = output<string>();
  readonly api = inject(UchService);
  private i18n = inject(PtxI18nService);
  private router = inject(Router);
  readonly tools = viewChild.required(UchToolsComponent);
  readonly d = signal<any>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly rupees = rupees;
  readonly date = dateText;
  readonly mode = (m: string) => MODE_TEXT[m] || m;
  readonly lang = computed<'en' | 'te'>(() => (this.i18n.lang() === 'te' ? 'te' : 'en'));
  readonly te = computed(() => this.lang() === 'te');

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get(`/mine/accounts/${encodeURIComponent(this.no())}`).subscribe({ next: (x) => this.d.set(x), error: () => this.failed.set(true) });
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  given(c: any): string {
    if (c.state === 'ASKED') return this.L(`An answer comes by ${dateText(c.decideBy)}.`, `సమాధానం ${dateText(c.decideBy, 'te')} లోపు.`);
    if (c.state === 'REFUSED') return `${this.L('Refused', 'తిరస్కరించారు')}. ${c.note || ''}`;
    return `${dateText(c.validFrom, this.lang())} – ${dateText(c.validTo, this.lang())}`;
  }

  ask(x: any): Ask {
    return concessionAsk(x.userNo, x.concessionKinds, this.te());
  }

  complain(): void {
    this.router.navigate(['/modules/grv', 'citizen', 'report']);
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }
}
