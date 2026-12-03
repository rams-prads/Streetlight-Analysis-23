import { Component, OnInit, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterAccess } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import {
  ConfirmationComponent, ErrorSummaryComponent, FieldComponent, PjFormError, PjSummaryRow, StepHeadComponent, SummaryListComponent,
} from '../../../../shared/ui';
import { currentPosition, errorText } from '../../water-utils';

const STEPS = 5;

/**
 * Apply for a new water connection, one group of questions at a time (spec section 5, step-by-step form): you, the place,
 * the connection, documents, then "Check your answers" with a Change link on each, and the application number (WB-01).
 */
@Component({
  selector: 'app-water-citizen-apply',
  standalone: true,
  imports: [FormsModule, ConfirmationComponent, ErrorSummaryComponent, FieldComponent, StepHeadComponent, SummaryListComponent],
  host: { class: 'pj-citizen-section' },
  templateUrl: './water-citizen-apply.component.html',
})
export class WaterCitizenApplyComponent implements OnInit {
  readonly access = input.required<WaterAccess>();
  /** The Property Tax property the form is filled in from, if the citizen started from one. */
  readonly property = input<any>(null);
  private water = inject(WaterService);
  readonly i18n = inject(WaterI18nService);
  readonly of = STEPS;
  readonly pipeSizes = [15, 20, 25, 40, 50];

  readonly step = signal(1);
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);
  readonly uploading = signal(false);
  readonly filed = signal<any>(null);
  /** Set after a Change link, so Continue goes straight back to the answers. */
  private returning = false;
  documents: { ref: string; name: string }[] = [];
  consent = false;
  f: any = {};

  ngOnInit(): void {
    this.reset();
  }

  private reset(): void {
    const p = this.property();
    this.f = {
      applicantName: p?.ownerNames || '', mobileNumber: p?.contactMobile || '', email: '', aadhaarNumber: '',
      wardId: p?.wardId || this.access().wards[0]?.wardId || '', doorNo: p?.doorNo || '', address: p?.address || '', locality: '',
      pincode: p?.pincode || '', latitude: p?.latitude ?? null, longitude: p?.longitude ?? null,
      upin: p?.upin || '', oldAssessmentNo: p?.oldAssessmentNo || '', categoryCode: '', pipeSizeMm: 15, isMetered: true,
    };
    this.documents = [];
    this.consent = false;
    this.returning = false;
    this.errors.set([]);
    this.step.set(1);
  }

  again(): void {
    this.filed.set(null);
    this.reset();
  }

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  count(): string {
    return this.L(`Step ${this.step()} of ${STEPS}`, `దశ ${this.step()} / ${STEPS}`);
  }

  heading(): string {
    return this.stepNames()[this.step() - 1];
  }

  stepNames(): string[] {
    return [
      this.L('About you', 'మీ గురించి'),
      this.L('Where is the connection wanted?', 'కనెక్షన్ ఎక్కడ కావాలి?'),
      this.L('The connection you want', 'మీకు కావలసిన కనెక్షన్'),
      this.L('Documents', 'పత్రాలు'),
      this.L('Check your answers', 'మీ సమాధానాలు సరిచూడండి'),
    ];
  }

  err(id: string): string {
    return this.errors().find((e) => e.fieldId === id)?.text || '';
  }

  private ward(): string {
    const w = this.access().wards.find((x) => x.wardId === this.f.wardId);
    return w ? `${w.wardNumber} · ${w.wardName}` : '';
  }

  private categoryName(): string {
    const c = this.access().categories.find((x) => x.code === this.f.categoryCode);
    return c ? (this.i18n.lang() === 'te' ? c.nameTe : c.nameEn) : '';
  }

  answers(): PjSummaryRow[] {
    const f = this.f;
    const aadhaar = (f.aadhaarNumber || '').replace(/\s/g, '');
    return [
      { label: this.L('Name', 'పేరు'), value: f.applicantName, changeId: '1' },
      { label: this.i18n.t('mobile'), value: f.mobileNumber, mono: true, changeId: '1' },
      { label: this.L('Email', 'ఇమెయిల్'), value: f.email, changeId: '1' },
      { label: 'Aadhaar', value: aadhaar ? `•••• •••• ${aadhaar.slice(-4)}` : '', changeId: '1' },
      { label: this.i18n.t('ward'), value: this.ward(), changeId: '2' },
      { label: this.i18n.t('address'), value: [f.doorNo, f.address, f.locality, f.pincode].filter((x: string) => x).join(', '), changeId: '2' },
      { label: this.i18n.t('category'), value: this.categoryName(), changeId: '3' },
      { label: this.i18n.t('pipeSize'), value: `${f.pipeSizeMm} mm`, changeId: '3' },
      { label: this.L('Meter', 'మీటర్'), value: f.isMetered ? this.i18n.t('metered') : this.i18n.t('nonMetered'), changeId: '3' },
      { label: this.L('Documents', 'పత్రాలు'), value: this.documents.map((d) => d.name).join(', ') || this.L('None attached', 'ఏదీ జతచేయలేదు'), changeId: '4' },
    ];
  }

  private check(step: number): PjFormError[] {
    const f = this.f;
    const list: PjFormError[] = [];
    if (step === 1) {
      if (!f.applicantName.trim()) list.push({ fieldId: 'apply-name', text: this.L('Enter your name', 'మీ పేరు నమోదు చేయండి') });
      if (!/^[6-9]\d{9}$/.test((f.mobileNumber || '').trim())) list.push({ fieldId: 'apply-mobile', text: this.L('Enter a 10-digit mobile number', '10 అంకెల మొబైల్ సంఖ్య నమోదు చేయండి') });
      const a = (f.aadhaarNumber || '').replace(/\s/g, '');
      if (a && !/^\d{12}$/.test(a)) list.push({ fieldId: 'apply-aadhaar', text: this.L('Aadhaar has 12 digits', 'ఆధార్‌లో 12 అంకెలు ఉంటాయి') });
    }
    if (step === 2) {
      if (!f.wardId) list.push({ fieldId: 'apply-ward', text: this.L('Choose the ward', 'వార్డు ఎంచుకోండి') });
      if (!f.address.trim()) list.push({ fieldId: 'apply-address', text: this.L('Enter the address', 'చిరునామా నమోదు చేయండి') });
    }
    if (step === 3 && !f.categoryCode) list.push({ fieldId: 'apply-category', text: this.L('Choose what the water is for', 'నీరు దేనికో ఎంచుకోండి') });
    return list;
  }

  next(): void {
    const list = this.check(this.step());
    this.errors.set(list);
    if (list.length) return;
    this.step.set(this.returning ? STEPS : this.step() + 1);
    if (this.step() === STEPS) this.returning = false;
  }

  back(): void {
    this.errors.set([]);
    this.returning = false;
    this.step.update((s) => Math.max(1, s - 1));
  }

  change(step: string): void {
    this.errors.set([]);
    this.returning = true;
    this.step.set(Number(step));
  }

  async locate(): Promise<void> {
    try {
      const p = await currentPosition();
      this.f.latitude = p.lat;
      this.f.longitude = p.lng;
      this.errors.set([]);
    } catch (e: any) {
      this.errors.set([{ fieldId: 'apply-gps', text: `The location could not be read: ${e?.message || 'the device did not give one'}` }]);
    }
  }

  upload(ev: Event): void {
    const input = ev.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;
    this.uploading.set(true);
    this.water.upload(file, file.name).subscribe({
      next: (r) => {
        this.documents = [...this.documents, { ref: r.ref, name: file.name }];
        input.value = '';
        this.errors.set([]);
        this.uploading.set(false);
      },
      error: (e) => {
        this.errors.set([{ fieldId: 'apply-doc', text: `The document was not uploaded: ${errorText(e)}` }]);
        this.uploading.set(false);
      },
    });
  }

  removeDocument(ref: string): void {
    this.documents = this.documents.filter((d) => d.ref !== ref);
  }

  send(): void {
    if (!this.consent) {
      this.errors.set([{ fieldId: 'apply-consent', text: this.L('Tick the box to agree before sending', 'పంపే ముందు అంగీకార పెట్టె టిక్ చేయండి') }]);
      return;
    }
    const f = this.f;
    const body = {
      ...f, appType: 'NEW_CONNECTION', channel: 'PORTAL', consent: true, supplyArea: '',
      applicantName: f.applicantName.trim(), mobileNumber: f.mobileNumber.trim(), address: f.address.trim(),
      pipeSizeMm: Number(f.pipeSizeMm), aadhaarNumber: (f.aadhaarNumber || '').replace(/\s/g, '') || null,
      documents: this.documents.map((d) => d.ref),
    };
    this.errors.set([]);
    this.busy.set(true);
    this.water.post<any>('/applications', body).subscribe({
      next: (a) => {
        this.busy.set(false);
        this.filed.set(a);
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'apply-consent', text: `The application was not sent: ${errorText(e)}` }]);
      },
    });
  }
}
