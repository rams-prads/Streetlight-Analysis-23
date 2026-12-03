import { Component, computed, inject, input, output } from '@angular/core';
import { WaterApplication, WorkflowStep } from '../../../../core/models/water.model';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { dateText, moneyExact } from '../../../../shared/format/pj-format';
import { PjSummaryRow, PjTone, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';

/** What each kind of application is, in plain words. */
export const APPLICATION_TYPES: { value: string; label: string }[] = [
  { value: 'NEW_CONNECTION', label: 'New connection' },
  { value: 'OWNER_CHANGE', label: 'Change of owner' },
  { value: 'CATEGORY_CHANGE', label: 'Change of use' },
  { value: 'PIPE_SIZE_CHANGE', label: 'Change of pipe size' },
  { value: 'TEMP_DISCONNECTION', label: 'Disconnect for a while' },
  { value: 'TEMP_RECONNECTION', label: 'Reconnect after a break' },
  { value: 'PERM_DISCONNECTION', label: 'Close the connection' },
];

export function applicationTypeText(code: string): string {
  return APPLICATION_TYPES.find((t) => t.value === code)?.label || code;
}

/** Where the application has got to, as the counter would say it. */
export function applicationTag(a: Pick<WaterApplication, 'status'>): { tone: PjTone; text: string } {
  if (a.status === 'COMPLETED') return { tone: 'done', text: 'Done' };
  if (a.status === 'REJECTED') return { tone: 'problem', text: 'Turned down' };
  if (a.status === 'CANCELLED') return { tone: 'neutral', text: 'Withdrawn' };
  return { tone: 'pending', text: 'In progress' };
}

/** The step the application is waiting on, if any. */
export function currentStep(a: Pick<WaterApplication, 'steps'>): WorkflowStep | undefined {
  return (a.steps || []).find((s) => s.status === 'CURRENT');
}

/** True when the step it is waiting on has run past its time limit. */
export function stepOverdue(a: Pick<WaterApplication, 'steps' | 'status'>): boolean {
  const s = currentStep(a);
  return a.status === 'IN_PROGRESS' && !!s?.dueAt && new Date(s.dueAt).getTime() < Date.now();
}

/**
 * Record panel for the application register (PUROJAS spec 5 and 7.2): who applied, for what, which step it waits on and by
 * when, and what is still to pay. The steps are worked in the full application.
 */
@Component({
  selector: 'app-application-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row()?.applicantName || row()?.applicationNo" (closed)="closed.emit()">
      @if (row()) { <pj-tag pjPanelTag [tone]="tag().tone">{{ tag().text }}</pj-tag> }
      @if (row(); as a) {
        @if (overdue()) {
          <p class="ptx-panel-note">This step is past its time limit{{ a.escalationLevel ? ', and has moved up to a senior officer' : '' }}.</p>
        }
        @if (a.warnings.length) {
          <p class="ptx-panel-note">There may already be a connection at this address. Check before it goes further.</p>
        }
      }
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="openFull.emit(row()!.applicationNo)" [disabled]="!row()">
          {{ row()?.status === 'IN_PROGRESS' ? 'Work on it' : 'Open the application' }}</button>
      </div>
    </pj-side-panel>
  `,
})
export class ApplicationPanelComponent {
  readonly row = input<WaterApplication | null>(null);
  readonly open = input<boolean>(false);
  readonly closed = output<void>();
  readonly openFull = output<string>();
  i18n = inject(WaterI18nService);

  readonly overdue = computed(() => (this.row() ? stepOverdue(this.row()!) : false));
  /** Late shows first, as in the list. */
  readonly tag = computed(() => (this.overdue() ? { tone: 'problem' as const, text: 'Late' } : applicationTag(this.row() ?? { status: 'IN_PROGRESS' })));

  readonly facts = computed<PjSummaryRow[]>(() => {
    const a = this.row();
    if (!a) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Application number', value: a.applicationNo, mono: true },
      { label: 'For', value: applicationTypeText(a.appType) },
    ];
    if (a.consumerNo) rows.push({ label: 'Consumer number', value: a.consumerNo, mono: true });
    if (a.address) rows.push({ label: this.i18n.t('address'), value: a.address });
    if (a.wardNumber != null) rows.push({ label: this.i18n.t('ward'), value: a.wardName ? `${a.wardNumber} · ${a.wardName}` : String(a.wardNumber) });
    if (a.mobileMasked) rows.push({ label: this.i18n.t('mobile'), value: a.mobileMasked, mono: true });
    const step = currentStep(a);
    if (step) rows.push({ label: 'Waiting on', value: step.dueAt ? `${step.label}, by ${dateText(step.dueAt)}` : step.label });
    if (a.estimateTotal != null) {
      const left = Math.max(0, (a.estimateTotal || 0) - (a.amountPaid || 0));
      rows.push({ label: 'Charges', value: left > 0 ? `${moneyExact(a.estimateTotal)}, ${moneyExact(left)} still to pay` : `${moneyExact(a.estimateTotal)}, paid` });
    }
    rows.push({ label: 'Filed', value: `${dateText(a.createdAt)}, ${channelText(a.channel)}` });
    return rows;
  });
}

/** Where an application came in. */
export function channelText(c: string): string {
  return ({ COUNTER: 'at the counter', CSC: 'at a Meeseva or CSC centre', PORTAL: 'online', APP: 'on the app', FIELD: 'in the field' } as Record<string, string>)[c]
    || (c || '').toLowerCase();
}
