import { Component, computed, input, output } from '@angular/core';
import { Petition } from '../../../../../core/models/ptx.model';
import { dateText } from '../../../../../shared/format/pj-format';
import { PjSummaryRow, PjTone, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../../shared/ui';

/** The status tag of a revision petition or appeal. */
export function petitionTag(p: Pick<Petition, 'status'>): { tone: PjTone; text: string } {
  switch (p.status) {
    case 'ALLOWED': return { tone: 'done', text: 'Allowed' };
    case 'PARTLY_ALLOWED': return { tone: 'done', text: 'Allowed in part' };
    case 'REJECTED': return { tone: 'problem', text: 'Rejected' };
    case 'WITHDRAWN': return { tone: 'neutral', text: 'Withdrawn' };
    default: return { tone: 'pending', text: 'Waiting for a decision' };
  }
}

/**
 * Record panel for revision petitions and appeals (PUROJAS spec 5 and 7.2): the grounds in full, who filed it and when, and
 * the decision once made. The decision is recorded in the application it belongs to.
 */
@Component({
  selector: 'app-petition-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row()?.petitionNo" (closed)="closed.emit()">
      @if (row()) { <pj-tag pjPanelTag [tone]="tag().tone">{{ tag().text }}</pj-tag> }
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">
        @if (row()?.applicationNo) {
          <button type="button" class="pj-btn pj-btn-main" (click)="openFull.emit(row()!.applicationNo!)">Open the application</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class PetitionPanelComponent {
  readonly row = input<Petition | null>(null);
  readonly open = input<boolean>(false);
  readonly closed = output<void>();
  readonly openFull = output<string>();

  readonly tag = computed(() => petitionTag(this.row() ?? { status: 'FILED' }));

  readonly facts = computed<PjSummaryRow[]>(() => {
    const p = this.row();
    if (!p) return [];
    const rows: PjSummaryRow[] = [{ label: 'Kind', value: p.levelName }];
    if (p.applicationNo) rows.push({ label: 'Application', value: p.applicationNo, mono: true });
    if (p.upin) rows.push({ label: 'Property number (UPIN)', value: p.upin, mono: true });
    rows.push({ label: 'Grounds', value: p.grounds });
    rows.push({ label: 'Filed', value: `${dateText(p.filedAt)}, by ${p.filedBy}` });
    if (p.decision) rows.push({ label: 'Decision', value: p.decision });
    if (p.orderReference) rows.push({ label: 'Order', value: p.orderReference });
    if (p.decidedAt) rows.push({ label: 'Decided', value: p.decidedBy ? `${dateText(p.decidedAt)}, by ${p.decidedBy}` : dateText(p.decidedAt) });
    if (p.newAssessmentNo) rows.push({ label: 'New assessment', value: p.newAssessmentNo, mono: true });
    return rows;
  });
}
