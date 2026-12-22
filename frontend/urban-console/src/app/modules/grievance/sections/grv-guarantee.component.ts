import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, GrvGuaranteeCase, GrvGuaranteeLaw, GrvGuaranteeService, GrvGuaranteeSummary } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { dayText, plural, whenText } from '../grv-utils';
import { rupees } from '../rti-utils';
import { guaranteeTag } from '../guarantee-utils';
import { GrvGuaranteeDecideComponent } from '../parts/grv-guarantee-decide.component';
import { GrvGuaranteeLawComponent } from '../parts/grv-guarantee-law.component';
import { GrvGuaranteeServiceEditComponent } from '../parts/grv-guarantee-service-edit.component';
import { GrvTicketDrawerComponent } from '../parts/grv-ticket-drawer.component';

/**
 * The state's services guarantee law (SRS GRV-FR-015): the complaints past the law's own time limit with their penalties, and what
 * the law covers. Until the grievance cell names a law nothing is tracked, and the page says so.
 */
@Component({
  selector: 'app-grv-guarantee',
  standalone: true,
  imports: [...PJ_UI, PtxOutcomeComponent, GrvGuaranteeDecideComponent, GrvGuaranteeLawComponent, GrvGuaranteeServiceEditComponent, GrvTicketDrawerComponent],
  templateUrl: './grv-guarantee.component.html',
})
export class GrvGuaranteeComponent implements OnInit {
  @Input() access!: GrvAccess;
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly dayText = dayText;
  readonly plural = plural;
  readonly rupees = rupees;
  readonly tag = guaranteeTag;

  readonly tab = signal<'cases' | 'services'>('cases');
  readonly summary = signal<GrvGuaranteeSummary | null>(null);
  readonly summaryFailed = signal(false);
  readonly notice = signal<PtxOutcome | null>(null);
  /** The complaint opened from a case, and the case being decided. */
  readonly ticket = signal('');
  readonly deciding = signal(false);

  readonly views = [
    { value: 'to_decide', label: 'Penalty to decide' }, { value: 'running', label: 'Complaint still open' }, { value: 'decided', label: 'Decided' },
    { value: 'all', label: 'Any' },
  ];
  readonly cases = new PtxRegister<GrvGuaranteeCase>((q) => this.grv.get<Page<GrvGuaranteeCase>>('/guarantee/cases', { ...q, view: q['view'] || 'all' }), { view: '' },
    { view: (v) => this.views.find((o) => o.value === v)?.label || v });
  readonly services = new PtxRegister<GrvGuaranteeService>((q) => this.grv.get<Page<GrvGuaranteeService>>('/guarantee/services', q), {});

  readonly facts = computed<PjSummaryRow[]>(() => {
    const c = this.cases.panelRow();
    if (!c) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Complaint', value: c.ticketNo, mono: true },
      { label: 'Where', value: c.address || '–' },
      { label: 'With', value: `${c.officerName || 'No one yet'}, ${c.departmentEn}` },
      { label: 'Came in', value: whenText(c.startedAt) },
      { label: 'Limit under the law', value: whenText(c.dueAt) },
      { label: c.finishedAt ? 'Dealt with' : 'Now', value: `${c.finishedAt ? `${whenText(c.finishedAt)}, ` : ''}${plural(c.daysLate, 'day')} late` },
      { label: 'Penalty', value: `${rupees(c.penalty)} (${rupees(c.penaltyPerDay)} a day, at most ${rupees(c.penaltyMax)})` },
    ];
    if (c.decidedAt) {
      rows.push({ label: 'Decision', value: `${c.status === 'IMPOSED' ? `${rupees(c.decidedAmount)} imposed` : 'Waived'} by ${c.decidedByName}, ${dayText(c.decidedAt)}` });
      if (c.reason) rows.push({ label: 'Reason', value: c.reason });
      if (c.orderRef) rows.push({ label: 'Order', value: c.orderRef, mono: true });
    }
    return rows;
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.summaryFailed.set(false);
    this.grv.get<GrvGuaranteeSummary>('/guarantee/summary').subscribe({ next: (s) => this.summary.set(s), error: () => this.summaryFailed.set(true) });
    this.cases.load();
    this.services.load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  openCase(c: GrvGuaranteeCase): void {
    this.deciding.set(false);
    this.cases.open(c);
  }

  openTicket(no: string): void {
    this.cases.closePanel();
    this.ticket.set(no);
  }

  decided(c: GrvGuaranteeCase): void {
    this.cases.closePanel();
    this.deciding.set(false);
    this.notice.set({ tone: 'ok', text: c.status === 'IMPOSED' ? `${c.ticketNo}: penalty of ${rupees(c.decidedAmount)} imposed on ${c.officerName}.` : `${c.ticketNo}: penalty waived.` });
    this.load();
  }

  lawSaved(law: GrvGuaranteeLaw): void {
    this.notice.set({ tone: 'ok', text: law.inForce ? `${law.law} is on. Complaints from ${dayText(law.fromDate)} count.` : 'Saved. No law is in force, so nothing is tracked.' });
    this.load();
  }

  serviceSaved(s: GrvGuaranteeService): void {
    this.services.closePanel();
    this.notice.set({ tone: 'ok', text: s.covered ? `${s.nameEn}: ${plural(s.days!, 'day')} under the law, ${rupees(s.penaltyPerDay)} for each day late.` : `${s.nameEn}: no longer covered. Cases already recorded stay.` });
    this.load();
  }
}
