import { ChangeDetectorRef, Component, Input, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { WaterAccess, WaterBill, WaterReceipt } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { DialogService } from '../../../core/services/dialog.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { WaterDocumentComponent } from '../water-document.component';
import { WaterCitizenDashboardComponent } from './water-citizen-dashboard.component';
import { currentPosition, dmy, errorText } from '../water-utils';

const FOUND_KEY = 'urban_wtr_citizen';
const PARTS = ['connection', 'pay', 'bills', 'reading', 'complaints', 'apply'];

/**
 * Citizen self-service, mobile friendly, one part per sidebar item: find the connection (SRS 3.1.1), pay, bills and receipts,
 * own meter reading (WB-18), complaints with photo and location (WB-50) and tracking, and applying for a new connection (WB-01). The connection found is kept while the
 * citizen moves between the parts, and for the rest of the browser tab. Login by mobile OTP is a platform service.
 */
@Component({
  selector: 'app-water-citizen',
  standalone: true,
  imports: [CommonModule, FormsModule, IconComponent, WaterDocumentComponent, WaterCitizenDashboardComponent],
  templateUrl: './water-citizen.component.html',
})
export class WaterCitizenComponent implements OnInit {
  @Input() access!: WaterAccess;
  /** The part chosen in the sidebar (the :view of the route). */
  @Input() set part(v: string) {
    this.view.set(PARTS.includes(v) ? v : 'connection');
    this.receipt.set(null);
    this.bill.set(null);
  }
  private water = inject(WaterService);
  private dialog = inject(DialogService);
  private router = inject(Router);
  private route = inject(ActivatedRoute);
  private cdr = inject(ChangeDetectorRef);
  i18n = inject(WaterI18nService);
  dmy = dmy;
  types = ['LEAK', 'NO_SUPPLY', 'DIRTY_WATER', 'METER', 'BILLING', 'OTHER'];

  view = signal<string>('connection');
  find = { consumerNo: '', mobile: '' };
  account = signal<any>(null);
  amount = 0;
  order = signal<any>(null);
  bill = signal<WaterBill | null>(null);
  receipt = signal<WaterReceipt | null>(null);
  reading: any = { value: null, photoRef: '', latitude: null, longitude: null };
  complaint: any = { complaintType: 'NO_SUPPLY', description: '', photoRef: '', latitude: null, longitude: null };
  /** A new-connection application; it needs no existing connection, so it works before one is found. */
  application: any = {};
  filed = signal<any>(null);
  filing = signal(false);

  /** The citizen's properties (from Property Tax) and the water connection on each, loaded as soon as the portal opens. */
  mine = signal<{ enabled: boolean; properties: any[]; connections: any[] } | null>(null);
  /** The property whose details filled in the application form, so the form can say where they came from. */
  prefilled = signal<any>(null);

  ngOnInit(): void {
    this.resetApplication();
    // ?consumerNo= (the City Map's Pay button) opens that connection; the server lets a citizen open it only when it is on
    // one of their own properties, else the portal asks for the registered mobile as usual
    const linked = this.route.snapshot.queryParamMap.get('consumerNo');
    if (linked) {
      this.find = { consumerNo: linked, mobile: '' };
      this.lookup();
      this.loadMine(false);
      return;
    }
    // the connection found earlier in this tab is looked up again, so a refresh does not ask for it twice
    let restored = false;
    try {
      const saved = JSON.parse(sessionStorage.getItem(FOUND_KEY) || 'null');
      if (saved?.consumerNo) {
        this.find = { consumerNo: saved.consumerNo, mobile: saved.mobile || '' };
        this.lookup(true);
        restored = true;
      }
    } catch {
      /* nothing saved, or storage blocked: the citizen enters it again */
    }
    this.loadMine(!restored);
  }

  /**
   * The properties this citizen has in Property Tax, and the water connection on each. When nothing was chosen yet and a
   * connection is found, it opens by itself: the citizen does not type a consumer number or a mobile.
   */
  loadMine(openFirst: boolean): void {
    this.water.get('/citizen/my-connections').subscribe({
      next: (m) => {
        this.mine.set(m);
        if (openFirst && !this.account() && m.connections?.length) this.openLinked(m.connections[0]);
      },
      error: () => this.mine.set({ enabled: false, properties: [], connections: [] }),
    });
  }

  /** Opens a connection that is on one of the citizen's own properties. The mobile is the citizen's own, from Property Tax. */
  openLinked(c: any): void {
    this.find = { consumerNo: c.consumerNo, mobile: c.contactMobile || '' };
    this.lookup();
  }

  /** True when the connection on screen is on one of the citizen's properties (so the portal can say so). */
  linkedProperty(consumerNo?: string): any {
    return (this.mine()?.properties || []).find((p) => (p.consumerNos || []).includes(consumerNo)) || null;
  }

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  /** The connections listed for a property. */
  connectionsOn(property: any): any[] {
    return (this.mine()?.connections || []).filter((c) => (property.consumerNos || []).includes(c.consumerNo));
  }

  /** Properties of this citizen that have no water connection yet. */
  get withoutConnection(): any[] {
    return (this.mine()?.properties || []).filter((p) => !(p.consumerNos || []).length);
  }

  /** Opens the application form with the property's details already filled in. */
  applyFor(property: any): void {
    this.resetApplication();
    Object.assign(this.application, {
      applicantName: property.ownerNames || '', mobileNumber: property.contactMobile || '', wardId: property.wardId || this.application.wardId,
      doorNo: property.doorNo || '', address: property.address || '', pincode: property.pincode || '', upin: property.upin,
      oldAssessmentNo: property.oldAssessmentNo || '', latitude: property.latitude ?? '', longitude: property.longitude ?? '',
    });
    this.filed.set(null);
    this.prefilled.set(property);
    this.go('apply');
  }

  lookup(quiet = false): void {
    this.water.get('/citizen/lookup', { consumerNo: this.find.consumerNo.trim().toUpperCase(), mobile: this.find.mobile }).subscribe({
      next: (a) => {
        this.account.set(a);
        this.amount = a.dues.netPayable;
        this.order.set(null);
        this.save();
      },
      error: (e) => {
        if (quiet) this.forget();
        else this.dialog.showToast(errorText(e), 'error');
      },
    });
  }

  resetApplication(): void {
    this.prefilled.set(null);
    this.application = { appType: 'NEW_CONNECTION', channel: 'PORTAL', applicantName: '', mobileNumber: '', email: '', aadhaarNumber: '', consent: false,
      wardId: this.access?.wards[0]?.wardId || '', address: '', doorNo: '', locality: '', pincode: '', latitude: '', longitude: '',
      oldAssessmentNo: '', upin: '', categoryCode: '', pipeSizeMm: 15, isMetered: true, supplyArea: '', documents: '' };
  }

  uploadDocument(ev: Event): void {
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    this.water.upload(file, file.name).subscribe({
      next: (r) => {
        this.application.documents = [this.application.documents, r.ref].filter((x: string) => x).join(', ');
        this.cdr.markForCheck();
      },
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }

  submitApplication(): void {
    const f = this.application;
    const body = { ...f, pipeSizeMm: Number(f.pipeSizeMm), latitude: f.latitude === '' ? null : Number(f.latitude),
      longitude: f.longitude === '' ? null : Number(f.longitude), aadhaarNumber: f.aadhaarNumber || null,
      documents: (f.documents || '').split(',').map((d: string) => d.trim()).filter((d: string) => d) };
    this.filing.set(true);
    this.water.post('/applications', body).subscribe({
      next: (a) => {
        this.filing.set(false);
        this.filed.set(a);
        this.resetApplication();
        this.dialog.showToast(`Application ${a.applicationNo} filed. You will get SMS updates.`, 'success');
      },
      error: (e) => {
        this.filing.set(false);
        this.dialog.showToast(errorText(e), 'error');
      },
    });
  }

  /** Another connection: lists the citizen's own properties and asks for a consumer number and mobile for any other. */
  change(): void {
    this.forget();
    this.account.set(null);
    this.order.set(null);
    this.receipt.set(null);
    this.bill.set(null);
  }

  private save(): void {
    try {
      sessionStorage.setItem(FOUND_KEY, JSON.stringify({ consumerNo: this.account().consumerNo, mobile: this.find.mobile }));
    } catch {
      /* storage blocked: the citizen enters it again after a refresh */
    }
  }

  private forget(): void {
    try {
      sessionStorage.removeItem(FOUND_KEY);
    } catch {
      /* nothing to clear */
    }
  }

  go(part: string): void {
    this.router.navigate(['/modules/wtr', 'citizen', part]);
  }

  showBill(b: any): void {
    // the consumer's own bill, with the verification QR and the UPI QR
    this.water.get<WaterBill>(`/citizen/bill/${encodeURIComponent(b.billNo)}`, { consumerNo: this.account().consumerNo, mobile: this.find.mobile })
      .subscribe({ next: (full) => this.bill.set(full), error: (e) => this.dialog.showToast(errorText(e), 'error') });
  }

  pay(): void {
    const a = this.account();
    this.water.post('/payments/online/initiate', { consumerNo: a.consumerNo, amount: Number(this.amount), channel: 'PORTAL' }).subscribe({
      next: (o) => this.order.set(o),
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }

  confirm(outcome: 'SUCCESS' | 'FAILURE'): void {
    this.water.post('/payments/online/stub-gateway', { orderId: this.order().orderId, outcome }).subscribe({
      next: (r) => {
        this.order.set(null);
        if (r.receipt) {
          this.receipt.set(r.receipt);
          this.dialog.showToast(`Paid. Receipt ${r.receipt.receiptNo} sent by SMS.`, 'success');
          this.refresh();
        } else {
          this.dialog.showToast('Payment did not go through. No money was taken; please try again.', 'warning');
        }
      },
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }

  refresh(): void {
    this.water.get('/citizen/lookup', { consumerNo: this.account().consumerNo, mobile: this.find.mobile }).subscribe({
      next: (a) => {
        this.account.set(a);
        this.amount = a.dues.netPayable;
      },
    });
  }

  photo(ev: Event, target: any): void {
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    this.water.upload(file, file.name).subscribe({ next: (r) => { target.photoRef = r.ref; this.cdr.markForCheck(); }, error: (e) => this.dialog.showToast(errorText(e), 'error') });
  }

  async locate(target: any): Promise<void> {
    try {
      const p = await currentPosition();
      target.latitude = p.lat;
      target.longitude = p.lng;
      this.cdr.markForCheck();
    } catch (e: any) {
      this.dialog.showToast(e.message, 'warning');
    }
  }

  submitReading(): void {
    const a = this.account();
    this.water.post('/citizen/self-reading', { consumerNo: a.consumerNo, mobileNumber: this.find.mobile, readingValue: Number(this.reading.value),
      photoRef: this.reading.photoRef, latitude: this.reading.latitude, longitude: this.reading.longitude }).subscribe({
      next: (r) => {
        this.dialog.showToast(r.status === 'PENDING_REVIEW' ? 'Reading received. It is unusual, so an officer will check it before billing.' : 'Reading received. Thank you.', 'success');
        this.reading = { value: null, photoRef: '', latitude: null, longitude: null };
      },
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }

  submitComplaint(): void {
    const a = this.account();
    this.water.post('/complaints', { ...this.complaint, source: 'PORTAL', consumerNo: a.consumerNo, complainantMobile: this.find.mobile,
      photoRef: this.complaint.photoRef || null }).subscribe({
      next: (c) => {
        this.dialog.showToast(`Complaint ${c.complaintNo} registered. You will get SMS updates.`, 'success');
        this.complaint = { complaintType: 'NO_SUPPLY', description: '', photoRef: '', latitude: null, longitude: null };
        this.refresh();
      },
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }
}
