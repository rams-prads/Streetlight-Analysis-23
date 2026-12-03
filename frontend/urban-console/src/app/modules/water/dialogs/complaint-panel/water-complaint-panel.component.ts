import { Component, computed, inject, input, output } from '@angular/core';
import { WaterComplaint } from '../../../../core/models/water.model';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { dateText } from '../../../../shared/format/pj-format';
import { PjSummaryRow, PjTone, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';

/** The status tag of a complaint; one past its time limit shows as late. */
export function waterComplaintTag(c: Pick<WaterComplaint, 'status' | 'overdue'>): { tone: PjTone; text: string } {
  if (c.status === 'CLOSED') return { tone: 'done', text: 'Closed' };
  if (c.overdue) return { tone: 'problem', text: 'Late' };
  if (c.status === 'IN_PROGRESS') return { tone: 'info', text: 'Being worked on' };
  return { tone: 'pending', text: 'Received' };
}

/** Where a complaint came in. */
export function complaintSourceText(s: string): string {
  return ({ PORTAL: 'online', APP: 'on the app', WHATSAPP: 'on WhatsApp', CALL_CENTRE: 'by phone', FIELD: 'in the field', COUNTER: 'at the counter' } as Record<string, string>)[s]
    || (s || '').toLowerCase();
}

/**
 * Record panel for the complaint register (PUROJAS spec 5 and 7.2): what was reported, where, who has it and by when it
 * must be fixed. Starting, closing with a photo and passing it on happen in the full complaint.
 */
@Component({
  selector: 'app-water-complaint-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row() ? i18n.t(row()!.complaintType) : ''" (closed)="closed.emit()">
      @if (row()) { <pj-tag pjPanelTag [tone]="tag().tone">{{ tag().text }}</pj-tag> }
      @if (row()?.overdue && row()?.status !== 'CLOSED') {
        <p class="ptx-panel-note">Past its time limit{{ row()!.escalationLevel ? ', and moved up to a senior officer' : '' }}.</p>
      }
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="openFull.emit(row()!.complaintNo)" [disabled]="!row()">
          {{ row()?.status === 'CLOSED' || !canWork() ? 'Open the complaint' : 'Work on it' }}</button>
      </div>
    </pj-side-panel>
  `,
})
export class WaterComplaintPanelComponent {
  readonly row = input<WaterComplaint | null>(null);
  readonly open = input<boolean>(false);
  readonly canWork = input<boolean>(false);
  readonly closed = output<void>();
  readonly openFull = output<string>();
  i18n = inject(WaterI18nService);

  readonly tag = computed(() => waterComplaintTag(this.row() ?? { status: 'OPEN', overdue: false }));

  readonly facts = computed<PjSummaryRow[]>(() => {
    const c = this.row();
    if (!c) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Complaint number', value: c.complaintNo, mono: true },
      { label: 'What they said', value: c.description },
    ];
    if (c.consumerNo) rows.push({ label: 'Consumer number', value: c.consumerNo, mono: true });
    if (c.address) rows.push({ label: 'Where', value: c.address });
    if (c.wardNumber != null) rows.push({ label: this.i18n.t('ward'), value: c.wardName ? `${c.wardNumber} · ${c.wardName}` : String(c.wardNumber) });
    rows.push({ label: 'Received', value: `${dateText(c.createdAt)}, ${complaintSourceText(c.source)}` });
    if (c.assignedTo) rows.push({ label: 'With', value: c.assignedTo });
    if (c.status !== 'CLOSED') rows.push({ label: 'To be fixed by', value: dateText(c.slaDueAt) });
    if (c.closedAt) rows.push({ label: 'Closed', value: dateText(c.closedAt) });
    if (c.closingRemark) rows.push({ label: 'What was done', value: c.closingRemark });
    return rows;
  });
}
