import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinMove } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { FieldComponent, PjSummaryRow, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';
import { errorText, moveTag, who } from '../../fin-utils';

/** One re-appropriation: approve or refuse it. */
@Component({
  selector: 'app-fin-move-panel',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, SummaryListComponent, TagComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="move()?.number || 'Move'" (closed)="closed.emit()">
      @if (move(); as m) { <pj-tag pjPanelTag [tone]="tag(m.status).tone">{{ tag(m.status).text }}</pj-tag> }
      @if (move()) {
        <div class="fin-panel">
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          <pj-summary-list [rows]="rows()" />
          @if (refusing()) {
            <form class="fin-ask" id="fin-refuse" (submit)="$event.preventDefault(); decide('reject')" novalidate>
              <pj-field label="Why it is refused"><input class="pj-input" name="reason" maxlength="500" [(ngModel)]="reason" /></pj-field>
            </form>
          }
        </div>
      }
      <div pjPanelFoot class="fin-foot">
        @if (refusing()) {
          <button type="submit" form="fin-refuse" class="pj-btn pj-btn-main" [disabled]="busy()">Refuse</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="refusing.set(false)">Go back</button>
        } @else {
          @if (move()?.canDecide) {
            <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="decide('approve')">Approve</button>
            <button type="button" class="pj-btn pj-btn-secondary" (click)="refusing.set(true)">Refuse</button>
          }
          <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class FinMovePanelComponent {
  readonly move = input<FinMove | null>(null);
  readonly open = input(false);
  readonly closed = output<void>();
  readonly changed = output<void>();

  private fin = inject(FinService);
  readonly refusing = signal(false);
  readonly busy = signal(false);
  readonly problem = signal('');
  reason = '';
  tag = moveTag;

  readonly rows = computed<PjSummaryRow[]>(() => {
    const m = this.move();
    if (!m) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Amount', value: moneyExact(m.amount) }, { label: 'From', value: m.from }, { label: 'To', value: m.to }, { label: 'Fund', value: m.fundCode },
      { label: 'Why', value: m.reason }, { label: 'Asked by', value: who(m.requestedBy) },
    ];
    if (m.decidedBy) rows.push({ label: 'Decided by', value: who(m.decidedBy) });
    if (m.remark) rows.push({ label: 'Remark', value: m.remark });
    return rows;
  });

  constructor() {
    effect(() => {
      this.open();
      this.move();
      untracked(() => {
        this.refusing.set(false);
        this.problem.set('');
        this.reason = '';
      });
    });
  }

  decide(what: 'approve' | 'reject'): void {
    if (what === 'reject' && this.reason.trim().length < 5) {
      this.problem.set('Say why.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post(`/reappropriations/${this.move()!.id}/${what}`, what === 'reject' ? { reason: this.reason } : {}).subscribe({
      next: () => {
        this.busy.set(false);
        this.changed.emit();
        this.closed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
