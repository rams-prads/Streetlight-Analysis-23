import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinMonthView } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent, SkeletonComponent, TagComponent } from '../../../../shared/ui';
import { day, errorText, monthName, who } from '../../fin-utils';
import { FinChecksComponent } from '../../sections/fin-checks.component';

/** One month: what must and should be done, closing it with a note, or reopening it with a reason. */
@Component({
  selector: 'app-fin-month-panel',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, TagComponent, FieldComponent, SkeletonComponent, FinChecksComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="title()" (closed)="closed.emit()">
      @if (view(); as v) { <pj-tag pjPanelTag [tone]="v.status === 'CLOSED' ? 'neutral' : 'done'">{{ v.status === 'CLOSED' ? 'Closed' : 'Open' }}</pj-tag> }
      <div class="fin-panel">
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        @if (view(); as v) {
          @if (v.changedBy) { <p class="fin-note">{{ v.status === 'CLOSED' ? 'Closed' : 'Reopened' }} by {{ who(v.changedBy) }}@if (v.changedAt) { on {{ date(v.changedAt) }} }@if (v.reason) { : {{ v.reason }} }</p> }
          @if (v.status === 'OPEN') { <app-fin-checks [checks]="v.checks" (go)="go.emit($event)" /> }
          @if (v.canClose || v.canReopen) {
            <form class="fin-ask" id="fin-month" (submit)="$event.preventDefault(); act()" novalidate>
              <pj-field [label]="v.canClose ? 'Note on closing the month' : 'Why it is being reopened'"><input class="pj-input" name="reason" maxlength="500" [(ngModel)]="reason" /></pj-field>
            </form>
          }
        } @else if (!problem()) { <pj-skeleton shape="block" height="12rem" /> }
      </div>
      <div pjPanelFoot class="fin-foot">
        @if (view()?.canClose) { <button type="submit" form="fin-month" class="pj-btn pj-btn-main" [disabled]="busy()">Close the month</button> }
        @if (view()?.canReopen) { <button type="submit" form="fin-month" class="pj-btn pj-btn-secondary" [disabled]="busy()">Reopen the month</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close this panel</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinMonthPanelComponent {
  readonly periodId = input('');
  readonly open = input(false);
  readonly closed = output<void>();
  readonly changed = output<void>();
  readonly go = output<string>();

  private fin = inject(FinService);
  readonly view = signal<FinMonthView | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly title = computed(() => (this.view() ? monthName(this.view()!.month) : 'Month'));
  reason = '';
  date = day;
  who = who;

  constructor() {
    effect(() => {
      const id = this.periodId();
      const open = this.open();
      untracked(() => {
        if (!open || !id) return;
        this.view.set(null);
        this.problem.set('');
        this.reason = '';
        this.load();
      });
    });
  }

  private load(): void {
    this.fin.get<FinMonthView>(`/closing/months/${this.periodId()}`).subscribe({ next: (v) => this.view.set(v), error: (e) => this.problem.set(errorText(e)) });
  }

  act(): void {
    const v = this.view();
    if (!v) return;
    if (this.reason.trim().length < 5) {
      this.problem.set('Write a short note first.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post(`/periods/${v.id}/${v.status === 'OPEN' ? 'close' : 'reopen'}`, { reason: this.reason }).subscribe({
      next: () => {
        this.busy.set(false);
        this.reason = '';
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
