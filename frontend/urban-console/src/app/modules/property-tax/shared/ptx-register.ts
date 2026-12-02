import { Component, computed, input, output, signal } from '@angular/core';
import { Observable } from 'rxjs';
import { Page } from '../../../core/models/ptx.model';
import { PJ_PAGE_SIZES, PjFilterChip } from '../../../shared/ui';

/** A register's filters: each key is a query parameter, '' meaning "any". */
export type RegisterFilters = Record<string, string>;

/**
 * The state of one register (PUROJAS spec 7.2): search, filters shown as removable chips, paging with skip and limit
 * (AGENTS.md 3.2), loading and failure, and the row shown in the record panel. Only the newest request is shown, so a slow
 * answer never replaces a newer one.
 *
 *   readonly list = new PtxRegister<Notice>((q) => this.ptx.get('/notices', q), { type: '', wardId: '' }, {
 *     type: (v) => NOTICE_TYPES[v], wardId: (v) => this.wardLabel(v),
 *   });
 */
export class PtxRegister<T, F extends RegisterFilters = RegisterFilters> {
  readonly search = signal('');
  readonly filters;
  readonly filtersOpen = signal(false);
  readonly rows = signal<T[]>([]);
  readonly total = signal(0);
  readonly skip = signal(0);
  readonly limit = signal<number>(PJ_PAGE_SIZES[1]);
  readonly loading = signal(true);
  readonly failed = signal(false);
  readonly loadedAt = signal<Date | null>(null);
  /** The record panel's row; kept after the panel closes so it does not empty while it slides away. */
  readonly panelRow = signal<T | null>(null);
  readonly panelOpen = signal(false);
  private request = 0;

  /** The filters that are on, as removable chips, in the order the filters are declared. */
  readonly chips = computed<PjFilterChip[]>(() => {
    const f = this.filters();
    return Object.keys(f)
      .filter((k) => f[k] !== '')
      .map((k) => ({ id: k, label: this.labels[k]?.(f[k]) || f[k] }));
  });

  /** True when the search or a filter narrows the list, so an empty list means "nothing matches" rather than "nothing yet". */
  readonly narrowed = computed(() => !!this.search().trim() || this.chips().length > 0);

  constructor(
    private readonly fetch: (query: Record<string, string | number>) => Observable<Page<T>>,
    initial: F,
    private readonly labels: { [K in keyof F]?: (value: string) => string } = {},
  ) {
    this.filters = signal<F>({ ...initial });
  }

  load(): void {
    const id = ++this.request;
    this.loading.set(true);
    this.failed.set(false);
    this.fetch({ search: this.search().trim(), ...this.filters(), skip: this.skip(), limit: this.limit() }).subscribe({
      next: (r) => {
        if (id !== this.request) return;
        this.rows.set(r.items);
        this.total.set(r.total);
        this.loading.set(false);
        this.loadedAt.set(new Date());
      },
      error: () => {
        if (id !== this.request) return;
        this.rows.set([]);
        this.total.set(0);
        this.loading.set(false);
        this.failed.set(true);
      },
    });
  }

  /** Back to the first page and load: after the search or a filter changes. */
  reload(): void {
    this.skip.set(0);
    this.load();
  }

  setFilter(key: keyof F & string, value: string): void {
    this.filters.update((f) => ({ ...f, [key]: value }));
    this.reload();
  }

  /** A chip's remove button: that filter back to "any". */
  remove(key: string): void {
    this.setFilter(key as keyof F & string, '');
  }

  /** Every filter and the search back to "any". */
  clear(): void {
    const f = { ...this.filters() };
    for (const k of Object.keys(f)) (f as RegisterFilters)[k] = '';
    this.filters.set(f);
    this.search.set('');
    this.reload();
  }

  setSkip(skip: number): void {
    this.skip.set(skip);
    this.load();
  }

  setLimit(limit: number): void {
    this.limit.set(limit);
    this.reload();
  }

  open(row: T): void {
    this.panelRow.set(row);
    this.panelOpen.set(true);
  }

  /** Close the record panel first: it sits in the top layer, so a question or older dialog opened over it would be hidden. */
  closePanel(): void {
    this.panelOpen.set(false);
  }
}

/** An outcome that concerns money or a record: it stays on the page until dismissed or replaced, never in a toast (spec 5). */
export interface PtxOutcome {
  tone: 'ok' | 'warn' | 'error';
  text: string;
}

/** Shows a {@link PtxOutcome} above a register, with a Dismiss button. Errors are announced at once; the rest politely. */
@Component({
  selector: 'app-ptx-outcome',
  standalone: true,
  template: `
    @if (outcome(); as o) {
      <div [class]="'ptx-alert ptx-notice ' + o.tone" [attr.role]="o.tone === 'error' ? 'alert' : 'status'">
        <span>{{ o.text }}</span>
        <button type="button" class="pj-btn pj-btn-tertiary" (click)="dismiss.emit()">Dismiss</button>
      </div>
    }
  `,
})
export class PtxOutcomeComponent {
  readonly outcome = input<PtxOutcome | null>(null);
  readonly dismiss = output<void>();
}

/** A ward as people say it: "Ward 12 · Hanamkonda". */
export function wardText(wards: { wardId: string; wardNumber: number; wardName: string }[], wardId: string, word = 'Ward'): string {
  const w = wards.find((x) => x.wardId === wardId);
  return w ? `${word} ${w.wardNumber} · ${w.wardName}` : word;
}
