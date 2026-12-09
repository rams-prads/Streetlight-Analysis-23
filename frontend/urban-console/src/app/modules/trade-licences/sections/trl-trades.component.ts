import { Component, Injectable, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { TrlAccess, TrlClass, TrlRegisterSummary, TrlTradeRow, TrlWard } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { dateText, moneyWhole, plural } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent,
  TagComponent,
} from '../../../shared/ui';
import { statusOf } from '../trl-utils';

/** The quick views above the register: what this year's licence row says. */
interface Quick { key: string; label: string; query: { status?: string; renewal?: string }; count: (s: TrlRegisterSummary) => number }

const QUICK: Quick[] = [
  { key: 'all', label: 'All', query: {}, count: (s) => s.total },
  { key: 'force', label: 'In force', query: { status: 'IN_FORCE' }, count: (s) => s.inForce },
  { key: 'none', label: 'Not renewed', query: { status: 'NOT_RENEWED' }, count: (s) => s.notRenewed },
  { key: 'new', label: 'New this year', query: { renewal: 'NEW' }, count: (s) => s.newThisYear },
  { key: 'ontime', label: 'Renewed on time', query: { renewal: 'ON_TIME' }, count: (s) => s.renewedOnTime },
  { key: 'late', label: 'Renewed late', query: { renewal: 'LATE' }, count: (s) => s.renewedLate },
];

const NOUNS: Record<string, [string, string]> = {
  all: ['trade', 'trades'], force: ['trade in force', 'trades in force'], none: ['trade not renewed', 'trades not renewed'],
  new: ['new trade', 'new trades'], ontime: ['renewal on time', 'renewals on time'], late: ['late renewal', 'late renewals'],
};

/**
 * The register's state lives for the visit, so opening a trade and coming back keeps the search, filters and page.
 * It starts again when the city changes.
 */
@Injectable({ providedIn: 'root' })
export class TrlTradesState {
  private trl = inject(TrlService);
  readonly quick = signal('all');
  tenantId = '';
  wardLabels: Record<string, string> = {};
  classLabels: Record<string, string> = {};
  readonly list = new PjRegister<TrlTradeRow, { wardId: string; classCode: string }>(
    (q) => this.trl.get<PjPage<TrlTradeRow>>('/establishments', { ...q, ...(QUICK.find((x) => x.key === this.quick())?.query ?? {}) }),
    { wardId: '', classCode: '' },
    { wardId: (v) => this.wardLabels[v] || 'Ward', classCode: (v) => this.classLabels[v] || `Class ${v}` },
  );
}

/** Trades (TRL-T18): every establishment the city has licensed, opening to each trade's record. */
@Component({
  selector: 'app-trl-trades',
  standalone: true,
  imports: [RouterLink, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent, ErrorStateComponent, TagComponent],
  templateUrl: './trl-trades.component.html',
})
export class TrlTradesComponent implements OnInit {
  readonly access = input.required<TrlAccess>();
  readonly navigate = output<string>();
  private trl = inject(TrlService);
  private route = inject(ActivatedRoute);
  readonly state = inject(TrlTradesState);
  readonly list = this.state.list;
  readonly quick = QUICK;

  readonly summary = signal<TrlRegisterSummary | null>(null);
  readonly wards = signal<TrlWard[]>([]);
  readonly classes = signal<TrlClass[]>([]);
  readonly statusOf = statusOf;
  readonly money = moneyWhole;

  /** The page's answer in one sentence. */
  readonly answer = computed(() => {
    const s = this.summary();
    if (!s) return '';
    const a = this.access();
    const parts = [`${plural(s.total, 'trade')} on the register; ${s.inForce.toLocaleString('en-IN')} hold a licence for ${s.yearLabel}`];
    if (s.notRenewed) parts.push(`${s.notRenewed.toLocaleString('en-IN')} have not renewed since their licence ended on ${dateText(this.endedOn(a))}`);
    return parts.join(', and ') + '.';
  });

  readonly narrowed = computed(() => this.list.narrowed() || this.state.quick() !== 'all');
  /** What the counter calls the rows in each view: "Showing 1 to 20 of 271 trades not renewed". */
  readonly noun = computed<[string, string]>(() => NOUNS[this.state.quick()] ?? NOUNS['all']);

  ngOnInit(): void {
    const tenant = this.access().tenantId;
    if (this.state.tenantId !== tenant) {
      this.state.tenantId = tenant;
      this.state.quick.set('all');
      this.list.filters.set({ wardId: '', classCode: '' });
      this.list.search.set('');
      this.list.skip.set(0);
      this.list.limit.set(20);
    }
    // Home's keys open the register on one view (?show=ontime); Reports opens it on a ward, a fee class or a trade
    // (?wardId=, ?classCode=, ?search=), starting from a clean search
    const q = this.route.snapshot.queryParamMap;
    const show = q.get('show');
    if (q.has('wardId') || q.has('classCode') || q.has('search')) {
      this.state.quick.set('all');
      this.list.filters.set({ wardId: q.get('wardId') || '', classCode: q.get('classCode') || '' });
      this.list.search.set(q.get('search') || '');
      this.list.skip.set(0);
    }
    if (show && QUICK.some((x) => x.key === show)) {
      this.state.quick.set(show);
      this.list.skip.set(0);
    }
    this.list.load();
    this.trl.get<TrlRegisterSummary>('/establishments/summary').subscribe({ next: (s) => this.summary.set(s), error: () => this.summary.set(null) });
    this.trl.wards().subscribe((w) => {
      this.wards.set(w);
      this.state.wardLabels = Object.fromEntries(w.map((x) => [x.id, `Ward ${x.number}, ${x.name}`]));
      this.list.filters.update((f) => ({ ...f }));
    });
    this.trl.classes().subscribe((c) => {
      this.classes.set(c);
      this.state.classLabels = Object.fromEntries(c.map((x) => [x.code, x.name]));
      this.list.filters.update((f) => ({ ...f }));
    });
  }

  /** The day last year's licences ended: 31 March of the year this licence year starts. */
  endedOn(a: TrlAccess): string {
    return `${a.licenceYear}-03-31`;
  }

  setQuick(key: string): void {
    this.state.quick.set(key);
    this.list.reload();
  }

  count(q: Quick): string {
    const s = this.summary();
    return s ? q.count(s).toLocaleString('en-IN') : '';
  }

  clearAll(): void {
    this.state.quick.set('all');
    this.list.clear();
  }
}
