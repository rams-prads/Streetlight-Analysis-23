import { Component, computed, effect, inject, input, output, signal } from '@angular/core';
import { UchSpace } from '../../../core/models/uch.model';
import { UchService } from '../../../core/services/uch.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText, monthText } from '../../../shared/format/pj-format';
import { cityDay, clockText, dayFrom, monthFrom, monthGrid } from '../uch-utils';

interface Day { day: string; n: number; state: 'free' | 'part' | 'full' | 'closed' | 'past' | 'soon'; text: string }

/** One place's month (UCH-FR-017): which days are free, partly taken, taken or closed. A free day can be chosen to book. */
@Component({
  selector: 'app-uch-calendar',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="uch-cal">
      <div class="uch-cal-head">
        <button type="button" class="pj-btn pj-btn-secondary" (click)="step(-1)" [disabled]="month() <= first" [attr.aria-label]="L('Month before', 'ముందు నెల')"><app-icon name="ri-arrow-left-s-line" [size]="20"></app-icon></button>
        <h3 aria-live="polite">{{ monthText(month(), te() ? 'te' : 'en') }}</h3>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="step(1)" [disabled]="month() >= last()" [attr.aria-label]="L('Next month', 'తర్వాతి నెల')"><app-icon name="ri-arrow-right-s-line" [size]="20"></app-icon></button>
      </div>
      <table [attr.aria-busy]="loading()">
        <caption class="pj-sr-only">{{ name() }}</caption>
        <thead><tr>@for (d of names(); track $index) { <th scope="col">{{ d }}</th> }</tr></thead>
        <tbody>@for (w of weeks(); track $index) { <tr>@for (c of w; track $index) { <td>
          @if (c) { <button type="button" [class]="'uch-day ' + c.state" [class.on]="chosen() === c.day" [disabled]="c.state === 'past'" [attr.aria-pressed]="chosen() === c.day" [attr.aria-label]="date(c.day, te() ? 'te' : 'en') + ', ' + c.text" (click)="pick(c)"><b>{{ c.n }}</b><span>{{ c.state === 'past' ? '' : c.text }}</span></button> }
        </td> }</tr> }</tbody>
      </table>
      @if (problem()) { <p class="uch-bad" role="alert">{{ problem() }}</p> }
      @if (chosen()) {
        <div class="uch-cal-day" aria-live="polite"><b>{{ date(chosen(), te() ? 'te' : 'en') }}</b>
          @for (t of onDay(); track $index) { <p>{{ t }}</p> } @empty { <p>{{ L('Nothing is booked.', 'బుకింగ్‌లు లేవు.') }}</p> }
          @if (tooSoon()) { <p>{{ L('Book at least ' + (full()!.leadDays === 1 ? 'a day' : full()!.leadDays + ' days') + ' before.', 'కనీసం ' + full()!.leadDays + ' రోజు ముందు బుక్ చేయండి.') }}</p> }
          @if (canBook()) { <button type="button" class="pj-btn pj-btn-main" (click)="book.emit({ space: full()!, day: chosen() })">{{ L('Book this day', 'ఈ రోజు బుక్ చేయండి') }}</button> }
        </div>
      }
    </div>
  `,
})
export class UchCalendarComponent {
  readonly code = input.required<string>();
  readonly name = input('');
  readonly te = input(false);
  /** Whether a day can be booked from here. */
  readonly bookable = input(false);
  /** Raised by one to read the month again. */
  readonly version = input(0);
  readonly book = output<{ space: UchSpace; day: string }>();
  readonly loaded = output<UchSpace>();
  private api = inject(UchService);
  readonly first = monthFrom(0);
  readonly month = signal(this.first);
  readonly full = signal<UchSpace | null>(null);
  readonly loading = signal(false);
  readonly problem = signal('');
  readonly chosen = signal('');
  readonly date = dateText;
  readonly monthText = monthText;
  readonly last = computed(() => (this.full()?.aheadDays ? `${dayFrom(this.full()!.aheadDays!).slice(0, 7)}-01` : monthFrom(6)));
  readonly names = computed(() => (this.te() ? ['సోమ', 'మంగళ', 'బుధ', 'గురు', 'శుక్ర', 'శని', 'ఆది'] : ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']));
  readonly weeks = computed<(Day | null)[][]>(() => monthGrid(this.month()).map((w) => w.map((d) => (d ? this.dayOf(d) : null))));
  readonly canBook = computed(() => {
    const s = this.full(), d = this.chosen();
    return this.bookable() && !!s && s.isActive && d >= dayFrom(s.leadDays || 0) && d <= dayFrom(s.aheadDays || 180) && !['full', 'closed', 'past', 'soon'].includes(this.dayOf(d).state);
  });

  readonly tooSoon = computed(() => !!this.full() && !!this.chosen() && this.dayOf(this.chosen()).state === 'soon');

  constructor() {
    effect((onCleanup) => {
      this.version();
      this.loading.set(true);
      this.problem.set('');
      const sub = this.api.get<UchSpace>(`/spaces/${encodeURIComponent(this.code())}`, { month: this.month() }).subscribe({
        next: (s) => { this.full.set(s); this.loading.set(false); this.loaded.emit(s); },
        error: () => { this.loading.set(false); this.problem.set(this.L('The calendar could not be read. Try again.', 'క్యాలెండర్ తెరవలేకపోయాం. మళ్లీ ప్రయత్నించండి.')); },
      });
      onCleanup(() => sub.unsubscribe());
    });
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  step(n: number): void {
    const [y, m] = this.month().split('-').map(Number);
    this.month.set(monthFrom(n, new Date(y, m - 1, 1)));
    this.chosen.set('');
  }

  pick(d: Day): void {
    this.chosen.set(d.day);
  }

  private takenOn(day: string) {
    return (this.full()?.taken || []).filter((t) => cityDay(t.startsAt) <= day && cityDay(t.endsAt) >= day);
  }

  private closedOn(day: string) {
    return (this.full()?.closed || []).find((c) => c.fromDate <= day && c.toDate >= day);
  }

  /** The part of the day's opening hours already taken, each hour by the share of the place it uses. */
  private dayOf(day: string): Day {
    const n = Number(day.slice(8)), s = this.full();
    if (day < dayFrom(0)) return { day, n, state: 'past', text: this.L('past', 'గడిచింది') };
    if (this.closedOn(day)) return { day, n, state: 'closed', text: this.L('Closed', 'మూసివేత') };
    const taken = this.takenOn(day);
    if (s && day < dayFrom(s.leadDays || 0)) return { day, n, state: 'soon', text: this.L('Too soon', 'గడువు లేదు') };
    if (!s || !taken.length) return { day, n, state: 'free', text: this.L('Free', 'ఖాళీ') };
    const from = Number(s.opens.slice(0, 2)), to = Math.max(from + 1, Math.ceil(Number(s.closes.slice(0, 2)) + Number(s.closes.slice(3, 5)) / 60));
    const free = Array.from({ length: to - from }, (_, i) => from + i).some((h) => {
      const a = `${day}T${String(h).padStart(2, '0')}:00:00`, b = `${day}T${String(h).padStart(2, '0')}:59:59`;
      return taken.filter((t) => t.startsAt <= b && t.endsAt > a).reduce((sum, t) => sum + t.sharePercent, 0) < 100;
    });
    return free ? { day, n, state: 'part', text: this.L('Part taken', 'కొంత ఖాళీ') } : { day, n, state: 'full', text: this.L('Taken', 'నిండింది') };
  }

  onDay(): string[] {
    const day = this.chosen(), closed = this.closedOn(day), at = (v: string, end: boolean) => (cityDay(v) === day ? clockText(Number(v.slice(11, 13)), Number(v.slice(14, 16))) : end ? this.L('the end of the day', 'రోజు చివర') : this.L('the start of the day', 'రోజు మొదలు'));
    return [...(closed ? [`${this.L('Closed', 'మూసివేత')}: ${closed.reason}`] : []),
      ...this.takenOn(day).map((t) => `${at(t.startsAt, false)} ${this.L('to', 'నుండి')} ${at(t.endsAt, true)}: ${t.title || this.L('taken', 'తీసుకోబడింది')}${t.sharePercent < 100 ? `, ${t.sharePercent}%` : ''}${t.state === 'ASKED' ? this.L(', waiting for a decision', ', నిర్ణయం కోసం వేచి ఉంది') : ''}`)];
  }
}
