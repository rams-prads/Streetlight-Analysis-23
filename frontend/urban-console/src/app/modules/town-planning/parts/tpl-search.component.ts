import { Component, DestroyRef, inject, input, output, signal } from '@angular/core';
import { TplService } from '../../../core/services/tpl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';

export interface TplFound { number: string; text: string; detail: string; kind: 'PROPERTY' | 'SURVEY' | 'PARCEL' }

/** One box that finds a piece of land by property number, survey number, owner's door or address. Arrow keys and Enter work as in any search box. */
@Component({
  selector: 'app-tpl-search',
  standalone: true,
  imports: [IconComponent],
  host: { '(focusout)': 'left($event)' },
  template: `
    <div class="tpl-find">
      <app-icon name="ri-search-line" [size]="20"></app-icon>
      <input class="pj-input" type="search" role="combobox" autocomplete="off" enterkeyhint="search" aria-autocomplete="list" aria-controls="tpl-found" [attr.aria-expanded]="open()" [attr.aria-activedescendant]="at() >= 0 ? 'tpl-found-' + at() : null"
        [attr.aria-label]="te() ? 'స్థలం వెతకండి' : 'Find a plot'" [placeholder]="te() ? 'ఆస్తి సంఖ్య, సర్వే సంఖ్య లేదా చిరునామా' : 'Property number, survey number or address'" [value]="text()" (input)="typed($any($event.target).value)" (keydown)="key($event)" (focus)="open.set(found().length > 0)" />
      @if (open()) {
        <ul id="tpl-found" role="listbox" [attr.aria-label]="te() ? 'దొరికినవి' : 'Found'">
          @for (f of found(); track f.kind + f.number; let i = $index) { <li [id]="'tpl-found-' + i" role="option" [attr.aria-selected]="at() === i" [class.on]="at() === i" (mousedown)="$event.preventDefault()" (click)="take(f)" (mousemove)="at.set(i)"><app-icon [name]="f.kind === 'SURVEY' ? 'ri-landscape-line' : 'ri-home-4-line'" [size]="18"></app-icon><span><b>{{ f.text }}</b><small>{{ f.detail }}</small></span></li> }
          @empty { <li class="none" role="option" aria-disabled="true" aria-selected="false">{{ te() ? 'ఏదీ సరిపోలలేదు. మ్యాప్‌పై నొక్కండి.' : 'Nothing matches. Click the plot on the map instead.' }}</li> }
        </ul>
      }
    </div>
  `,
})
export class TplSearchComponent {
  readonly te = input(false);
  readonly chosen = output<TplFound>();
  private api = inject(TplService);
  readonly text = signal('');
  readonly found = signal<TplFound[]>([]);
  readonly open = signal(false);
  readonly at = signal(-1);
  private timer?: ReturnType<typeof setTimeout>;
  private turn = 0;

  constructor() {
    inject(DestroyRef).onDestroy(() => clearTimeout(this.timer));
  }

  typed(v: string): void {
    this.text.set(v);
    this.at.set(-1);
    clearTimeout(this.timer);
    this.turn++;
    if (v.trim().length < 2) { this.found.set([]); this.open.set(false); return; }
    this.timer = setTimeout(() => this.find(v.trim()), 220);
  }

  private find(search: string, takeFirst = false): void {
    const turn = ++this.turn;
    this.api.get<{ items: TplFound[] }>('/find', { search, limit: 8 }).subscribe({
      next: (r) => {
        if (turn !== this.turn) return;
        this.found.set(r.items);
        if (takeFirst && r.items.length) return this.take(r.items[0]);
        this.open.set(true);
      },
      error: () => undefined,
    });
  }

  key(e: KeyboardEvent): void {
    const n = this.found().length;
    if (e.key === 'Escape') { if (this.open()) e.stopPropagation(); this.open.set(false); }
    else if (e.key === 'ArrowDown' && n) { e.preventDefault(); this.open.set(true); this.at.set((this.at() + 1) % n); }
    else if (e.key === 'ArrowUp' && n) { e.preventDefault(); this.at.set((this.at() - 1 + n) % n); }
    else if (e.key === 'Enter') {
      e.preventDefault();
      clearTimeout(this.timer);
      if (this.at() >= 0 && this.open()) this.take(this.found()[this.at()]);
      else if (this.text().trim().length > 1) this.find(this.text().trim(), true);
    }
  }

  take(f: TplFound): void {
    this.text.set(f.text);
    this.open.set(false);
    this.at.set(-1);
    this.chosen.emit(f);
  }

  left(e: FocusEvent): void {
    if (!(e.currentTarget as HTMLElement).contains(e.relatedTarget as Node)) this.open.set(false);
  }
}
