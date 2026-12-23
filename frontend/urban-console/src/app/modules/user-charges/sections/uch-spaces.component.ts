import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { UchMoney, UchOptions, UchPage, UchSpace } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { Ask, AskDialogComponent, AskField, fact } from '../../../shared/register';
import { MiniMapComponent, PJ_UI, PjRegister, PjSummaryRow } from '../../../shared/ui';
import { UchCalendarComponent } from '../parts/uch-calendar.component';
import { bookingAsk } from '../uch-asks';
import { can, dayFrom, ifAny, num, openText, optionsOf, rupees, wardOptions } from '../uch-utils';

/** What one purpose costs: "₹500 an hour or ₹4,000 a day". */
export function costText(p: { hour: UchMoney; day: UchMoney }, te = false): string {
  const parts = [num(p.hour) ? `${rupees(p.hour)} ${te ? 'గంటకు' : 'an hour'}` : '', num(p.day) ? `${rupees(p.day)} ${te ? 'రోజుకు' : 'a day'}` : ''].filter(Boolean);
  return parts.length ? parts.join(te ? ' లేదా ' : ' or ') : te ? 'ఉచితం' : 'Free';
}

/** Places to book (UCH-FR-017): the list on one side, the chosen place's month, prices and conditions on the other. */
@Component({
  selector: 'app-uch-spaces',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, MiniMapComponent, UchCalendarComponent],
  template: `
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @let r = list;
    <div class="uch-split">
      <section class="uch-block" aria-label="Places">
        <div class="ptx-register-bar"><pj-filter-bar searchLabel="Search places" placeholder="Name or address" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" />
          @if (can(o(), 'spaces.manage')) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(placeAsk())">Add a place</button> }</div>
        @if (r.failed()) { <pj-error-state heading="We could not load the places" (retry)="r.load()" /> }
        @else if (r.loading() && !r.rows().length) { <pj-skeleton shape="block" height="280px" /> }
        @else {
          <ul class="uch-pick">@for (s of r.rows(); track s.code) {
            <li><button type="button" [attr.aria-pressed]="picked()?.code === s.code" (click)="pick(s)"><b>{{ s.name }}</b><span>{{ s.kindText }}, ward {{ s.wardNumber }}</span><span>Up to {{ s.capacity }} people{{ s.isActive ? '' : ', not in use' }}</span></button></li>
          } @empty { <li><pj-empty-state icon="ri-community-line" heading="No places here" text="Add the city’s parks, grounds and halls." /></li> }</ul>
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="place" many="places" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        }
      </section>
      @if (picked(); as s) {
        <section class="uch-card uch-place" [attr.aria-label]="s.name">
          <header class="uch-block-head"><div><h2>{{ s.name }}</h2><p class="ptx-muted">{{ s.address }}</p></div>
            @if (can(o(), 'spaces.manage')) { <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(placeAsk(s))">Change</button><button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(closeAsk(s))">Close for some days</button></div> }</header>
          @for (k of [s.code]; track k) { <app-uch-calendar [code]="s.code" [name]="s.name" [bookable]="true" [version]="version()" (book)="asking.set(book($event))" /> }
          <h3>Prices</h3>
          <pj-summary-list [rows]="prices(s)" />
          @if (s.conditions.length) { <h3>Conditions</h3><ul class="uch-dots">@for (c of s.conditions; track $index) { <li>{{ c }}</li> }</ul> }
          @if (s.latitude != null) { <pj-mini-map [lat]="s.latitude" [lng]="s.longitude" [label]="'Map of ' + s.name" /> }
        </section>
      }
    </div>
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class UchSpacesComponent implements OnInit {
  readonly o = input.required<UchOptions>();
  readonly navigate = output<string>();
  readonly api = inject(UchService);
  readonly list = new PjRegister<UchSpace>((q) => this.api.get<UchPage<UchSpace>>('/spaces', q), {});
  private readonly chosen = signal<string>('');
  /** The place clicked, or the first of the list. */
  readonly picked = computed(() => this.list.rows().find((s) => s.code === this.chosen()) || this.list.rows()[0] || null);
  readonly version = signal(0);
  readonly done = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly can = can;

  ngOnInit(): void {
    this.list.load();
  }

  pick(s: UchSpace): void {
    this.chosen.set(s.code);
  }

  prices(s: UchSpace): PjSummaryRow[] {
    return [...s.purposes.flatMap((p) => fact(p.name, costText(p))), ...fact('A group’s month', ifAny(s.groupMonth)), ...fact('Cleaning', ifAny(s.cleaning)), ...fact('Deposit, returned', ifAny(s.deposit)), ...fact('Open', openText(s.opens, s.closes)), ...fact('Size', s.areaSqm ? `${s.areaSqm} sq m` : '')];
  }

  book(e: { space: UchSpace; day: string }): Ask {
    return bookingAsk(e.space, this.o(), this.api, false, e.day);
  }

  closeAsk(s: UchSpace): Ask {
    return {
      heading: `Close ${s.name} for some days`, intro: 'Nobody can book it on these days. Bookings already made are not changed.', path: `/spaces/${s.code}/closed`, saveText: 'Close it',
      fields: [{ key: 'fromDate', label: 'First day', kind: 'date', min: dayFrom(0), value: dayFrom(1) }, { key: 'toDate', label: 'Last day', kind: 'date', min: dayFrom(0), value: dayFrom(1) }, { key: 'reason', label: 'Why', kind: 'text', min: 3 }],
      rules: (v) => [[v['toDate'] < v['fromDate'], 'toDate', 'Choose the same day or a later one']],
    };
  }

  placeAsk(s?: UchSpace): Ask {
    const o = this.o(), money = (key: string, label: string, value: UchMoney | undefined): AskField => ({ key, label, kind: 'money', min: 0, optional: true, value: num(value) ?? '' });
    return {
      heading: s ? `Change ${s.name}` : 'Add a place', method: 'put', saveText: 'Save the place', path: (v) => `/spaces/${encodeURIComponent(s?.code || String(v['code']).trim().toUpperCase())}`,
      fields: [
        ...(s ? [] : [{ key: 'code', label: 'Short code', kind: 'text', min: 2, hint: 'Capital letters, numbers and dashes, such as PARK-7' } as AskField]), { key: 'name', label: 'Name', kind: 'text', min: 3, value: s?.name || '' }, { key: 'kind', label: 'Kind', kind: 'select', value: s?.kind || '', options: optionsOf(o.spaceKinds) },
        { key: 'wardId', label: 'Ward', kind: 'select', value: s?.wardId || '', options: wardOptions(o) }, { key: 'address', label: 'Address', kind: 'long', min: 5, value: s?.address || '' }, { key: 'at', label: 'On the map', kind: 'shape', shape: 'point', optional: true, value: s?.latitude != null ? [[s.longitude, s.latitude]] : [] },
        { key: 'capacity', label: 'People it holds', kind: 'number', min: 1, value: s?.capacity ?? '' }, { key: 'areaSqm', label: 'Size (sq m)', kind: 'number', min: 1, value: s?.areaSqm ?? '' }, { key: 'opens', label: 'Opens', kind: 'time', value: s?.opens || '06:00' }, { key: 'closes', label: 'Closes', kind: 'time', value: s?.closes || '22:00' },
        ...o.purposes.flatMap((p) => [money(`hour_${p.code}`, `${p.name}: an hour (₹)`, s?.rates[p.code]?.hour), money(`day_${p.code}`, `${p.name}: a day (₹)`, s?.rates[p.code]?.day)]),
        money('groupMonth', 'A group’s month (₹)', s?.groupMonth), money('cleaning', 'Cleaning (₹)', s?.cleaning), money('deposit', 'Deposit (₹)', s?.deposit),
        { key: 'conditions', label: 'Conditions', kind: 'long', optional: true, hint: 'One on each line', value: (s?.conditions || []).join('\n') }, { key: 'isActive', label: 'In use', kind: 'tick', optional: true, value: s ? s.isActive : true },
      ],
      intro: 'A purpose with no price an hour or a day is not allowed here.',
      body: (v) => {
        const rates: Record<string, any> = {};
        for (const p of o.purposes) if (v[`hour_${p.code}`] !== null || v[`day_${p.code}`] !== null) rates[p.code] = { hour: v[`hour_${p.code}`] || 0, day: v[`day_${p.code}`] || 0 };
        const at = v['at']?.coordinates;
        return {
          code: s?.code || String(v['code']).toUpperCase(), name: v['name'], kind: v['kind'], wardId: v['wardId'], address: v['address'], capacity: v['capacity'], areaSqm: v['areaSqm'], opens: v['opens'], closes: v['closes'], rates, deposit: v['deposit'] || 0, cleaning: v['cleaning'] || 0,
          groupMonth: v['groupMonth'] || 0, conditions: String(v['conditions'] || '').split('\n').map((c) => c.trim()).filter(Boolean), isActive: v['isActive'], latitude: at?.[1] ?? null, longitude: at?.[0] ?? null,
        };
      },
    };
  }

  answered(d: { text: string } | null): void {
    this.asking.set(null);
    if (!d) return;
    this.done.set(d.text);
    this.version.update((n) => n + 1);
    this.list.load();
  }
}
