import { Component, DestroyRef, computed, inject, input, model, output } from '@angular/core';
import { IconComponent } from '../components/icon/icon.component';
import { timeText } from '../format/pj-format';

/** An active filter shown as a removable chip: "Ward 3", "Due only". */
export interface PjFilterChip {
  id: string;
  label: string;
}

/**
 * Search and filter bar (spec section 5): the list's one search field (mandatory on every list, AGENTS.md 3.1/3.2), one
 * "Filters" button showing how many filters are on, the active filters as removable chips, and when the list was updated
 * with a refresh button. The search is live: `search` fires 300ms after the person stops typing, and at once on Enter.
 *
 *   <pj-filter-bar searchLabel="Search properties" placeholder="For example, 1-2-34 or Ravi Kumar"
 *     [(query)]="q" (search)="load()" [filters]="chips()" (filtersClick)="openFilters()" (remove)="drop($event)"
 *     [updatedAt]="loadedAt()" (refresh)="load()" />
 */
@Component({
  selector: 'pj-filter-bar',
  standalone: true,
  imports: [IconComponent],
  host: { class: 'pj-filter-bar', role: 'search' },
  template: `
    <div class="pj-filter-search">
      <app-icon class="pj-filter-search-icon" name="ri-search-line" [size]="20"></app-icon>
      <input class="pj-input" type="search" [attr.aria-label]="searchLabel()" [placeholder]="placeholder()" [value]="query()"
        (input)="typed($any($event.target).value)" (keydown.enter)="now()" autocomplete="off" enterkeyhint="search" />
    </div>

    @if (showFilters()) {
      <button type="button" class="pj-btn pj-btn-secondary" (click)="filtersClick.emit()"
        [attr.aria-label]="filters().length ? 'Filters, ' + filters().length + ' on' : 'Filters'">
        <app-icon name="ri-filter-3-line" [size]="20"></app-icon>
        <span aria-hidden="true">Filters</span>
        @if (filters().length) { <span class="pj-filter-count" aria-hidden="true">{{ filters().length }}</span> }
      </button>
    }

    @if (updatedText()) {
      <span class="pj-filter-updated">
        <span>Updated {{ updatedText() }}</span>
        <button type="button" class="pj-btn pj-btn-tertiary pj-btn-icon" (click)="refresh.emit()" aria-label="Refresh the list" title="Refresh">
          <app-icon name="ri-refresh-line" [size]="20"></app-icon>
        </button>
      </span>
    }

    <ul class="pj-chips" aria-label="Filters on">@for (chip of filters(); track chip.id) {<li>
      <button type="button" class="pj-chip" (click)="remove.emit(chip.id)" [attr.aria-label]="'Remove filter: ' + chip.label">
        {{ chip.label }}<app-icon name="ri-close-line" [size]="16"></app-icon>
      </button>
    </li>}</ul>
  `,
})
export class FilterBarComponent {
  /** Names what is searched, for screen readers: "Search properties". */
  readonly searchLabel = input<string>('Search');
  /** An example of what to type, never a label: "For example, 1-2-34 or Ravi Kumar". */
  readonly placeholder = input<string>('');
  readonly query = model<string>('');
  readonly filters = input<PjFilterChip[]>([]);
  readonly showFilters = input<boolean>(true);
  /** When the list was last loaded; shows "Updated 4:30 pm" with a refresh button. */
  readonly updatedAt = input<Date | string | number | null>(null);

  /** The search text, once the person pauses typing (or presses Enter). */
  readonly search = output<string>();
  readonly filtersClick = output<void>();
  /** The id of the chip the person removed. */
  readonly remove = output<string>();
  readonly refresh = output<void>();

  readonly updatedText = computed(() => (this.updatedAt() ? timeText(this.updatedAt()) : ''));

  private timer: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    inject(DestroyRef).onDestroy(() => clearTimeout(this.timer));
  }

  typed(value: string): void {
    this.query.set(value);
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.search.emit(this.query().trim()), 300);
  }

  now(): void {
    clearTimeout(this.timer);
    this.search.emit(this.query().trim());
  }
}
