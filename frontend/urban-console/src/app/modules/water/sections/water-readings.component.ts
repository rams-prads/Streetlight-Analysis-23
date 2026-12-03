import { Component, Input, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Page } from '../../../core/models/ptx.model';
import { RouteProgress, WaterAccess, WaterReading } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { dateText } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { WaterReadingReviewDialogComponent, readingFlagText, readingSourceText } from '../dialogs/reading-review-dialog/water-reading-review-dialog.component';
import { errorText, newKey } from '../water-utils';

/**
 * Meter readings: route progress (WB-12), readings held back for a check (WB-15), the bulk and automatic reading intake
 * (WB-19) and the meter register (WB-10). The two lists follow the PUROJAS register layout (spec 7.2); a held reading is
 * checked in its own dialog; outcomes show on the page, never in a toast.
 */
@Component({
  selector: 'app-water-readings',
  standalone: true,
  imports: [
    FormsModule, FilterBarComponent, FieldComponent, TagComponent, SkeletonRowsComponent, EmptyStateComponent, ErrorStateComponent,
    PaginationComponent, PtxOutcomeComponent, WaterReadingReviewDialogComponent,
  ],
  templateUrl: './water-readings.component.html',
})
export class WaterReadingsComponent implements OnInit {
  @Input() access!: WaterAccess;
  private water = inject(WaterService);
  i18n = inject(WaterI18nService);
  readonly dateText = dateText;
  readonly flagText = readingFlagText;
  readonly sourceText = readingSourceText;
  readonly notice = signal<PtxOutcome | null>(null);

  // routes
  cycle = '';
  readonly routes = signal<RouteProgress[]>([]);
  routeForm = { code: '', name: '', wardId: '', readerUsername: '' };
  readonly routeTried = signal(false);
  assign = { routeId: '', consumerNos: '' };

  // readings held back
  readonly statusOptions = [
    { value: 'PENDING_REVIEW', label: 'To check' },
    { value: 'ACCEPTED', label: 'Accepted' },
    { value: 'REJECTED', label: 'Rejected' },
    { value: '', label: 'Any' },
  ];
  readonly queue = new PtxRegister(
    (q) => this.water.readings(q),
    { status: 'PENDING_REVIEW', routeId: '' },
    {
      status: (v) => this.statusOptions.find((o) => o.value === v)?.label || v,
      routeId: (v) => `Route ${this.routes().find((r) => r.id === v)?.code || v}`,
    },
  );
  readonly reviewing = signal<WaterReading | null>(null);
  /** The queue's own "to check" view is not a narrowed search: only a search, a route or another status is. */
  readonly queueNarrowed = computed(() => !!this.queue.search().trim() || !!this.queue.filters()['routeId']
    || this.queue.filters()['status'] !== 'PENDING_REVIEW');

  // bulk intake
  bulkText = 'consumerNo,readingValue,noReadingReason,readingAt\n';
  bulkSource: 'BULK' | 'AMR' | 'OFFICE' = 'BULK';
  readonly bulkResult = signal<any>(null);
  readonly bulkError = signal('');
  readonly sending = signal(false);

  // meters
  readonly meterStatuses = [
    { value: '', label: 'Any' },
    { value: 'ACTIVE', label: 'Working' },
    { value: 'FAULTY', label: 'Not working' },
    { value: 'REPLACED', label: 'Replaced' },
    { value: 'REMOVED', label: 'Removed' },
  ];
  readonly meters = new PtxRegister(
    (q) => this.water.get<Page<any>>('/meters', q),
    { status: '' },
    { status: (v) => this.meterStatuses.find((o) => o.value === v)?.label || v },
  );

  ngOnInit(): void {
    this.water.get('/cycles/current').subscribe({
      next: (c) => {
        this.cycle = c.cycle;
        this.loadRoutes();
      },
      error: (e) => this.notice.set({ tone: 'error', text: `The current cycle could not be loaded: ${errorText(e)}` }),
    });
    this.queue.load();
    this.meters.load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  // ---- routes ---------------------------------------------------------------------------------------------------

  loadRoutes(): void {
    this.water.routes(this.cycle).subscribe({
      next: (r) => this.routes.set(r),
      error: (e) => this.notice.set({ tone: 'error', text: `The routes could not be loaded: ${errorText(e)}` }),
    });
  }

  routeError(): string {
    return this.routeTried() && !this.routeForm.code.trim() ? 'Give the route a short code' : '';
  }

  createRoute(): void {
    this.routeTried.set(true);
    if (this.routeError()) return;
    const f = this.routeForm;
    this.water.post<any>('/routes', { ...f, code: f.code.trim(), wardId: f.wardId || null, readerUsername: f.readerUsername.trim() || null }).subscribe({
      next: (r) => {
        this.notice.set({ tone: 'ok', text: `Route ${r.code} is created.` });
        this.routeForm = { code: '', name: '', wardId: '', readerUsername: '' };
        this.routeTried.set(false);
        this.loadRoutes();
      },
      error: (e) => this.notice.set({ tone: 'error', text: `The route was not created: ${errorText(e)}` }),
    });
  }

  assignConnections(): void {
    const nos = this.assign.consumerNos.split(/[\s,]+/).map((s) => s.trim()).filter((s) => s);
    if (!this.assign.routeId || !nos.length) {
      this.notice.set({ tone: 'warn', text: 'Choose a route and enter at least one consumer number.' });
      return;
    }
    this.water.post<any>(`/routes/${this.assign.routeId}/assign`, { consumerNos: nos }).subscribe({
      next: (r) => {
        this.notice.set({ tone: 'ok', text: r.message || `${nos.length} connections are put on the route.` });
        this.assign.consumerNos = '';
        this.loadRoutes();
      },
      error: (e) => this.notice.set({ tone: 'error', text: `The connections were not put on the route: ${errorText(e)}` }),
    });
  }

  // ---- held readings --------------------------------------------------------------------------------------------

  readingTag(r: WaterReading): { tone: 'done' | 'pending' | 'problem' | 'neutral'; text: string } {
    if (r.status === 'ACCEPTED') return { tone: 'done', text: 'Accepted' };
    if (r.status === 'REJECTED') return { tone: 'problem', text: 'Rejected' };
    return { tone: 'pending', text: 'To check' };
  }

  reviewed(text: string | null): void {
    this.reviewing.set(null);
    if (!text) return;
    this.notice.set({ tone: 'ok', text });
    this.queue.load();
    this.loadRoutes();
  }

  // ---- bulk intake ----------------------------------------------------------------------------------------------

  loadFile(ev: Event): void {
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    file.text().then((t) => (this.bulkText = t));
  }

  submitBulk(): void {
    this.bulkError.set('');
    const lines = this.bulkText.split(/\r?\n/).map((l) => l.trim()).filter((l) => l);
    const head = (lines[0] || '').split(',').map((h) => h.trim());
    const idx = (n: string) => head.indexOf(n);
    if (idx('consumerNo') < 0) {
      this.bulkError.set('Start with a header line that has a consumerNo column');
      return;
    }
    if (lines.length < 2) {
      this.bulkError.set('Add at least one reading under the header line');
      return;
    }
    const readings = lines.slice(1).map((line) => {
      const c = line.split(',').map((x) => x.trim());
      const value = idx('readingValue') >= 0 ? c[idx('readingValue')] : '';
      const reason = idx('noReadingReason') >= 0 ? c[idx('noReadingReason')] : '';
      const at = idx('readingAt') >= 0 ? c[idx('readingAt')] : '';
      return { consumerNo: c[idx('consumerNo')], readingValue: value === '' ? null : Number(value), noReadingReason: reason || null,
        readingAt: at || null, clientRef: `bulk-${newKey()}` };
    });
    this.sending.set(true);
    this.water.post<any>('/readings/intake', { source: this.bulkSource, readings }).subscribe({
      next: (r) => {
        this.sending.set(false);
        this.bulkResult.set(r);
        this.queue.load();
        this.loadRoutes();
      },
      error: (e) => {
        this.sending.set(false);
        this.bulkError.set(`The readings were not taken in: ${errorText(e)}`);
      },
    });
  }

  resultText(result: string): string {
    return ({ STORED: 'Taken in', DUPLICATE_IGNORED: 'Already in', ERROR: 'Not taken in' } as Record<string, string>)[result]
      || (result || '').toLowerCase();
  }

  meterTag(status: string): { tone: 'done' | 'problem' | 'neutral'; text: string } {
    if (status === 'ACTIVE') return { tone: 'done', text: 'Working' };
    if (status === 'FAULTY') return { tone: 'problem', text: 'Not working' };
    return { tone: 'neutral', text: this.meterStatuses.find((o) => o.value === status)?.label || status };
  }
}
