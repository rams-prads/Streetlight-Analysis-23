import { Component, Directive, OnInit, computed, inject, input, output, signal, viewChildren } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { UchOptions, UchPage, UchParkPlace, UchSpace } from '../../../core/models/uch.model';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { UchService } from '../../../core/services/uch.service';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { MiniMapComponent, PJ_UI, PjRegister } from '../../../shared/ui';
import { newKey } from '../../water/water-utils';
import { UchCalendarComponent } from '../parts/uch-calendar.component';
import { costText } from '../sections/uch-spaces.component';
import { bookingAsk, committeeAsk, eventAsk, parkAsk, passAsk, pickupAsk } from '../uch-asks';
import { ifAny, num, openText, rupees } from '../uch-utils';
import { UchMineListComponent } from './uch-mine-list.component';

/** What every page a citizen asks from has: the language, one form at a time, and their own lists to bring up to date. */
@Directive()
abstract class CitizenPage {
  readonly o = input.required<UchOptions>();
  readonly navigate = output<string>();
  readonly api = inject(UchService);
  protected i18n = inject(PtxI18nService);
  readonly te = computed(() => this.i18n.lang() === 'te');
  readonly asking = signal<Ask | null>(null);
  readonly lists = viewChildren(UchMineListComponent);

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  answered(d: { text: string; answer: any } | null): void {
    this.asking.set(null);
    if (!d) return;
    this.lists()[0]?.reload(d.text);
    this.lists().slice(1).forEach((l) => l.reload());
    this.after(d.answer);
  }

  protected after(_answer: any): void {
    /* a page with more to bring up to date says so */
  }
}

/** Book a place (UCH-FR-017): choose it, see the free days, then ask for one. */
@Component({
  selector: 'app-uch-book',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, MiniMapComponent, UchCalendarComponent, UchMineListComponent],
  template: `
    @let r = list;
    <pj-filter-bar [searchLabel]="L('Search places', 'స్థలాలు వెతకండి')" [placeholder]="L('Name or area', 'పేరు లేదా ప్రాంతం')" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" />
    <div class="uch-chips" role="group" [attr.aria-label]="L('What for', 'దేనికోసం')"><button type="button" [attr.aria-pressed]="!purpose()" (click)="forWhat('')">{{ L('Anything', 'ఏదైనా') }}</button>@for (p of o().purposes; track p.code) { <button type="button" [attr.aria-pressed]="purpose() === p.code" (click)="forWhat(p.code)">{{ (te() && p.nameTe) || p.name }}</button> }</div>
    @if (r.failed()) { <pj-error-state [heading]="L('We could not load the places', 'స్థలాలు తెరవలేకపోయాం')" (retry)="r.load()" /> }
    @else if (r.loading() && !r.rows().length) { <pj-skeleton shape="block" height="320px" /> }
    @else if (!r.rows().length) { <pj-empty-state icon="ri-community-line" [heading]="L('No place matches', 'ఏ స్థలం దొరకలేదు')" [text]="L('Try another purpose or a shorter word.', 'మరో అవసరం లేదా చిన్న పదం ప్రయత్నించండి.')" /> }
    @else {
      <div class="uch-split book">
        <div class="uch-block"><ul class="uch-pick">@for (s of r.rows(); track s.code) { <li><button type="button" [attr.aria-pressed]="picked()?.code === s.code" (click)="chosen.set(s.code)"><b>{{ s.name }}</b><span>{{ (te() && s.kindTextTe) || s.kindText }}, {{ L('up to', '') }} {{ s.capacity }} {{ L('people', 'మంది వరకు') }}</span><span>{{ from(s) }}</span></button></li> }</ul>
          @if (r.total() > r.limit()) { <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="place" many="places" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" /> }</div>
        @if (picked(); as s) {
          <section class="uch-card uch-place" [attr.aria-label]="s.name">
            <h2>{{ s.name }}</h2><p class="ptx-muted">{{ s.address }}. {{ open(s.opens, s.closes, te()) }}</p>
            @for (k of [s.code]; track k) { <app-uch-calendar [code]="s.code" [name]="s.name" [te]="te()" [bookable]="true" [version]="version()" (book)="ask($event)" /> }
            <div class="pj-cols even">
              <div><h3>{{ L('Prices', 'ధరలు') }}</h3><ul class="uch-lines">@for (p of s.purposes; track p.code) { <li><b>{{ (te() && p.nameTe) || p.name }}</b><span>{{ cost(p, te()) }}</span></li> }@if (any(s.cleaning); as c) { <li><b>{{ L('Cleaning', 'శుభ్రత') }}</b><span>{{ c }}</span></li> }@if (any(s.deposit); as c) { <li><b>{{ L('Deposit, returned', 'డిపాజిట్, తిరిగి ఇస్తారు') }}</b><span>{{ c }}</span></li> }</ul></div>
              @if (s.latitude != null) { <pj-mini-map [lat]="s.latitude" [lng]="s.longitude" [label]="s.name" /> }
            </div>
            @if (s.conditions.length) { <h3>{{ L('Conditions', 'షరతులు') }}</h3><ul class="uch-dots">@for (c of s.conditions; track $index) { <li>{{ c }}</li> }</ul> }
          </section>
        }
      </div>
    }
    <app-uch-mine-list what="bookings" [o]="o()" (navigate)="navigate.emit($event)" (changed)="after()" />
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class UchBookComponent extends CitizenPage implements OnInit {
  readonly list = new PjRegister<UchSpace>((q) => this.api.get<UchPage<UchSpace>>('/spaces', { ...q, purpose: this.purpose() }), {});
  readonly purpose = signal('');
  readonly chosen = signal('');
  readonly picked = computed(() => this.list.rows().find((s) => s.code === this.chosen()) || this.list.rows()[0] || null);
  readonly version = signal(0);
  readonly cost = costText;
  readonly any = ifAny;
  readonly open = openText;

  ngOnInit(): void {
    this.list.load();
  }

  forWhat(code: string): void {
    this.purpose.set(code);
    this.list.reload();
  }

  from(s: UchSpace): string {
    const day = s.purposes.map((p) => num(p.hour) || num(p.day) || 0).filter((n) => n > 0);
    return day.length ? this.L(`From ${rupees(Math.min(...day))}`, `${rupees(Math.min(...day))} నుండి`) : this.L('Free', 'ఉచితం');
  }

  ask(e: { space: UchSpace; day: string }): void {
    this.asking.set(bookingAsk(e.space, this.o(), this.api, this.te(), e.day));
  }

  override after(): void {
    this.version.update((n) => n + 1);
  }
}

/** Use a road (UCH-FR-019): one application goes to every department at once; committees keep their place every year. */
@Component({
  selector: 'app-uch-road',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, UchMineListComponent],
  template: `
    <section class="uch-card uch-lead" aria-labelledby="ro-h">
      <div><h2 id="ro-h">{{ L('One application for every department', 'అన్ని విభాగాలకు ఒకే దరఖాస్తు') }}</h2>
        <p>{{ L('Draw the route or the place, and see the fee and any clash with another event or road work before you send it. We ask the police, traffic and fire services for you.', 'మార్గం లేదా స్థలం గీయండి. పంపే ముందే రుసుము, ఇతర కార్యక్రమాలతో ఘర్షణ కనిపిస్తాయి. పోలీసు, ట్రాఫిక్, అగ్నిమాపక విభాగాలను మేమే అడుగుతాం.') }}</p>
        <p class="ptx-muted">{{ L('Apply at least ' + o().eventLeadDays + ' days before.', 'కనీసం ' + o().eventLeadDays + ' రోజుల ముందు దరఖాస్తు చేయండి.') }}</p></div>
      <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="event()">{{ L('Apply to use a road', 'రహదారి కోసం దరఖాస్తు') }}</button><button type="button" class="pj-btn pj-btn-secondary" (click)="committee()">{{ L('Register a festival committee', 'ఉత్సవ కమిటీ నమోదు') }}</button></div>
    </section>
    <app-uch-mine-list what="permits" [o]="o()" (navigate)="navigate.emit($event)" />
    <app-uch-mine-list what="committees" [o]="o()" (navigate)="navigate.emit($event)" />
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class UchRoadComponent extends CitizenPage {
  event(): void {
    this.asking.set(eventAsk(this.o(), this.api, this.te()));
  }

  committee(): void {
    this.asking.set(committeeAsk(this.o(), this.te()));
  }
}

/** Waste pickups (UCH-FR-010): the price before asking, then the day it is fetched. */
@Component({
  selector: 'app-uch-pickup',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, UchMineListComponent],
  template: `
    <section class="uch-card uch-lead" aria-labelledby="pk-h">
      <div><h2 id="pk-h">{{ L('We fetch what the daily round cannot', 'రోజువారీ సేకరణలో తీసుకోలేనివి మేము తీసుకెళ్తాం') }}</h2>
        <ul class="uch-lines">@for (k of o().pickupKinds; track k.code) { <li><b>{{ (te() && k.nameTe) || k.name }}</b><span>{{ price(k) }}</span></li> }</ul></div>
      <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="ask()">{{ L('Ask for a pickup', 'సేకరణ కోసం అడగండి') }}</button></div>
    </section>
    <app-uch-mine-list what="pickups" [o]="o()" (navigate)="navigate.emit($event)" />
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class UchPickupComponent extends CitizenPage {
  price(k: UchOptions['pickupKinds'][number]): string {
    const each = k.perUnit ? `${rupees(k.perUnit)} ${this.L('for each', 'ఒక్కో')} ${(this.te() && k.unitTe) || k.unit}` : '';
    return [k.base ? rupees(k.base) : '', each].filter(Boolean).join(this.L(' and ', ' + ')) || this.L('Free', 'ఉచితం');
  }

  ask(): void {
    this.asking.set(pickupAsk(this.o(), this.api, this.te()));
  }

  protected override after(answer: any): void {
    if (answer?.pickupNo && num(answer.total)) this.navigate.emit(`pay?type=PICKUP&no=${answer.pickupNo}`);
  }
}

/** Parking (UCH-FR-018): where there is a free bay now, park by phone, passes, and fines on their vehicles. */
@Component({
  selector: 'app-uch-park',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, MiniMapComponent, UchMineListComponent],
  template: `
    @let r = list;
    <app-uch-mine-list what="tickets" [o]="o()" (navigate)="navigate.emit($event)" (changed)="r.load()" />
    <section class="trl-me-sect" aria-labelledby="pk-find"><h2 id="pk-find">{{ L('Find a place to park', 'పార్కింగ్ స్థలం వెతకండి') }}</h2>
      <div class="ptx-register-bar"><pj-filter-bar [searchLabel]="L('Search parking places', 'పార్కింగ్ స్థలాలు వెతకండి')" [placeholder]="L('Name or area', 'పేరు లేదా ప్రాంతం')" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" /><button type="button" class="pj-btn pj-btn-secondary" (click)="nearest()">{{ L('Nearest first', 'దగ్గరివి ముందు') }}</button></div>
      @if (nearNote()) { <p class="ptx-muted" role="status">{{ nearNote() }}</p> }
      @if (r.failed()) { <pj-error-state [heading]="L('We could not load the places', 'స్థలాలు తెరవలేకపోయాం')" (retry)="r.load()" /> }
      @else if (r.loading() && !r.rows().length) { <pj-skeleton shape="block" height="280px" /> }
      @else {
        <div class="uch-split book"><div class="uch-block"><ul class="uch-pick">@for (p of places(); track p.code) { <li><button type="button" [attr.aria-pressed]="picked()?.code === p.code" (click)="chosen.set(p.code)"><b>{{ p.name }}</b><span>{{ (te() && p.kindTextTe) || p.kindText }}@if (far(p); as f) {, {{ f }}}</span><span [class.uch-bad]="full(p)">{{ p.runBy !== 'CITY' ? p.allBays + L(' bays, pay at the gate', ' స్థలాలు, గేటు వద్ద చెల్లించండి') : p.allBays > p.insideAll ? p.allBays - p.insideAll + L(' bays free now', ' ఖాళీలు ఇప్పుడు') : L('Full now', 'ఇప్పుడు నిండింది') }}</span></button></li> } @empty { <li><pj-empty-state icon="ri-parking-line" [heading]="L('No place matches', 'ఏ స్థలం దొరకలేదు')" text="" /></li> }</ul>
            @if (r.total() > r.limit()) { <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="place" many="places" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" /> }</div>
          @if (picked(); as p) {
            <section class="uch-card uch-place" [attr.aria-label]="p.name">
              <h2>{{ p.name }}</h2><p class="ptx-muted">{{ open(p.opens, p.closes, te()) }}. {{ p.runBy === 'CITY' ? L('Run by the city', 'నగరం నడుపుతుంది') : L('Run by a contractor; pay at the gate', 'కాంట్రాక్టర్ నడుపుతున్నారు; గేటు వద్ద చెల్లించండి') }}</p>
              <div class="pj-table-wrap"><table class="pj-table"><caption class="pj-sr-only">{{ L('Free bays and prices', 'ఖాళీలు, ధరలు') }}</caption><thead><tr><th scope="col">{{ L('Vehicle', 'వాహనం') }}</th><th scope="col" class="pj-num">{{ p.runBy === 'CITY' ? L('Free', 'ఖాళీ') : L('Bays', 'స్థలాలు') }}</th><th scope="col" class="pj-num">{{ L('First hour', 'మొదటి గంట') }}</th><th scope="col" class="pj-num">{{ L('Each hour after', 'తర్వాత గంటకు') }}</th><th scope="col" class="pj-num">{{ L('A day', 'రోజుకు') }}</th></tr></thead>
                <tbody>@for (b of p.bays; track b.code) { <tr><td>{{ (te() && b.nameTe) || b.name }}</td><td class="pj-num">{{ p.runBy === 'CITY' ? b.free : b.bays }}</td><td class="pj-num">{{ rupees(b.firstHour) }}</td><td class="pj-num">{{ rupees(b.nextHour) }}</td><td class="pj-num">{{ rupees(b.day) }}</td></tr> }</tbody></table></div>
              @if (p.runBy === 'CITY') { <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" [disabled]="full(p)" (click)="park(p)">{{ L('Park here now', 'ఇప్పుడు ఇక్కడ పార్క్ చేయండి') }}</button><button type="button" class="pj-btn pj-btn-secondary" (click)="pass(p)">{{ L('Ask for a pass', 'పాస్ కోసం అడగండి') }}</button></div> }
              <pj-mini-map [lat]="p.latitude" [lng]="p.longitude" [label]="p.name" />
            </section>
          }</div>
      }
    </section>
    <app-uch-mine-list what="passes" [o]="o()" (navigate)="navigate.emit($event)" />
    <app-uch-mine-list what="parking-fines" [o]="o()" (navigate)="navigate.emit($event)" />
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class UchParkComponent extends CitizenPage implements OnInit {
  readonly list = new PjRegister<UchParkPlace>((q) => this.api.get<UchPage<UchParkPlace>>('/parking/places', q), {});
  readonly chosen = signal(inject(ActivatedRoute).snapshot.queryParamMap.get('place') || '');
  readonly here = signal<GeolocationCoordinates | null>(null);
  readonly nearNote = signal('');
  readonly rupees = rupees;
  readonly open = openText;
  readonly places = computed(() => (this.here() ? [...this.list.rows()].sort((a, b) => this.metres(a) - this.metres(b)) : this.list.rows()));
  readonly picked = computed(() => this.places().find((p) => p.code === this.chosen()) || this.places()[0] || null);

  ngOnInit(): void {
    this.list.limit.set(50);
    this.list.load();
  }

  nearest(): void {
    this.nearNote.set(this.L('Finding where you are…', 'మీరు ఎక్కడ ఉన్నారో చూస్తున్నాం…'));
    if (!navigator.geolocation) return this.nearNote.set(this.L('This device cannot tell where it is.', 'ఈ పరికరం స్థానం చెప్పలేదు.'));
    navigator.geolocation.getCurrentPosition(
      (p) => { this.here.set(p.coords); this.chosen.set(''); this.nearNote.set(''); },
      () => this.nearNote.set(this.L('Allow the location for this page, then try again.', 'ఈ పేజీకి స్థానాన్ని అనుమతించి మళ్లీ ప్రయత్నించండి.')), { timeout: 10000, maximumAge: 60000 },
    );
  }

  /** Only the city's own places are counted as cars come and go. */
  full(p: UchParkPlace): boolean {
    return p.runBy === 'CITY' && p.allBays <= p.insideAll;
  }

  private metres(p: UchParkPlace): number {
    const h = this.here()!, k = Math.PI / 180, x = (p.longitude - h.longitude) * k * Math.cos(((p.latitude + h.latitude) / 2) * k), y = (p.latitude - h.latitude) * k;
    return Math.hypot(x, y) * 6371000;
  }

  far(p: UchParkPlace): string {
    if (!this.here()) return '';
    const m = this.metres(p);
    return m < 950 ? `${Math.round(m / 50) * 50} m` : `${(m / 1000).toFixed(1)} km`;
  }

  park(p: UchParkPlace): void {
    this.asking.set(parkAsk(this.api, p, newKey(), this.te()));
  }

  pass(p: UchParkPlace): void {
    this.asking.set(passAsk(this.o(), this.api, this.te(), p));
  }

  protected override after(answer: any): void {
    this.list.load();
    if (answer?.ticketNo && num(answer.due)) this.navigate.emit(`pay?type=TICKET&no=${answer.ticketNo}`);
  }
}
