import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { CaseType, Complaint, Page, Petition, PtxAccess, PtxCase } from '../../../core/models/ptx.model';
import { PtxService } from '../../../core/services/ptx.service';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { PjDatePipe } from '../../../shared/format/pj-format.pipes';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxRegister, wardText } from '../shared/ptx-register';
import { CaseFormDialogComponent } from './dialogs/case-form-dialog/case-form-dialog.component';
import { CaseDetailDialogComponent } from './dialogs/case-detail-dialog/case-detail-dialog.component';
import { ComplaintDialogComponent } from './dialogs/complaint-dialog/complaint-dialog.component';
import { CasePanelComponent, caseOverdue, caseTag, currentStep } from './dialogs/case-panel/case-panel.component';
import { PetitionPanelComponent, petitionTag } from './dialogs/petition-panel/petition-panel.component';
import { ComplaintPanelComponent, complaintTag } from './dialogs/complaint-panel/complaint-panel.component';
import { CASE_TYPES, caseTypeInfo } from './case-types';

type Tab = 'cases' | 'petitions' | 'complaints';

/**
 * Applications (PT-12..PT-21), revision petitions and appeals, and complaints, each a register (PUROJAS spec 7.2): search,
 * filters as removable chips, paging, and a record panel for the chosen row whose main action opens the full record.
 */
@Component({
  selector: 'app-ptx-cases',
  standalone: true,
  imports: [
    PjDatePipe, FilterBarComponent, FieldComponent, TagComponent, SkeletonRowsComponent, EmptyStateComponent, ErrorStateComponent,
    PaginationComponent, CasePanelComponent, PetitionPanelComponent, ComplaintPanelComponent, CaseFormDialogComponent,
    CaseDetailDialogComponent, ComplaintDialogComponent,
  ],
  templateUrl: './ptx-cases.component.html',
})
export class PtxCasesComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private route = inject(ActivatedRoute);
  i18n = inject(PtxI18nService);
  types = CASE_TYPES;
  caseTag = caseTag;
  petitionTag = petitionTag;
  complaintTag = complaintTag;
  overdue = caseOverdue;

  /** The part to show, chosen in the sidebar. */
  @Input() view = '';
  tab = signal<Tab>('cases');

  readonly caseStatuses = [
    { value: 'IN_PROGRESS', label: 'In progress' },
    { value: 'COMPLETED', label: 'Completed' },
    { value: 'REJECTED', label: 'Not approved' },
  ];
  readonly petitionStatuses = [
    { value: 'FILED', label: 'Waiting for a decision' },
    { value: 'ALLOWED', label: 'Allowed' },
    { value: 'PARTLY_ALLOWED', label: 'Allowed in part' },
    { value: 'REJECTED', label: 'Rejected' },
  ];
  readonly petitionLevels = [
    { value: 'REVISION_PETITION', label: 'Revision petition' },
    { value: 'APPEAL', label: 'Appeal' },
  ];
  readonly complaintStatuses = [
    { value: 'UNRESOLVED', label: 'Not yet resolved' },
    { value: 'OPEN', label: 'Received' },
    { value: 'IN_PROGRESS', label: 'Being looked into' },
    { value: 'RESOLVED', label: 'Resolved' },
  ];

  readonly cases = new PtxRegister((q) => this.ptx.cases(q), { status: 'IN_PROGRESS', appType: '', wardId: '' }, {
    status: (v) => this.label(this.caseStatuses, v),
    appType: (v) => caseTypeInfo(v)?.label || v,
    wardId: (v) => wardText(this.access.wards, v, this.i18n.t('ward')),
  });
  readonly petitions = new PtxRegister((q) => this.ptx.get<Page<Petition>>('/petitions', q), { status: 'FILED', level: '' }, {
    status: (v) => this.label(this.petitionStatuses, v),
    level: (v) => this.label(this.petitionLevels, v),
  });
  readonly complaints = new PtxRegister((q) => this.ptx.get<Page<Complaint>>('/complaints', q), { status: 'UNRESOLVED', category: '', overdue: '' }, {
    status: (v) => this.label(this.complaintStatuses, v),
    category: (v) => this.i18n.name(this.access.codes.COMPLAINT_CATEGORY?.find((c) => c.code === v), v),
    overdue: () => 'Past the time limit',
  });

  formOpen = signal(false);
  presetUpin = signal<string>('');
  /** Set when the form should open straight to one application type, e.g. "New assessment" from the map. */
  presetType = signal<CaseType | ''>('');
  /** A map parcel passed in from the map's "Register this property" link, so the new application starts linked to it (PTX-P01). */
  presetFootprint = signal<any | null>(null);
  /** The full application, opened from its panel (or straight away from ?applicationNo=). */
  openNo = signal<string | null>(null);
  complaintOpen = signal<string | null>(null);
  newComplaint = signal(false);

  ngOnInit(): void {
    const q = this.route.snapshot.queryParamMap;
    const upin = q.get('upin');
    if (upin && this.can('case.create')) {
      this.presetUpin.set(upin);
      this.formOpen.set(true);
    }
    const footprintId = q.get('regFootprintId');
    if (footprintId && this.can('case.create')) {
      this.presetType.set('NEW_ASSESSMENT');
      this.presetFootprint.set({
        footprintId, ref: q.get('regRef') || footprintId, lat: Number(q.get('regLat')), lng: Number(q.get('regLng')),
        wardId: q.get('regWard') || '', wardNumber: Number(q.get('regWardNo')) || undefined, mapSqft: Number(q.get('regSqft')) || 0,
      });
      this.formOpen.set(true);
    }
    const no = q.get('applicationNo');
    if (no) this.openNo.set(no);
    this.tab.set(this.view === 'petitions' || this.view === 'complaints' ? this.view : 'cases');
    this.register().load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  private label(options: { value: string; label: string }[], value: string): string {
    return options.find((o) => o.value === value)?.label || value;
  }

  /** The register of the part on screen. */
  register(): { load(): void } {
    return this.tab() === 'petitions' ? this.petitions : this.tab() === 'complaints' ? this.complaints : this.cases;
  }

  stepLabel(c: PtxCase): string {
    return currentStep(c)?.label || '';
  }

  // ----- applications -----

  newCase(): void {
    this.presetUpin.set('');
    this.presetType.set('');
    this.presetFootprint.set(null);
    this.formOpen.set(true);
  }

  onFiled(applicationNo: string | null): void {
    this.formOpen.set(false);
    this.presetType.set('');
    this.presetFootprint.set(null);
    if (applicationNo) {
      this.cases.load();
      this.openNo.set(applicationNo);
    }
  }

  /** From a panel: the full application opens once the panel has closed, or it would sit behind it. */
  openApplication(no: string): void {
    this.cases.closePanel();
    this.petitions.closePanel();
    this.openNo.set(no);
  }

  onDetailClosed(changed: boolean): void {
    this.openNo.set(null);
    if (changed) this.register().load();
  }

  // ----- complaints -----

  openComplaint(no: string): void {
    this.complaints.closePanel();
    this.complaintOpen.set(no);
  }

  onComplaintClosed(changed: boolean): void {
    this.complaintOpen.set(null);
    this.newComplaint.set(false);
    if (changed) this.complaints.load();
  }
}
