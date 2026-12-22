import { Component, computed, inject, input, output } from '@angular/core';
import { Complaint } from '../../../../../core/models/ptx.model';
import { PtxI18nService } from '../../../../../core/services/ptx-i18n.service';
import { dateText } from '../../../../../shared/format/pj-format';
import { PjSummaryRow, PjTone, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../../shared/ui';
import { channelText } from '../case-panel/case-panel.component';

/** The status tag of a complaint. */
export function complaintTag(c: Pick<Complaint, 'status'>): { tone: PjTone; text: string } {
  if (c.status === 'RESOLVED') return { tone: 'done', text: 'Resolved' };
  if (c.status === 'IN_PROGRESS') return { tone: 'info', text: 'Being looked into' };
  return { tone: 'pending', text: 'Received' };
}

/**
 * Record panel for the complaints register (PUROJAS spec 5 and 7.2): what the owner said in full, the reply due date and
 * whether it has moved up, and the resolution once given. Replying and resolving happen in the full complaint.
 */
@Component({
  selector: 'app-complaint-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row()?.complaintNo" (closed)="closed.emit()">
      @if (row()) { <pj-tag pjPanelTag [tone]="tag().tone">{{ tag().text }}</pj-tag> }
      @if (row()?.overdue && row()?.status !== 'RESOLVED') {
        <p class="ptx-panel-note">Past its time limit{{ row()!.escalationLevel ? ', and moved up to a senior officer' : '' }}.</p>
      }
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="openFull.emit(row()!.complaintNo)" [disabled]="!row()">
          {{ row()?.status === 'RESOLVED' ? 'Open the complaint' : 'Reply or resolve' }}</button>
      </div>
    </pj-side-panel>
  `,
})
export class ComplaintPanelComponent {
  readonly row = input<Complaint | null>(null);
  readonly open = input<boolean>(false);
  readonly closed = output<void>();
  readonly openFull = output<string>();
  i18n = inject(PtxI18nService);

  readonly tag = computed(() => complaintTag(this.row() ?? { status: 'OPEN' }));

  readonly facts = computed<PjSummaryRow[]>(() => {
    const c = this.row();
    if (!c) return [];
    const rows: PjSummaryRow[] = [{ label: 'About', value: this.i18n.lang() === 'te' && c.categoryNameTe ? c.categoryNameTe : c.categoryName }];
    rows.push({ label: 'What they said', value: c.description });
    if (c.upin) rows.push({ label: 'Property number (UPIN)', value: c.upin, mono: true });
    if (c.ticketNos?.length) rows.push({ label: c.ticketNos.length > 1 ? 'Grievance numbers' : 'Grievance number', value: c.ticketNos.join(', '), mono: true });
    if (c.refNo) rows.push({ label: 'Their reference', value: c.refNo, mono: true });
    rows.push({ label: 'Received', value: `${dateText(c.createdAt)}, ${channelText(c.channel)}` });
    if (c.status !== 'RESOLVED') rows.push({ label: 'Reply due', value: dateText(c.dueAt) });
    if (c.applicationNo) rows.push({ label: 'Application', value: c.applicationNo, mono: true });
    if (c.resolution) rows.push({ label: 'Resolution', value: c.resolution });
    if (c.resolvedAt) rows.push({ label: 'Resolved', value: c.resolvedBy ? `${dateText(c.resolvedAt)}, by ${c.resolvedBy}` : dateText(c.resolvedAt) });
    return rows;
  });
}
