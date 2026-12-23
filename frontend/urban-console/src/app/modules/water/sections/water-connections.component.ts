import { Component, DestroyRef, Input, OnInit, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { tap } from 'rxjs';
import { ConnectionDetail, ConnectionSummary, WaterAccess, WaterBill } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { DialogService } from '../../../core/services/dialog.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PJ_PAGE_SIZES, PaginationComponent, SkeletonRowsComponent,
  TagComponent,
} from '../../../shared/ui';
import { PtxRegister, wardText } from '../../property-tax/shared/ptx-register';
import { ConnectionPanelComponent, addressText, connectionTag } from '../dialogs/connection-panel/connection-panel.component';
import { WaterPlaceFormComponent } from '../dialogs/network/water-place-form.component';
import { WaterDocumentComponent } from '../water-document.component';
import { dmy, errorText, saveBlob, todayIso } from '../water-utils';

/**
 * Connection register (WB-07; PUROJAS spec 7.2), laid out like the Property Tax register: search by consumer number, old
 * number, name, mobile, address or UPIN, filters as removable chips, paging, and a record panel from the right. The panel's
 * "Full record" opens the record drawer: dues, bills, statement, readings, history (WB-08) and meters (WB-10, WB-11).
 */
@Component({
  selector: 'app-water-connections',
  standalone: true,
  imports: [
    CommonModule, FormsModule, IconComponent, PjMoneyPipe, FilterBarComponent, FieldComponent, TagComponent, SkeletonRowsComponent,
    EmptyStateComponent, ErrorStateComponent, PaginationComponent, ConnectionPanelComponent, WaterDocumentComponent, WaterPlaceFormComponent,
  ],
  templateUrl: './water-connections.component.html',
})
export class WaterConnectionsComponent implements OnInit {
  @Input() access!: WaterAccess;
  private water = inject(WaterService);
  private dialog = inject(DialogService);
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  i18n = inject(WaterI18nService);
  dmy = dmy;

  readonly statusOptions = [
    { value: '', label: 'Any' },
    { value: 'ACTIVE', label: 'Supplied' },
    { value: 'TEMP_DISCONNECTED', label: 'Disconnected for now' },
    { value: 'DISCONNECTED', label: 'Disconnected' },
    { value: 'CLOSED', label: 'Closed' },
  ];
  readonly paymentOptions = [
    { value: '', label: 'Any' },
    { value: 'PAID', label: 'Paid' },
    { value: 'DUE', label: 'This bill due' },
    { value: 'ARREARS', label: 'Older dues (arrears)' },
  ];

  /** A consumer number asked for in the address (?consumerNo=), opened once the list has loaded. */
  private wanted: string | null = null;

  readonly list = new PtxRegister(
    (q) => this.water.searchConnections(q).pipe(tap((page) => this.openWanted(page.items))),
    { wardId: '', status: '', category: '', paymentStatus: '', locationPending: '' },
    {
      wardId: (v) => wardText(this.access.wards, v, this.i18n.t('ward')),
      status: (v) => this.statusOptions.find((o) => o.value === v)?.label || v,
      category: (v) => this.categoryName(v),
      paymentStatus: (v) => this.paymentOptions.find((o) => o.value === v)?.label || v,
      locationPending: () => 'Map location still to capture',
    },
  );

  /** The full record, opened from the panel (or straight away when the connection is not in the list). */
  selected = signal<ConnectionDetail | null>(null);
  readonly placing = signal(false);
  tab = signal<string>('details');
  bills = signal<WaterBill[]>([]);
  ledger = signal<any[]>([]);
  readings = signal<any[]>([]);
  history = signal<any[]>([]);
  meters = signal<any[]>([]);
  doc = signal<WaterBill | null>(null);

  edit: any = {};
  meterForm: any = {};
  change: any = {};

  private destroyRef = inject(DestroyRef);

  ngOnInit(): void {
    this.list.limit.set(PJ_PAGE_SIZES[2]);
    // ?consumerNo= opens that connection: on arrival, and again when the top bar's search picks another one while this page is open
    let shown: string | null | undefined;
    this.route.queryParamMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((params) => {
      const q = params.get('consumerNo');
      if (shown !== undefined && q === shown) return;
      const first = shown === undefined;
      shown = q;
      if (q) {
        this.list.search.set(q);
        this.wanted = q;
      }
      if (first || q) this.list.reload();
    });
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  categoryName(code: string): string {
    const c = this.access.categories.find((x) => x.code === code);
    return c ? (this.i18n.lang() === 'te' ? c.nameTe : c.nameEn) : code;
  }

  tagOf(c: ConnectionSummary) {
    return connectionTag(c);
  }

  tagText(c: ConnectionSummary): string {
    const t = connectionTag(c);
    return t.text ?? this.i18n.t(t.key!);
  }

  address = addressText;

  /** What kind of connection, in a few words, under the address. */
  kind(c: ConnectionSummary): string {
    return `${this.categoryName(c.categoryCode)} · ${c.pipeSizeMm} mm · ${c.isMetered ? 'meter' : 'no meter'}`;
  }

  /** A connection asked for by number opens in the panel; one not in the list opens as the full record. */
  private openWanted(rows: ConnectionSummary[]): void {
    const no = this.wanted;
    if (!no) return;
    this.wanted = null;
    const want = no.toUpperCase();
    const row = rows.find((c) => c.consumerNo.toUpperCase() === want || (c.oldConsumerNo || '').toUpperCase() === want);
    if (row) this.list.open(row);
    else this.open(no);
  }

  /** The panel's "Full record": the panel closes first, so the record drawer is not hidden behind it. */
  openRecord(consumerNo: string): void {
    this.list.closePanel();
    this.open(consumerNo);
  }

  exportRegister(): void {
    this.water.getBlob('/export/connections?format=csv').subscribe({
      next: (b) => saveBlob(b, `water-connection-register-${todayIso()}.csv`),
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }

  open(consumerNo: string): void {
    this.water.connection(consumerNo).subscribe({
      next: (c) => {
        this.selected.set(c);
        this.doc.set(null);
        this.edit = { mobileNumber: '', email: c.email || '', doorNo: c.doorNo || '', address: c.address, upin: c.upin || '',
          oldAssessmentNo: c.oldAssessmentNo || '', supplyArea: c.supplyArea || '', latitude: c.latitude ?? '', longitude: c.longitude ?? '',
          reason: '' };
        this.meterForm = { serialNo: '', make: '', sizeMm: c.pipeSizeMm, sealNo: '', initialReading: 0, fixedOn: todayIso(),
          finalReadingOfOld: null, reason: '' };
        this.change = { appType: 'OWNER_CHANGE', applicantName: '', mobileNumber: '', categoryCode: c.categoryCode,
          pipeSizeMm: c.pipeSizeMm, reason: '', documents: '' };
        this.setTab(this.tab());
      },
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }

  close(): void {
    this.selected.set(null);
  }

  placed(done: unknown): void {
    this.placing.set(false);
    if (!done) return;
    this.dialog.showToast('Its place on the network is saved', 'success');
    this.open(this.selected()!.consumerNo);
  }

  /** The connection on the City Map, beside the property it is on and its tax. */
  viewOnMap(consumerNo: string): void {
    this.router.navigate(['/gis'], { queryParams: { focus: `connection:${consumerNo}` } });
  }

  setTab(t: string): void {
    this.tab.set(t);
    const c = this.selected();
    if (!c) return;
    const no = encodeURIComponent(c.consumerNo);
    const fail = (e: unknown) => this.dialog.showToast(errorText(e), 'error');
    if (t === 'bills') this.water.bills(c.consumerNo).subscribe({ next: (b) => this.bills.set(b), error: fail });
    if (t === 'ledger') this.water.get(`/connections/${no}/ledger`).subscribe({ next: (r) => this.ledger.set(r), error: fail });
    if (t === 'readings') this.water.get(`/connections/${no}/readings`).subscribe({ next: (r) => this.readings.set(r), error: fail });
    if (t === 'history') this.water.get(`/connections/${no}/history`).subscribe({ next: (r) => this.history.set(r), error: fail });
    if (t === 'meters') this.water.get(`/connections/${no}/meters`).subscribe({ next: (r) => this.meters.set(r), error: fail });
  }

  showBill(b: WaterBill): void {
    this.water.bill(b.billNo).subscribe({ next: (full) => this.doc.set(full), error: (e) => this.dialog.showToast(errorText(e), 'error') });
  }

  async requestAdjustment(b: WaterBill): Promise<void> {
    const amount = await this.dialog.prompt({ title: `Correct bill ${b.billNo}`, inputLabel: 'Amount (negative reduces the bill)',
      placeholder: '-120.50', required: true });
    if (amount === null) return;
    const reason = await this.dialog.prompt({ title: 'Reason for the correction', inputLabel: 'Reason', required: true });
    if (!reason) return;
    this.water.post(`/bills/${encodeURIComponent(b.billNo)}/adjustments`, { amount: Number(amount), reason }).subscribe({
      next: (r) => this.dialog.showToast(r.message, 'success'),
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }

  saveEdit(): void {
    const c = this.selected()!;
    const body: any = { reason: this.edit.reason };
    ['email', 'doorNo', 'address', 'upin', 'oldAssessmentNo', 'supplyArea'].forEach((k) => {
      if ((this.edit[k] ?? '') !== ((c as any)[k] ?? '')) body[k] = this.edit[k];
    });
    if (this.edit.mobileNumber) body.mobileNumber = this.edit.mobileNumber;
    if (String(this.edit.latitude) !== String(c.latitude ?? '') || String(this.edit.longitude) !== String(c.longitude ?? '')) {
      body.latitude = this.edit.latitude === '' ? null : Number(this.edit.latitude);
      body.longitude = this.edit.longitude === '' ? null : Number(this.edit.longitude);
    }
    this.water.patch(`/connections/${encodeURIComponent(c.consumerNo)}`, body).subscribe({
      next: (r) => {
        this.dialog.showToast(`${r.message}: ${r.changedFields.join(', ')}`, 'success');
        this.open(c.consumerNo);
        this.list.load();
      },
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }

  saveMeter(): void {
    const c = this.selected()!;
    const body = { ...this.meterForm };
    if (!c.meter) delete body.finalReadingOfOld;
    this.water.post(`/connections/${encodeURIComponent(c.consumerNo)}/meter`, body).subscribe({
      next: (r) => {
        this.dialog.showToast(r.message, 'success');
        this.open(c.consumerNo);
      },
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }

  async meterStatus(status: 'ACTIVE' | 'FAULTY'): Promise<void> {
    const c = this.selected()!;
    const reason = await this.dialog.prompt({ title: `Mark meter ${status}`, inputLabel: 'Reason', required: true });
    if (!reason) return;
    this.water.post(`/connections/${encodeURIComponent(c.consumerNo)}/meter/status`, { status, reason }).subscribe({
      next: (r) => {
        this.dialog.showToast(r.message, 'success');
        this.open(c.consumerNo);
      },
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }

  fileChange(): void {
    const c = this.selected()!;
    const ch = this.change;
    const body: any = { appType: ch.appType, consumerNo: c.consumerNo, channel: 'COUNTER', consent: true, reason: ch.reason,
      documents: (ch.documents || '').split(',').map((d: string) => d.trim()).filter((d: string) => d) };
    if (ch.appType === 'OWNER_CHANGE') Object.assign(body, { applicantName: ch.applicantName, mobileNumber: ch.mobileNumber });
    if (ch.appType === 'CATEGORY_CHANGE') body.categoryCode = ch.categoryCode;
    if (ch.appType === 'PIPE_SIZE_CHANGE') body.pipeSizeMm = Number(ch.pipeSizeMm);
    this.water.post('/applications', body).subscribe({
      next: (a) => this.dialog.showToast(`Application ${a.applicationNo} filed. Track it under Applications.`, 'success'),
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }

  async uploadDoc(ev: Event): Promise<void> {
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    this.water.upload(file, file.name).subscribe({
      next: (r) => {
        this.change.documents = [this.change.documents, r.ref].filter((x) => x).join(', ');
        this.dialog.showToast('Document uploaded', 'success');
      },
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }
}
