import { Component, OnDestroy, OnInit, inject, input, model, output, signal } from '@angular/core';
import { Page, PropertySummary } from '../../../core/models/ptx.model';
import { PtxService } from '../../../core/services/ptx.service';
import { fullAddress } from '../ptx-utils';

let nextId = 0;

/**
 * Finds the property a form is about: type a property number, owner, door number or mobile and pick it from the matches.
 * `value` is the property number once one is chosen, and '' while nothing is.
 */
@Component({
  selector: 'app-ptx-find',
  standalone: true,
  host: { class: 'ptx-find' },
  template: `
    <input class="pj-input" type="text" role="combobox" autocomplete="off" [id]="fieldId()" [attr.aria-label]="label()" [attr.aria-expanded]="open()"
      aria-autocomplete="list" [attr.aria-controls]="listId" [attr.aria-activedescendant]="open() && at() >= 0 ? listId + '-' + at() : null"
      placeholder="Property number, owner, door number or mobile" [value]="text()" (input)="type($any($event.target).value)" (keydown)="key($event)" (blur)="leave()" />
    @if (open()) {
      <ul class="ptx-find-list" role="listbox" [id]="listId" aria-label="Properties that match">
        @for (p of found(); track p.upin; let i = $index) {
          <li role="option" [id]="listId + '-' + i" [class.on]="i === at()" [attr.aria-selected]="i === at()" (mousedown)="$event.preventDefault(); pick(p)">
            <b>{{ p.upin }}</b><span>{{ p.ownerNames }} · {{ fullAddress(p.doorNo, p.address) }}</span>
          </li>
        } @empty { <li class="none" role="presentation">{{ failed() ? 'The search did not work. Try again.' : 'No property matches.' }}</li> }
      </ul>
    }
    @if (chosen(); as p) { <span class="ptx-cell-note" role="status">{{ p.ownerNames }} · {{ p.address }} · Ward {{ p.wardNumber }}</span> }
  `,
})
export class PtxFindComponent implements OnInit, OnDestroy {
  readonly fullAddress = fullAddress;
  readonly value = model<string>('');
  readonly fieldId = input('ptx-find');
  readonly label = input('Property');
  /** Only buildings, or only vacant land. */
  readonly only = input<'' | 'BUILT' | 'VACANT_LAND'>('');
  readonly picked = output<PropertySummary | null>();
  private ptx = inject(PtxService);
  readonly listId = `ptx-find-${++nextId}`;
  readonly text = signal('');
  readonly found = signal<PropertySummary[]>([]);
  readonly chosen = signal<PropertySummary | null>(null);
  readonly open = signal(false);
  readonly failed = signal(false);
  readonly at = signal(-1);
  private timer?: ReturnType<typeof setTimeout>;
  private request = 0;

  /** Opened for a property already: show which one. */
  ngOnInit(): void {
    if (!this.value()) return;
    this.text.set(this.value());
    this.search(this.value(), (items) => this.chosen.set(items.find((p) => p.upin === this.value()) || null));
  }

  ngOnDestroy(): void {
    clearTimeout(this.timer);
  }

  type(text: string): void {
    this.text.set(text);
    clearTimeout(this.timer);
    this.request++;
    if (this.value()) {
      this.value.set('');
      this.chosen.set(null);
      this.picked.emit(null);
    }
    if (text.trim().length < 3) {
      this.open.set(false);
      return;
    }
    this.timer = setTimeout(() => this.search(text.trim(), (items) => {
      this.found.set(items);
      this.at.set(items.length ? 0 : -1);
      this.open.set(true);
    }), 250);
  }

  private search(text: string, done: (items: PropertySummary[]) => void): void {
    const id = ++this.request;
    this.failed.set(false);
    this.ptx.get<Page<PropertySummary>>('/properties', { search: text, status: 'ACTIVE', limit: this.only() ? 50 : 8 }).subscribe({
      next: (r) => { if (id === this.request) done(r.items.filter((p) => !this.only() || p.propertyType === this.only()).slice(0, 8)); },
      error: () => { if (id === this.request) { this.failed.set(true); done([]); } },
    });
  }

  pick(p: PropertySummary): void {
    this.text.set(p.upin);
    this.chosen.set(p);
    this.open.set(false);
    this.value.set(p.upin);
    this.picked.emit(p);
  }

  key(e: KeyboardEvent): void {
    if (!this.open()) return;
    const n = this.found().length;
    if (e.key === 'ArrowDown' && n) this.at.set((this.at() + 1) % n);
    else if (e.key === 'ArrowUp' && n) this.at.set((this.at() - 1 + n) % n);
    else if (e.key === 'Enter' && this.at() >= 0) this.pick(this.found()[this.at()]);
    else if (e.key === 'Escape') this.open.set(false);
    else return;
    e.preventDefault();
    e.stopPropagation();
  }

  /** A full number typed or pasted counts without choosing it from the list. */
  leave(): void {
    const exact = this.found().find((p) => p.upin.toLowerCase() === this.text().trim().toLowerCase());
    if (!this.value() && exact) this.pick(exact);
    this.open.set(false);
  }
}
