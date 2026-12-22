import { Component, computed, inject, input, output } from '@angular/core';
import { PtxCase } from '../../../../../core/models/ptx.model';
import { PtxI18nService } from '../../../../../core/services/ptx-i18n.service';
import { dateText, moneyExact } from '../../../../../shared/format/pj-format';
import { PjSummaryRow, PjTone, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../../shared/ui';

/** The status tag of an application. */
export function caseTag(c: Pick<PtxCase, 'status'>): { tone: PjTone; key: string } {
  if (c.status === 'COMPLETED') return { tone: 'done', key: 'COMPLETED' };
  if (c.status === 'REJECTED') return { tone: 'problem', key: 'REJECTED' };
  return { tone: 'pending', key: 'IN_PROGRESS' };
}

/** The step an application is waiting on, or null once it is finished. */
export function currentStep(c: Pick<PtxCase, 'steps'>) {
  return c.steps.find((s) => s.status === 'CURRENT') || null;
}

/** True when the step it waits on is past its time limit (the notice step waits on the owner, so it never counts). */
export function caseOverdue(c: Pick<PtxCase, 'steps'>): boolean {
  const s = currentStep(c);
  return !!s?.dueAt && s.code !== 'NOTICE' && new Date(`${s.dueAt}Z`).getTime() < Date.now();
}

/** How the application came in, in words. */
export function channelText(channel: string): string {
  const words: { [code: string]: string } = { COUNTER: 'at the counter', PORTAL: 'online', ONLINE: 'online', FIELD: 'in the field', CSC: 'at a Meeseva or CSC centre', GRIEVANCE: 'from the grievance desk' };
  return words[channel] || channel.toLowerCase();
}

/**
 * Record panel for the applications register (PUROJAS spec 5 and 7.2): what the application is, who it is for, the step it
 * is waiting on and by when, and the result once decided. The work itself happens in the full application, its main action.
 */
@Component({
  selector: 'app-case-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row()?.applicationNo" (closed)="closed.emit()">
      @if (row()) { <pj-tag pjPanelTag [tone]="tag().tone">{{ i18n.t(tag().key) }}</pj-tag> }
      @if (row(); as c) {
        @if (overdue()) { <p class="ptx-panel-note">The step it is waiting on is past its time limit.</p> }
        @if (c.objectionText && !c.objectionDecision) { <p class="ptx-panel-note">The owner has objected; the objection needs a decision.</p> }
        <pj-summary-list [rows]="facts()" />
      }
      <div pjPanelFoot class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="openFull.emit(row()!.applicationNo)" [disabled]="!row()">Open the application</button>
      </div>
    </pj-side-panel>
  `,
})
export class CasePanelComponent {
  readonly row = input<PtxCase | null>(null);
  readonly open = input<boolean>(false);
  readonly closed = output<void>();
  /** Open the full application, where its steps are acted on. */
  readonly openFull = output<string>();
  i18n = inject(PtxI18nService);

  readonly tag = computed(() => caseTag(this.row() ?? { status: 'IN_PROGRESS' }));
  readonly overdue = computed(() => !!this.row() && this.row()!.status === 'IN_PROGRESS' && caseOverdue(this.row()!));

  readonly facts = computed<PjSummaryRow[]>(() => {
    const c = this.row();
    if (!c) return [];
    const rows: PjSummaryRow[] = [{ label: 'What it is for', value: c.typeLabel }];
    rows.push({ label: 'Property number (UPIN)', value: c.upin || 'A new property, not numbered yet', mono: !!c.upin });
    if (c.applicantName) rows.push({ label: 'Applicant', value: c.mobileMasked ? `${c.applicantName}, ${c.mobileMasked}` : c.applicantName });
    if (c.wardNumber != null) rows.push({ label: this.i18n.t('ward'), value: c.wardName ? `${c.wardNumber} · ${c.wardName}` : String(c.wardNumber) });
    rows.push({ label: 'Filed', value: `${dateText(c.createdAt)}, ${channelText(c.channel)}` });
    const step = currentStep(c);
    if (c.status === 'IN_PROGRESS' && step) {
      rows.push({ label: 'Waiting on', value: step.dueAt ? `${step.label}, by ${dateText(step.dueAt)}` : step.label });
    }
    if (c.proposedAnnualTax != null) rows.push({ label: 'Tax for the year', value: moneyExact(c.proposedAnnualTax) });
    if (c.effectiveFrom) rows.push({ label: 'From', value: dateText(c.effectiveFrom) });
    if (c.objectionUntil && !c.objectionText && c.status === 'IN_PROGRESS') rows.push({ label: 'Objections until', value: dateText(c.objectionUntil) });
    if (c.completedAt) rows.push({ label: c.status === 'REJECTED' ? 'Not approved on' : 'Completed on', value: dateText(c.completedAt) });
    return rows;
  });
}
