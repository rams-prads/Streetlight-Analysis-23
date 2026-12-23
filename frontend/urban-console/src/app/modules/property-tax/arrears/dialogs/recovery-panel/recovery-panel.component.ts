import { Component, computed, input, output } from '@angular/core';
import { RecoveryCase } from '../../../../../core/models/ptx.model';
import { dateText, moneyExact } from '../../../../../shared/format/pj-format';
import { PjSummaryRow, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../../shared/ui';

/** A recovery stage code in words: "WARRANT_ISSUED" → "Warrant issued". */
export function stageText(stage: string): string {
  const t = stage.replaceAll('_', ' ').toLowerCase();
  return t.charAt(0).toUpperCase() + t.slice(1);
}

/**
 * Record panel for recovery cases (PUROJAS spec 5 and 7.2): what was owed when the case opened and what is owed now, exact to
 * the paisa, and every stage with its date and remark. Moving to the next stage is the main action; closing is beside it.
 */
@Component({
  selector: 'app-recovery-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row()?.caseNo" (closed)="closed.emit()">
      @if (row()) { <pj-tag pjPanelTag [tone]="row()!.status === 'OPEN' ? 'pending' : 'done'">{{ row()!.status === 'OPEN' ? 'Open' : 'Closed' }}</pj-tag> }
      @if (hint()) { <p class="ptx-panel-note">{{ hint() }}</p> }
      <pj-summary-list [rows]="facts()" />
      @if (row()?.stages?.length) {
        <h3 class="ptx-pay-sub">What has been done</h3>
        <ol class="ptx-history">
          @for (s of row()!.stages; track $index) {
            <li><b>{{ stage(s.stage) }}</b> <span class="ptx-cell-note">{{ date(s.at) }}, {{ s.by }}</span>@if (s.remark) { <span>{{ s.remark }}</span> }</li>
          }
        </ol>
      }
      <div pjPanelFoot class="pj-btn-row">
        @if (canAct() && row()?.status === 'OPEN') {
          @if (blocked()) {
            <button type="button" class="pj-btn pj-btn-main" (click)="showCause.emit(row()!)">{{ row()!.showCauseNo ? 'Open the show-cause notice' : 'Prepare a show-cause notice' }}</button>
          } @else if (row()!.nextStage !== null && !row()!.stayOrderNo) {
            <button type="button" class="pj-btn pj-btn-main" (click)="advance.emit(row()!)">Move to the next stage</button>
          }
          <button type="button" class="pj-btn pj-btn-secondary" (click)="closeCase.emit(row()!)">Close the case</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class RecoveryPanelComponent {
  readonly row = input<RecoveryCase | null>(null);
  readonly open = input<boolean>(false);
  readonly canAct = input<boolean>(false);
  readonly closed = output<void>();
  readonly advance = output<RecoveryCase>();
  readonly closeCase = output<RecoveryCase>();
  /** The next stage needs the owner to be asked for reasons first. */
  readonly showCause = output<RecoveryCase>();
  stage = stageText;
  date = dateText;

  readonly blocked = computed(() => !!this.row()?.needsShowCause && this.row()?.showCauseOutcome !== 'CONFIRMED');

  /** Why the case cannot simply move on, in a sentence. */
  readonly hint = computed(() => {
    const c = this.row();
    if (!c || c.status !== 'OPEN') return '';
    if (c.stayOrderNo) return `Recovery is stayed by order ${c.stayOrderNo}${c.stayUntil ? ` until ${dateText(c.stayUntil)}` : ''}.`;
    if (!this.blocked()) return '';
    const next = stageText(c.nextStage || '').toLowerCase();
    if (!c.showCauseNo) return `Before ${next}, the owner must be asked for reasons and given a chance to be heard.`;
    return c.showCauseOutcome === 'DROPPED' ? `The show-cause notice was dropped, so ${next} cannot go ahead.` : `Waiting for the order on show-cause notice ${c.showCauseNo} before ${next}.`;
  });

  readonly facts = computed<PjSummaryRow[]>(() => {
    const c = this.row();
    if (!c) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Property number (UPIN)', value: c.upin, mono: true },
      { label: 'Ward', value: String(c.wardNumber) },
      { label: 'Stage now', value: stageText(c.stage) },
      { label: 'Owed when opened', value: moneyExact(c.duesAtOpen) },
      { label: 'Owed now', value: moneyExact(c.currentDue) },
      ...(c.disputed ? [{ label: 'Held in a dispute', value: moneyExact(c.disputed) }, { label: 'Can be recovered now', value: moneyExact(c.recoverable) }] : []),
      ...(c.status === 'OPEN' && c.nextStage ? [{ label: 'Next stage', value: stageText(c.nextStage) }] : []),
      { label: 'Opened', value: `${dateText(c.openedAt)}, by ${c.openedBy}` },
    ];
    if (c.closedAt) rows.push({ label: 'Closed', value: dateText(c.closedAt) });
    if (c.closureReason) rows.push({ label: 'Why it was closed', value: c.closureReason });
    return rows;
  });
}
