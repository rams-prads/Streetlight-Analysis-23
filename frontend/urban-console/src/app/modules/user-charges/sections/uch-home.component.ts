import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { UchMoney, UchOptions } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { dateText, moneyShort, plural } from '../../../shared/format/pj-format';
import { PageHeaderComponent } from '../../../shared/frame/page-header.component';
import { PJ_UI, PjTask } from '../../../shared/ui';
import { ShapeGeometry } from '../../../shared/ui/shape-map.component';
import { UchChartComponent, UchColumn } from '../parts/uch-chart.component';
import { UchCityMapComponent, UchMark, middleOf } from '../parts/uch-city-map.component';
import { can, cityDay, cityWhen, clockText, dayFrom, num, rupees } from '../uch-utils';

interface Queue { page: string; state: string | null; text: string; count: number; late: number }
interface Coming { page: string; no: string; title: string; place: string; startsAt: string; endsAt: string; people: number; latitude: number | null; longitude: number | null; geometry: ShapeGeometry | null }
interface Place { code: string; name: string; wardNumber: number | null; latitude: number; longitude: number; geometry: ShapeGeometry; runBy: string; bays: number; taken: number | null }
export interface UchHome {
  queues: Queue[];
  today: { received: UchMoney; receipts: number };
  month?: { received: UchMoney; billed: UchMoney; bills: number; accounts: number };
  daily?: { day: string; receipts: number; received: UchMoney }[];
  overdue?: { accounts: number; amount: UchMoney; longestDays: number };
  parking?: { places: number; bays: number; taken: number; percent: number | null; received: UchMoney };
  places?: Place[];
  coming?: Coming[];
}

/** The key each list keeps its buttons under, when it is not `state`. */
const GROUP_KEY: Record<string, string> = { rates: 'status', overdue: 'group', leases: 'month', 'day-close': 'status' };
/** The kinds of work, and the pages each holds. A place to check after a booking is work on the street, wherever it is listed. */
const KINDS: { name: string; pages: string[] }[] = [
  { name: 'Requests to decide', pages: ['bookings', 'events', 'committees', 'concessions', 'passes', 'disputes'] },
  { name: 'Money', pages: ['rates', 'changes', 'overdue', 'day-close', 'leases'] },
  { name: 'On the street', pages: ['orders', 'pickups', 'parking-fines', 'bulk', 'differences'] },
];

/** What waits, kind by kind; late first within each. */
export function workOf(queues: Queue[]): { name: string; tasks: PjTask[] }[] {
  const kindOf = (q: Queue) => (q.state === 'CHECK' ? 'On the street' : KINDS.find((k) => k.pages.includes(q.page))?.name || 'On the street');
  return KINDS.map((k) => ({
    name: k.name,
    tasks: queues.map((q, i) => ({ q, i })).filter(({ q }) => kindOf(q) === k.name).sort((a, b) => b.q.late - a.q.late)
      .map(({ q, i }) => ({ id: String(i), label: q.text[0].toUpperCase() + q.text.slice(1), ...(q.late ? { tag: `${q.count}, ${q.late} late`, tone: 'problem' as const } : { count: q.count }) })),
  })).filter((k) => k.tasks.length);
}

export function greeting(hour: number): string {
  return hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
}

/** Staff home (SRS UCH-FR-022): the money, what waits for this person, where things are and what is coming up. Each part shows only to those who may use it. */
@Component({
  selector: 'app-uch-home',
  standalone: true,
  imports: [...PJ_UI, PageHeaderComponent, UchChartComponent, UchCityMapComponent],
  template: `
    <pj-page-header [title]="hello" [hint]="today" tenancy="Level 2 — City / ULB municipal body">
      @for (a of shortcuts(); track a.go; let first = $first) { <button type="button" class="pj-btn" [class.pj-btn-main]="first" [class.pj-btn-secondary]="!first" (click)="navigate.emit(a.go)">{{ a.text }}</button> }
    </pj-page-header>
    @if (failed()) { <pj-error-state heading="We could not load your home page" (retry)="load()" /> }
    @else if (d(); as h) {
      <div class="pj-figures uch-figures">
        <pj-figure label="Received today" [value]="short(h.today.received)" [exact]="rupees(h.today.received)" [context]="plural(h.today.receipts, 'receipt')" />
        @if (h.month; as m) { <pj-figure label="Received this month" [value]="short(m.received)" [exact]="rupees(m.received)" [context]="'Waste bills this month come to ' + short(m.billed)" /> }
        @if (h.overdue; as x) { <pj-figure label="Overdue" [value]="short(x.amount)" [exact]="rupees(x.amount)" [context]="x.accounts ? plural(x.accounts, 'account') + ', the longest by ' + plural(x.longestDays, 'day') : 'Nobody is late'" /> }
      </div>
      <div class="uch-home">
        <div class="uch-side">
          <section class="uch-card" aria-labelledby="uh-wait">
            <h2 id="uh-wait">Needs your attention</h2>
            @for (k of work(); track k.name) { <div class="uch-kind"><h3>{{ k.name }}</h3><pj-task-list [tasks]="k.tasks" (open)="openTask($event)" /></div> }
            @empty { <pj-empty-state icon="ri-checkbox-circle-line" heading="Nothing is waiting for you" text="New work appears here as it comes in." /> }
          </section>
          @if (marks().length) {
            <section class="uch-card" aria-labelledby="uh-map">
              <div class="uch-block-head"><h2 id="uh-map">Around the city</h2>
                @if (h.parking; as p) { <p class="ptx-muted">{{ p.taken }} of {{ p.bays }} bays taken at the city’s own parking places</p> }</div>
              <app-uch-city-map [marks]="marks()" label="Map of parking places, bookings and road events" (go)="navigate.emit($event)" />
              <ul class="uch-key"><li><i class="parking"></i>Parking, bays taken</li><li><i class="full"></i>Parking, nearly full</li>@if (h.coming) { <li><i class="booking"></i>Booking</li><li><i class="event"></i>Road event</li> }</ul>
            </section>
          }
        </div>
        <div class="uch-side">
          @if (h.daily) {
            <section class="uch-card" aria-labelledby="uh-days">
              <div class="uch-block-head"><h2 id="uh-days">Received each day</h2><p class="ptx-muted">Last 30 days, every charge and fine</p></div>
              <app-uch-chart [columns]="days()" [series]="['Received']" about="Money received on each of the last 30 days" [every]="7" height="250px" />
            </section>
          }
          @if (h.coming; as rows) {
            <section class="uch-card" aria-labelledby="uh-next">
              <div class="uch-block-head"><h2 id="uh-next">Coming up</h2><p class="ptx-muted">Next 14 days</p></div>
              @if (rows.length) {
                <ul class="uch-agenda">@for (c of rows; track c.no) { <li><span class="uch-date" aria-hidden="true"><b>{{ dayNo(c.startsAt) }}</b>{{ monthOf(c.startsAt) }}</span><div><button type="button" class="pj-row-link" (click)="navigate.emit(c.page + '?search=' + c.no)">{{ c.title }}</button><small>{{ c.place }}, {{ c.people }} people</small></div><span class="uch-when"><span class="pj-sr-only">{{ date(c.startsAt) }}, </span>{{ times(c) }}</span></li> }</ul>
              } @else { <p class="uch-none">No bookings or road events in the next 14 days.</p> }
            </section>
          }
        </div>
      </div>
    } @else {
      <div class="pj-figures uch-figures" aria-hidden="true">@for (i of [1, 2, 3]; track i) { <pj-skeleton shape="block" height="112px" /> }</div>
      <div class="uch-home" aria-busy="true"><pj-skeleton shape="block" height="420px" /><pj-skeleton shape="block" height="420px" /></div>
    }
  `,
})
export class UchHomeComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly navigate = output<string>();
  private api = inject(UchService);
  readonly d = signal<UchHome | null>(null);
  readonly failed = signal(false);
  readonly rupees = rupees;
  readonly plural = plural;
  readonly short = (v: UchMoney) => moneyShort(num(v));
  readonly date = (v: string) => dateText(cityDay(v));
  readonly hello = greeting(new Date().getHours());
  readonly today = new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  /** At most two, the everyday ones first. */
  readonly shortcuts = computed(() => [
    { text: 'Take a payment', go: 'collect', may: ['payment.collect'] }, { text: 'Raise bills', go: 'bills', may: ['bills.run'] }, { text: 'Book a place', go: 'spaces', may: ['bookings.decide'] },
    { text: 'Open the report', go: 'report', may: ['home.view'] }, { text: 'See the activity', go: 'activity', may: ['activity.view'] },
  ].filter((a) => can(this.o(), ...a.may)).slice(0, can(this.o(), 'bills.run') ? 3 : 2));
  readonly work = computed(() => workOf(this.d()?.queues || []));
  readonly days = computed<UchColumn[]>(() => (this.d()?.daily || []).map((x) => ({ label: x.day === dayFrom(0) ? 'Today' : dateText(x.day).replace(/ \d{4}$/, ''), name: `${dateText(x.day)}, ${plural(x.receipts, 'receipt')}:`, values: [Number(x.received)] })));
  readonly marks = computed<UchMark[]>(() => {
    const h = this.d();
    return [
      ...(h?.places || []).map((p): UchMark => ({
        id: p.code, kind: 'parking', lat: p.latitude, lng: p.longitude, geometry: p.geometry, title: p.name, short: p.taken === null ? undefined : `${p.taken}/${p.bays}`, go: `parking?search=${encodeURIComponent(p.code)}`, full: p.taken !== null && p.taken >= p.bays * 0.9,
        text: p.taken === null ? `${p.bays} bays, run by a contractor` : `${p.taken} of ${p.bays} bays taken`,
      })),
      ...(h?.coming || []).flatMap((c): UchMark[] => {
        const at = c.latitude !== null && c.longitude !== null ? { lat: c.latitude, lng: c.longitude } : middleOf(c.geometry);
        return at ? [{ id: c.no, kind: c.page === 'events' ? 'event' : 'booking', ...at, geometry: c.geometry, title: c.title, text: `${cityWhen(c.startsAt)}, ${c.people} people`, go: `${c.page}?search=${c.no}` }] : [];
      }),
    ];
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<UchHome>('/home').subscribe({ next: (h) => this.d.set(h), error: () => this.failed.set(true) });
  }

  openTask(t: PjTask): void {
    const q = this.d()!.queues[Number(t.id)];
    this.navigate.emit(q.state ? `${q.page}?${GROUP_KEY[q.page] || 'state'}=${q.state}` : q.page);
  }

  dayNo(v: string): string {
    return String(Number(v.slice(8, 10)));
  }

  monthOf(v: string): string {
    return dateText(cityDay(v)).split(' ')[1];
  }

  /** "10 am to 8 pm", or the last day when it runs over several. */
  times(c: Coming): string {
    const at = (v: string) => clockText(Number(v.slice(11, 13)), Number(v.slice(14, 16)));
    return cityDay(c.startsAt) === cityDay(c.endsAt) ? `${at(c.startsAt)} to ${at(c.endsAt)}` : `until ${dateText(cityDay(c.endsAt))}`;
  }
}
