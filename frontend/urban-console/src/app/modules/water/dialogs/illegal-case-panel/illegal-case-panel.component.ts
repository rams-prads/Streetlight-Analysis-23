import { Component, computed, inject, input, output } from '@angular/core';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { dateText, moneyExact } from '../../../../shared/format/pj-format';
import { PjSummaryRow, PjTone, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';

/** A suspected illegal connection, as the API returns it. */
export interface WaterIllegalCase {
  id: string;
  caseNo: string;
  source: string;
  wardId?: string;
  wardNumber?: number;
  wardName?: string;
  address?: string;
  description?: string;
  latitude?: number;
  longitude?: number;
  photoRef?: string;
  status: 'REPORTED' | 'INSPECTED' | 'REGULARISED' | 'DISCONNECTED' | 'CLOSED_NO_ISSUE' | string;
  inspection?: { findings: string; confirmedIllegal: boolean; inspectedBy?: string; inspectedAt?: string } | null;
  penaltyAmount?: number | null;
  regularisedConsumerNo?: string | null;
  closureRemark?: string | null;
  reportedBy?: string;
  createdAt: string;
  closedAt?: string | null;
  timeline?: { action: string; remark?: string; actor: string; at: string }[];
}

/** Where the case stands. */
export function illegalCaseTag(c: Pick<WaterIllegalCase, 'status'>): { tone: PjTone; text: string } {
  switch (c.status) {
    case 'REPORTED': return { tone: 'pending', text: 'To inspect' };
    case 'INSPECTED': return { tone: 'info', text: 'To decide' };
    case 'REGULARISED': return { tone: 'done', text: 'Made legal' };
    case 'DISCONNECTED': return { tone: 'problem', text: 'Cut off' };
    case 'CLOSED_NO_ISSUE': return { tone: 'neutral', text: 'Nothing wrong' };
    default: return { tone: 'neutral', text: c.status };
  }
}

/**
 * Record panel for the illegal connection cases (WB-53; PUROJAS spec 5 and 7.2): where it was seen, what the inspection
 * found and what was decided. The inspection and the decision are recorded in the full case.
 */
@Component({
  selector: 'app-illegal-case-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row()?.address || row()?.caseNo" (closed)="closed.emit()">
      @if (row()) { <pj-tag pjPanelTag [tone]="tag().tone">{{ tag().text }}</pj-tag> }
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="openFull.emit(row()!.caseNo)" [disabled]="!row()">{{ action() }}</button>
      </div>
    </pj-side-panel>
  `,
})
export class IllegalCasePanelComponent {
  readonly row = input<WaterIllegalCase | null>(null);
  readonly open = input<boolean>(false);
  readonly canProcess = input<boolean>(false);
  readonly closed = output<void>();
  readonly openFull = output<string>();
  i18n = inject(WaterI18nService);

  readonly tag = computed(() => illegalCaseTag(this.row() ?? { status: 'REPORTED' }));
  readonly action = computed(() => {
    const s = this.row()?.status;
    if (!this.canProcess()) return 'Open the case';
    return s === 'REPORTED' ? 'Record the inspection' : s === 'INSPECTED' ? 'Decide' : 'Open the case';
  });

  readonly facts = computed<PjSummaryRow[]>(() => {
    const c = this.row();
    if (!c) return [];
    const rows: PjSummaryRow[] = [{ label: 'Case number', value: c.caseNo, mono: true }];
    if (c.wardNumber != null) rows.push({ label: this.i18n.t('ward'), value: c.wardName ? `${c.wardNumber} · ${c.wardName}` : String(c.wardNumber) });
    if (c.description) rows.push({ label: 'What was seen', value: c.description });
    rows.push({ label: 'Reported', value: c.reportedBy ? `${dateText(c.createdAt)}, by ${c.reportedBy}` : dateText(c.createdAt) });
    if (c.inspection) rows.push({ label: 'Inspection', value: `${c.inspection.confirmedIllegal ? 'Illegal' : 'Not illegal'}: ${c.inspection.findings}` });
    if (c.regularisedConsumerNo) rows.push({ label: 'New consumer number', value: c.regularisedConsumerNo, mono: true });
    if (c.penaltyAmount != null) rows.push({ label: 'Penalty', value: moneyExact(c.penaltyAmount) });
    if (c.closureRemark) rows.push({ label: 'Decision note', value: c.closureRemark });
    return rows;
  });
}
