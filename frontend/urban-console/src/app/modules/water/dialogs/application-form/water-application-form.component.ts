import { Component, EventEmitter, HostListener, Input, OnInit, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterAccess, WaterApplication } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../shared/ui';
import { currentPosition, errorText } from '../../water-utils';

interface DuplicateWarning { consumerNo: string; consumerName: string; reason: string; distanceM?: number | null }

/**
 * File a new water connection at the counter (WB-04). Its own dialog, apart from the register (AGENTS.md 3.2). Problems
 * show next to the field and in a summary at the top; nothing goes to a toast. The duplicate check is a warning only: the
 * application can still be filed, and the warning travels with it.
 */
@Component({
  selector: 'app-water-application-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, ErrorSummaryComponent],
  templateUrl: './water-application-form.component.html',
})
export class WaterApplicationFormComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  /** The application once filed, or null when the dialog was closed without filing. */
  @Output() closed = new EventEmitter<WaterApplication | null>();
  private water = inject(WaterService);
  i18n = inject(WaterI18nService);

  readonly pipeSizes = [15, 20, 25, 40, 50];
  form: any = {};
  readonly errors = signal<PjFormError[]>([]);
  readonly warnings = signal<DuplicateWarning[] | null>(null);
  readonly note = signal('');
  readonly busy = signal(false);
  readonly uploading = signal(false);

  ngOnInit(): void {
    this.form = {
      appType: 'NEW_CONNECTION', channel: 'COUNTER', applicantName: '', mobileNumber: '', email: '', aadhaarNumber: '', consent: false,
      wardId: this.access.wards.length === 1 ? this.access.wards[0].wardId : '', address: '', doorNo: '', locality: '', pincode: '',
      latitude: '', longitude: '', oldAssessmentNo: '', upin: '', categoryCode: this.access.categories[0]?.code || '', pipeSizeMm: 15,
      isMetered: true, documents: [] as string[],
    };
  }

  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (!this.busy()) this.closed.emit(null);
  }

  err(fieldId: string): string {
    return this.errors().find((e) => e.fieldId === fieldId)?.text || '';
  }

  async locate(): Promise<void> {
    this.note.set('');
    try {
      const p = await currentPosition();
      this.form.latitude = p.lat;
      this.form.longitude = p.lng;
    } catch (e: any) {
      this.note.set(`The location could not be read: ${e?.message || 'the device did not give one'}. Type it in, or leave it for the site visit.`);
    }
  }

  upload(ev: Event): void {
    const input = ev.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;
    this.uploading.set(true);
    this.note.set('');
    this.water.upload(file, file.name).subscribe({
      next: (r) => {
        this.uploading.set(false);
        this.form.documents = [...this.form.documents, r.ref];
        input.value = '';
      },
      error: (e) => {
        this.uploading.set(false);
        this.note.set(`The document was not uploaded: ${errorText(e)}`);
      },
    });
  }

  private point(v: any): number | null {
    return v === '' || v === null || v === undefined ? null : Number(v);
  }

  checkDuplicates(): void {
    const f = this.form;
    if (!f.address.trim() && f.latitude === '') {
      this.errors.set([{ fieldId: 'app-address', text: 'Enter the address, or capture the location, to look for a connection already there' }]);
      return;
    }
    this.water.post<DuplicateWarning[]>('/connections/duplicate-check', { address: f.address, doorNo: f.doorNo,
      latitude: this.point(f.latitude), longitude: this.point(f.longitude) }).subscribe({
      next: (w) => this.warnings.set(w),
      error: (e) => this.note.set(`The check could not be run: ${errorText(e)}`),
    });
  }

  submit(): void {
    const f = this.form;
    const list: PjFormError[] = [];
    if (!f.applicantName.trim()) list.push({ fieldId: 'app-name', text: "Enter the applicant's name" });
    if (!/^[6-9]\d{9}$/.test(`${f.mobileNumber}`.trim())) list.push({ fieldId: 'app-mobile', text: 'Enter a 10-digit mobile number' });
    if (f.aadhaarNumber && !/^\d{12}$/.test(`${f.aadhaarNumber}`.replace(/\s/g, ''))) list.push({ fieldId: 'app-aadhaar', text: 'Enter the 12 digits of the Aadhaar number, or leave it empty' });
    if (!f.wardId) list.push({ fieldId: 'app-ward', text: 'Choose the ward' });
    if (!f.address.trim()) list.push({ fieldId: 'app-address', text: 'Enter the address where the connection is wanted' });
    if (!f.categoryCode) list.push({ fieldId: 'app-category', text: 'Choose what the water is used for' });
    if (!f.consent) list.push({ fieldId: 'app-consent', text: 'Record that the applicant agrees to the use of these details' });
    this.errors.set(list);
    if (list.length) return;
    const body = { ...f, pipeSizeMm: Number(f.pipeSizeMm), latitude: this.point(f.latitude), longitude: this.point(f.longitude),
      aadhaarNumber: f.aadhaarNumber ? `${f.aadhaarNumber}`.replace(/\s/g, '') : null, email: f.email || null };
    this.busy.set(true);
    this.water.post<WaterApplication>('/applications', body).subscribe({
      next: (a) => {
        this.busy.set(false);
        this.closed.emit(a);
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'app-name', text: `The application was not filed: ${errorText(e)}` }]);
      },
    });
  }
}
