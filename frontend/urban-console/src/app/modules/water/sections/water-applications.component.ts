import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { WaterAccess, WaterApplication } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText, moneyExact } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import {
  ConfirmDialogComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent,
  SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister, wardText } from '../../property-tax/shared/ptx-register';
import { WaterApplicationFormComponent } from '../dialogs/application-form/water-application-form.component';
import {
  APPLICATION_TYPES, ApplicationPanelComponent, applicationFacts, applicationTag, applicationTypeText, channelText, currentStep, stepOverdue,
} from '../dialogs/application-panel/application-panel.component';
import { sewerOnlyAsk, temporaryAsk } from '../dialogs/service/application-asks';
import { currentPosition, errorText, newKey, todayIso } from '../water-utils';

/**
 * Application register (WB-04, WB-05, WB-06; PUROJAS spec 7.2): new connections, changes and disconnections, each with its
 * steps and their time limits. A row opens the record panel; "Work on it" opens the full application, where the step it
 * waits on is completed or the application turned down. Outcomes show on the page, never in a toast.
 */
@Component({
  selector: 'app-water-applications',
  standalone: true,
  imports: [
    AskDialogComponent, FormsModule, IconComponent, PjMoneyPipe, FilterBarComponent, FieldComponent, TagComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent, PaginationComponent, ConfirmDialogComponent, PtxOutcomeComponent, ApplicationPanelComponent, WaterApplicationFormComponent,
  ],
  templateUrl: './water-applications.component.html',
})
export class WaterApplicationsComponent implements OnInit {
  @Input() access!: WaterAccess;
  readonly water = inject(WaterService);
  private route = inject(ActivatedRoute);
  i18n = inject(WaterI18nService);

  readonly types = APPLICATION_TYPES;
  readonly typeText = applicationTypeText;
  readonly tagOf = applicationTag;
  readonly stepOf = currentStep;
  readonly overdue = stepOverdue;
  readonly channelText = channelText;
  readonly dateText = dateText;
  readonly statusOptions = [
    { value: 'IN_PROGRESS', label: 'In progress' },
    { value: 'COMPLETED', label: 'Done' },
    { value: 'REJECTED', label: 'Turned down' },
    { value: '', label: 'Any' },
  ];

  readonly list = new PtxRegister(
    (q) => this.water.applications(q),
    { status: 'IN_PROGRESS', appType: '', wardId: '' },
    {
      status: (v) => this.statusOptions.find((o) => o.value === v)?.label || v,
      appType: (v) => applicationTypeText(v),
      wardId: (v) => wardText(this.access.wards, v, this.i18n.t('ward')),
    },
  );

  readonly filing = signal(false);
  /** The other two kinds asked for without a connection. */
  readonly asking = signal<Ask | null>(null);
  readonly temporary = () => this.asking.set(temporaryAsk(this.access));
  readonly sewerOnly = () => this.asking.set(sewerOnlyAsk(this.access));
  readonly factsOf = (a: WaterApplication) => applicationFacts(a, (code) => this.access.categories.find((c) => c.code === code)?.nameEn || code);
  readonly notice = signal<PtxOutcome | null>(null);

  /** The full application, opened from the panel. */
  readonly selected = signal<WaterApplication | null>(null);
  readonly stepNotice = signal<PtxOutcome | null>(null);
  readonly busy = signal(false);
  readonly askingCollect = signal(false);
  readonly askingReject = signal(false);
  act: any = {};

  ngOnInit(): void {
    this.list.load();
    const no = this.route.snapshot.queryParamMap.get('applicationNo');
    if (no) this.openFull(no);
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  /** The step label and its due date for the list. */
  stepText(a: WaterApplication): string {
    const s = currentStep(a);
    return s ? s.label : a.status === 'COMPLETED' ? 'All steps done' : '–';
  }

  filed(a: WaterApplication | null): void {
    this.filing.set(false);
    if (!a) return;
    const warn = a.warnings?.length ? ' There may already be a connection at this address; the warning stays on the application.' : '';
    this.notice.set({ tone: a.warnings?.length ? 'warn' : 'ok', text: `Application ${a.applicationNo} is filed for ${a.applicantName}.${warn}` });
    this.list.reload();
    this.openFull(a.applicationNo);
  }

  asked(done: { text: string; answer: WaterApplication } | null): void {
    this.asking.set(null);
    if (done) this.filed({ ...done.answer, warnings: done.answer.warnings || [] });
  }

  openFull(no: string): void {
    this.list.closePanel();
    this.stepNotice.set(null);
    this.water.get<WaterApplication>(`/applications/${encodeURIComponent(no)}`).subscribe({
      next: (a) => this.show(a),
      error: (e) => this.notice.set({ tone: 'error', text: `Application ${no} could not be opened: ${errorText(e)}` }),
    });
  }

  private show(a: WaterApplication): void {
    this.selected.set(a);
    this.act = {
      remark: '', roadCuttingMetres: a.details?.roadCuttingMetres || 0, roadSurface: this.access.roadSurfaces?.[0]?.code || '', plotAreaSqm: a.details?.plotAreaSqm || null, sewerLineNo: '', photoRef: '', latitude: null, longitude: null, finalReading: null,
      meter: { serialNo: '', make: '', sizeMm: a.details?.pipeSizeMm || a.details?.sizeMm || 15, sealNo: '', initialReading: 0, fixedOn: todayIso(), owner: 'CITY', accuracyClass: '', warrantyUntil: '' },
    };
  }

  private refresh(no: string): void {
    this.water.get<WaterApplication>(`/applications/${encodeURIComponent(no)}`).subscribe({ next: (a) => this.show(a), error: () => undefined });
  }

  close(): void {
    if (!this.busy()) this.selected.set(null);
  }

  /** Steps done by someone else show who does them, instead of a form. */
  canAct(a: WaterApplication): boolean {
    const step = currentStep(a);
    if (!step) return false;
    return this.access.roles.some((r) => step.roles.includes(r) || r === 'super_admin' || r === 'system_admin');
  }

  roleText(roles: string[]): string {
    return roles.map((r) => r.replace(/^water_/, '').replace(/_/g, ' ')).join(' or ');
  }

  stepNote(s: { status: string; slaHours: number; dueAt?: string; doneBy?: string; doneAt?: string }): string {
    if (s.status === 'DONE') return s.doneBy ? `Done by ${s.doneBy}, ${dateText(s.doneAt)}` : `Done ${dateText(s.doneAt)}`;
    if (s.status === 'SKIPPED') return 'Not needed for this application';
    if (s.status === 'REJECTED') return s.doneBy ? `Turned down by ${s.doneBy}, ${dateText(s.doneAt)}` : 'Turned down';
    if (s.status === 'CURRENT') return s.dueAt ? `Due by ${dateText(s.dueAt)} (${s.slaHours} hours allowed)` : `${s.slaHours} hours allowed`;
    return `${s.slaHours} hours allowed`;
  }

  stepTone(status: string): 'done' | 'pending' | 'problem' | 'neutral' | 'info' {
    return ({ DONE: 'done', CURRENT: 'info', REJECTED: 'problem', SKIPPED: 'neutral' } as Record<string, any>)[status] || 'neutral';
  }

  stepTagText(status: string): string {
    return ({ DONE: 'Done', CURRENT: 'Now', REJECTED: 'Turned down', SKIPPED: 'Not needed', PENDING: 'Later' } as Record<string, string>)[status] || status;
  }

  async locate(): Promise<void> {
    try {
      const p = await currentPosition();
      this.act.latitude = p.lat;
      this.act.longitude = p.lng;
    } catch (e: any) {
      this.stepNotice.set({ tone: 'warn', text: `The location could not be read: ${e?.message || 'the device did not give one'}.` });
    }
  }

  upload(ev: Event): void {
    const input = ev.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;
    this.water.upload(file, file.name).subscribe({
      next: (r) => (this.act.photoRef = r.ref),
      error: (e) => this.stepNotice.set({ tone: 'error', text: `The photo was not uploaded: ${errorText(e)}` }),
    });
  }

  /** The work order that takes a meter out needs its last reading. */
  takesOut(a: WaterApplication, step: string): boolean {
    return step === 'WORK_ORDER' && a.details?.toMetered === false;
  }

  remarkError(): string {
    return (this.act.remark || '').trim().length >= 3 ? '' : 'Write a short note on what was done or found (3 letters or more)';
  }

  doAction(action: 'COMPLETE_STEP' | 'REJECT'): void {
    const a = this.selected()!;
    const step = currentStep(a)!;
    if (this.remarkError()) {
      this.act.tried = true;
      return;
    }
    const data: any = {};
    if (step.code === 'SITE_INSPECTION') {
      data.roadCuttingMetres = Number(this.act.roadCuttingMetres || 0);
      if (data.roadCuttingMetres > 0) data.roadSurface = this.act.roadSurface;
      if (a.appType === 'SEWER_CONNECTION') Object.assign(data, { plotAreaSqm: Number(this.act.plotAreaSqm) || null, sewerLineNo: this.act.sewerLineNo || null });
    }
    if (step.code === 'WORK_ORDER' && a.details?.isMetered) {
      data.meter = { ...this.act.meter, sizeMm: Number(this.act.meter.sizeMm), initialReading: Number(this.act.meter.initialReading),
        accuracyClass: this.act.meter.accuracyClass || null, warrantyUntil: this.act.meter.warrantyUntil || null };
    }
    if (this.takesOut(a, step.code) && this.act.finalReading != null && this.act.finalReading !== '') data.finalReading = Number(this.act.finalReading);
    if (step.code === 'FIELD_EXECUTION' && this.act.finalReading !== null && this.act.finalReading !== '') data.finalReading = Number(this.act.finalReading);
    const body = { action, remark: this.act.remark, data, photoRef: this.act.photoRef || null, latitude: this.act.latitude, longitude: this.act.longitude };
    this.busy.set(true);
    this.water.post<any>(`/applications/${encodeURIComponent(a.applicationNo)}/actions`, body).subscribe({
      next: (r) => {
        this.busy.set(false);
        const text = action === 'REJECT'
          ? `The application is turned down. ${a.applicantName || 'The applicant'} is told by SMS.`
          : r.status === 'COMPLETED' && r.consumerNo
            ? `All steps are done. The new consumer number is ${r.consumerNo}.`
            : `"${step.label}" is done. ${r.message || ''}`.trim();
        this.stepNotice.set({ tone: action === 'REJECT' ? 'warn' : 'ok', text });
        this.list.reload();
        this.refresh(a.applicationNo);
      },
      error: (e) => {
        this.busy.set(false);
        this.stepNotice.set({ tone: 'error', text: `Nothing was changed: ${errorText(e)}` });
      },
    });
  }

  /** Charges are paid in full, in cash, at the counter; a receipt is issued. */
  collect(): void {
    this.askingCollect.set(false);
    const a = this.selected()!;
    this.busy.set(true);
    this.water.post<any>('/payments', { applicationNo: a.applicationNo, amount: a.amountOutstanding, paymentMode: 'CASH', channel: 'COUNTER',
      idempotencyKey: newKey() }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.stepNotice.set({ tone: 'ok', text: `${moneyExact(a.amountOutstanding)} received. Receipt ${r.receiptNo} is issued.` });
        this.refresh(a.applicationNo);
      },
      error: (e) => {
        this.busy.set(false);
        this.stepNotice.set({ tone: 'error', text: `The payment was not recorded: ${errorText(e)}` });
      },
    });
  }

  /** A timeline entry's action as words ("COMPLETE_STEP" reads "complete step"). */
  actionText(action: string): string {
    return (action || '').toLowerCase().replace(/_/g, ' ');
  }

  money(v: number | null | undefined): string {
    return moneyExact(v ?? 0);
  }
}
