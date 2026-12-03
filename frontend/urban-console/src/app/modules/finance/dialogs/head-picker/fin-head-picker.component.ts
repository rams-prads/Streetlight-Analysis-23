import { Component, DestroyRef, OnInit, inject, input, model, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Subject, of } from 'rxjs';
import { catchError, debounceTime, switchMap } from 'rxjs/operators';
import { FinHead } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';

let nextId = 0;

/**
 * Chooses one account by typing part of its name or code. A chart can hold thousands of accounts, so they are searched on the
 * server, never listed in full. Arrows move, Enter chooses, Escape closes.
 */
@Component({
  selector: 'app-fin-head-picker',
  standalone: true,
  host: { class: 'fin-picker' },
  template: `
    <input #field class="pj-input" type="search" role="combobox" autocomplete="off" [id]="inputId()" [attr.aria-label]="label() || null"
      placeholder="Type a name or code" [value]="text()" [attr.aria-expanded]="open()" [attr.aria-controls]="listId" aria-autocomplete="list"
      (input)="typed($any($event.target).value)" (focus)="start()" (blur)="leave()" (keydown)="onKey($event)" />
    @if (open()) {
      <ul class="fin-picker-list" role="listbox" [id]="listId">
        @for (h of hits(); track h.id; let i = $index) {
          <li role="option" [class.active]="i === active()" [attr.aria-selected]="i === active()" (mousedown)="$event.preventDefault()" (click)="choose(h)">
            <span>{{ h.name }}</span><span class="pj-mono">{{ h.code }}</span>
          </li>
        } @empty {
          <li class="fin-picker-none" role="presentation">{{ searching() ? 'Searching…' : 'No account matches.' }}</li>
        }
      </ul>
    }
  `,
})
export class FinHeadPickerComponent implements OnInit {
  readonly head = model<FinHead | null>(null);
  readonly label = input('');
  readonly inputId = input(`fin-picker-${++nextId}`);
  /** Extra query values, e.g. { cashOnly: true }. */
  readonly query = input<{ [key: string]: any }>({});

  private fin = inject(FinService);
  private destroyRef = inject(DestroyRef);
  readonly listId = `fin-picker-list-${++nextId}`;
  readonly open = signal(false);
  readonly hits = signal<FinHead[]>([]);
  readonly active = signal(0);
  readonly searching = signal(false);
  private readonly typedText = signal<string | null>(null);
  private terms$ = new Subject<string>();

  /** What the box shows: what is being typed, else the chosen account. */
  text(): string {
    const t = this.typedText();
    if (t !== null) return t;
    const h = this.head();
    return h ? `${h.code} · ${h.name}` : '';
  }

  ngOnInit(): void {
    this.terms$
      .pipe(
        debounceTime(200),
        switchMap((q) => this.fin.findHeads(q, this.query()).pipe(catchError(() => of([] as FinHead[])))),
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
    if (!value.trim()) this.head.set(null);
    this.search(value);
  }

  private search(value: string): void {
    this.searching.set(true);
    this.terms$.next(value.trim());
  }

  choose(h: FinHead): void {
    this.head.set(h);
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
