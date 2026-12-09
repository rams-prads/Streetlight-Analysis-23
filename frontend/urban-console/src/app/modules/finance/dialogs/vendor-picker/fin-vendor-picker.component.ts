import { Component, DestroyRef, OnInit, inject, input, model, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Subject, of } from 'rxjs';
import { catchError, debounceTime, map, switchMap } from 'rxjs/operators';
import { FinVendor } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { PjPage } from '../../../../shared/ui';

let nextId = 0;

/** Chooses one payee by typing part of the name, number or PAN. Works like the account picker. */
@Component({
  selector: 'app-fin-vendor-picker',
  standalone: true,
  host: { class: 'fin-picker' },
  template: `
    <input class="pj-input" type="search" role="combobox" autocomplete="off" [attr.aria-label]="label() || null"
      placeholder="Name, number or PAN" [value]="text()" [attr.aria-expanded]="open()" [attr.aria-controls]="listId" aria-autocomplete="list"
      (input)="typed($any($event.target).value)" (focus)="start()" (blur)="leave()" (keydown)="onKey($event)" />
    @if (open()) {
      <ul class="fin-picker-list" role="listbox" [id]="listId">
        @for (v of hits(); track v.id; let i = $index) {
          <li role="option" [class.active]="i === active()" [attr.aria-selected]="i === active()" (mousedown)="$event.preventDefault()" (click)="choose(v)">
            <span>{{ v.name }}</span><span class="pj-mono">{{ v.vendorNo }}</span>
          </li>
        } @empty {
          <li class="fin-picker-none" role="presentation">{{ searching() ? 'Searching…' : 'No verified payee matches.' }}</li>
        }
      </ul>
    }
  `,
})
export class FinVendorPickerComponent implements OnInit {
  readonly vendor = model<FinVendor | null>(null);
  readonly label = input('');
  /** Extra query values, e.g. { kind: 'EMPLOYEE' }. */
  readonly query = input<{ [key: string]: any }>({});

  private fin = inject(FinService);
  private destroyRef = inject(DestroyRef);
  readonly listId = `fin-vendor-list-${++nextId}`;
  readonly open = signal(false);
  readonly hits = signal<FinVendor[]>([]);
  readonly active = signal(0);
  readonly searching = signal(false);
  private readonly typedText = signal<string | null>(null);
  private terms$ = new Subject<string>();

  text(): string {
    const t = this.typedText();
    if (t !== null) return t;
    const v = this.vendor();
    return v ? v.name : '';
  }

  ngOnInit(): void {
    this.terms$
      .pipe(
        debounceTime(200),
        switchMap((search) => this.fin.get<PjPage<FinVendor>>('/vendors', { search, status: 'ACTIVE', limit: 20, ...this.query() })
          .pipe(map((p) => p.items), catchError(() => of([] as FinVendor[])))),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((hits) => {
        this.hits.set(hits);
        this.active.set(0);
        this.searching.set(false);
      });
  }

  start(): void {
    this.open.set(true);
    this.search(this.typedText() ?? '');
  }

  typed(value: string): void {
    this.typedText.set(value);
    this.open.set(true);
    if (!value.trim()) this.vendor.set(null);
    this.search(value);
  }

  private search(value: string): void {
    this.searching.set(true);
    this.terms$.next(value.trim());
  }

  choose(v: FinVendor): void {
    this.vendor.set(v);
    this.typedText.set(null);
    this.open.set(false);
  }

  leave(): void {
    this.open.set(false);
    this.typedText.set(null);
  }

  onKey(e: KeyboardEvent): void {
    const n = this.hits().length;
    if (e.key === 'ArrowDown' && n) {
      e.preventDefault();
      this.open.set(true);
      this.active.set((this.active() + 1) % n);
    } else if (e.key === 'ArrowUp' && n) {
      e.preventDefault();
      this.active.set((this.active() - 1 + n) % n);
    } else if (e.key === 'Enter' && this.open() && n) {
      e.preventDefault();
      this.choose(this.hits()[this.active()]);
    } else if (e.key === 'Escape' && this.open()) {
      e.preventDefault();
      e.stopPropagation();
      this.leave();
    }
  }
}
