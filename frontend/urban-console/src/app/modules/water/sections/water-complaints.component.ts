import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../core/models/ptx.model';
import { WaterAccess, WaterComplaint } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister, wardText } from '../../property-tax/shared/ptx-register';
import { COMPLAINT_TYPES, WaterComplaintFormComponent } from '../dialogs/complaint-form/water-complaint-form.component';
import { WaterComplaintPanelComponent, complaintSourceText, waterComplaintTag } from '../dialogs/complaint-panel/water-complaint-panel.component';
import { IllegalCaseFormComponent } from '../dialogs/illegal-case-form/illegal-case-form.component';
import { IllegalCasePanelComponent, WaterIllegalCase, illegalCaseTag } from '../dialogs/illegal-case-panel/illegal-case-panel.component';
import { currentPosition, errorText } from '../water-utils';

/**
 * Complaints with time limits, automatic assignment and closing proof (WB-50..WB-52), and suspected illegal connections
 * from report to decision (WB-53). Both are registers in the PUROJAS layout (spec 7.2): a row opens the record panel, the
 * panel opens the full record where the work is done. Outcomes show on the page, never in a toast.
 */
@Component({
  selector: 'app-water-complaints',
  standalone: true,
  imports: [
    FormsModule, IconComponent, FilterBarComponent, FieldComponent, TagComponent, SkeletonRowsComponent, EmptyStateComponent, ErrorStateComponent,
    PaginationComponent, PtxOutcomeComponent, WaterComplaintPanelComponent, WaterComplaintFormComponent, IllegalCasePanelComponent,
    IllegalCaseFormComponent,
  ],
  templateUrl: './water-complaints.component.html',
})
export class WaterComplaintsComponent implements OnInit {
  @Input() access!: WaterAccess;
  /** The part of the screen chosen in the sidebar (the :view of the route). */
  @Input() part = '';
  private water = inject(WaterService);
  i18n = inject(WaterI18nService);

  readonly types = COMPLAINT_TYPES;
  readonly dateText = dateText;
  readonly sourceText = complaintSourceText;
  readonly complaintTag = waterComplaintTag;
  readonly caseTag = illegalCaseTag;
  readonly view = signal<'complaints' | 'illegal'>('complaints');
  readonly notice = signal<PtxOutcome | null>(null);
  readonly adding = signal(false);

  readonly complaintStatuses = [
    { value: 'OPEN,IN_PROGRESS', label: 'Still open' },
    { value: 'CLOSED', label: 'Closed' },
    { value: '', label: 'Any' },
  ];
  readonly caseStatuses = [
    { value: '', label: 'Any' },
    { value: 'REPORTED', label: 'To inspect' },
    { value: 'INSPECTED', label: 'To decide' },
    { value: 'REGULARISED', label: 'Made legal' },
    { value: 'DISCONNECTED', label: 'Cut off' },
    { value: 'CLOSED_NO_ISSUE', label: 'Nothing wrong' },
  ];

  readonly complaints = new PtxRegister(
    (q) => this.water.complaints(q),
    { status: 'OPEN,IN_PROGRESS', type: '', wardId: '', overdue: '', mine: '' },
    {
      status: (v) => this.complaintStatuses.find((o) => o.value === v)?.label || v,
      type: (v) => this.i18n.t(v),
      wardId: (v) => wardText(this.access.wards, v, this.i18n.t('ward')),
      overdue: () => 'Past the time limit',
      mine: () => 'Given to me',
    },
  );

  readonly cases = new PtxRegister(
    (q) => this.water.get<Page<WaterIllegalCase>>('/illegal-cases', q),
    { status: '', wardId: '' },
    {
      status: (v) => this.caseStatuses.find((o) => o.value === v)?.label || v,
      wardId: (v) => wardText(this.access.wards, v, this.i18n.t('ward')),
    },
  );

  /** The full complaint or case, opened from its panel. */
  readonly complaint = signal<WaterComplaint | null>(null);
  readonly kase = signal<WaterIllegalCase | null>(null);
  readonly drawerNotice = signal<PtxOutcome | null>(null);
  readonly busy = signal(false);
  act: any = {};
  inspection: any = {};
  decision: any = {};

  ngOnInit(): void {
    if (this.part === 'illegal') {
      this.view.set('illegal');
      this.cases.load();
    } else {
      this.complaints.load();
    }
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  // ---- adding ---------------------------------------------------------------------------------------------------

  complaintLogged(c: WaterComplaint | null): void {
    this.adding.set(false);
    if (!c) return;
    this.notice.set({ tone: 'ok', text: `Complaint ${c.complaintNo} is logged and given to ${c.assignedTo || 'the ward team'}. It is to be fixed by ${dateText(c.slaDueAt)}.` });
    this.complaints.reload();
  }

  caseReported(c: WaterIllegalCase | null): void {
    this.adding.set(false);
    if (!c) return;
    this.notice.set({ tone: 'ok', text: `Case ${c.caseNo} is opened. The field team will inspect it.` });
    this.cases.reload();
  }

  // ---- shared field work: location and photos ---------------------------------------------------------------------

  async locate(target: any): Promise<void> {
    try {
      const p = await currentPosition();
      target.latitude = p.lat;
      target.longitude = p.lng;
    } catch (e: any) {
      this.drawerNotice.set({ tone: 'warn', text: `The location could not be read: ${e?.message || 'the device did not give one'}.` });
    }
  }

  upload(ev: Event, target: any): void {
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    this.water.upload(file, file.name).subscribe({
      next: (r) => (target.photoRef = r.ref),
      error: (e) => this.drawerNotice.set({ tone: 'error', text: `The photo was not uploaded: ${errorText(e)}` }),
    });
  }

  actionText(action: string): string {
    return (action || '').toLowerCase().replace(/_/g, ' ');
  }

  // ---- a complaint ---------------------------------------------------------------------------------------------

  openComplaint(no: string): void {
    this.complaints.closePanel();
    this.drawerNotice.set(null);
    this.water.get<WaterComplaint>(`/complaints/${encodeURIComponent(no)}`).subscribe({
      next: (d) => {
        this.complaint.set(d);
        this.act = { remark: '', photoRef: '', assignTo: '', tried: false };
      },
      error: (e) => this.notice.set({ tone: 'error', text: `Complaint ${no} could not be opened: ${errorText(e)}` }),
    });
  }

  /** What is missing before this action can be saved, or ''. */
  complaintProblem(kind: 'START' | 'CLOSE' | 'REASSIGN'): string {
    if ((this.act.remark || '').trim().length < 3) return 'Write a short note (3 letters or more)';
    if (kind === 'CLOSE' && !this.act.photoRef) return 'Attach a photo of the work done before closing';
    if (kind === 'REASSIGN' && !(this.act.assignTo || '').trim()) return 'Enter the username of the person to pass it to';
    return '';
  }

  complaintAction(kind: 'START' | 'CLOSE' | 'REASSIGN'): void {
    const c = this.complaint()!;
    this.act.tried = kind;
    if (this.complaintProblem(kind)) return;
    this.busy.set(true);
    this.water.post<any>(`/complaints/${encodeURIComponent(c.complaintNo)}/actions`, { action: kind, remark: this.act.remark.trim(),
      photoRef: this.act.photoRef || null, assignTo: this.act.assignTo?.trim() || null }).subscribe({
      next: () => {
        this.busy.set(false);
        const text = kind === 'CLOSE' ? 'The complaint is closed. The person who complained is told by SMS.'
          : kind === 'START' ? 'Work has started. The person who complained is told.'
            : `The complaint is passed to ${this.act.assignTo.trim()}.`;
        this.drawerNotice.set({ tone: 'ok', text });
        this.complaints.reload();
        this.water.get<WaterComplaint>(`/complaints/${encodeURIComponent(c.complaintNo)}`).subscribe({
          next: (d) => {
            this.complaint.set(d);
            this.act = { remark: '', photoRef: '', assignTo: '', tried: false };
          },
        });
      },
      error: (e) => {
        this.busy.set(false);
        this.drawerNotice.set({ tone: 'error', text: `Nothing was changed: ${errorText(e)}` });
      },
    });
  }

  // ---- an illegal connection case ------------------------------------------------------------------------------

  openCase(no: string): void {
    this.cases.closePanel();
    this.drawerNotice.set(null);
    this.water.get<WaterIllegalCase>(`/illegal-cases/${encodeURIComponent(no)}`).subscribe({
      next: (d) => this.showCase(d),
      error: (e) => this.notice.set({ tone: 'error', text: `Case ${no} could not be opened: ${errorText(e)}` }),
    });
  }

  private showCase(d: WaterIllegalCase): void {
    this.kase.set(d);
    this.inspection = { findings: '', confirmedIllegal: true, photoRef: '', tried: false };
    this.decision = { decision: 'REGULARISE', remark: '', consumerName: '', mobileNumber: '', categoryCode: this.access.categories[0]?.code || '',
      pipeSizeMm: 15, isMetered: false, doorNo: '', photoRef: '', latitude: null, longitude: null, tried: false };
  }

  private reloadCase(no: string): void {
    this.cases.reload();
    this.water.get<WaterIllegalCase>(`/illegal-cases/${encodeURIComponent(no)}`).subscribe({ next: (d) => this.showCase(d) });
  }

  inspectionProblem(): string {
    return (this.inspection.findings || '').trim().length < 5 ? 'Write what was found (5 letters or more)' : '';
  }

  inspect(): void {
    const c = this.kase()!;
    this.inspection.tried = true;
    if (this.inspectionProblem()) return;
    this.busy.set(true);
    this.water.post(`/illegal-cases/${encodeURIComponent(c.caseNo)}/inspection`, { findings: this.inspection.findings.trim(),
      confirmedIllegal: this.inspection.confirmedIllegal, photoRef: this.inspection.photoRef || null }).subscribe({
      next: () => {
        this.busy.set(false);
        this.drawerNotice.set({ tone: 'ok', text: this.inspection.confirmedIllegal ? 'The inspection is recorded. The case now waits for a decision.' : 'The inspection is recorded as not illegal. The case now waits for a decision.' });
        this.reloadCase(c.caseNo);
      },
      error: (e) => {
        this.busy.set(false);
        this.drawerNotice.set({ tone: 'error', text: `The inspection was not recorded: ${errorText(e)}` });
      },
    });
  }

  decisionProblems(): { field: string; text: string }[] {
    const d = this.decision;
    const list: { field: string; text: string }[] = [];
    if (d.decision === 'REGULARISE' && !(d.consumerName || '').trim()) list.push({ field: 'name', text: 'Enter the name for the new connection' });
    if (d.decision === 'REGULARISE' && d.mobileNumber && !/^[6-9]\d{9}$/.test(`${d.mobileNumber}`.trim())) list.push({ field: 'mobile', text: 'Enter a 10-digit mobile number, or leave it empty' });
    if (d.decision === 'DISCONNECT' && !d.photoRef) list.push({ field: 'photo', text: 'Attach a photo of the cut connection' });
    if (d.decision === 'DISCONNECT' && d.latitude == null) list.push({ field: 'gps', text: 'Capture the location at the spot' });
    if ((d.remark || '').trim().length < 3) list.push({ field: 'remark', text: 'Write a short note on the decision (3 letters or more)' });
    return list;
  }

  decisionError(field: string): string {
    return this.decision.tried ? this.decisionProblems().find((p) => p.field === field)?.text || '' : '';
  }

  decide(): void {
    const c = this.kase()!;
    const d = this.decision;
    d.tried = true;
    if (this.decisionProblems().length) return;
    this.busy.set(true);
    const { tried, ...body } = d;
    this.water.post<any>(`/illegal-cases/${encodeURIComponent(c.caseNo)}/decision`, { ...body, pipeSizeMm: Number(d.pipeSizeMm),
      mobileNumber: d.mobileNumber || null, photoRef: d.photoRef || null, remark: d.remark.trim() }).subscribe({
      next: (r) => {
        this.busy.set(false);
        const text = r.consumerNo
          ? `The connection is made legal as consumer ${r.consumerNo}. Any penalty is added to its dues and the owner is told by SMS.`
          : d.decision === 'DISCONNECT' ? 'The connection is recorded as cut off.' : 'The case is closed with nothing wrong found.';
        this.drawerNotice.set({ tone: 'ok', text });
        this.reloadCase(c.caseNo);
      },
      error: (e) => {
        this.busy.set(false);
        this.drawerNotice.set({ tone: 'error', text: `The decision was not recorded: ${errorText(e)}` });
      },
    });
  }
}
