import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinAccess, FinPeriod, FinYear } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { ErrorStateComponent, FieldComponent, SidePanelComponent, SkeletonComponent, TagComponent } from '../../../../shared/ui';
import { day, errorText, monthName, todayIso, who } from '../../fin-utils';

/**
 * One financial year in the side panel: its twelve months, which are closed, and closing or reopening one with a reason.
 * Months close in order, and only after they end; the server holds to both.
 */
@Component({
  selector: 'app-fin-year-panel',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, TagComponent, SkeletonComponent, ErrorStateComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="year() ? 'Financial year ' + year()!.code : 'Financial year'" (closed)="closed.emit()">
      @if (failed()) {
        <pj-error-state heading="We could not load the months" (retry)="load()" />
      } @else if (!months().length) {
        <div aria-busy="true"><pj-skeleton shape="block" height="16rem" /></div>
      } @else {
        <div class="fin-panel">
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          <ul class="fin-months">
            @for (m of months(); track m.id) {
              <li>
                <div class="fin-month-row">
                  <span><b>{{ name(m.month) }}</b>
                    @if (m.waitingVouchers) { <span class="fin-note">{{ m.waitingVouchers }} waiting for approval</span> }
                    @else if (m.status === 'CLOSED' && m.changedBy) { <span class="fin-note">Closed by {{ by(m.changedBy) }}@if (m.changedAt) { · {{ date(m.changedAt) }} }</span> }
                  </span>
                  <pj-tag [tone]="m.status === 'CLOSED' ? 'neutral' : 'done'">{{ m.status === 'CLOSED' ? 'Closed' : 'Open' }}</pj-tag>
                  @if (m.status === 'OPEN' && can('period.close') && m.endDate < today) {
                    <button type="button" class="pj-btn pj-btn-tertiary" (click)="ask(m)">Close<span class="pj-sr-only"> {{ name(m.month) }}</span></button>
                  } @else if (m.status === 'CLOSED' && can('period.reopen')) {
                    <button type="button" class="pj-btn pj-btn-tertiary" (click)="ask(m)">Reopen<span class="pj-sr-only"> {{ name(m.month) }}</span></button>
                  }
                </div>
                @if (asking()?.id === m.id) {
                  <form class="fin-ask" (submit)="$event.preventDefault(); act()">
                    <pj-field [label]="m.status === 'OPEN' ? 'Note on closing ' + name(m.month) : 'Why ' + name(m.month) + ' is being reopened'">
                      <input class="pj-input" name="reason" maxlength="500" [(ngModel)]="reason" />
                    </pj-field>
                    <div class="pj-btn-row">
                      <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()">{{ m.status === 'OPEN' ? 'Close the month' : 'Reopen the month' }}</button>
                      <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(null)">Go back</button>
                    </div>
                  </form>
                }
              </li>
            }
          </ul>
        </div>
      }
      <div pjPanelFoot class="fin-foot">
        @if (can('opening.load')) { <button type="button" class="pj-btn pj-btn-main" (click)="opening.emit(year()!)">Load opening balances</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinYearPanelComponent {
  readonly open = input(false);
  readonly year = input<FinYear | null>(null);
  readonly access = input.required<FinAccess>();
  readonly closed = output<void>();
  readonly changed = output<void>();
  readonly opening = output<FinYear>();

  private fin = inject(FinService);
  readonly months = signal<FinPeriod[]>([]);
  readonly failed = signal(false);
  readonly problem = signal('');
  readonly busy = signal(false);
  readonly asking = signal<FinPeriod | null>(null);
  readonly today = todayIso();
  reason = '';

  name = monthName;
  by = who;
  date = day;

  constructor() {
    effect(() => {
      const year = this.year();
      const open = this.open();
      untracked(() => {
        if (!open || !year) return;
        this.months.set([]);
        this.load();
      });
    });
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  load(): void {
    this.failed.set(false);
    this.problem.set('');
    this.asking.set(null);
    this.fin.get<FinPeriod[]>(`/years/${this.year()!.id}/periods`).subscribe({ next: (m) => this.months.set(m), error: () => this.failed.set(true) });
  }

  ask(m: FinPeriod): void {
    this.reason = '';
    this.problem.set('');
    this.asking.set(m);
  }

  act(): void {
    const m = this.asking()!;
    if (this.reason.trim().length < 5) {
      this.problem.set('Give a reason of at least 5 letters.');
      return;
    }
    this.busy.set(true);
    this.fin.post(`/periods/${m.id}/${m.status === 'OPEN' ? 'close' : 'reopen'}`, { reason: this.reason.trim() }).subscribe({
      next: () => {
        this.busy.set(false);
        this.load();
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
