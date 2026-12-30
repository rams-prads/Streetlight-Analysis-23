import { Component, ElementRef, OnDestroy, inject, input, output, signal, viewChild } from '@angular/core';
import { Subject, catchError, debounceTime, of, switchMap } from 'rxjs';
import { InvItem, InvPage } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { qty } from '../inv-utils';

let nextId = 0;

/** Finds an item by its name in either language, or its code; the arrow keys and Enter choose it. A scanner that types the code and Enter works too. */
@Component({
  selector: 'app-inv-pick',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="inv-find" (focusout)="left($event)">
      <app-icon name="ri-search-line" [size]="20"></app-icon>
      <input #box class="pj-input" type="text" autocomplete="off" role="combobox" [placeholder]="placeholder()" [attr.aria-label]="label()" aria-autocomplete="list" [attr.aria-expanded]="shown()" [attr.aria-controls]="id" [attr.aria-activedescendant]="shown() && at() >= 0 ? id + '-' + at() : null"
        (input)="typed($any($event.target).value)" (keydown)="key($event)" (focus)="typed(box.value)" />
      @if (shown()) {
        <ul [id]="id" role="listbox" [attr.aria-label]="label()">
          @for (x of rows(); track x.code; let i = $index) {
            <li [id]="id + '-' + i" role="option" [attr.aria-selected]="at() === i" [class.on]="at() === i" (pointerdown)="$event.preventDefault()" (click)="choose(x)" (pointerenter)="at.set(i)">
              <span><b>{{ x.name }}</b><small>{{ x.code }}@if (x.nameTe) {, <span lang="te">{{ x.nameTe }}</span>}</small></span><span [class.bad]="x.free <= 0">{{ x.free > 0 ? n(x.free, x.unit) + ' free' : 'None left' }}</span></li>
          } @empty { <li class="none" role="option" aria-selected="false" aria-disabled="true">No item matches. Try fewer letters.</li> }
        </ul>
      }
    </div>
  `,
  styles: [`
    .inv-find { position: relative; }
    .inv-find > app-icon { position: absolute; left: var(--pj-space-3); top: 50%; transform: translateY(-50%); color: var(--pj-slate); pointer-events: none; z-index: 1; }
    .pj-input { width: 100%; min-height: 48px; padding-left: calc(var(--pj-space-3) + 28px); }
    ul { position: absolute; z-index: 20; top: calc(100% + var(--pj-space-1)); left: 0; right: 0; max-height: 22rem; overflow-y: auto; margin: 0; padding: var(--pj-space-1); list-style: none; background: var(--pj-surface);
      border: 1px solid var(--pj-line); border-radius: var(--pj-radius-md); box-shadow: var(--pj-shadow-float); }
    li { display: flex; justify-content: space-between; align-items: center; gap: var(--pj-space-3); min-height: var(--pj-touch-min); padding: var(--pj-space-2) var(--pj-space-3); border-radius: var(--pj-radius-sm); cursor: pointer; }
    li > span:first-child { min-width: 0; }
    li > span:last-child:not(:first-child) { flex: none; font-size: var(--pj-text-small); white-space: nowrap; }
    small { display: block; color: var(--pj-slate); }
    .on { background: var(--pj-selected); }
    .none { cursor: default; color: var(--pj-slate); }
    .bad { color: var(--pj-problem-ink); }
  `],
})
export class InvPickComponent implements OnDestroy {
  readonly label = input('Find an item');
  readonly placeholder = input('Name or code, such as pipe or PIPE110');
  /** Codes already chosen, left out of the list. */
  readonly without = input<string[]>([]);
  readonly picked = output<InvItem>();
  private api = inject(InvService);
  private box = viewChild.required<ElementRef<HTMLInputElement>>('box');
  readonly id = `inv-pick-${nextId++}`;
  readonly n = qty;
  readonly rows = signal<InvItem[]>([]);
  readonly shown = signal(false);
  readonly at = signal(-1);
  private enter = false;
  private words = new Subject<string>();
  private sub = this.words.pipe(debounceTime(180), switchMap((w) => (w.trim().length < 2 ? of(null) : this.api.get<InvPage<InvItem>>('/items', { search: w.trim(), limit: 8 }).pipe(catchError(() => of(null)))))).subscribe((p) => {
    if (!p) { this.shown.set(false); return; }
    this.rows.set(p.items.filter((x) => !this.without().includes(x.code)));
    this.at.set(this.rows().length ? 0 : -1);
    this.shown.set(true);
    // Enter came before the answer, as it does from a scanner
    if (this.enter && this.rows().length) this.choose(this.rows().find((x) => x.code === this.box().nativeElement.value.trim().toUpperCase()) || this.rows()[0]);
    this.enter = false;
  });

  typed(v: string): void {
    this.enter = false;
    this.words.next(v);
  }

  key(e: KeyboardEvent): void {
    const last = this.rows().length - 1;
    if (e.key === 'Enter') {
      e.preventDefault();
      if (this.shown() && this.at() >= 0) this.choose(this.rows()[this.at()]);
      else if (!this.shown()) this.enter = true;
    } else if (e.key === 'Escape' && this.shown()) { e.stopPropagation(); this.shown.set(false); }
    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); this.at.set(Math.max(0, Math.min(last, this.at() + (e.key === 'ArrowDown' ? 1 : -1)))); }
  }

  choose(x: InvItem): void {
    this.shown.set(false);
    this.box().nativeElement.value = '';
    this.words.next('');
    this.picked.emit(x);
  }

  left(e: FocusEvent): void {
    if (!(e.currentTarget as HTMLElement).contains(e.relatedTarget as Node)) this.shown.set(false);
  }

  focus(): void {
    this.box().nativeElement.focus();
  }

  ngOnDestroy(): void {
    this.sub.unsubscribe();
  }
}
