import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { Observable } from 'rxjs';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import {
  EmptyStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SidePanelComponent, SkeletonComponent,
} from '../../../../shared/ui';
import { errorText } from '../../fin-utils';

export interface FinPick {
  heading: string;
  submit: string;
  path: string;
  query?: { [key: string]: any };
  note?: string;
  placeholder: string;
  empty: string;
  title: (row: any) => string;
  sub: (row: any) => string;
  amount: (row: any) => number;
  /** A line of text asked for with the choice, e.g. the project. */
  ask?: string;
  send: (ids: string[], text: string) => Observable<unknown>;
  done: string;
}

/** Choosing several entries already in the books (spending to charge or register, bills to claim) from a searchable list. */
@Component({
  selector: 'app-fin-pick-panel',
  standalone: true,
  imports: [SidePanelComponent, FieldComponent, FilterBarComponent, PaginationComponent, EmptyStateComponent, SkeletonComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="pick()?.heading || ''" (closed)="closed.emit()">
      @if (pick(); as p) {
        <div class="fin-panel">
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          @if (p.note) { <p class="fin-note">{{ p.note }}</p> }
          @if (p.ask) { <pj-field [label]="p.ask"><input class="pj-input" maxlength="300" [value]="text()" (input)="text.set($any($event.target).value)" autocomplete="off" /></pj-field> }
          <pj-filter-bar searchLabel="Search" [placeholder]="p.placeholder" [(query)]="list.search" (search)="list.reload()" [showFilters]="false" [updatedAt]="null" (refresh)="list.load()" />
          @if (list.loading()) { <pj-skeleton shape="block" height="8rem" /> }
          @else {
            <ul class="fin-panel-lines">
              @for (x of list.rows(); track x.id) {
                <li>
                  <div class="fin-pick"><input type="checkbox" [checked]="has(x.id)" (change)="choose(x, $any($event.target).checked)" [attr.aria-label]="'Choose ' + p.title(x)" />
                    <div><b>{{ p.title(x) }}</b><span class="fin-note">{{ p.sub(x) }}</span></div></div>
                  <div class="fin-panel-amount">{{ money(p.amount(x)) }}</div>
                </li>
              } @empty { <li><pj-empty-state icon="ri-inbox-line" [heading]="list.narrowed() ? 'Nothing matches' : p.empty" /></li> }
            </ul>
          }
          <pj-pagination [loading]="list.loading()" [total]="list.total()" [skip]="list.skip()" [limit]="list.limit()" one="entry" many="entries" (skipChange)="list.setSkip($event)" (limitChange)="list.setLimit($event)" />
        </div>
      }
      <div pjPanelFoot class="fin-foot">
        <button type="button" class="pj-btn pj-btn-main" [disabled]="busy() || !chosen().length" (click)="save()">{{ pick()?.submit }}@if (chosen().length) { · {{ money(total()) }} }</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinPickPanelComponent {
  readonly pick = input<FinPick | null>(null);
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<string>();

  private fin = inject(FinService);
  readonly list = new PjRegister<any>((q) => this.fin.get<PjPage<any>>(this.pick()!.path, { ...q, ...(this.pick()!.query || {}) }), {});
  readonly chosen = signal<any[]>([]);
  readonly text = signal('');
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly total = computed(() => Math.round(this.chosen().reduce((s, x) => s + this.pick()!.amount(x), 0) * 100) / 100);
  money = moneyExact;

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open || !this.pick()) return;
        this.chosen.set([]);
        this.text.set('');
        this.problem.set('');
        this.list.search.set('');
        this.list.limit.set(10);
        this.list.reload();
      });
    });
  }

  has(id: string): boolean {
    return this.chosen().some((x) => x.id === id);
  }

  choose(row: any, on: boolean): void {
    this.chosen.update((l) => (on ? [...l, row] : l.filter((x) => x.id !== row.id)));
  }

  save(): void {
    const p = this.pick()!;
    if (p.ask && this.text().trim().length < 3) {
      this.problem.set(`${p.ask}: fill this in.`);
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    p.send(this.chosen().map((x) => x.id), this.text().trim()).subscribe({
      next: () => {
        this.busy.set(false);
        this.saved.emit(p.done);
        this.closed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
