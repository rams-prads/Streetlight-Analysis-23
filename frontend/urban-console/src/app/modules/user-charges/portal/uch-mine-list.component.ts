import { Component, ElementRef, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { UchOptions, UchPage } from '../../../core/models/uch.model';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { UchService } from '../../../core/services/uch.service';
import { dateText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent, fact, refusalText } from '../../../shared/register';
import { ShapeMapComponent } from '../../../shared/ui/shape-map.component';
import { PJ_UI, PjRegister, PjSummaryRow } from '../../../shared/ui';
import { UchHistoryComponent } from '../parts/uch-parts';
import { UchToolsComponent } from '../parts/uch-tools.component';
import { UchPaperKind } from '../uch-paper';
import { cancelAsk, policeAsk } from '../uch-asks';
import { citySpan, cityWhen, dayFrom, num, rupees, stateTag, unitsText } from '../uch-utils';

export type UchMine = 'bookings' | 'permits' | 'committees' | 'tickets' | 'passes' | 'parking-fines' | 'pickups' | 'fines';
type Row = any;

interface Kind {
  refType: string;
  head: [string, string];
  none: [string, string];
  /** What to do and what happens next, shown until there is a first one. */
  steps?: [string, string][];
  one: string;
  many: string;
  id(x: Row): string;
  title(x: Row, te: boolean): string;
  sub(x: Row, te: boolean): string;
  /** The page with everything about one, when there is more to say than the card does. */
  path?: string;
  paper?: { kind: UchPaperKind; when(x: Row): boolean };
  cancel?: { when(x: Row): boolean; path: string; note: [string, string] };
}

const KINDS: Record<UchMine, Kind> = {
  bookings: {
    refType: 'BOOKING', head: ['Your bookings', 'మీ బుకింగ్‌లు'], none: ['No bookings yet. This is how one goes:', 'ఇంకా బుకింగ్‌లు లేవు. ఇలా జరుగుతుంది:'],
    steps: [['Choose a place and a free day above, and send the request.', 'పైన స్థలం, ఖాళీ రోజు ఎంచుకుని అభ్యర్థన పంపండి.'], ['An officer answers. You get a message and pay here.', 'అధికారి సమాధానం ఇస్తారు. మీకు సందేశం వస్తుంది, ఇక్కడే చెల్లించండి.'], ['The day is yours. The deposit comes back after the place is checked.', 'ఆ రోజు మీదే. స్థలం పరిశీలించాక డిపాజిట్ తిరిగి వస్తుంది.']], one: 'booking', many: 'bookings', path: '/bookings/',
    id: (x) => x.bookingNo, title: (x) => x.title, sub: (x, te) => `${x.spaceName}. ${x.isPass ? x.whenText : citySpan(x.startsAt, x.endsAt, te ? 'te' : 'en')}`,
    cancel: { when: (x) => ['ASKED', 'CONFIRMED', 'BOOKED'].includes(x.state) && x.endsAt > `${dayFrom(0)}T`, path: '/bookings/', note: ['How much comes back depends on how many days are left. The deposit always comes back.', 'ఎంత తిరిగి వస్తుందో మిగిలిన రోజులపై ఆధారపడి ఉంటుంది. డిపాజిట్ ఎప్పుడూ తిరిగి వస్తుంది.'] },
  },
  permits: {
    refType: 'EVENT', head: ['Your permits', 'మీ అనుమతులు'], none: ['No road permits yet. This is how one goes:', 'ఇంకా రహదారి అనుమతులు లేవు. ఇలా జరుగుతుంది:'],
    steps: [['Draw the route or place, choose the time and send one application.', 'మార్గం లేదా స్థలం గీసి, సమయం ఎంచుకుని ఒకే దరఖాస్తు పంపండి.'], ['The police, traffic and fire services answer the city. You see each answer here.', 'పోలీసు, ట్రాఫిక్, అగ్నిమాపక విభాగాలు నగరానికి సమాధానం ఇస్తాయి. ప్రతి సమాధానం ఇక్కడ కనిపిస్తుంది.'], ['Pay the fee and show the permit on your phone.', 'రుసుము చెల్లించి మీ ఫోన్‌లో అనుమతి చూపండి.']], one: 'permit', many: 'permits', path: '/events/', paper: { kind: 'permit', when: (x) => ['PERMITTED', 'CLOSED'].includes(x.state) },
    id: (x) => x.eventNo, title: (x) => x.title, sub: (x, te) => `${(te && x.kindTextTe) || x.kindText}, ${x.place}. ${citySpan(x.startsAt, x.endsAt, te ? 'te' : 'en')}`,
    cancel: { when: (x) => ['ASKED', 'AGREED', 'PERMITTED'].includes(x.state) && x.startsAt > `${dayFrom(0)}T`, path: '/events/', note: ['The deposit comes back. The city tells the police and the other departments.', 'డిపాజిట్ తిరిగి వస్తుంది. నగరం పోలీసులకు, ఇతర విభాగాలకు తెలియజేస్తుంది.'] },
  },
  committees: {
    refType: '', head: ['Your festival committees', 'మీ ఉత్సవ కమిటీలు'], none: ['No committees yet. A committee keeps the same place every year with one permit.', 'ఇంకా కమిటీలు లేవు. ఒక్క అనుమతితో కమిటీకి ప్రతి ఏటా అదే స్థలం.'], one: 'committee', many: 'committees', path: '/committees/',
    id: (x) => x.permitNo, title: (x) => x.name, sub: (x, te) => `${x.place}${x.validTo ? `. ${te ? 'వరకు' : 'Valid to'} ${dateText(x.validTo, te ? 'te' : 'en')}` : ''}`,
  },
  tickets: {
    refType: 'TICKET', head: ['Your parking', 'మీ పార్కింగ్'], none: ['You have not parked by phone yet. This is how it goes:', 'మీరు ఇంకా ఫోన్‌తో పార్క్ చేయలేదు. ఇలా జరుగుతుంది:'],
    steps: [['Choose a place below, or scan the code at the bay.', 'కింద స్థలం ఎంచుకోండి, లేదా అక్కడి కోడ్ స్కాన్ చేయండి.'], ['Give the vehicle number and the hours, and pay.', 'వాహనం సంఖ్య, గంటలు ఇచ్చి చెల్లించండి.'], ['Press “I am leaving” when you go. Staying longer is paid then.', 'వెళ్లేటప్పుడు “నేను వెళ్తున్నాను” నొక్కండి. ఎక్కువసేపు ఉంటే అప్పుడు చెల్లించండి.']], one: 'ticket', many: 'tickets', paper: { kind: 'ticket', when: () => true },
    id: (x) => x.ticketNo, title: (x) => `${x.vehicleNo}, ${x.placeName}`, sub: (x, te) => (x.leftAt ? `${cityWhen(x.enteredAt, te ? 'te' : 'en')} – ${cityWhen(x.leftAt, te ? 'te' : 'en')}` : `${te ? 'సమయం వరకు' : 'Paid until'} ${cityWhen(x.paidUntil, te ? 'te' : 'en')}`),
  },
  passes: {
    refType: 'PASS', head: ['Your passes', 'మీ పాసులు'], none: ['No passes yet. Open a place above and choose “Ask for a pass” to park there every day.', 'ఇంకా పాసులు లేవు. రోజూ పార్క్ చేయడానికి పైన స్థలం తెరిచి “పాస్ కోసం అడగండి” నొక్కండి.'], one: 'pass', many: 'passes', path: '/parking/passes/',
    id: (x) => x.passNo, title: (x) => `${x.vehicleNo}, ${x.placeName}`, sub: (x, te) => `${(te && x.kindTextTe) || x.kindText}. ${dateText(x.validFrom, te ? 'te' : 'en')} – ${dateText(x.validTo, te ? 'te' : 'en')}`,
    cancel: { when: (x) => ['ASKED', 'TO_PAY'].includes(x.state), path: '/parking/passes/', note: ['You can ask again at any time.', 'మీరు ఎప్పుడైనా మళ్లీ అడగవచ్చు.'] },
  },
  'parking-fines': {
    refType: 'ACTION', head: ['Fines on your vehicles', 'మీ వాహనాలపై జరిమానాలు'], none: ['No fines on your vehicles.', 'మీ వాహనాలపై జరిమానాలు లేవు.'], one: 'fine', many: 'fines',
    id: (x) => x.actionNo, title: (x) => `${x.vehicleNo}: ${x.reason}`, sub: (x) => [x.place, x.keptAt ? `Kept at ${x.keptAt}` : ''].filter(Boolean).join('. '),
  },
  pickups: {
    refType: 'PICKUP', head: ['Your pickups', 'మీ సేకరణలు'], none: ['No pickups yet. This is how one goes:', 'ఇంకా సేకరణలు లేవు. ఇలా జరుగుతుంది:'],
    steps: [['Say what it is, how much, and choose a day.', 'ఏమిటి, ఎంత అని చెప్పి రోజు ఎంచుకోండి.'], ['Pay, and keep it ready at your gate that morning.', 'చెల్లించి, ఆ ఉదయం మీ గేటు దగ్గర సిద్ధంగా ఉంచండి.'], ['The crew takes a photo when it is done, and you get a message.', 'పని అయ్యాక సిబ్బంది ఫోటో తీస్తారు, మీకు సందేశం వస్తుంది.']], one: 'pickup', many: 'pickups',
    id: (x) => x.pickupNo, title: (x, te) => `${(te && x.kindTextTe) || x.kindText}, ${unitsText(Number(x.quantity), x.unit, x.unitTe, te)}`, sub: (x, te) => `${dateText(x.pickupOn, te ? 'te' : 'en')}, ${x.address}`,
    cancel: { when: (x) => ['ASKED', 'READY'].includes(x.state) && x.pickupOn > dayFrom(0), path: '/pickups/', note: ['What you paid comes back.', 'మీరు చెల్లించింది తిరిగి వస్తుంది.'] },
  },
  fines: {
    refType: 'FINE', head: ['Fines', 'జరిమానాలు'], none: ['No fines.', 'జరిమానాలు లేవు.'], one: 'fine', many: 'fines',
    id: (x) => x.fineNo, title: (x, te) => (te && x.offenceTe) || x.offence, sub: (x, te) => `${x.place || ''} ${dateText(x.issuedOn, te ? 'te' : 'en')}`.trim(),
  },
};

const STATE_TE: Record<string, string> = {
  ASKED: 'నిర్ణయం కోసం వేచి ఉంది', CONFIRMED: 'చెల్లించాలి', AGREED: 'చెల్లించాలి', TO_PAY: 'చెల్లించాలి', DUE: 'చెల్లించాలి', BOOKED: 'బుక్ అయింది', PERMITTED: 'అనుమతి ఇచ్చారు', GIVEN: 'అమలులో ఉంది', ACTIVE: 'అమలులో ఉంది',
  REFUSED: 'తిరస్కరించారు', CANCELLED: 'రద్దు', CLOSED: 'ముగిసింది', ENDED: 'ముగిసింది', IN: 'లోపల ఉంది', OUT: 'వెళ్లింది', READY: 'తీసుకెళ్తారు', DONE: 'తీసుకెళ్లారు', PAID: 'చెల్లించారు', ADDED: 'బకాయికి కలిపారు', REMOVED: 'తీసివేశారు', RELEASED: 'తిరిగి ఇచ్చారు',
};

/** One kind of thing a person asked the city for: where each stands, what to do next, and everything about it. */
@Component({
  selector: 'app-uch-mine-list',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, ShapeMapComponent, UchHistoryComponent, UchToolsComponent],
  template: `
    @let k = kind();
    @let r = list;
    <section class="trl-me-sect" [attr.aria-label]="L(k.head)">
      <h2>{{ L(k.head) }}</h2>
      <app-uch-tools #tools [o]="o()" />
      @if (note(); as n) { <p class="ptx-alert ptx-notice" [class.ok]="n.ok" [class.error]="!n.ok" role="status"><span>{{ n.text }}</span></p> }
      @if (r.total() > 5 || r.narrowed()) { <pj-filter-bar [searchLabel]="te() ? 'వెతకండి' : 'Search ' + k.many" [placeholder]="te() ? 'పేరు లేదా సంఖ్య' : 'Name or number'" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" /> }
      @if (r.failed()) { <pj-error-state [heading]="te() ? 'తెరవలేకపోయాం' : 'We could not load this list'" (retry)="r.load()" /> }
      @else if (r.loading() && !r.rows().length) { <pj-skeleton shape="block" height="120px" /> }
      @else if (!r.rows().length) { <p class="uch-none">{{ r.narrowed() ? (te() ? 'ఏదీ దొరకలేదు.' : 'Nothing matches.') : L(k.none) }}</p>@if (k.steps && !r.narrowed()) { <ol class="uch-steps">@for (t of k.steps; track $index) { <li>{{ L(t) }}</li> }</ol> } }
      @else {
        <div class="trl-me-grid" [attr.aria-busy]="r.loading()">@for (x of r.rows(); track idOf(x)) {
          <article class="trl-me-card uch-mine" [class.needs]="owes(x)" [attr.aria-labelledby]="'m-' + k.id(x)">
            <header class="trl-me-head"><div><h3 [id]="'m-' + k.id(x)">{{ k.title(x, te()) }}</h3><span class="trl-me-sub">{{ k.sub(x, te()) }}</span></div><pj-tag [tone]="tag(x).tone">{{ tag(x).text }}</pj-tag></header>
            @if (x.note && x.state === 'REFUSED') { <p class="uch-why">{{ x.note }}</p> }
            @if (police(x)) { <p class="uch-why">{{ te() ? 'ఇంత మందికి పోలీసు అనుమతి కావాలి.' : 'This many people need the police’s permission.' }}</p> }
            <div class="trl-me-acts">
              @if (owes(x)) { <button type="button" class="pj-btn pj-btn-main" (click)="pay(x)">{{ te() ? 'చెల్లించండి' : 'Pay' }} {{ rupees(x.due) }}</button> }
              @if (police(x)) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(policeAsk(x, te()))">{{ te() ? 'అనుమతి జోడించండి' : 'Add the permission' }}</button> }
              @if (what() === 'tickets' && x.state === 'IN' && !owes(x)) { <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="leave(x)">{{ te() ? 'నేను వెళ్తున్నాను' : 'I am leaving' }}</button> }
              @if (k.paper && k.paper.when(x)) { <button type="button" class="pj-btn pj-btn-secondary" (click)="tools.paper(k.paper.kind, k.id(x))">{{ te() ? 'పత్రం చూడండి' : k.paper.kind === 'permit' ? 'Show the permit' : 'Show the ticket' }}</button> }
              @if (k.path) { <button type="button" class="pj-btn pj-btn-secondary" (click)="see(x)">{{ te() ? 'వివరాలు' : 'See it' }}<span class="pj-sr-only"> {{ k.id(x) }}</span></button> }
              @if (k.cancel && k.cancel.when(x)) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancel(x)">{{ te() ? 'రద్దు చేయండి' : 'Cancel it' }}</button> }
              <span class="trl-me-ref pj-mono">{{ k.id(x) }}</span>
            </div>
          </article>
        }</div>
        @if (r.total() > r.limit()) { <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" [one]="k.one" [many]="k.many" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" /> }
      }
    </section>
    <pj-side-panel [open]="!!opened()" [heading]="opened() ? k.title(opened(), te()) : ''" (closed)="opened.set(null)">
      @if (opened(); as x) {
        <pj-summary-list [rows]="facts(x)" />
        @if (x.nocs?.length) { <h3>{{ te() ? 'విభాగాల అనుమతులు' : 'What the departments said' }}</h3><ul class="uch-nocs">@for (n of x.nocs; track n.code) { <li><b>{{ n.name }}</b><pj-tag [tone]="n.state === 'GIVEN' ? 'done' : n.state === 'REFUSED' ? 'problem' : 'pending'">{{ n.stateText }}</pj-tag>@if (n.note) { <small>{{ n.note }}</small> }</li> }</ul> }
        @if (x.geometry) { <pj-shape-map [shape]="x.geometry" [label]="k.title(x, te())" [te]="te()" /> }
        @if (conditions(x).length) { <h3>{{ te() ? 'షరతులు' : 'Conditions' }}</h3><ul class="uch-dots">@for (c of conditions(x); track $index) { <li>{{ c }}</li> }</ul> }
        @if (x.history?.length) { <h3>{{ te() ? 'ఏం జరిగింది' : 'What happened' }}</h3><app-uch-history [rows]="x.history" [lang]="te() ? 'te' : 'en'" /> }
      }
    </pj-side-panel>
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class UchMineListComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly what = input.required<UchMine>();
  readonly navigate = output<string>();
  readonly changed = output<void>();
  readonly api = inject(UchService);
  private i18n = inject(PtxI18nService);
  private host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  readonly te = computed(() => this.i18n.lang() === 'te');
  readonly kind = computed(() => KINDS[this.what()]);
  readonly list = new PjRegister<Row>((q) => this.api.get<UchPage>(`/mine/${this.what()}`, q), {});
  readonly opened = signal<Row | null>(null);
  readonly asking = signal<Ask | null>(null);
  readonly note = signal<{ ok: boolean; text: string } | null>(null);
  readonly busy = signal(false);
  readonly rupees = rupees;
  readonly policeAsk = policeAsk;
  readonly tools = viewChild.required(UchToolsComponent);

  ngOnInit(): void {
    this.list.limit.set(5);
    this.list.load();
  }

  idOf(x: Row): string {
    return this.kind().id(x);
  }

  L(v: [string, string]): string {
    return this.te() ? v[1] : v[0];
  }

  reload(text?: string): void {
    if (text) setTimeout(() => this.show());
    if (text) this.note.set({ ok: true, text });
    this.list.load();
  }

  owes(x: Row): boolean {
    return !!this.kind().refType && (num(x.due) || 0) > 0 && !['REFUSED', 'CANCELLED', 'REMOVED'].includes(x.state) && (x.state !== 'ASKED' || this.what() === 'pickups');
  }

  police(x: Row): boolean {
    return this.what() === 'bookings' && x.needsPolice && !x.policeNo && x.state === 'ASKED';
  }

  tag(x: Row) {
    const state = this.what() === 'pickups' && x.state === 'ASKED' ? 'TO_PAY' : x.state;
    const text = this.te() ? STATE_TE[state] || x.stateText : x.stateText || { IN: x.overstayed ? 'Over its time' : 'Inside', OUT: 'Left' }[state as string] || state;
    return stateTag(state, text, !!x.overstayed);
  }

  facts(x: Row): PjSummaryRow[] {
    const te = this.te(), T = (en: string, t: string) => (te ? t : en), lang = te ? 'te' : 'en';
    return [...fact(T('Number', 'సంఖ్య'), this.kind().id(x), true), ...fact(T('State', 'స్థితి'), this.tag(x).text), ...fact(T('When', 'ఎప్పుడు'), x.startsAt && x.endsAt && !x.isPass ? citySpan(x.startsAt, x.endsAt, this.te() ? 'te' : 'en') : x.whenText), ...fact(T('Place', 'స్థలం'), x.spaceName || x.placeName || x.place), ...fact(T('People', 'మంది'), x.guests || x.crowd ? String(x.guests || x.crowd) : ''),
      ...fact(T('Charge', 'రుసుము'), num(x.charge ?? x.fee ?? x.amount) !== null ? rupees(x.charge ?? x.fee ?? x.amount) : ''), ...fact(T('Taken off', 'తగ్గింపు'), num(x.concession) ? rupees(x.concession) : ''), ...fact(T('Cleaning', 'శుభ్రత'), num(x.cleaning) ? rupees(x.cleaning) : ''), ...fact('GST', num(x.gst) ? rupees(x.gst) : ''),
      ...fact(T('Deposit, returned after', 'డిపాజిట్, తర్వాత తిరిగి ఇస్తారు'), num(x.deposit) ? rupees(x.deposit) : ''), ...fact(T('Total', 'మొత్తం'), num(x.total) ? rupees(x.total) : ''), ...fact(T('Decided by', 'నిర్ణయం వచ్చే తేదీ'), x.state === 'ASKED' && x.decideBy ? dateText(x.decideBy, lang) : ''),
      ...fact(T('Pay by', 'చెల్లించాల్సిన సమయం'), ['CONFIRMED'].includes(x.state) && x.payBy ? cityWhen(x.payBy, lang) : ''), ...fact(T('If you cancel today', 'ఈ రోజు రద్దు చేస్తే'), x.refundPercent != null ? T(`${x.refundPercent}% of the charge comes back`, `రుసుములో ${x.refundPercent}% తిరిగి వస్తుంది`) : ''),
      ...fact(T('What the officer wrote', 'అధికారి రాసింది'), x.note), ...fact(T('After the event', 'కార్యక్రమం తర్వాత'), x.inspectionNote), ...fact(T('Damage', 'నష్టం'), num(x.damage) ? rupees(x.damage) : '')];
  }

  conditions(x: Row): string[] {
    return Array.isArray(x.conditions) ? x.conditions : x.conditions ? [x.conditions] : [];
  }

  see(x: Row): void {
    this.api.get(`${this.kind().path}${encodeURIComponent(this.kind().id(x))}`).subscribe({ next: (d) => this.opened.set(d), error: (e) => this.note.set({ ok: false, text: refusalText(e) }) });
  }

  pay(x: Row): void {
    this.navigate.emit(`pay?type=${this.kind().refType}&no=${encodeURIComponent(this.kind().id(x))}`);
  }

  cancel(x: Row): void {
    const c = this.kind().cancel!, id = this.kind().id(x);
    this.asking.set(cancelAsk(`${c.path}${encodeURIComponent(id)}/cancel`, this.te() ? id : `the ${this.kind().one}`, this.L(c.note), this.te()));
  }

  leave(x: Row): void {
    this.busy.set(true);
    this.api.post(`/parking/tickets/${x.ticketNo}/leave`, { idempotencyKey: `leave-${x.ticketNo}` }).subscribe({
      next: (t: any) => { this.busy.set(false); this.reload(t.message); this.changed.emit(); },
      error: (e) => { this.busy.set(false); this.note.set({ ok: false, text: refusalText(e) }); },
    });
  }

  /** The answer is shown on this list, which can be far below the form it came from. */
  private show(): void {
    const top = this.host.getBoundingClientRect().top;
    if (top > 80 && top < innerHeight * 0.6) return;
    this.host.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
  }

  answered(d: { text: string } | null): void {
    this.asking.set(null);
    if (!d) return;
    this.reload(d.text);
    this.changed.emit();
  }
}
