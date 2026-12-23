import { Component, computed, input, output } from '@angular/core';
import { Notice } from '../../../../../core/models/ptx.model';
import { dateText, moneyExact } from '../../../../../shared/format/pj-format';
import { PjSummaryRow, PjTone, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../../shared/ui';
import { fullAddress } from '../../../ptx-utils';

/** The kinds of notice, in words. */
export const NOTICE_TYPES: { value: Notice['noticeType']; label: string }[] = [
  { value: 'DEMAND', label: 'Demand notice' },
  { value: 'REMINDER', label: 'Reminder' },
  { value: 'RECOVERY', label: 'Recovery notice' },
  { value: 'ASSESSMENT', label: 'Assessment notice' },
  { value: 'SHOW_CAUSE', label: 'Show-cause notice' },
];

export function noticeTypeText(type: string): string {
  return NOTICE_TYPES.find((t) => t.value === type)?.label || type.toLowerCase();
}

/** Whether the notice reached the owner. */
export function serviceTag(n: Pick<Notice, 'serviceStatus'>): { tone: PjTone; text: string } {
  if (n.serviceStatus === 'SERVED') return { tone: 'done', text: 'Served' };
  if (n.serviceStatus === 'NOT_SERVED') return { tone: 'problem', text: 'Could not serve' };
  return { tone: 'pending', text: 'Not yet served' };
}

/**
 * Record panel for the notices register (PUROJAS spec 5 and 7.2): the kind of notice, the amount exact to the paisa, who
 * issued it and whether it was served. Showing the printable notice is the main action; recording its service is beside it.
 */
@Component({
  selector: 'app-notice-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row()?.noticeNo" (closed)="closed.emit()">
      @if (row()) { <pj-tag pjPanelTag [tone]="tag().tone">{{ tag().text }}</pj-tag> }
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="show.emit(row()!.noticeNo)" [disabled]="!row()">Show the notice</button>
        @if (canServe() && row()?.serviceStatus === 'PENDING') {
          <button type="button" class="pj-btn pj-btn-secondary" (click)="serve.emit(row()!)">Record service</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class NoticePanelComponent {
  readonly row = input<Notice | null>(null);
  readonly open = input<boolean>(false);
  readonly canServe = input<boolean>(false);
  readonly closed = output<void>();
  readonly show = output<string>();
  readonly serve = output<Notice>();

  readonly tag = computed(() => serviceTag(this.row() ?? { serviceStatus: 'PENDING' }));

  readonly facts = computed<PjSummaryRow[]>(() => {
    const n = this.row();
    if (!n) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Kind', value: noticeTypeText(n.noticeType) },
      { label: 'Property number (UPIN)', value: n.upin, mono: true },
      { label: 'Address', value: fullAddress(n.doorNo, n.address) },
      ...(n.amount ? [{ label: 'Amount', value: moneyExact(n.amount) }] : []),
      { label: 'Issued', value: `${dateText(n.issuedAt)}, by ${n.issuedBy}` },
    ];
    if (n.servedAt) rows.push({ label: n.serviceStatus === 'SERVED' ? 'Served' : 'Tried', value: n.servedBy ? `${dateText(n.servedAt)}, by ${n.servedBy}` : dateText(n.servedAt) });
    if (n.notServedReason) rows.push({ label: 'Why it was not served', value: n.notServedReason });
    if (n.serviceLatitude != null) rows.push({ label: 'Where it was served', value: 'Location recorded' });
    rows.push({ label: 'Check code', value: n.verificationCode, mono: true });
    return rows;
  });
}
