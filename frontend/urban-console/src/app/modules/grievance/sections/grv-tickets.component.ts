import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvTicket } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxRegister, wardText } from '../../property-tax/shared/ptx-register';
import { channelText, dueText, grvTag, happinessText, plural, priorityText, whenText } from '../grv-utils';
import { REQUEST_TYPES, requestTypeText } from '../kind-utils';
import { GrvTicketDrawerComponent } from '../parts/grv-ticket-drawer.component';

/** The filters each list opens with (the :view of the route). */
const STARTING: { [part: string]: { [k: string]: string } } = {
  open: { view: 'open' },
  mine: { view: 'open', mine: 'true' },
  late: { view: 'late' },
  checks: { audit: 'DUE' },
  all: {},
  unassigned: { status: 'OPEN' },
  repeats: { repeats: 'true' },
  stuck: { view: 'open', handoff: 'NEEDS_NUMBER,RETURNED' },
  vip: { view: 'open', vip: 'true' },
  reopened: { view: 'open', reopened: 'true' },
  rating: { status: 'RESOLVED' },
};

/**
 * The complaint register (PUROJAS spec 7.2): search, filters as chips, paging; a row opens the record panel, the panel opens
 * the full complaint where the work is done. The sidebar's lists (open, mine, late, checks, all) and the home page's links
 * (not given to anyone, repeats, VIP, waiting for the citizen's answer) are this register with different starting filters.
 */
@Component({
  selector: 'app-grv-tickets',
  standalone: true,
  imports: [...PJ_UI, GrvTicketDrawerComponent],
  templateUrl: './grv-tickets.component.html',
})
export class GrvTicketsComponent implements OnInit {
  @Input() access!: GrvAccess;
  @Input() part = 'open';
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly whenText = whenText;
  readonly requestTypes = REQUEST_TYPES;
  readonly channelText = (c: string) => channelText(c, this.i18n.lang());
  readonly tag = (t: GrvTicket) => grvTag(t, this.i18n.lang());
  readonly due = (t: GrvTicket) => dueText(t, this.i18n.lang());
  readonly priorityText = (p: string) => priorityText(p, this.i18n.lang());

  readonly views = [
    { value: 'open', label: 'Still open' },
    { value: 'late', label: 'Past the time limit' },
    { value: 'resolved', label: 'Fixed, waiting for the citizen' },
    { value: 'closed', label: 'Closed' },
    { value: '', label: 'Any' },
  ];

  list!: PtxRegister<GrvTicket>;
  /** The complaint open in the drawer. */
  readonly opened = signal<string>('');

  ngOnInit(): void {
    const start = STARTING[this.part] ?? STARTING['open'];
    this.list = new PtxRegister<GrvTicket>(
      (q) => this.grv.get<Page<GrvTicket>>('/tickets', q),
      { view: '', departmentCode: '', wardId: '', requestType: '', priority: '', channel: '', handoff: '', mine: '', vip: '', repeats: '', reopened: '', audit: '', status: '', ...start },
      {
        view: (v) => this.views.find((o) => o.value === v)?.label || v,
        departmentCode: (v) => this.i18n.name(this.access.departments.find((d) => d.code === v)) || v,
        wardId: (v) => wardText(this.access.wards, v),
        requestType: (v) => requestTypeText(v),
        priority: (v) => `${this.priorityText(v)} priority`,
        channel: (v) => channelText(v),
        handoff: (v) => ({ WITH_MODULE: 'With another module', NEEDS_NUMBER: 'Needs a number', RETURNED: 'Sent back' } as Record<string, string>)[v] || 'To be sent on',
        mine: () => 'Given to me',
        vip: () => 'VIP references',
        repeats: () => 'Possible repeats',
        reopened: () => 'Reopened again and again',
        audit: (v) => (v === 'DUE' ? 'Quality check due' : `Check ${v.toLowerCase()}`),
        status: (v) => (v === 'OPEN' ? 'Not given to anyone' : v === 'RESOLVED' ? 'Waiting for the citizen’s answer' : v.toLowerCase()),
      },
    );
    this.list.load();
  }

  readonly facts = computed<PjSummaryRow[]>(() => {
    const t = this.list?.panelRow();
    if (!t) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Complaint number', value: t.ticketNo, mono: true },
      { label: 'What was reported', value: t.description },
      { label: 'Where', value: [t.address, t.wardNumber != null ? `ward ${t.wardNumber} · ${t.wardName}` : ''].filter(Boolean).join(', ') || '–' },
      { label: 'About', value: [t.subcategoryEn, requestTypeText(t.requestType).toLowerCase()].filter(Boolean).join(', ').replace(/^./, (c) => c.toUpperCase()) },
      { label: 'Department', value: this.i18n.L(t.departmentEn, t.departmentTe) },
      { label: 'Received', value: `${whenText(t.createdAt)}, ${channelText(t.channel).toLowerCase()}` },
      { label: 'With', value: t.assignedToName || 'Not yet given to anyone' },
    ];
    if (t.handoff) rows.push({ label: 'Worked on by', value: t.handoff.ref ? `${t.handoff.moduleName}, ${t.handoff.ref}` : t.handoff.status === 'NEEDS_NUMBER' ? `${t.handoff.moduleName}, once the ${t.handoff.numberName} is added` : `Sent back by ${t.handoff.moduleName}` });
    if (t.assetCode) rows.splice(3, 0, { label: 'Scanned', value: `${t.assetName} (${t.assetCode})` });
    rows.push(t.resolvedAt ? { label: 'Fixed', value: `${whenText(t.resolvedAt)} (${this.due(t).toLowerCase()})` }
      : { label: 'To be fixed by', value: `${whenText(t.slaDueAt)} (${this.due(t).toLowerCase()})` });
    if (t.possibleDuplicateOf) rows.push({ label: 'Looks like', value: t.possibleDuplicateOf, mono: true });
    if (t.reopenCount) rows.push({ label: 'Reopened', value: plural(t.reopenCount, 'time') });
    if (t.happiness) rows.push({ label: 'The citizen is', value: `${happinessText(t.happiness)}${t.feedback ? ` — “${t.feedback}”` : ''}` });
    return rows;
  });

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  open(no: string): void {
    this.list.closePanel();
    this.opened.set(no);
  }
}
