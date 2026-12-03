import { Component, computed, input, output } from '@angular/core';
import { IconComponent } from '../components/icon/icon.component';
import { plural } from '../format/pj-format';

/** Rows per page offered on every list (AGENTS.md 3.2). */
export const PJ_PAGE_SIZES = [5, 10, 20, 50] as const;

/** What the counter and the page controls show for a list position; skip = (page - 1) * limit (AGENTS.md 3.2). */
export function pageWindow(total: number, skip: number, limit: number) {
  const size = Math.max(1, Math.floor(limit) || 1);
  const count = Math.max(0, Math.floor(total) || 0);
  const pages = Math.max(1, Math.ceil(count / size));
  const page = Math.min(pages, Math.floor(Math.max(0, skip) / size) + 1);
  const from = count === 0 ? 0 : (page - 1) * size + 1;
  const to = Math.min(count, page * size);
  return { page, pages, from, to, total: count, hasPrev: page > 1, hasNext: page < pages };
}

/**
 * Pagination (spec section 5): "Showing 1 to 20 of 25 properties", rows per page 5 / 10 / 20 / 50, previous and next with
 * the page number. It holds no state: give it the total, skip and limit, and it asks for a new skip or limit.
 *
 *   <pj-pagination [total]="total()" [skip]="skip()" [limit]="limit()" one="property" many="properties"
 *     (skipChange)="skip.set($event); load()" (limitChange)="limit.set($event); skip.set(0); load()" />
 */
@Component({
  selector: 'pj-pagination',
  standalone: true,
  imports: [IconComponent],
  host: { class: 'pj-pagination', role: 'navigation', '[attr.aria-label]': "'Pages of ' + many()" },
  template: `
    <span class="pj-pagination-count" aria-live="polite">
      @if (loading()) { Loading {{ many() }}… } @else if (w().total) { Showing {{ w().from }} to {{ w().to }} of {{ totalText() }} } @else { No {{ many() }} to show }
    </span>

    <label class="pj-pagination-size">
      <span>Rows per page</span>
      <select class="pj-input" [value]="limit()" (change)="limitChange.emit(+$any($event.target).value)">
        @for (size of sizes; track size) { <option [value]="size" [selected]="size === limit()">{{ size }}</option> }
      </select>
    </label>

    <div class="pj-pagination-nav">
      <button type="button" class="pj-btn pj-btn-secondary pj-btn-icon" [disabled]="loading() || !w().hasPrev" (click)="go(w().page - 1)"
        aria-label="Previous page" title="Previous page">
        <app-icon name="ri-arrow-left-s-line" [size]="20"></app-icon>
      </button>
      <span class="pj-pagination-page">Page {{ w().page }} of {{ w().pages }}</span>
      <button type="button" class="pj-btn pj-btn-secondary pj-btn-icon" [disabled]="loading() || !w().hasNext" (click)="go(w().page + 1)"
        aria-label="Next page" title="Next page">
        <app-icon name="ri-arrow-right-s-line" [size]="20"></app-icon>
      </button>
    </div>
  `,
})
export class PaginationComponent {
  readonly total = input.required<number>();
  readonly skip = input<number>(0);
  readonly limit = input<number>(20);
  /** The item, singular and plural, so the counter names it: "property" / "properties". */
  readonly one = input<string>('entry');
  readonly many = input<string>('entries');
  /** While the list loads: the counter says "Loading properties…" and the page buttons wait. */
  readonly loading = input<boolean>(false);

  readonly skipChange = output<number>();
  readonly limitChange = output<number>();

  readonly sizes = PJ_PAGE_SIZES;
  readonly w = computed(() => pageWindow(this.total(), this.skip(), this.limit()));
  readonly totalText = computed(() => plural(this.w().total, this.one(), this.many()));

  go(page: number): void {
    const w = this.w();
    if (page < 1 || page > w.pages || page === w.page) return;
    this.skipChange.emit((page - 1) * Math.max(1, this.limit()));
  }
}
