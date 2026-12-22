import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvAccess, RtiApplication, RtiSetup } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { GrvI18nService } from '../../../core/services/grv-i18n.service';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { FEE_MODES, RTI_STAFF_CHANNELS, feeModeText, rtiChannelText, rupees, todayInIndia } from '../rti-utils';

/**
 * An RTI application (GRV-G20): who asks and where the reply goes, what information, and the fee. Citizens pay online after
 * sending; at a counter the fee is taken there. People below the poverty line pay nothing. Which unit answers is found from
 * the words, or chosen by staff.
 */
@Component({
  selector: 'app-rti-apply-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, ErrorSummaryComponent],
  templateUrl: './rti-apply-form.component.html',
})
export class RtiApplyFormComponent implements OnInit {
  readonly access = input.required<GrvAccess>();
  readonly filed = output<RtiApplication>();

  private grv = inject(GrvService);
  i18n = inject(GrvI18nService);
  readonly L = (en: string, te?: string) => this.i18n.L(en, te);
  readonly rupees = rupees;
  readonly channels = RTI_STAFF_CHANNELS;
  readonly channelText = (c: string) => rtiChannelText(c, this.i18n.lang());
  readonly feeModes = FEE_MODES.filter((m) => m !== 'ONLINE');
  readonly feeModeText = feeModeText;
  readonly today = todayInIndia();

  readonly staff = computed(() => !this.access().isCitizen);
  readonly setup = signal<RtiSetup | null>(null);
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly tried = signal(false);
  readonly sendError = signal('');
  readonly summary = signal<PjFormError[]>([]);
  f: any = this.blank();

  private blank(): any {
    return {
      channel: 'WALK_IN', applicantName: '', address: '', mobile: '', email: '', subject: '', information: '', lifeLiberty: false,
      isBpl: false, bplCardNo: '', bplProofRef: '', unitCode: '', feeMode: 'CASH', feeReference: '',
      receivedOn: todayInIndia(), portalNo: '',
    };
  }

  ngOnInit(): void {
    this.grv.get<RtiSetup>('/rti/setup').subscribe({ next: (s) => this.setup.set(s), error: () => this.setup.set(null) });
    if (!this.staff()) this.f.applicantName = this.access().name || '';
  }

  feeLine(): string {
    const s = this.setup();
    if (!s) return '';
    if (this.f.isBpl && s.fees.bplExempt) return this.L('No fee: below the poverty line (Section 7(5)).', 'రుసుము లేదు: దారిద్ర్యరేఖకు దిగువ.');
    return this.L(`Application fee ${rupees(s.fees.application)}; copies ${rupees(s.fees.perPage)} a page, asked later if needed.`,
      `దరఖాస్తు రుసుము ${rupees(s.fees.application)}; ప్రతులు పేజీకి ${rupees(s.fees.perPage)}.`);
  }

  mobileOk(): boolean {
    return /^[6-9]\d{9}$/.test(`${this.f.mobile || ''}`.trim());
  }

  attachProof(ev: Event): void {
    const input = ev.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;
    this.uploading.set(true);
    this.grv.upload(file, file.name).subscribe({
      next: (r) => {
        this.f.bplProofRef = r.ref;
        this.uploading.set(false);
      },
      error: (e) => {
        this.uploading.set(false);
        input.value = '';
        this.sendError.set(`${this.L('The file was not added', 'ఫైల్ జత కాలేదు')}: ${grvErrorText(e)}`);
      },
    });
  }

  problems(): PjFormError[] {
    const f = this.f;
    const list: PjFormError[] = [];
    if ((f.applicantName || '').trim().length < 2) list.push({ fieldId: 'rti-name', text: this.L('Enter the applicant’s name', 'దరఖాస్తుదారు పేరు రాయండి') });
    if ((f.address || '').trim().length < 10) list.push({ fieldId: 'rti-address', text: this.L('Enter the full postal address, where a reply can be posted', 'పూర్తి చిరునామా రాయండి') });
    if (f.mobile && !this.mobileOk()) list.push({ fieldId: 'rti-mobile', text: this.L('Enter a 10-digit mobile number that starts with 6, 7, 8 or 9', '6, 7, 8 లేదా 9తో మొదలయ్యే 10 అంకెల మొబైల్ నంబర్') });
    else if (!f.mobile && !(f.email || '').trim() && (!this.staff() || f.channel === 'WALK_IN')) {
      list.push({ fieldId: 'rti-mobile', text: this.L('Enter a mobile number or e-mail, so the applicant hears how it goes', 'మొబైల్ లేదా ఇ-మెయిల్ ఇవ్వండి') });
    }
    if ((f.subject || '').trim().length < 5) list.push({ fieldId: 'rti-subject', text: this.L('Give the application a short subject (5 letters or more)', 'చిన్న విషయం రాయండి (5 అక్షరాలు లేదా ఎక్కువ)') });
    if ((f.information || '').trim().length < 20) list.push({ fieldId: 'rti-info', text: this.L('Say what information you want, with the period it covers (20 letters or more)', 'ఏ సమాచారం కావాలో, ఏ కాలానిదో రాయండి (20 అక్షరాలు లేదా ఎక్కువ)') });
    if (f.isBpl && !(f.bplCardNo || '').trim() && !f.bplProofRef) list.push({ fieldId: 'rti-bpl', text: this.L('Give the BPL card number, or add a copy of it', 'BPL కార్డు సంఖ్య ఇవ్వండి లేదా ప్రతి జత చేయండి') });
    if (this.fromPortal() && (f.portalNo || '').trim().length < 3) list.unshift({ fieldId: 'rti-portal-no', text: 'Enter the state portal’s registration number' });
    if (this.staff() && f.receivedOn > this.today) list.unshift({ fieldId: 'rti-received', text: 'The day it was received cannot be in the future' });
    if (this.staff() && !this.fromPortal() && !this.noFee() && f.feeMode !== 'CASH' && !(f.feeReference || '').trim()) list.push({ fieldId: 'rti-fee-ref', text: 'Enter the draft, postal order or stamp number' });
    return list;
  }

  /** From the state's own RTI portal: it has a number there, and the fee was paid there. */
  fromPortal(): boolean {
    return this.staff() && this.f.channel === 'STATE_PORTAL';
  }

  noFee(): boolean {
    return this.f.isBpl && !!this.setup()?.fees.bplExempt;
  }

  err(id: string): string {
    return this.tried() ? this.problems().find((p) => p.fieldId === id)?.text || '' : '';
  }

  send(): void {
    this.tried.set(true);
    this.sendError.set('');
    this.summary.set(this.problems());
    if (this.summary().length) return;
    const f = this.f;
    const body: any = {
      applicantName: f.applicantName.trim(), address: f.address.trim(), mobile: f.mobile.trim() || null, email: f.email.trim() || null,
      subject: f.subject.trim(), information: f.information.trim(), lifeLiberty: f.lifeLiberty, isBpl: f.isBpl,
      bplCardNo: f.isBpl ? f.bplCardNo.trim() || null : null, bplProofRef: f.isBpl ? f.bplProofRef || null : null,
    };
    if (this.staff()) {
      Object.assign(body, {
        channel: f.channel, unitCode: f.unitCode || null, feeMode: this.noFee() ? null : this.fromPortal() ? 'ONLINE' : f.feeMode,
        feeReference: this.noFee() ? null : f.feeReference.trim() || null, receivedOn: f.receivedOn || null,
        portalRegistrationNo: this.fromPortal() ? f.portalNo.trim() : null,
      });
    }
    this.busy.set(true);
    this.grv.post<RtiApplication>('/rti/applications', body).subscribe({
      next: (a) => {
        this.busy.set(false);
        this.filed.emit(a);
      },
      error: (e) => {
        this.busy.set(false);
        this.sendError.set(`${this.L('The application was not sent', 'దరఖాస్తు పంపబడలేదు')}: ${grvErrorText(e)}`);
      },
    });
  }

  reset(): void {
    this.f = this.blank();
    if (!this.staff()) this.f.applicantName = this.access().name || '';
    this.tried.set(false);
    this.summary.set([]);
    this.sendError.set('');
  }
}
