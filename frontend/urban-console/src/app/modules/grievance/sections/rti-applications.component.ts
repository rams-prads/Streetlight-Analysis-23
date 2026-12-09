import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { Page } from '../../../core/models/ptx.model';
import { GrvAccess, RtiApplication, RtiSetup } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { PtxRegister } from '../../property-tax/shared/ptx-register';
import { dayText, whenText } from '../grv-utils';
import { decisionText, feeText, rtiChannelText, rtiDueText, rtiTag } from '../rti-utils';
import { RtiDrawerComponent } from '../parts/rti-drawer.component';

/** The list each sidebar entry opens with (the :view of the route). */
const STARTING: { [part: string]: string } = { open: 'open', mine: 'mine', late: 'late', fee_due: 'fee_due', all: '' };

/**
 * The RTI register (GRV-G20..G22) in the PUROJAS register layout: search, filters as chips, paging; a row opens the record
 * panel, the panel opens the full application where the PIO replies. The sidebar's lists are this register with different
 * starting filters.
 */
@Component({
  selector: 'app-rti-applications',
  standalone: true,
  imports: [...PJ_UI, RtiDrawerComponent],
  templateUrl: './rti-applications.component.html',
})
export class RtiApplicationsComponent implements OnInit {
  @Input() access!: GrvAccess;
  @Input() part = 'open';
  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly whenText = whenText;
  readonly dayText = dayText;
  readonly tag = (a: RtiApplication) => rtiTag(a, this.i18n.lang());
  readonly due = (a: RtiApplication) => rtiDueText(a, this.i18n.lang());

  readonly views = [
    { value: 'open', label: 'Still open' },
    { value: 'mine', label: 'Waiting for my reply' },
    { value: 'late', label: 'Past the time limit' },
    { value: 'fee_due', label: 'Waiting for a fee' },
    { value: 'replied', label: 'Answered' },
    { value: 'transferred', label: 'Transferred' },
    { value: '', label: 'Any' },
  ];

  readonly setup = signal<RtiSetup | null>(null);
  list!: PtxRegister<RtiApplication>;
  readonly opened = signal('');

  ngOnInit(): void {
    this.grv.get<RtiSetup>('/rti/setup').subscribe({ next: (s) => this.setup.set(s) });
    this.list = new PtxRegister<RtiApplication>(
      (q) => this.grv.get<Page<RtiApplication>>('/rti/applications', q),
      { view: STARTING[this.part] ?? 'open', unitCode: '' },
      {
        view: (v) => this.views.find((o) => o.value === v)?.label || v,
        unitCode: (v) => this.i18n.name(this.setup()?.units.find((u) => u.code === v)) || v,
      },
    );
    this.list.load();
  }

  readonly facts = computed<PjSummaryRow[]>(() => {
    const a = this.list?.panelRow();
    if (!a) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Application number', value: a.rtiNo, mono: true },
      { label: 'Information asked for', value: a.information },
      { label: 'From', value: `${a.applicantName}, ${rtiChannelText(a.channel).toLowerCase()} on ${dayText(a.createdAt)}` },
      { label: 'Unit and PIO', value: `${this.i18n.L(a.unitEn || '–', a.unitTe)} · ${a.pioName || 'no PIO named'}` },
      { label: 'Fee', value: feeText(a) },
    ];
    rows.push(a.repliedAt ? { label: 'Answered', value: `${dayText(a.repliedAt)}: ${decisionText(a.decision)}` }
      : { label: 'Reply due by', value: a.dueAt ? `${dayText(a.dueAt)} (${this.due(a).toLowerCase()})` : this.due(a) });
    if (a.openAppealNo) rows.push({ label: 'Open appeal', value: a.openAppealNo, mono: true });
    return rows;
  });

  open(no: string): void {
    this.list.closePanel();
    this.opened.set(no);
  }
}
